using System;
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

    internal sealed class Sender : IDisposable
    {
        private readonly AutoResetEvent ready = new AutoResetEvent(false);
        private readonly Thread thread;
        private readonly object lifecycle = new object();
        private Snapshot latest, ending;
        private bool stopped;
        private Exception error;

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
                Interlocked.Exchange(ref ending, packet);
            }
            else Interlocked.Exchange(ref latest, packet);
            ready.Set();
        }

        internal Exception TakeError() => Interlocked.Exchange(ref error, null);

        private void Run(int port)
        {
            var address = new IPEndPoint(IPAddress.Loopback, port);
            var serializer = new DataContractJsonSerializer(typeof(Snapshot));
            using (var buffer = new MemoryStream(2048))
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
                        try
                        {
                            if (socket == null)
                                socket = new Socket(AddressFamily.InterNetwork, SocketType.Dgram, ProtocolType.Udp)
                                { Blocking = false };
                            if (end != null && next?.session_id != end.session_id) Send(end);
                            if (next != null && (end == null || next.session_id != end.session_id))
                            {
                                if (lastSession != next.session_id)
                                {
                                    Send(new Snapshot { type = "hello", session_id = next.session_id, status = next.status,
                                        session_started_ms = next.session_started_ms });
                                    lastSession = next.session_id;
                                }
                                Send(next);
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

                void Send(Snapshot packet)
                {
                    buffer.SetLength(0);
                    serializer.WriteObject(buffer, packet);
                    if (buffer.Length > 8192) throw new IOException("Telemetry exceeded 8 KiB");
                    socket.SendTo(buffer.GetBuffer(), 0, (int)buffer.Length, SocketFlags.None, address);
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
