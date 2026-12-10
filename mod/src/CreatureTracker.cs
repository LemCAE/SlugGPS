using System;
using System.Collections.Generic;
using System.Diagnostics;
using MoreSlugcats;
using RWCustom;
using UnityEngine;

namespace SlugGPS
{
    internal sealed class CreatureTrackerConfig
    {
        public bool Enabled = true;
        public int RealizedFrequency = 10;
        public int AbstractFrequency = 2;
        public int MaxRealizedCount = 120;
        public int MaxAbstractCount = 240;
        public int RealizedMaxRoomDistance = -1;
        public int AbstractMaxRoomDistance = -1;
    }

    internal sealed class CreatureTracker
    {
        private readonly CreatureTrackerConfig config;
        private readonly Stopwatch captureWatch = new Stopwatch();
        private readonly HashSet<int> playerEntityNumbers = new HashSet<int>();
        private readonly HashSet<int> seenEntityNumbers = new HashSet<int>();
        private readonly HashSet<int> realizedEntityNumbers = new HashSet<int>();
        private readonly Dictionary<int, int> roomDistances = new Dictionary<int, int>(128);
        private readonly Queue<int> bfsQueue = new Queue<int>(64);
        private readonly Dictionary<int, (string room, bool? alive, bool inShortcut, bool inDen)> previousRealized =
            new Dictionary<int, (string, bool?, bool, bool)>(64);

        private double nextRealizedAt;
        private double nextAbstractAt;
        private long creatureSequence;
        private long realizedFrameId;
        private long abstractFrameId;
        private int previousActiveRoomCount = -1;
        private int previousPlayerRoom = -1;
        private bool sentEmptyRealized;
        private bool sentEmptyAbstract;

        internal double LastCaptureMs { get; private set; }

        internal CreatureTracker(CreatureTrackerConfig config)
        {
            this.config = config;
        }

        internal void Reset()
        {
            nextRealizedAt = 0;
            nextAbstractAt = 0;
            creatureSequence = 0;
            realizedFrameId = 0;
            abstractFrameId = 0;
            previousActiveRoomCount = -1;
            previousPlayerRoom = -1;
            sentEmptyRealized = false;
            sentEmptyAbstract = false;
            previousRealized.Clear();
            realizedEntityNumbers.Clear();
        }

        internal void Tick(
            RainWorldGame game,
            Sender sender,
            Meadow meadow,
            string sessionId,
            long sessionStartedMs,
            string region,
            string status,
            double now)
        {
            if (!config.Enabled || game == null || game.world == null || status == "menu" || status == "ended")
            {
                return;
            }

            double realizedInterval = 1.0 / Math.Max(1, Math.Min(30, config.RealizedFrequency));
            double abstractInterval = 1.0 / Math.Max(1, Math.Min(10, config.AbstractFrequency));
            if (status == "paused")
            {
                realizedInterval = Math.Max(realizedInterval, 0.5);
                abstractInterval = Math.Max(abstractInterval, 1.0);
            }

            var world = game.world;
            int activeRoomCount = world.activeRooms?.Count ?? 0;
            int playerRoom = ResolvePrimaryPlayerRoomIndex(game, meadow);
            bool activeRoomsChanged = activeRoomCount != previousActiveRoomCount || playerRoom != previousPlayerRoom;
            previousActiveRoomCount = activeRoomCount;
            previousPlayerRoom = playerRoom;

            bool realizedChanged = DetectRealizedTransitions(game, world);
            bool dueRealized = now >= nextRealizedAt || realizedChanged || activeRoomsChanged;
            bool dueAbstract = config.MaxAbstractCount > 0 && (now >= nextAbstractAt || activeRoomsChanged);

            if (!dueRealized && !dueAbstract)
            {
                return;
            }

            captureWatch.Restart();
            try
            {
                BuildPlayerExclusionSet(game);
                var primaryPlayer = ResolvePrimaryPlayer(game, meadow);
                ComputeRoomDistances(world, playerRoom);

                long sampledAtMs = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds();
                string campaign = game.IsStorySession ? game.StoryCharacter?.value : null;
                string mapVariant = ModManager.MSC ? "downpour" : "base";

                if (dueRealized)
                {
                    nextRealizedAt = now + realizedInterval;
                    var realized = CaptureRealized(game, world, meadow, primaryPlayer, region, out bool truncated);
                    if (realized.Count > 0 || !sentEmptyRealized)
                    {
                        sentEmptyRealized = realized.Count == 0;
                        var template = new CreatureSnapshot
                        {
                            session_id = sessionId,
                            sequence = creatureSequence + 1,
                            session_started_ms = sessionStartedMs,
                            frame_id = ++realizedFrameId,
                            scope = "realized",
                            campaign = campaign,
                            map_variant = mapVariant,
                            status = status,
                            region = region,
                            truncated = truncated,
                            sampled_at_ms = sampledAtMs
                        };
                        var packets = Sender.ChunkCreatures(template, realized);
                        creatureSequence += packets.Length;
                        sender.PublishCreatures(packets, "realized");
                    }
                }

                if (dueAbstract)
                {
                    nextAbstractAt = now + abstractInterval;
                    var abstracted = CaptureAbstract(world, meadow, primaryPlayer, region, out bool truncated);
                    if (abstracted.Count > 0 || !sentEmptyAbstract)
                    {
                        sentEmptyAbstract = abstracted.Count == 0;
                        var template = new CreatureSnapshot
                        {
                            session_id = sessionId,
                            sequence = creatureSequence + 1,
                            session_started_ms = sessionStartedMs,
                            frame_id = ++abstractFrameId,
                            scope = "abstract",
                            campaign = campaign,
                            map_variant = mapVariant,
                            status = status,
                            region = region,
                            truncated = truncated,
                            sampled_at_ms = sampledAtMs
                        };
                        var packets = Sender.ChunkCreatures(template, abstracted);
                        creatureSequence += packets.Length;
                        sender.PublishCreatures(packets, "abstract");
                    }
                }
            }
            finally
            {
                captureWatch.Stop();
                LastCaptureMs = captureWatch.Elapsed.TotalMilliseconds;
            }
        }

        private void BuildPlayerExclusionSet(RainWorldGame game)
        {
            playerEntityNumbers.Clear();
            if (game.Players == null) return;
            for (int i = 0; i < game.Players.Count; i++)
            {
                var p = game.Players[i];
                if (p != null) playerEntityNumbers.Add(p.ID.number);
            }
        }

        private static AbstractCreature ResolvePrimaryPlayer(RainWorldGame game, Meadow meadow)
        {
            if (game.Players == null) return null;
            for (int i = 0; i < game.Players.Count; i++)
            {
                var p = game.Players[i];
                if (p != null && meadow.Owns(p) == true) return p;
            }
            return game.Players.Count > 0 ? game.Players[0] : null;
        }

        private static int ResolvePrimaryPlayerRoomIndex(RainWorldGame game, Meadow meadow)
        {
            var player = ResolvePrimaryPlayer(game, meadow);
            if (player?.realizedCreature?.room != null) return player.realizedCreature.room.abstractRoom.index;
            if (player != null) return player.pos.room;
            if (game.cameras != null && game.cameras.Length > 0 && game.cameras[0]?.room != null)
                return game.cameras[0].room.abstractRoom.index;
            return -1;
        }

        private void ComputeRoomDistances(World world, int startRoomIndex)
        {
            roomDistances.Clear();
            bfsQueue.Clear();
            if (world == null || startRoomIndex < 0) return;
            if (world.GetAbstractRoom(startRoomIndex) == null) return;
            roomDistances[startRoomIndex] = 0;
            bfsQueue.Enqueue(startRoomIndex);
            while (bfsQueue.Count > 0)
            {
                int current = bfsQueue.Dequeue();
                int nextDist = roomDistances[current] + 1;
                var room = world.GetAbstractRoom(current);
                if (room?.connections == null) continue;
                for (int i = 0; i < room.connections.Length; i++)
                {
                    int target = room.connections[i];
                    if (target >= 0 && !roomDistances.ContainsKey(target) && world.GetAbstractRoom(target) != null)
                    {
                        roomDistances[target] = nextDist;
                        bfsQueue.Enqueue(target);
                    }
                }
            }
        }

        private int RoomDistance(int roomIndex)
        {
            return roomDistances.TryGetValue(roomIndex, out int dist) ? dist : int.MaxValue;
        }

        private bool DetectRealizedTransitions(RainWorldGame game, World world)
        {
            if (world.activeRooms == null) return false;
            bool changed = false;
            int totalSeen = 0;

            for (int r = 0; r < world.activeRooms.Count; r++)
            {
                var room = world.activeRooms[r];
                var creatures = room?.abstractRoom?.creatures;
                if (creatures == null) continue;
                for (int i = 0; i < creatures.Count; i++)
                {
                    var ac = creatures[i];
                    if (ac == null || ac.slatedForDeletion) continue;
                    var realized = ac.realizedCreature;
                    if (realized == null) continue;
                    totalSeen++;
                    var current = (room.abstractRoom.name, (bool?)!realized.dead, realized.inShortcut, ac.InDen);
                    if (!previousRealized.TryGetValue(ac.ID.number, out var prev) || !current.Equals(prev))
                    {
                        changed = true;
                        previousRealized[ac.ID.number] = current;
                    }
                }
            }

            if (totalSeen != previousRealized.Count)
            {
                changed = true;
                if (previousRealized.Count > totalSeen * 2 + 64)
                {
                    previousRealized.Clear();
                }
            }
            return changed;
        }

        private bool ShouldIncludeCreature(AbstractCreature ac)
        {
            if (ac == null || ac.slatedForDeletion || ac.creatureTemplate == null) return false;
            if (playerEntityNumbers.Contains(ac.ID.number)) return false;
            var type = ac.creatureTemplate.type;
            if (type == CreatureTemplate.Type.Slugcat)
            {
                if (ac.realizedCreature is Player p && p.isNPC) return true;
                return false;
            }
            if (ac.realizedCreature is Player player && !player.isNPC) return false;
            return true;
        }

        private List<CreatureSample> CaptureRealized(
            RainWorldGame game,
            World world,
            Meadow meadow,
            AbstractCreature primaryPlayer,
            string fallbackRegion,
            out bool truncated)
        {
            truncated = false;
            seenEntityNumbers.Clear();
            realizedEntityNumbers.Clear();

            var rooms = new List<Room>();
            if (world.activeRooms != null)
            {
                for (int i = 0; i < world.activeRooms.Count; i++)
                {
                    var room = world.activeRooms[i];
                    if (room?.abstractRoom == null || room.abstractRoom.offScreenDen) continue;
                    int dist = RoomDistance(room.abstractRoom.index);
                    if (config.RealizedMaxRoomDistance >= 0 && dist > config.RealizedMaxRoomDistance) continue;
                    rooms.Add(room);
                }
            }
            rooms.Sort((a, b) => RoomDistance(a.abstractRoom.index).CompareTo(RoomDistance(b.abstractRoom.index)));

            var result = new List<CreatureSample>(Math.Min(config.MaxRealizedCount, 64));

            for (int r = 0; r < rooms.Count; r++)
            {
                var room = rooms[r];
                if (room.physicalObjects != null)
                {
                    for (int layer = 0; layer < room.physicalObjects.Length; layer++)
                    {
                        var list = room.physicalObjects[layer];
                        if (list == null) continue;
                        for (int i = 0; i < list.Count; i++)
                        {
                            if (!(list[i] is Creature creature) || creature.slatedForDeletetion) continue;
                            var ac = creature.abstractCreature;
                            if (!ShouldIncludeCreature(ac) || !seenEntityNumbers.Add(ac.ID.number)) continue;
                            if (result.Count >= config.MaxRealizedCount)
                            {
                                truncated = true;
                                return result;
                            }
                            realizedEntityNumbers.Add(ac.ID.number);
                            result.Add(BuildRealizedSample(ac, creature, room, null, primaryPlayer, fallbackRegion));
                        }
                    }
                }
            }

            // Capture creatures in shortcuts or between-room travel vessels whose Creature.room is null.
            var shortcuts = game.shortcuts;
            if (shortcuts?.transportVessels != null)
            {
                for (int i = 0; i < shortcuts.transportVessels.Count; i++)
                {
                    var vessel = shortcuts.transportVessels[i];
                    var creature = vessel?.creature;
                    if (creature == null || creature.slatedForDeletetion) continue;
                    var ac = creature.abstractCreature;
                    if (!ShouldIncludeCreature(ac) || !seenEntityNumbers.Add(ac.ID.number)) continue;
                    if (vessel.room != null && config.RealizedMaxRoomDistance >= 0
                        && RoomDistance(vessel.room.index) > config.RealizedMaxRoomDistance)
                    {
                        continue;
                    }
                    if (result.Count >= config.MaxRealizedCount)
                    {
                        truncated = true;
                        return result;
                    }
                    realizedEntityNumbers.Add(ac.ID.number);
                    result.Add(BuildShortcutSample(ac, creature, vessel, primaryPlayer, fallbackRegion));
                }
            }

            if (shortcuts?.betweenRoomsWaitingLobby != null)
            {
                for (int i = 0; i < shortcuts.betweenRoomsWaitingLobby.Count; i++)
                {
                    var vessel = shortcuts.betweenRoomsWaitingLobby[i];
                    var creature = vessel?.creature;
                    if (creature == null || creature.slatedForDeletetion) continue;
                    var ac = creature.abstractCreature;
                    if (!ShouldIncludeCreature(ac) || !seenEntityNumbers.Add(ac.ID.number)) continue;
                    if (result.Count >= config.MaxRealizedCount)
                    {
                        truncated = true;
                        return result;
                    }
                    realizedEntityNumbers.Add(ac.ID.number);
                    result.Add(BuildTransitSample(ac, creature, vessel.room, true, primaryPlayer, fallbackRegion));
                }
            }

            if (shortcuts?.borderTravelVessels != null)
            {
                for (int i = 0; i < shortcuts.borderTravelVessels.Count; i++)
                {
                    var vessel = shortcuts.borderTravelVessels[i];
                    var creature = vessel?.creature;
                    if (creature == null || creature.slatedForDeletetion) continue;
                    var ac = creature.abstractCreature;
                    if (!ShouldIncludeCreature(ac) || !seenEntityNumbers.Add(ac.ID.number)) continue;
                    if (result.Count >= config.MaxRealizedCount)
                    {
                        truncated = true;
                        return result;
                    }
                    realizedEntityNumbers.Add(ac.ID.number);
                    result.Add(BuildTransitSample(ac, creature, vessel.room, false, primaryPlayer, fallbackRegion));
                }
            }

            return result;
        }

        private List<CreatureSample> CaptureAbstract(
            World world,
            Meadow meadow,
            AbstractCreature primaryPlayer,
            string fallbackRegion,
            out bool truncated)
        {
            truncated = false;
            var rooms = new List<AbstractRoom>();
            if (world.abstractRooms != null)
            {
                for (int i = 0; i < world.abstractRooms.Length; i++)
                {
                    var room = world.abstractRooms[i];
                    if (room == null || room.offScreenDen) continue;
                    int dist = RoomDistance(room.index);
                    if (config.AbstractMaxRoomDistance >= 0 && dist > config.AbstractMaxRoomDistance) continue;
                    if ((room.creatures == null || room.creatures.Count == 0)
                        && (room.entitiesInDens == null || room.entitiesInDens.Count == 0))
                    {
                        continue;
                    }
                    rooms.Add(room);
                }
            }
            rooms.Sort((a, b) => RoomDistance(a.index).CompareTo(RoomDistance(b.index)));

            var result = new List<CreatureSample>(Math.Min(config.MaxAbstractCount, 128));
            seenEntityNumbers.Clear();

            for (int r = 0; r < rooms.Count; r++)
            {
                var room = rooms[r];
                if (room.creatures != null)
                {
                    for (int i = 0; i < room.creatures.Count; i++)
                    {
                        var ac = room.creatures[i];
                        if (!ShouldIncludeCreature(ac)) continue;
                        if (ac.realizedCreature != null || realizedEntityNumbers.Contains(ac.ID.number)) continue;
                        if (!seenEntityNumbers.Add(ac.ID.number)) continue;
                        if (result.Count >= config.MaxAbstractCount)
                        {
                            truncated = true;
                            return result;
                        }
                        result.Add(BuildAbstractSample(ac, room, ac.InDen, primaryPlayer, fallbackRegion));
                    }
                }
                if (room.entitiesInDens != null)
                {
                    for (int i = 0; i < room.entitiesInDens.Count; i++)
                    {
                        if (!(room.entitiesInDens[i] is AbstractCreature ac)) continue;
                        if (!ShouldIncludeCreature(ac)) continue;
                        if (ac.realizedCreature != null || realizedEntityNumbers.Contains(ac.ID.number)) continue;
                        if (!seenEntityNumbers.Add(ac.ID.number)) continue;
                        if (result.Count >= config.MaxAbstractCount)
                        {
                            truncated = true;
                            return result;
                        }
                        result.Add(BuildAbstractSample(ac, room, true, primaryPlayer, fallbackRegion));
                    }
                }
            }
            return result;
        }

        private static CreatureSample BuildRealizedSample(
            AbstractCreature ac,
            Creature creature,
            Room room,
            ShortcutHandler.ShortCutVessel vessel,
            AbstractCreature primaryPlayer,
            string fallbackRegion)
        {
            var abstractRoom = room.abstractRoom;
            int width = room.TileWidth;
            int height = room.TileHeight;
            var chunk = GetStableChunk(creature);
            float? x = null;
            float? y = null;
            float? vx = null;
            float? vy = null;
            string precision = "room";

            if (chunk != null && Finite(chunk.pos.x).HasValue && Finite(chunk.pos.y).HasValue)
            {
                float rawX = chunk.pos.x;
                float rawY = chunk.pos.y;
                if (width > 0 && height > 0 && rawX >= -20f && rawX <= width * 20f + 20f
                    && rawY >= -20f && rawY <= height * 20f + 20f)
                {
                    x = Round1(Mathf.Clamp(rawX, 0f, width * 20f));
                    y = Round1(Mathf.Clamp(rawY, 0f, height * 20f));
                    precision = "precise";
                }
                var rawVx = Finite(chunk.vel.x * 40f);
                var rawVy = Finite(chunk.vel.y * 40f);
                if (rawVx.HasValue && rawVy.HasValue)
                {
                    vx = Round1(rawVx.Value);
                    vy = Round1(rawVy.Value);
                }
            }

            return new CreatureSample
            {
                id = CreatureId(ac),
                species = SpeciesName(ac),
                room = SanitizeId(abstractRoom?.name),
                region = SanitizeId(abstractRoom?.world?.region?.name ?? fallbackRegion),
                x = x,
                y = y,
                vx = vx,
                vy = vy,
                width_tiles = width > 0 ? (int?)width : null,
                height_tiles = height > 0 ? (int?)height : null,
                alive = !creature.dead,
                realized = true,
                in_shortcut = creature.inShortcut,
                in_den = ac.InDen,
                precision = precision,
                body_size = Round2(ac.creatureTemplate?.bodySize),
                variant = DetectVariant(ac, creature),
                relation = DetectRelation(ac, primaryPlayer)
            };
        }

        private static CreatureSample BuildShortcutSample(
            AbstractCreature ac,
            Creature creature,
            ShortcutHandler.ShortCutVessel vessel,
            AbstractCreature primaryPlayer,
            string fallbackRegion)
        {
            var abstractRoom = vessel.room ?? ac.Room;
            var realizedRoom = abstractRoom?.realizedRoom;
            bool validRoom = abstractRoom != null && !abstractRoom.offScreenDen;
            int? width = realizedRoom?.TileWidth ?? (abstractRoom != null && abstractRoom.size.x > 0 ? (int?)abstractRoom.size.x : null);
            int? height = realizedRoom?.TileHeight ?? (abstractRoom != null && abstractRoom.size.y > 0 ? (int?)abstractRoom.size.y : null);

            int? sx = null;
            int? sy = null;
            string precision = validRoom ? "room" : "unavailable";
            if (validRoom && realizedRoom != null && vessel.pos.x >= 0 && vessel.pos.y >= 0
                && vessel.pos.x < realizedRoom.TileWidth && vessel.pos.y < realizedRoom.TileHeight)
            {
                sx = vessel.pos.x;
                sy = vessel.pos.y;
                precision = "tile";
            }

            return new CreatureSample
            {
                id = CreatureId(ac),
                species = SpeciesName(ac),
                room = validRoom ? SanitizeId(abstractRoom.name) : null,
                region = SanitizeId(abstractRoom?.world?.region?.name ?? fallbackRegion),
                width_tiles = width,
                height_tiles = height,
                shortcut_tile_x = sx,
                shortcut_tile_y = sy,
                alive = !creature.dead,
                realized = true,
                in_shortcut = true,
                in_den = ac.InDen,
                precision = precision,
                body_size = Round2(ac.creatureTemplate?.bodySize),
                variant = DetectVariant(ac, creature),
                relation = DetectRelation(ac, primaryPlayer)
            };
        }

        private static CreatureSample BuildTransitSample(
            AbstractCreature ac,
            Creature creature,
            AbstractRoom vesselRoom,
            bool inShortcut,
            AbstractCreature primaryPlayer,
            string fallbackRegion)
        {
            var targetRoom = vesselRoom ?? ac.Room;
            bool validRoom = targetRoom != null && !targetRoom.offScreenDen;
            return new CreatureSample
            {
                id = CreatureId(ac),
                species = SpeciesName(ac),
                room = validRoom ? SanitizeId(targetRoom.name) : null,
                region = SanitizeId(targetRoom?.world?.region?.name ?? fallbackRegion),
                width_tiles = validRoom && targetRoom.size.x > 0 ? (int?)targetRoom.size.x : null,
                height_tiles = validRoom && targetRoom.size.y > 0 ? (int?)targetRoom.size.y : null,
                alive = !creature.dead,
                realized = true,
                in_shortcut = inShortcut,
                in_den = ac.InDen,
                precision = validRoom ? "room" : "unavailable",
                body_size = Round2(ac.creatureTemplate?.bodySize),
                variant = DetectVariant(ac, creature),
                relation = DetectRelation(ac, primaryPlayer)
            };
        }

        private static CreatureSample BuildAbstractSample(
            AbstractCreature ac,
            AbstractRoom room,
            bool inDen,
            AbstractCreature primaryPlayer,
            string fallbackRegion)
        {
            int? width = room.size.x > 0 ? (int?)room.size.x : null;
            int? height = room.size.y > 0 ? (int?)room.size.y : null;
            int? tileX = null;
            int? tileY = null;
            string precision = "room";

            if (!inDen && ac.pos.room == room.index && ac.pos.TileDefined
                && ac.pos.x >= 0 && ac.pos.y >= 0
                && (!width.HasValue || ac.pos.x < width.Value)
                && (!height.HasValue || ac.pos.y < height.Value))
            {
                tileX = ac.pos.x;
                tileY = ac.pos.y;
                precision = "tile";
            }

            return new CreatureSample
            {
                id = CreatureId(ac),
                species = SpeciesName(ac),
                room = SanitizeId(room.name),
                region = SanitizeId(room.world?.region?.name ?? fallbackRegion),
                width_tiles = width,
                height_tiles = height,
                tile_x = tileX,
                tile_y = tileY,
                node = ac.pos.abstractNode >= 0 ? (int?)ac.pos.abstractNode : null,
                alive = ac.state?.alive,
                realized = false,
                in_shortcut = false,
                in_den = inDen,
                precision = precision,
                body_size = Round2(ac.creatureTemplate?.bodySize),
                variant = DetectVariant(ac, null),
                relation = DetectRelation(ac, primaryPlayer)
            };
        }

        private static BodyChunk GetStableChunk(Creature creature)
        {
            var chunks = creature.bodyChunks;
            if (chunks == null || chunks.Length == 0) return null;
            int idx = creature.mainBodyChunkIndex;
            return idx >= 0 && idx < chunks.Length ? chunks[idx] : chunks[0];
        }

        private static string CreatureId(AbstractCreature ac) => $"creature-{ac.ID.spawner}-{ac.ID.number}";

        private static string SpeciesName(AbstractCreature ac)
        {
            string raw = ac.creatureTemplate?.type?.value ?? ac.creatureTemplate?.name ?? "Unknown";
            return SanitizeSpecies(raw);
        }

        private static string DetectVariant(AbstractCreature ac, Creature realized)
        {
            if (ac.creatureTemplate?.type == CreatureTemplate.Type.Centipede && realized is Centipede cent)
            {
                return cent.size < 0.255f ? "small" : cent.size < 0.6f ? "medium" : "large";
            }
            if (ModManager.Watcher && ac.state is LizardState ls && ls.rotType != LizardState.RotType.None)
            {
                return ls.rotType == LizardState.RotType.Full ? "proto" : "rot";
            }
            if (realized is Scavenger scav)
            {
                if (scav.King) return "king";
                if (scav.Elite) return "elite";
            }
            if (ModManager.MSC && ac.state is PlayerNPCState npc && npc.isPup)
            {
                return "pup";
            }
            return null;
        }

        private static string DetectRelation(AbstractCreature ac, AbstractCreature primaryPlayer)
        {
            if (primaryPlayer == null || ac.state?.socialMemory == null) return null;
            var rel = ac.state.socialMemory.GetRelationship(primaryPlayer.ID);
            if (rel == null) return null;
            if (rel.like >= 0.45f) return "friendly";
            if (rel.fear >= 0.5f) return "fearful";
            if (rel.like <= -0.45f) return "hostile";
            return null;
        }

        private static string SanitizeId(string value)
        {
            if (string.IsNullOrWhiteSpace(value)) return null;
            if (value.Length > 96) value = value.Substring(0, 96);
            return value;
        }

        private static string SanitizeSpecies(string value)
        {
            if (string.IsNullOrWhiteSpace(value)) return "Unknown";
            if (value.Length > 96) value = value.Substring(0, 96);
            return value;
        }

        private static float? Finite(float? value) =>
            value.HasValue && (float.IsNaN(value.Value) || float.IsInfinity(value.Value)) ? null : value;

        private static float Round1(float value) => (float)Math.Round(value, 1);

        private static float? Round2(float? value) =>
            value.HasValue && !float.IsNaN(value.Value) && !float.IsInfinity(value.Value)
                ? (float?)Math.Round(value.Value, 2)
                : null;
    }
}
