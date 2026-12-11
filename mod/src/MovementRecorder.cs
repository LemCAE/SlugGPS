using System;
using System.Globalization;
using System.IO;
using System.Text;
using UnityEngine;

namespace SlugGPS
{
    // Local, bounded, manually armed capture. Never sent over the telemetry socket.
    internal sealed class MovementRecorder : IDisposable
    {
        private const int TickLimit = 1800;
        private static readonly string DirectoryPath = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "SlugGPS", "movement");
        private static readonly string ArmPath = Path.Combine(DirectoryPath, "record.on");
        private StreamWriter writer;
        private RainWorldGame recordingGame;
        private bool armed, spent;
        private int ticks, rows;
        private double nextCheck;
        private string lastRoom;
        private bool lastShortcut;
        private readonly Action<Exception> warn;

        internal MovementRecorder(Action<Exception> warn) { this.warn = warn; }

        internal void Observe(RainWorldGame game, bool inLobby, double now)
        {
            try
            {
                if (now >= nextCheck)
                {
                    nextCheck = now + .5;
                    armed = File.Exists(ArmPath) && DateTime.UtcNow - File.GetLastWriteTimeUtc(ArmPath) < TimeSpan.FromMinutes(15);
                    if (!armed)
                    {
                        if (writer != null) Finish("disarmed");
                        spent = false;
                    }
                }
                if (writer == null) return;
                if (!ReferenceEquals(game, recordingGame) || !Eligible(game, inLobby))
                {
                    Finish("session-ended");
                    return;
                }
                var abstractPlayer = game.Players[0];
                var player = abstractPlayer.realizedCreature as Player;
                // Player.Update may not run when the player is inside a pipe.
                if (player == null) return;
                ObserveTransition(player, player.room?.abstractRoom?.name ?? abstractPlayer.Room?.name);
                if (player.dead) Finish("player-dead");
            }
            catch (Exception ex) { Fail(ex); }
        }

        internal bool IsArmed => armed && !spent;

        internal void Capture(Player player, bool inLobby, string thrownItem)
        {
            if (!armed || spent || inLobby) return;
            try
            {
                var game = player.room?.game;
                if (!Eligible(game, inLobby) ||
                    !ReferenceEquals(game.Players[0].realizedCreature, player) ||
                    game.GamePaused || player.dead || player.inShortcut ||
                    player.bodyChunks == null || player.bodyChunks.Length < 2 ||
                    player.input == null || player.input.Length == 0) return;
                var a = player.bodyChunks[0];
                var b = player.bodyChunks[1];
                if (!Finite(a.pos) || !Finite(b.pos) || !Finite(a.vel) || !Finite(b.vel)) return;
                if (writer != null && !ReferenceEquals(game, recordingGame))
                {
                    Finish("session-ended");
                    return;
                }
                var room = player.room.abstractRoom.name;
                if (writer == null)
                {
                    var path = Path.Combine(DirectoryPath,
                        DateTime.UtcNow.ToString("yyyyMMdd-HHmmss", CultureInfo.InvariantCulture) +
                        "-" + Guid.NewGuid().ToString("N").Substring(0, 8) + ".jsonl");
                    writer = new StreamWriter(new FileStream(path, FileMode.CreateNew, FileAccess.Write,
                        FileShare.Read), new UTF8Encoding(false), 16384);
                    recordingGame = game;
                    ticks = rows = 0;
                    lastRoom = room;
                    lastShortcut = false;
                    Write(new Row { kind = "start", room = room, campaign = game.StoryCharacter.value,
                        tick_limit = TickLimit, timestamp_utc = DateTime.UtcNow.ToString("O", CultureInfo.InvariantCulture) });
                }
                ObserveTransition(player, room);
                var input = player.input[0]; // Game-level controls, not physical keystrokes.
                Write(new Row { kind = "tick", tick = ++ticks, room = room,
                    input_x = input.x, input_y = input.y, jump = input.jmp, grab = input.pckp, throw_item = input.thrw,
                    throw_button = player.mapInput.thrw, throw_occurred = thrownItem != null, thrown_type = thrownItem,
                    a_position = a.pos, a_velocity = a.vel, b_position = b.pos, b_velocity = b.vel });
                if (ticks >= TickLimit) Finish("tick-limit");
            }
            catch (Exception ex) { Fail(ex); }
        }

        private static bool Eligible(RainWorldGame game, bool inLobby) =>
            !inLobby && game != null && game.IsStorySession &&
            game.StoryCharacter == SlugcatStats.Name.White && game.Players?.Count == 1;

        private static bool Finite(Vector2 v) =>
            !float.IsNaN(v.x) && !float.IsInfinity(v.x) && !float.IsNaN(v.y) && !float.IsInfinity(v.y);

        private void ObserveTransition(Player player, string room)
        {
            if (player.inShortcut != lastShortcut)
            {
                lastShortcut = player.inShortcut;
                var vessel = player.inShortcutVessel as ShortcutHandler.ShortCutVessel;
                Write(new Row { kind = lastShortcut ? "shortcut_enter" : "shortcut_exit", tick = ticks,
                    room = room, has_shortcut_tile = vessel != null && vessel.pos.x >= 0 && vessel.pos.y >= 0,
                    shortcut_x = vessel?.pos.x ?? 0, shortcut_y = vessel?.pos.y ?? 0 });
            }
            if (room != null && room != lastRoom)
            {
                Write(new Row { kind = "room_changed", tick = ticks, from_room = lastRoom, room = room });
                lastRoom = room;
            }
        }

        private void Write(Row row)
        {
            writer.WriteLine(JsonUtility.ToJson(row));
            if (++rows % 40 == 0 || row.kind == "start") writer.Flush();
        }

        private void Finish(string reason)
        {
            var current = writer;
            if (current == null) return;
            try { Write(new Row { kind = "end", tick = ticks, reason = reason, room = lastRoom }); }
            finally
            {
                writer = null;
                recordingGame = null;
                spent = true;
                current.Dispose();
            }
        }

        private void Fail(Exception ex)
        {
            var current = writer;
            writer = null;
            recordingGame = null;
            spent = true;
            try { current?.Dispose(); } catch (IOException) { }
            warn(ex);
        }

        public void Dispose()
        {
            try { Finish("plugin-disabled"); }
            catch (Exception ex) { Fail(ex); }
        }

        [Serializable]
        private sealed class Row
        {
            public int schema = 1;
            public string kind, room, from_room, reason, timestamp_utc, campaign;
            public int tick, tick_limit, input_x, input_y, shortcut_x, shortcut_y;
            public bool jump, grab, throw_item, throw_button, throw_occurred, has_shortcut_tile;
            public string thrown_type;
            public Vector2 a_position, a_velocity, b_position, b_velocity;
        }
    }
}
