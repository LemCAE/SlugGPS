using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Linq;
using BepInEx;

namespace SlugGPS
{
    [BepInPlugin("slug.gps", "SlugGPS Telemetry", "0.3.2")]
    public sealed class Plugin : BaseUnityPlugin
    {
        private readonly Stopwatch clock = Stopwatch.StartNew();
        private readonly Meadow meadow = new Meadow();
        private Sender sender;
        private ServiceOptions service;
        private int telemetryPort;

        private void RegisterService(On.RainWorld.orig_OnModsInit orig, RainWorld game)
        {
            orig(game);
            if (service != null) return;
            try
            {
                service = new ServiceOptions(telemetryPort);
                if (MachineConnector.SetRegisteredOI("slug.gps", service))
                {
                    MachineConnector.ReloadConfig(service);
                    service.StartIfEnabled();
                }
            }
            catch (Exception error) { Logger.LogError(error); }
        }
        private CreatureTracker creatureTracker;
        private MovementRecorder movementRecorder;
        private Player sampledPlayer;
        private string thrownItem;
        private RainWorldGame previousGame;
        private Snapshot lastStoryLocation;
        private string sessionId;
        private long sequence;
        private long sessionStartedMs;
        private double sampleInterval, nextSample, nextLog, nextProbe;
        private bool shareMeadowPeers;
        private string previousStatus, previousRegion;
        private bool previousMeadow;
        private readonly List<(string room, bool? dead, bool? shortcut, bool realized)> previousPlayers =
            new List<(string, bool?, bool?, bool)>(8);

        private void OnEnable()
        {
            var port = Math.Max(1, Math.Min(65535, Config.Bind("Telemetry", "Port", 8766, "Loopback UDP port").Value));
            var frequency = Math.Max(1, Math.Min(30, Config.Bind("Telemetry", "Frequency", 10, "Samples per second").Value));
            shareMeadowPeers = Config.Bind("Telemetry", "ShareMeadowPeers", false,
                "Include locally available Rain Meadow peer positions only with their consent").Value;
            var creatureConfig = new CreatureTrackerConfig
            {
                Enabled = Config.Bind("Creatures", "Enabled", true, "Enable live creature telemetry").Value,
                RealizedFrequency = Math.Max(1, Math.Min(30, Config.Bind("Creatures", "RealizedFrequency", 10, "Realized creature samples per second").Value)),
                AbstractFrequency = Math.Max(1, Math.Min(10, Config.Bind("Creatures", "AbstractFrequency", 2, "Abstract creature samples per second").Value)),
                MaxRealizedCount = Math.Max(1, Math.Min(500, Config.Bind("Creatures", "MaxRealizedCount", 120, "Maximum realized creatures per frame").Value)),
                MaxAbstractCount = Math.Max(0, Math.Min(500, Config.Bind("Creatures", "MaxAbstractCount", 240, "Maximum abstract creatures per frame (0 disables)").Value)),
                RealizedMaxRoomDistance = Math.Max(-1, Math.Min(20, Config.Bind("Creatures", "RealizedMaxRoomDistance", -1, "Max room hops for realized creatures (-1 = all active rooms)").Value)),
                AbstractMaxRoomDistance = Math.Max(-1, Math.Min(50, Config.Bind("Creatures", "AbstractMaxRoomDistance", -1, "Max room hops for abstract creatures (-1 = whole region)").Value))
            };
            creatureTracker = new CreatureTracker(creatureConfig);
            sampleInterval = 1d / frequency;
            sender = new Sender(port);
            telemetryPort = port;
            On.RainWorld.OnModsInit += RegisterService;
            movementRecorder = new MovementRecorder(Warn);
            On.Player.Update += AfterPlayerUpdate;
            On.Player.ThrowObject += AfterThrowObject;
            On.RainWorld.Update += AfterUpdate;
            Logger.LogInfo($"SlugGPS telemetry enabled, 127.0.0.1:{port}, {frequency} Hz, creatures={(creatureConfig.Enabled ? $"{creatureConfig.RealizedFrequency}/{creatureConfig.AbstractFrequency} Hz" : "off")}");
        }

        private void OnDisable()
        {
            On.RainWorld.OnModsInit -= RegisterService;
            service?.Shutdown();
            service = null;
            On.RainWorld.Update -= AfterUpdate;
            On.Player.Update -= AfterPlayerUpdate;
            On.Player.ThrowObject -= AfterThrowObject;
            movementRecorder?.Dispose();
            movementRecorder = null;
            EndSession();
            sender?.Dispose();
            sender = null;
            creatureTracker = null;
            previousGame = null;
            lastStoryLocation = null;
        }

        private void AfterPlayerUpdate(On.Player.orig_Update orig, Player player, bool eu)
        {
            if (movementRecorder?.IsArmed != true || meadow.InLobby)
            {
                orig(player, eu);
                return;
            }
            var previousPlayer = sampledPlayer;
            var previousThrow = thrownItem;
            sampledPlayer = player;
            thrownItem = null;
            try
            {
                orig(player, eu);
                movementRecorder.Capture(player, meadow.InLobby, thrownItem);
            }
            finally
            {
                sampledPlayer = previousPlayer;
                thrownItem = previousThrow;
            }
        }

        private void AfterThrowObject(On.Player.orig_ThrowObject orig, Player player, int grasp, bool eu)
        {
            Weapon item = null;
            if (ReferenceEquals(player, sampledPlayer) && grasp >= 0 && grasp < (player.grasps?.Length ?? 0))
                item = player.grasps[grasp]?.grabbed as Weapon;
            var wasThrown = item != null && item.mode == Weapon.Mode.Thrown;
            orig(player, grasp, eu);
            if (item != null && !wasThrown && item.mode == Weapon.Mode.Thrown && ReferenceEquals(item.thrownBy, player))
                thrownItem = item.GetType().Name;
        }

        private void AfterUpdate(On.RainWorld.orig_Update orig, RainWorld world)
        {
            orig(world);
            if (sender == null) return;
            try
            {
                var now = clock.Elapsed.TotalSeconds;
                if (now >= nextProbe)
                {
                    nextProbe = now + 1;
                    meadow.Probe();
                    service?.ServiceTick();
                }
                var error = sender.TakeError();
                if (error != null) Warn(error);
                var process = world.processManager?.currentMainLoop;
                var game = process as RainWorldGame;
                movementRecorder?.Observe(game, meadow.InLobby, now);
                if (process == null && lastStoryLocation != null) return;
                bool sleeping = game == null && lastStoryLocation != null &&
                    (process?.ID == ProcessManager.ProcessID.SleepScreen || process?.ID == ProcessManager.ProcessID.Dream);
                if (sessionId == null || (!sleeping && (previousStatus == "hibernating" || !ReferenceEquals(game, previousGame))))
                {
                    EndSession();
                    previousGame = game;
                    lastStoryLocation = null;
                    sessionId = Guid.NewGuid().ToString("N");
                    sessionStartedMs = Math.Max(sessionStartedMs + 1, DateTimeOffset.UtcNow.ToUnixTimeMilliseconds());
                    sequence = 0;
                    nextSample = 0;
                    previousPlayers.Clear();
                    creatureTracker?.Reset();
                }
                if (sleeping) previousGame = null;
                string region = sleeping ? lastStoryLocation.region : game?.world?.region?.name;
                string status = sleeping ? "hibernating" : game == null ? "menu" : game.GamePaused ? "paused" :
                    game.Players?.Count > 0 ? "playing" : "loading";
                bool changed = status != previousStatus || region != previousRegion || previousMeadow != meadow.InLobby;
                changed |= PlayerTransitions(game);
                if (changed || now >= nextSample)
                {
                    nextSample = now + (game == null ? 1 : sampleInterval);
                    if (region != previousRegion || (changed && (status == "menu" || sleeping)))
                    {
                        creatureTracker?.Reset();
                        sender.ClearPendingCreatures();
                    }
                    previousStatus = status;
                    previousRegion = region;
                    previousMeadow = meadow.InLobby;
                    var snapshot = sleeping ? CaptureSleep() : Capture(game, region, status);
                    if (snapshot.game_mode == "story" && !sleeping && snapshot.players.Any(player =>
                        player.is_local == true && player.room != null &&
                        (lastStoryLocation == null || player.x.HasValue && player.y.HasValue ||
                         player.shortcut_tile_x.HasValue && player.shortcut_tile_y.HasValue)))
                        lastStoryLocation = snapshot;
                    sender.Publish(snapshot);
                }
                if (game != null && (status == "playing" || status == "paused"))
                {
                    creatureTracker?.Tick(game, sender, meadow, sessionId, sessionStartedMs, region, status, now);
                }
            }
            catch (Exception ex) { Warn(ex); }
        }

        private Snapshot CaptureSleep()
        {
            var last = lastStoryLocation;
            return new Snapshot
            {
                session_id = sessionId, sequence = ++sequence, session_started_ms = sessionStartedMs,
                status = "hibernating", game_mode = last.game_mode, campaign = last.campaign,
                map_variant = last.map_variant, region = last.region, players = last.players,
                cycle = last.cycle, karma = last.karma, karma_cap = last.karma_cap, shelter = last.shelter
            };
        }

        private bool PlayerTransitions(RainWorldGame game)
        {
            int count = Math.Min(game?.Players?.Count ?? 0, 8);
            bool changed = count != previousPlayers.Count;
            if (changed) previousPlayers.Clear();
            for (int i = 0; i < count; i++)
            {
                var creature = game.Players[i];
                var player = creature?.realizedCreature as Player;
                var current = (player?.room?.abstractRoom?.name ?? creature?.Room?.name,
                    player?.dead, player?.inShortcut, player?.room != null);
                if (i >= previousPlayers.Count) previousPlayers.Add(current);
                else if (!current.Equals(previousPlayers[i]))
                {
                    changed = true;
                    previousPlayers[i] = current;
                }
            }
            return changed;
        }

        private Snapshot Capture(RainWorldGame game, string region, string status)
        {
            var packet = new Snapshot { session_id = sessionId, sequence = ++sequence, status = status, region = region,
                session_started_ms = sessionStartedMs };
            if (game == null) return packet;
            var save = (game.session as StoryGameSession)?.saveState;
            var rain = game.world?.rainCycle;
            packet.game_mode = meadow.InLobby ? "meadow" : game.IsStorySession ? "story" : game.IsArenaSession ? "arena" : "other";
            packet.campaign = game.IsStorySession ? game.StoryCharacter?.value : null;
            packet.map_variant = ModManager.MSC ? "downpour" : "base";
            packet.cycle = save?.cycleNumber;
            packet.karma = save?.deathPersistentSaveData?.karma;
            packet.karma_cap = save?.deathPersistentSaveData?.karmaCap;
            packet.shelter = save?.denPosition;
            if (rain != null && game.IsStorySession && !rain.RegionHidesTimer)
            {
                packet.rain_remaining_seconds = Math.Max(0, rain.TimeUntilRain) / 40f;
                packet.rain_state = rain.preTimer > 0 ? "precycle" : rain.RainGameOver ? "rain" : "countdown";
            }
            if (game.Players != null)
            {
                packet.players = game.Players.Where(creature => creature != null).Take(8).Select(creature =>
                {
                    var player = creature.realizedCreature as Player;
                    var room = player?.room;
                    bool? local = meadow.Owns(creature);
                    bool shortcut = player?.inShortcut == true;
                    var vessel = shortcut ? player.inShortcutVessel as ShortcutHandler.ShortCutVessel : null;
                    // A waiting vessel can name the destination while its tile still belongs to the old room.
                    var shortcutRoom = vessel != null && game.shortcuts?.transportVessels.Contains(vessel) == true
                        ? vessel.room.realizedRoom : null;
                    var abstractRoom = shortcutRoom?.abstractRoom ?? room?.abstractRoom ?? creature.Room;
                    var position = room != null && !shortcut && player.bodyChunks?.Length > 0
                        ? (UnityEngine.Vector2?)player.firstChunk.pos : null;
                    var measuredRoom = shortcutRoom ?? room;
                    return new PlayerSample
                    {
                        id = $"player-{creature.ID.spawner}-{creature.ID.number}", is_local = local,
                        room = abstractRoom?.name, region = abstractRoom?.world?.region?.name ?? region,
                        x = Finite(position?.x), y = Finite(position?.y),
                        width_tiles = measuredRoom?.TileWidth, height_tiles = measuredRoom?.TileHeight,
                        alive = player != null ? !player.dead : creature.state?.alive,
                        in_shortcut = player?.inShortcut, realized = measuredRoom != null,
                        shortcut_tile_x = shortcutRoom != null && vessel.pos.x >= 0 ? (int?)vessel.pos.x : null,
                        shortcut_tile_y = shortcutRoom != null && vessel.pos.y >= 0 ? (int?)vessel.pos.y : null,
                        food = player?.FoodInStomach, food_required = player?.slugcatStats?.foodToHibernate,
                        food_max = player?.MaxFoodInStomach
                    };
                }).Where(player => player.is_local == true || shareMeadowPeers && player.is_local == false).ToArray();
            }
            return packet;
        }

        private static float? Finite(float? value) =>
            value.HasValue && (float.IsNaN(value.Value) || float.IsInfinity(value.Value)) ? null : value;

        private void EndSession()
        {
            if (sessionId != null)
                sender?.Publish(new Snapshot { type = "session_end", session_id = sessionId, sequence = ++sequence,
                    status = "ended", session_started_ms = sessionStartedMs });
            sessionId = null;
        }

        private void Warn(Exception ex)
        {
            if (clock.Elapsed.TotalSeconds < nextLog) return;
            nextLog = clock.Elapsed.TotalSeconds + 15;
            Logger.LogWarning($"SlugGPS telemetry: {ex.GetType().Name}: {ex.Message}");
        }
    }
}
