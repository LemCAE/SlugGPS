using System;
using System.Collections.Generic;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Runtime.Serialization;
using System.Runtime.Serialization.Json;
using System.Threading;

namespace SlugGPS
{
    [DataContract]
    internal sealed class Snapshot
    {
        [DataMember] public int protocol_version = 1;
        [DataMember] public string type = "snapshot";
        [DataMember] public string source = "game";
        [DataMember] public string session_id;
        [DataMember] public long sequence;
        [DataMember] public long? session_started_ms;
        [DataMember] public string game_version = RainWorld.GAME_VERSION_STRING;
        [DataMember] public string game_mode, campaign, map_variant, status, region, rain_state, shelter;
        [DataMember] public int? cycle, karma, karma_cap;
        [DataMember] public float? rain_remaining_seconds;
        [DataMember] public PlayerSample[] players = Array.Empty<PlayerSample>();
    }

    [DataContract]
    internal sealed class PlayerSample
    {
        [DataMember] public string id, room, region;
        [DataMember] public bool? is_local, alive, in_shortcut, realized;
        [DataMember] public float? x, y;
        [DataMember] public int? width_tiles, height_tiles, food, food_required, food_max;
        [DataMember(EmitDefaultValue = false)] public int? shortcut_tile_x, shortcut_tile_y;
    }

    [DataContract]
    internal sealed class CreatureSnapshot
    {
        [DataMember] public int protocol_version = 1;
        [DataMember] public string type = "creatures_snapshot";
        [DataMember] public string source = "game";
        [DataMember] public string session_id;
        [DataMember] public long sequence;
        [DataMember(EmitDefaultValue = false)] public long? session_started_ms;
        [DataMember] public long frame_id;
        [DataMember] public string scope = "realized";
        [DataMember(EmitDefaultValue = false)] public string game_version = RainWorld.GAME_VERSION_STRING;
        [DataMember(EmitDefaultValue = false)] public string campaign, map_variant, status, region;
        [DataMember] public int part_index;
        [DataMember] public int part_count = 1;
        [DataMember] public bool complete = true;
        [DataMember] public bool truncated;
        [DataMember(EmitDefaultValue = false)] public int? total_count;
        [DataMember(EmitDefaultValue = false)] public long? sampled_at_ms;
        [DataMember] public CreatureSample[] creatures = Array.Empty<CreatureSample>();
    }

    [DataContract]
    internal sealed class CreatureSample
    {
        [DataMember] public string id, species;
        [DataMember(EmitDefaultValue = false)] public string room, region, variant, relation;
        [DataMember] public string precision = "unavailable";
        [DataMember(EmitDefaultValue = false)] public float? x, y, vx, vy, body_size;
        [DataMember(EmitDefaultValue = false)] public int? width_tiles, height_tiles, tile_x, tile_y, shortcut_tile_x, shortcut_tile_y, node;
        [DataMember] public bool? alive, realized, in_shortcut, in_den;
    }

    internal sealed class Sender : IDisposable
    {
        internal const int MaxCreatureDatagramBytes = 6400;
        internal const int MaxCreatureParts = 32;

        private readonly AutoResetEvent ready = new AutoResetEvent(false);
        private readonly Thread thread;
        private readonly object lifecycle = new object();
        private Snapshot latest, ending;
        private CreatureSnapshot[] latestRealizedCreatures, latestAbstractCreatures;
        private bool stopped;
        private Exception error;

        internal long PacketsSent;
        internal long CreaturePacketsSent;
        internal double LastSerializeMs;

        internal Sender(int port)
        {
            thread = new Thread(() => Run(port)) { IsBackground = true, Name = "SlugGPS UDP" };
            thread.Start();
        }

        internal void Publish(Snapshot packet)
        {
            if (packet.type == "session_end")
            {
                Interlocked.Exchange(ref latest, null);
                Interlocked.Exchange(ref latestRealizedCreatures, null);
                Interlocked.Exchange(ref latestAbstractCreatures, null);
                Interlocked.Exchange(ref ending, packet);
            }
            else Interlocked.Exchange(ref latest, packet);
            ready.Set();
        }

        internal void PublishCreatures(CreatureSnapshot[] packets, string scope)
        {
            if (packets == null || packets.Length == 0) return;
            if (scope == "abstract")
                Interlocked.Exchange(ref latestAbstractCreatures, packets);
            else
                Interlocked.Exchange(ref latestRealizedCreatures, packets);
            ready.Set();
        }

        internal void ClearPendingCreatures()
        {
            Interlocked.Exchange(ref latestRealizedCreatures, null);
            Interlocked.Exchange(ref latestAbstractCreatures, null);
        }

        internal static CreatureSnapshot[] ChunkCreatures(
            CreatureSnapshot template,
            IList<CreatureSample> items,
            int maxBytes = MaxCreatureDatagramBytes,
            int maxParts = MaxCreatureParts)
        {
            if (items == null || items.Count == 0)
            {
                var empty = CloneHeader(template, 0, 1, true, template.truncated, 0, Array.Empty<CreatureSample>());
                return new[] { empty };
            }

            var itemSerializer = new DataContractJsonSerializer(typeof(CreatureSample));
            var headerSerializer = new DataContractJsonSerializer(typeof(CreatureSnapshot));
            var headerEstimate = CloneHeader(template, maxParts - 1, maxParts, true, true, items.Count, Array.Empty<CreatureSample>());
            int headerBytes;
            using (var ms = new MemoryStream(512))
            {
                headerSerializer.WriteObject(ms, headerEstimate);
                headerBytes = (int)ms.Length + 32;
            }

            int payloadBudget = Math.Max(512, maxBytes - headerBytes);
            var chunks = new List<List<CreatureSample>>();
            var current = new List<CreatureSample>();
            int currentBytes = 0;

            using (var itemBuffer = new MemoryStream(512))
            {
                for (int i = 0; i < items.Count; i++)
                {
                    itemBuffer.SetLength(0);
                    itemSerializer.WriteObject(itemBuffer, items[i]);
                    int size = (int)itemBuffer.Length + 1;
                    if (current.Count > 0 && currentBytes + size > payloadBudget)
                    {
                        if (chunks.Count + 1 >= maxParts)
                        {
                            template.truncated = true;
                            break;
                        }
                        chunks.Add(current);
                        current = new List<CreatureSample>();
                        currentBytes = 0;
                    }
                    if (size > payloadBudget && current.Count == 0)
                    {
                        continue;
                    }
                    current.Add(items[i]);
                    currentBytes += size;
                }
            }
            if (current.Count > 0 && chunks.Count < maxParts)
                chunks.Add(current);
            if (chunks.Count == 0)
                chunks.Add(new List<CreatureSample>());

            int totalEmitted = 0;
            for (int i = 0; i < chunks.Count; i++) totalEmitted += chunks[i].Count;
            bool truncated = template.truncated || totalEmitted < items.Count;
            var result = new CreatureSnapshot[chunks.Count];
            for (int i = 0; i < chunks.Count; i++)
            {
                result[i] = CloneHeader(template, i, chunks.Count, true, truncated, items.Count, chunks[i].ToArray());
            }
            return result;
        }

        private static CreatureSnapshot CloneHeader(
            CreatureSnapshot src, int partIndex, int partCount, bool complete, bool truncated,
            int totalCount, CreatureSample[] items)
        {
            return new CreatureSnapshot
            {
                protocol_version = src.protocol_version,
                type = src.type,
                source = src.source,
                session_id = src.session_id,
                sequence = src.sequence + partIndex,
                session_started_ms = src.session_started_ms,
                frame_id = src.frame_id,
                scope = src.scope,
                game_version = src.game_version,
                campaign = src.campaign,
                map_variant = src.map_variant,
                status = src.status,
                region = src.region,
                part_index = partIndex,
                part_count = partCount,
                complete = complete,
                truncated = truncated,
                total_count = totalCount,
                sampled_at_ms = src.sampled_at_ms,
                creatures = items
            };
        }

        internal Exception TakeError() => Interlocked.Exchange(ref error, null);

        private void Run(int port)
        {
            var address = new IPEndPoint(IPAddress.Loopback, port);
            var playerSerializer = new DataContractJsonSerializer(typeof(Snapshot));
            var creatureSerializer = new DataContractJsonSerializer(typeof(CreatureSnapshot));
            var watch = new System.Diagnostics.Stopwatch();
            using (var buffer = new MemoryStream(8192))
            {
                Socket socket = null;
                string lastSession = null;
                try
                {
                    for (;;)
                    {
                        ready.WaitOne();
                        bool finish;
                        lock (lifecycle) finish = stopped;
                        var next = Interlocked.Exchange(ref latest, null);
                        var end = Interlocked.Exchange(ref ending, null);
                        var realizedCreatures = Interlocked.Exchange(ref latestRealizedCreatures, null);
                        var abstractCreatures = Interlocked.Exchange(ref latestAbstractCreatures, null);
                        try
                        {
                            if (socket == null)
                                socket = new Socket(AddressFamily.InterNetwork, SocketType.Dgram, ProtocolType.Udp)
                                { Blocking = false };
                            if (end != null && next?.session_id != end.session_id) SendObject(playerSerializer, end);
                            if (next != null && (end == null || next.session_id != end.session_id))
                            {
                                if (lastSession != next.session_id)
                                {
                                    SendObject(playerSerializer, new Snapshot
                                    {
                                        type = "hello",
                                        session_id = next.session_id,
                                        status = next.status,
                                        session_started_ms = next.session_started_ms
                                    });
                                    lastSession = next.session_id;
                                }
                                SendObject(playerSerializer, next);
                            }
                            if (end == null)
                            {
                                SendCreatureBatch(realizedCreatures, lastSession);
                                SendCreatureBatch(abstractCreatures, lastSession);
                            }
                        }
                        catch (Exception ex) when (ex is SocketException || ex is SerializationException || ex is IOException)
                        {
                            Interlocked.Exchange(ref error, ex);
                        }
                        if (finish) break;
                    }
                }
                finally
                {
                    socket?.Dispose();
                    ready.Dispose();
                }

                void SendCreatureBatch(CreatureSnapshot[] batch, string activeSession)
                {
                    if (batch == null || activeSession == null) return;
                    watch.Restart();
                    for (int i = 0; i < batch.Length; i++)
                    {
                        if (batch[i].session_id != activeSession) continue;
                        SendObject(creatureSerializer, batch[i]);
                        Interlocked.Increment(ref CreaturePacketsSent);
                    }
                    watch.Stop();
                    LastSerializeMs = watch.Elapsed.TotalMilliseconds;
                }

                void SendObject(DataContractJsonSerializer serializer, object packet)
                {
                    buffer.SetLength(0);
                    serializer.WriteObject(buffer, packet);
                    if (buffer.Length > 8192) throw new IOException("Telemetry exceeded 8 KiB");
                    socket.SendTo(buffer.GetBuffer(), 0, (int)buffer.Length, SocketFlags.None, address);
                    Interlocked.Increment(ref PacketsSent);
                }
            }
        }

        public void Dispose()
        {
            lock (lifecycle)
            {
                if (stopped) return;
                stopped = true;
                ready.Set();
            }
        }
    }
}
