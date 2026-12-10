using System;
using System.Linq;
using System.Reflection;

namespace SlugGPS
{
    internal sealed class Meadow
    {
        private FieldInfo lobby, map, owner;
        private MethodInfo lookup;
        private PropertyInfo isMe;
        private bool compatible;
        internal bool InLobby { get; private set; }

        internal void Probe()
        {
            if (lobby == null)
            {
                var assembly = AppDomain.CurrentDomain.GetAssemblies()
                    .FirstOrDefault(a => a.GetName().Name == "Rain Meadow");
                if (assembly == null) return;
                lobby = assembly.GetType("RainMeadow.OnlineManager")?.GetField("lobby");
                map = assembly.GetType("RainMeadow.OnlinePhysicalObject")?.GetField("map");
                owner = assembly.GetType("RainMeadow.OnlineEntity")?.GetField("owner");
                lookup = map?.FieldType.GetMethod("TryGetValue");
                isMe = assembly.GetType("RainMeadow.OnlinePlayer")?.GetProperty("isMe");
                compatible = map != null && lookup != null && owner != null && isMe != null;
            }
            InLobby = lobby?.GetValue(null) != null;
        }

        internal bool? Owns(AbstractCreature creature)
        {
            if (!InLobby) return true;
            if (!compatible) return null;
            var args = new object[] { creature, null };
            var entries = map.GetValue(null);
            if (entries == null || !(bool)lookup.Invoke(entries, args) || args[1] == null) return null;
            var player = owner.GetValue(args[1]);
            return player == null ? null : (bool?)isMe.GetValue(player);
        }
    }
}
