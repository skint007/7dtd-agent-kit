using System.Collections.Generic;
using HarmonyLib;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace AgentBridge
{
    /// <summary>
    /// Activity anchors: make an area behave as if a player stood there, so AI can be tested on a dedicated
    /// server nobody is connected to. Vanilla only does these things near players:
    ///  - keeps chunks loaded and lit (needed for collision meshes, which gate Entity.CanUpdateEntity)
    ///      -> a ChunkObserver at the anchor
    ///  - sets EntityAlive.aiActiveScale (0 means the AI never thinks)  -> World.EntityActivityUpdate postfix
    ///  - keeps A* pathing grids                                         -> AstarManager.AddLocation each second
    /// Plus two opt-ins: hold entities so they never despawn, and run the clock with no players online.
    /// </summary>
    internal static class Anchors
    {
        internal class Anchor
        {
            public int Id;
            public Vector3 Pos;
            public int ViewDim;
            public float Radius;
            public ChunkManager.ChunkObserver Observer;
        }

        internal static readonly Dictionary<int, Anchor> All = new Dictionary<int, Anchor>();
        internal static readonly HashSet<int> Held = new HashSet<int>();
        internal static bool ClockRunning;
        private static int nextId = 1;
        private static float pathTimer;
        private static float clockMs;

        public static Anchor Add(Vector3 pos, int viewDim, float radius)
        {
            var a = new Anchor { Id = nextId++, Pos = pos, ViewDim = Mathf.Clamp(viewDim, 2, 12), Radius = radius };
            a.Observer = GameManager.Instance.AddChunkObserver(pos, false, a.ViewDim, -1);
            All[a.Id] = a;
            return a;
        }

        public static bool Remove(int id)
        {
            if (!All.TryGetValue(id, out Anchor a))
            {
                return false;
            }
            if (a.Observer != null)
            {
                GameManager.Instance.RemoveChunkObserver(a.Observer);
            }
            All.Remove(id);
            return true;
        }

        public static void Clear()
        {
            foreach (int id in new List<int>(All.Keys))
            {
                Remove(id);
            }
            Held.Clear();
            ClockRunning = false;
        }

        public static JObject Describe(Anchor a) => new JObject
        {
            ["id"] = a.Id,
            ["pos"] = Rpc.Vec(a.Pos),
            ["view_dim_chunks"] = a.ViewDim,
            ["ai_radius"] = a.Radius,
        };

        public static bool Near(Vector3 p)
        {
            foreach (Anchor a in All.Values)
            {
                float dx = p.x - a.Pos.x, dz = p.z - a.Pos.z;
                if (dx * dx + dz * dz <= a.Radius * a.Radius)
                {
                    return true;
                }
            }
            return false;
        }

        public static void Tick()
        {
            World world = GameManager.Instance?.World;
            if (world == null)
            {
                return;
            }
            if (All.Count > 0)
            {
                pathTimer -= Time.deltaTime;
                if (pathTimer <= 0f && AstarManager.Instance != null)
                {
                    pathTimer = 1f;
                    foreach (Anchor a in All.Values)
                    {
                        AstarManager.Instance.AddLocation(a.Pos, Mathf.Max(32, (int)(a.Radius * 2f)));
                    }
                }
            }
            // Vanilla's GameManager.updateTimeOfDay does nothing on a dedicated server with no players.
            if (ClockRunning && GameManager.IsDedicatedServer && world.Players.list.Count == 0)
            {
                int perSec = GameStats.GetInt(EnumGameStats.TimeOfDayIncPerSec);
                if (perSec > 0)
                {
                    clockMs += Time.deltaTime * 1000f;
                    float msPerTick = 1000f / perSec;
                    if (clockMs > msPerTick)
                    {
                        int ticks = (int)(clockMs / msPerTick);
                        clockMs -= ticks * msPerTick;
                        world.SetTime(world.worldTime + (ulong)ticks);
                    }
                }
            }
        }
    }

    [HarmonyPatch(typeof(World), nameof(World.EntityActivityUpdate))]
    internal static class PatchEntityActivity
    {
        private static void Postfix(World __instance)
        {
            if (Anchors.All.Count == 0)
            {
                return;
            }
            List<EntityAlive> alive = __instance.EntityAlives;
            for (int i = 0; i < alive.Count; i++)
            {
                EntityAlive e = alive[i];
                if (e != null && !(e is EntityPlayer) && e.aiActiveScale < 1f && Anchors.Near(e.position))
                {
                    e.aiActiveScale = 1f;
                }
            }
        }
    }

    /// <summary>
    /// ChunkManager.task_Lighting runs `for (i = 0; i &lt; World.Players.list.Count * 2; i++)`, so with nobody
    /// connected no chunk is ever lit, collision meshes never build and Entity.CanUpdateEntity stays false.
    /// Count anchors as a player there (only there).
    /// </summary>
    [HarmonyPatch(typeof(ChunkManager), nameof(ChunkManager.task_Lighting))]
    internal static class PatchLightingWithAnchors
    {
        public static int PlayerCount(List<EntityPlayer> players) =>
            players.Count > 0 || Anchors.All.Count == 0 ? players.Count : 1;

        private static IEnumerable<CodeInstruction> Transpiler(IEnumerable<CodeInstruction> code)
        {
            var countGetter = AccessTools.PropertyGetter(typeof(List<EntityPlayer>), nameof(List<EntityPlayer>.Count));
            bool done = false;
            foreach (CodeInstruction ins in code)
            {
                if (!done && (ins.opcode == System.Reflection.Emit.OpCodes.Callvirt || ins.opcode == System.Reflection.Emit.OpCodes.Call)
                    && ins.operand is System.Reflection.MethodInfo mi && mi == countGetter)
                {
                    done = true;
                    yield return new CodeInstruction(System.Reflection.Emit.OpCodes.Call, AccessTools.Method(typeof(PatchLightingWithAnchors), nameof(PlayerCount)));
                    continue;
                }
                yield return ins;
            }
            if (!done)
            {
                Log.Warning("[AgentBridge] task_Lighting no longer reads Players.list.Count; anchors may not light chunks on this game version.");
            }
        }
    }

    [HarmonyPatch(typeof(EntityAlive), nameof(EntityAlive.CheckDespawn))]
    internal static class PatchHeldNoDespawn
    {
        private static bool Prefix(EntityAlive __instance) => !Anchors.Held.Contains(__instance.entityId);
    }
}
