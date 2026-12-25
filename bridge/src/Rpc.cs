using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.RegularExpressions;
using GamePath;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace AgentBridge
{
    /// <summary>POST /rpc {"method": "...", "params": {...}} -> {"ok": true, "result": ...} | {"ok": false, "error": "..."}.</summary>
    internal static class Rpc
    {
        private delegate JToken Method(JObject p);

        private static readonly Dictionary<string, (Method fn, string help)> methods = new Dictionary<string, (Method, string)>
        {
            ["help"] = (Help, "List methods."),
            ["info"] = (Info, "Role, versions, world, time, counts, anchors."),
            ["console"] = (Console, "{command}: run any console command (vanilla or a mod's) and return its output lines."),
            ["players"] = (Players, "Players with id, name, position, health."),
            ["entities"] = (Entities, "{class?: regex, near?: [x,y,z], radius?: 50, limit?: 50, include_players?: false}"),
            ["entity"] = (EntityDetail, "{id}: full state incl. AI tasks, targets, buffs, cvars, held item, activity."),
            ["spawn"] = (Spawn, "{class, pos: [x,y,z], count?: 1, hold?: true}: spawn entities; held ones never despawn."),
            ["remove"] = (Remove, "{id}"),
            ["hold"] = (Hold, "{id, on?: true}: stop (or allow) an entity despawning."),
            ["teleport"] = (Teleport, "{id, pos}: move an entity (players via teleportplayer)."),
            ["anchor_add"] = (AnchorAdd, "{pos, view_dim?: 4, radius?: 48}: keep an area loaded and its AI running with nobody nearby."),
            ["anchor_remove"] = (AnchorRemove, "{id}"),
            ["anchors"] = (AnchorList, "List anchors."),
            ["clock"] = (Clock, "{run?: bool, set?: 'day hh:mm'}: run the clock with no players online, or jump to a time."),
            ["blocks_get"] = (BlocksGet, "{pos} or {min, max} (<= 32768 cells): block name, rotation, meta, damage, child flag; air skipped unless include_air."),
            ["blocks_set"] = (BlocksSet, "{changes: [{pos, block, rotation?}]}: set blocks (networked like a player edit)."),
            ["stability"] = (Stability, "{min, max}: run the stability pass headless servers skip, then list blocks that would fall."),
            ["prefab_place"] = (PrefabPlace, "{name, x, z, rotation?: 0, y?: ground}: place a prefab through the POI decorator; returns its bounds."),
            ["prefabs_near"] = (PrefabsNear, "{pos, radius?: 100}: prefabs the world placed near a point (name, bounds, rotation)."),
            ["screenshot"] = (Screenshot, "{path?, scale?: 1}: client only; writes a PNG at the end of the frame."),
            ["inspect"] = (Inspect.Get, "{path, depth?: 1}: read any static member path, e.g. 'GameManager.Instance.World.worldTime'."),
            ["call"] = (Inspect.Call, "{path, args?: []}: call a static or instance method by path, e.g. 'GameManager.Instance.World.GetEntity' [171]."),
            ["log_marker"] = (LogMarker, "{text}: write a marker line into the game log (to slice logs per test step)."),
            ["client_state"] = (ClientControl.State, "Client: in world?, loading, open windows, local player (pos, health, held item, what the crosshair is on)."),
            ["game_load"] = (ClientControl.GameLoad, "Client: {world: 'Navezgane', name: 'AgentTest', fresh: false, online: false} start a local game from the main menu. online: true hosts it on the player's Steam account, for a second client to join."),
            ["game_connect"] = (ClientControl.GameConnect, "Client: {host, port, password?} join a server (e.g. a 7dtd-kit instance)."),
            ["spawn_player"] = (ClientControl.Spawn, "Client: {method?: random|bedroll|near_bedroll|backpack|death} answer the 'ready to spawn' screen."),
            ["audio"] = (ClientControl.Audio, "Client: {volume: 0-1} master volume for this profile (saved)."),
            ["quit"] = (ClientControl.Quit, "Client: quit the game process."),
            ["game_exit"] = (ClientControl.GameExit, "Client: leave the world, back to the main menu."),
            ["input_actions"] = (ClientControl.InputActions, "Client: names of every player/GUI/vehicle action."),
            ["input"] = (ClientControl.Input, "Client: {action, value?: 1, frames?: 2 | seconds? | hold?: true} press an action as if bound to a key."),
            ["input_release"] = (ClientControl.InputRelease, "Client: {action?} release one forced action, or all."),
            ["player"] = (ClientControl.PlayerInfo, "Client: local player state, incl. looking_at and walk_result."),
            ["look_at"] = (ClientControl.LookAt, "Client: {pos} turn the view to a point."),
            ["look"] = (ClientControl.Look, "Client: {yaw?, pitch?} set view angles."),
            ["walk_to"] = (ClientControl.WalkTo, "Client: {pos, run?, within?: 1.2, timeout?: 20} walk there with real movement (jumps when stuck)."),
            ["player_teleport"] = (ClientControl.Teleport, "Client: {pos, look?} teleport the local player."),
            ["glide"] = (ClientControl.Glide, "Client: {pos, seconds?, look_at?} | {stop: true} scripted straight move ignoring collisions."),
            ["player_mode"] = (ClientControl.PlayerMode, "Client: {god?, fly?, noclip?, first_person?}."),
            ["ui_windows"] = (ClientControl.UiWindows, "Client: {all?} open window groups (all ids with all:true)."),
            ["ui_open"] = (ClientControl.UiOpen, "Client: {window, close?, modal?} open or close a window group."),
            ["ui_tree"] = (ClientControl.UiTree, "Client: {window, include_hidden?, max?} elements with paths, text and what is pressable."),
            ["ui_set"] = (ClientControl.UiSet, "Client: {window, path, value} set a scrollbar (0-1), text box or toggle."),
            ["ui_press"] = (ClientControl.UiPress, "Client: {window, path, mouse_button?} press a UI element as a click would."),
        };

        public static string Handle(string path, string body)
        {
            JObject req;
            try
            {
                req = string.IsNullOrWhiteSpace(body) ? new JObject() : JObject.Parse(body);
            }
            catch (JsonException e)
            {
                return Err("request body is not JSON: " + e.Message);
            }
            string name = (string)req["method"] ?? path.Trim('/').Replace("rpc/", "");
            if (!methods.TryGetValue(name ?? "", out var m))
            {
                return Err($"unknown method '{name}'. Methods: {string.Join(", ", methods.Keys)}");
            }
            JObject p = req["params"] as JObject ?? new JObject();
            try
            {
                int timeout = (int?)p["timeout_ms"] ?? 20000;
                object result = name == "help" ? m.fn(p) : MainThread.Run(() => m.fn(p), timeout);
                return new JObject { ["ok"] = true, ["result"] = result as JToken ?? JToken.FromObject(result ?? "") }.ToString(Formatting.None);
            }
            catch (Exception e)
            {
                Exception inner = e is System.Reflection.TargetInvocationException t && t.InnerException != null ? t.InnerException : e;
                return Err($"{inner.GetType().Name}: {inner.Message}");
            }
        }

        private static string Err(string msg) => new JObject { ["ok"] = false, ["error"] = msg }.ToString(Formatting.None);

        // --- helpers -------------------------------------------------------------------------------

        internal static JArray Vec(Vector3 v) => new JArray(Math.Round(v.x, 2), Math.Round(v.y, 2), Math.Round(v.z, 2));
        internal static JArray Vec(Vector3i v) => new JArray(v.x, v.y, v.z);

        internal static Vector3 ParseVec(JToken t, string what = "pos")
        {
            if (t == null)
            {
                throw new ArgumentException($"missing {what}");
            }
            if (t is JArray a && a.Count == 3)
            {
                return new Vector3((float)a[0], (float)a[1], (float)a[2]);
            }
            if (t.Type == JTokenType.String)
            {
                string[] s = ((string)t).Split(new[] { ' ', ',' }, StringSplitOptions.RemoveEmptyEntries);
                if (s.Length == 3)
                {
                    return new Vector3(float.Parse(s[0]), float.Parse(s[1]), float.Parse(s[2]));
                }
            }
            if (t is JObject o)
            {
                return new Vector3((float)o["x"], (float)o["y"], (float)o["z"]);
            }
            throw new ArgumentException($"{what} must be [x, y, z]");
        }

        internal static Vector3i ParseVeci(JToken t, string what = "pos")
        {
            Vector3 v = ParseVec(t, what);
            return new Vector3i(Mathf.FloorToInt(v.x), Mathf.FloorToInt(v.y), Mathf.FloorToInt(v.z));
        }

        private static World W
        {
            get
            {
                World w = GameManager.Instance?.World;
                if (w == null)
                {
                    throw new InvalidOperationException("No world is loaded (main menu?).");
                }
                return w;
            }
        }

        private static string ClassName(Entity e) =>
            EntityClass.list.TryGetValue(e.entityClass, out EntityClass c) ? c.entityClassName : e.GetType().Name;

        private static JObject Summary(Entity e)
        {
            var o = new JObject
            {
                ["id"] = e.entityId,
                ["class"] = ClassName(e),
                ["type"] = e.GetType().Name,
                ["pos"] = Vec(e.position),
            };
            if (e is EntityAlive a)
            {
                o["health"] = a.Health;
                o["dead"] = a.IsDead();
                o["sleeping"] = a.IsSleeping;
                EntityAlive target = a.GetAttackTarget();
                if (target != null)
                {
                    o["attack_target"] = target.entityId;
                }
                o["held"] = Anchors.Held.Contains(e.entityId);
            }
            return o;
        }

        // --- methods -------------------------------------------------------------------------------

        private static JToken Help(JObject p)
        {
            var o = new JObject();
            foreach (var kv in methods)
            {
                o[kv.Key] = kv.Value.help;
            }
            return o;
        }

        private static JToken Info(JObject p)
        {
            var o = new JObject
            {
                ["bridge"] = BridgeMod.Version,
                ["role"] = GameManager.IsDedicatedServer ? "server" : "client",
                ["game_version"] = Constants.cVersionInformation.LongString,
                ["anchors"] = new JArray(Anchors.All.Values.Select(Anchors.Describe)),
                ["clock_running"] = Anchors.ClockRunning,
                ["held_entities"] = new JArray(Anchors.Held),
            };
            World w = GameManager.Instance?.World;
            o["in_world"] = w != null;
            if (w != null)
            {
                ulong t = w.worldTime;
                o["world"] = GamePrefs.GetString(EnumGamePrefs.GameWorld);
                o["game_name"] = GamePrefs.GetString(EnumGamePrefs.GameName);
                o["time"] = $"day {GameUtils.WorldTimeToDays(t)} {GameUtils.WorldTimeToHours(t):00}:{GameUtils.WorldTimeToMinutes(t):00}";
                o["world_time"] = t;
                o["players"] = w.Players.list.Count;
                o["entities"] = w.Entities.list.Count;
                if (w.GetPrimaryPlayer() is EntityPlayerLocal local)
                {
                    o["local_player"] = Summary(local);
                }
            }
            return o;
        }

        private static JToken Console(JObject p)
        {
            string cmd = (string)p["command"] ?? throw new ArgumentException("missing command");
            List<string> lines = SingletonMonoBehaviour<SdtdConsole>.Instance.ExecuteSync(cmd, null);
            return new JArray(lines ?? new List<string>());
        }

        private static JToken Players(JObject p) => new JArray(W.Players.list.Select(pl =>
        {
            JObject o = Summary(pl);
            o["name"] = pl.EntityName;
            return o;
        }));

        private static JToken Entities(JObject p)
        {
            Regex rx = p["class"] != null ? new Regex((string)p["class"], RegexOptions.IgnoreCase) : null;
            Vector3? near = p["near"] != null ? ParseVec(p["near"], "near") : (Vector3?)null;
            float radius = (float?)p["radius"] ?? 50f;
            int limit = (int?)p["limit"] ?? 50;
            bool players = (bool?)p["include_players"] ?? false;
            var list = new List<(float d, Entity e)>();
            foreach (Entity e in W.Entities.list)
            {
                if (e == null || (!players && e is EntityPlayer))
                {
                    continue;
                }
                if (rx != null && !rx.IsMatch(ClassName(e)))
                {
                    continue;
                }
                float d = near.HasValue ? Vector3.Distance(near.Value, e.position) : 0f;
                if (near.HasValue && d > radius)
                {
                    continue;
                }
                list.Add((d, e));
            }
            return new JObject
            {
                ["total"] = list.Count,
                ["entities"] = new JArray(list.OrderBy(x => x.d).Take(limit).Select(x =>
                {
                    JObject o = Summary(x.e);
                    if (near.HasValue)
                    {
                        o["distance"] = Math.Round(x.d, 1);
                    }
                    return o;
                })),
            };
        }

        private static Entity Get(JObject p)
        {
            int id = (int?)p["id"] ?? throw new ArgumentException("missing id");
            return W.GetEntity(id) ?? throw new ArgumentException($"no entity {id}");
        }

        private static void Try(JObject o, string key, Func<JToken> f)
        {
            try
            {
                o[key] = f();
            }
            catch (Exception e)
            {
                o[key] = "(error: " + e.GetType().Name + ")";
            }
        }

        private static JToken EntityDetail(JObject p)
        {
            Entity e = Get(p);
            JObject o = Summary(e);
            Try(o, "rotation", () => Vec(e.rotation));
            Try(o, "can_update", () => e.CanUpdateEntity());
            Try(o, "chunk_area_loaded", () => W.IsChunkAreaLoaded(e.position));
            if (e is EntityAlive a)
            {
                Try(o, "max_health", () => a.GetMaxHealth());
                Try(o, "ai_active_scale", () => a.aiActiveScale);
                Try(o, "on_ground", () => a.onGround);
                Try(o, "revenge_target", () => a.GetRevengeTarget()?.entityId);
                Try(o, "holding", () => a.inventory?.holdingItem?.Name);
                Try(o, "move_speed", () => Math.Round(a.GetMoveSpeed(), 2));
                Try(o, "ai_tasks_running", () => new JArray(a.aiManager?.tasks?.GetExecutingTasks()?.Select(t => t.action?.GetType().Name) ?? Enumerable.Empty<string>()));
                Try(o, "ai_target_tasks_running", () => new JArray(a.aiManager?.targetTasks?.GetExecutingTasks()?.Select(t => t.action?.GetType().Name) ?? Enumerable.Empty<string>()));
                Try(o, "ai_tasks", () => new JArray(a.aiManager?.tasks?.allTasks?.Select(t => t.action?.GetType().Name) ?? Enumerable.Empty<string>()));
                Try(o, "uses_ai_packages", () => EntityClass.list[a.entityClass].UseAIPackages);
                Try(o, "has_path", () => PathFinderThread.Instance?.GetPath(e.entityId)?.path != null);
                Try(o, "buffs", () => new JArray(a.Buffs?.ActiveBuffs?.Select(b => b.BuffName) ?? Enumerable.Empty<string>()));
                Try(o, "cvars", () =>
                {
                    var cv = new JObject();
                    if (a.Buffs?.CVars != null)
                    {
                        foreach (var kv in a.Buffs.CVars)
                        {
                            cv[kv.Key] = kv.Value;
                        }
                    }
                    return cv;
                });
            }
            return o;
        }

        private static JToken Spawn(JObject p)
        {
            string cls = (string)p["class"] ?? throw new ArgumentException("missing class (an entity_class name)");
            int classId = EntityClass.FromString(cls);
            if (!EntityClass.list.ContainsKey(classId))
            {
                throw new ArgumentException($"no entity class '{cls}'");
            }
            Vector3 pos = ParseVec(p["pos"]);
            int count = (int?)p["count"] ?? 1;
            bool hold = (bool?)p["hold"] ?? true;
            var ids = new JArray();
            for (int i = 0; i < count; i++)
            {
                Vector3 at = pos + new Vector3(i % 4 * 1.5f, 0f, i / 4 * 1.5f);
                Entity e = EntityFactory.CreateEntity(classId, at, new Vector3(0f, (float?)p["yaw"] ?? 0f, 0f));
                W.SpawnEntityInWorld(e);
                if (hold)
                {
                    Anchors.Held.Add(e.entityId);
                }
                ids.Add(e.entityId);
            }
            return new JObject { ["ids"] = ids, ["held"] = hold };
        }

        private static JToken Remove(JObject p)
        {
            Entity e = Get(p);
            Anchors.Held.Remove(e.entityId);
            W.RemoveEntity(e.entityId, EnumRemoveEntityReason.Despawned);
            return true;
        }

        private static JToken Hold(JObject p)
        {
            Entity e = Get(p);
            if ((bool?)p["on"] ?? true)
            {
                Anchors.Held.Add(e.entityId);
            }
            else
            {
                Anchors.Held.Remove(e.entityId);
            }
            return Anchors.Held.Contains(e.entityId);
        }

        private static JToken Teleport(JObject p)
        {
            Entity e = Get(p);
            Vector3 pos = ParseVec(p["pos"]);
            if (e is EntityPlayer)
            {
                return Console(new JObject { ["command"] = $"teleportplayer {e.entityId} {(int)pos.x} {(int)pos.y} {(int)pos.z}" });
            }
            e.SetPosition(pos);
            return Summary(e);
        }

        private static JToken AnchorAdd(JObject p)
        {
            Vector3 pos = ParseVec(p["pos"]);
            _ = W;
            return Anchors.Describe(Anchors.Add(pos, (int?)p["view_dim"] ?? 4, (float?)p["radius"] ?? 48f));
        }

        private static JToken AnchorRemove(JObject p) => Anchors.Remove((int?)p["id"] ?? -1);

        private static JToken AnchorList(JObject p) => new JArray(Anchors.All.Values.Select(Anchors.Describe));

        private static JToken Clock(JObject p)
        {
            if (p["run"] != null)
            {
                Anchors.ClockRunning = (bool)p["run"];
            }
            if (p["set"] != null)
            {
                Match m = Regex.Match((string)p["set"], @"^\s*(\d+)\s+(\d+):(\d+)\s*$");
                if (!m.Success)
                {
                    throw new ArgumentException("set must look like '3 22:00' (day hours:minutes)");
                }
                W.SetTime(GameUtils.DayTimeToWorldTime(int.Parse(m.Groups[1].Value), int.Parse(m.Groups[2].Value), int.Parse(m.Groups[3].Value)));
            }
            ulong t = W.worldTime;
            return new JObject
            {
                ["running_without_players"] = Anchors.ClockRunning,
                ["time"] = $"day {GameUtils.WorldTimeToDays(t)} {GameUtils.WorldTimeToHours(t):00}:{GameUtils.WorldTimeToMinutes(t):00}",
            };
        }

        private static JObject BlockJson(Vector3i pos, BlockValue bv)
        {
            var o = new JObject
            {
                ["pos"] = Vec(pos),
                ["block"] = bv.Block?.GetBlockName(),
                ["rotation"] = bv.rotation,
                ["meta"] = bv.meta,
            };
            if (bv.damage > 0)
            {
                o["damage"] = bv.damage;
            }
            if (bv.ischild)
            {
                o["child"] = true;
            }
            return o;
        }

        private static JToken BlocksGet(JObject p)
        {
            World w = W;
            if (p["pos"] != null)
            {
                Vector3i pos = ParseVeci(p["pos"]);
                if (w.GetChunkFromWorldPos(pos) == null)
                {
                    throw new InvalidOperationException("chunk not loaded (add an anchor there first)");
                }
                JObject o = BlockJson(pos, w.GetBlock(pos));
                o["density"] = w.GetDensity(pos);
                o["stability"] = w.GetStability(pos);
                return o;
            }
            Vector3i a = ParseVeci(p["min"], "min"), b = ParseVeci(p["max"], "max");
            Vector3i min = new Vector3i(Math.Min(a.x, b.x), Math.Min(a.y, b.y), Math.Min(a.z, b.z));
            Vector3i max = new Vector3i(Math.Max(a.x, b.x), Math.Max(a.y, b.y), Math.Max(a.z, b.z));
            long cells = (long)(max.x - min.x + 1) * (max.y - min.y + 1) * (max.z - min.z + 1);
            if (cells > 32768)
            {
                throw new ArgumentException($"{cells} cells; ask for at most 32768");
            }
            bool air = (bool?)p["include_air"] ?? false;
            var list = new JArray();
            int unloaded = 0;
            for (int x = min.x; x <= max.x; x++)
            {
                for (int y = min.y; y <= max.y; y++)
                {
                    for (int z = min.z; z <= max.z; z++)
                    {
                        var pos = new Vector3i(x, y, z);
                        if (w.GetChunkFromWorldPos(pos) == null)
                        {
                            unloaded++;
                            continue;
                        }
                        BlockValue bv = w.GetBlock(pos);
                        if (bv.isair && !air)
                        {
                            continue;
                        }
                        list.Add(BlockJson(pos, bv));
                    }
                }
            }
            return new JObject { ["blocks"] = list, ["unloaded_cells"] = unloaded };
        }

        private static JToken BlocksSet(JObject p)
        {
            var changes = new List<BlockChangeInfo>();
            foreach (JObject c in (JArray)p["changes"] ?? throw new ArgumentException("missing changes"))
            {
                Vector3i pos = ParseVeci(c["pos"]);
                string name = (string)c["block"] ?? "air";
                BlockValue bv = name == "air" ? BlockValue.Air : Block.GetBlockValue(name);
                if (name != "air" && bv.isair)
                {
                    throw new ArgumentException($"no block named '{name}'");
                }
                if (c["rotation"] != null)
                {
                    bv.rotation = (byte)(int)c["rotation"];
                }
                changes.Add(new BlockChangeInfo(pos, bv, true));
            }
            GameManager.Instance.SetBlocksRPC(changes);
            return changes.Count;
        }

        private static JToken Stability(JObject p)
        {
            World w = W;
            Vector3i a = ParseVeci(p["min"], "min"), b = ParseVeci(p["max"], "max");
            Vector3i min = new Vector3i(Math.Min(a.x, b.x), Math.Min(a.y, b.y), Math.Min(a.z, b.z));
            Vector3i max = new Vector3i(Math.Max(a.x, b.x), Math.Max(a.y, b.y), Math.Max(a.z, b.z));
            var chunks = new List<Chunk>();
            for (int cx = World.toChunkXZ(min.x) - 1; cx <= World.toChunkXZ(max.x) + 1; cx++)
            {
                for (int cz = World.toChunkXZ(min.z) - 1; cz <= World.toChunkXZ(max.z) + 1; cz++)
                {
                    if (w.GetChunkSync(cx, cz) is Chunk chunk)
                    {
                        chunks.Add(chunk);
                    }
                }
            }
            // The pass the chunk lighting thread runs (ChunkCluster.CalcStability). Servers with nobody
            // connected never light chunks, so stability reads 0 everywhere until this runs.
            var init = new StabilityInitializer(w);
            foreach (Chunk chunk in chunks)
            {
                chunk.ResetStability();
            }
            foreach (Chunk chunk in chunks)
            {
                init.DistributeStability(chunk);
            }
            var falling = new JArray();
            var values = new Dictionary<int, int>();
            int blocks = 0;
            for (int x = min.x; x <= max.x; x++)
            {
                for (int y = min.y; y <= max.y; y++)
                {
                    for (int z = min.z; z <= max.z; z++)
                    {
                        var pos = new Vector3i(x, y, z);
                        BlockValue bv = w.GetBlock(pos);
                        if (bv.isair || bv.ischild || !bv.Block.StabilitySupport)
                        {
                            continue;
                        }
                        blocks++;
                        int s = w.GetStability(pos);
                        values[s] = values.TryGetValue(s, out int n) ? n + 1 : 1;
                        if (StabilityCalculator.GetBlockStability(pos) <= 0f && falling.Count < 200)
                        {
                            falling.Add(BlockJson(pos, bv));
                        }
                    }
                }
            }
            var hist = new JObject();
            foreach (var kv in values.OrderBy(k => k.Key))
            {
                hist[kv.Key.ToString()] = kv.Value;
            }
            return new JObject { ["chunks"] = chunks.Count, ["blocks"] = blocks, ["would_fall"] = falling, ["stability_histogram"] = hist };
        }

        private static JToken PrefabPlace(JObject p)
        {
            World w = W;
            string name = (string)p["name"] ?? throw new ArgumentException("missing name");
            PathAbstractions.AbstractedLocation loc = PathAbstractions.PrefabsSearchPaths.GetLocation(name);
            if (loc.Type == PathAbstractions.EAbstractedLocationType.None)
            {
                throw new ArgumentException($"prefab '{name}' not found in any Prefabs folder (game or mods)");
            }
            var prefab = new Prefab();
            if (!prefab.Load(loc, true, true, false, false))
            {
                throw new InvalidOperationException($"prefab '{name}' failed to load from {loc.FullPath}");
            }
            byte rot = (byte)((int?)p["rotation"] ?? 0);
            if (rot != 0)
            {
                prefab.RotateY(true, rot);
            }
            int x = (int)p["x"], z = (int)p["z"];
            int ground = p["y"] != null ? (int)p["y"] : Mathf.RoundToInt(w.GetHeightAt(x + prefab.size.x / 2, z + prefab.size.z / 2));
            var pos = new Vector3i(x, ground + prefab.yOffset, z);
            DynamicPrefabDecorator deco = GameManager.Instance.GetDynamicPrefabDecorator();
            var inst = new PrefabInstance(deco.GetNextId(), loc, pos, rot, prefab, 0);
            // The decorator stamps a prefab into a chunk when the chunk is generated. Chunks that already exist,
            // in memory or saved in the region files (someone looked at the spot, an anchor loaded it, an earlier
            // placement), keep what they have.
            int existing = 0;
            if (!(w.ChunkCache.ChunkProvider is ChunkProviderGenerateWorld provider))
            {
                throw new InvalidOperationException("Prefab placement requires a generating world.");
            }
            RegionFileManager saved = provider.m_RegionFileManager;
            int minX = World.toChunkXZ(pos.x), maxX = World.toChunkXZ(pos.x + prefab.size.x - 1);
            int minZ = World.toChunkXZ(pos.z), maxZ = World.toChunkXZ(pos.z + prefab.size.z - 1);
            // GenerateChunksThread takes this lock at both ends of GenerateSingleChunk. Keep the next chunk
            // from starting until the decorator knows about the prefab. A running chunk may already have
            // passed DecorateChunk without reaching the cache, so leave the whole lot alone in that case.
            lock (provider.diagnosticLock)
            {
                if (provider.lastGenerationStartTimestamp > provider.lastGenerationEndTimestamp ||
                    provider.lastGenerationStartChunk != provider.lastGenerationEndChunk)
                {
                    Vector2i active = WorldChunkCache.extractXZ(provider.lastGenerationStartChunk);
                    if (active.x >= minX && active.x <= maxX && active.y >= minZ && active.y <= maxZ)
                    {
                        throw new InvalidOperationException("A chunk in the lot is generating. Retry at a fresh spot.");
                    }
                }
                for (int cx = minX; cx <= maxX; cx++)
                {
                    for (int cz = minZ; cz <= maxZ; cz++)
                    {
                        if (w.GetChunkSync(cx, cz) != null || (saved != null && saved.ContainsChunkSync(WorldChunkCache.MakeChunkKey(cx, cz))))
                        {
                            existing++;
                            continue;
                        }
                        // The world's own trees and rocks are kept apart from the chunks (DecoManager) and are put back
                        // into each chunk as it is made, over whatever a prefab put there: without this a tree grows
                        // through the floor of a placed building. Only in the chunks the prefab will be stamped into,
                        // and by where each is rooted: on a slope a tree rooted below the prefab's bottom stands in it.
                        int x0 = Math.Max(pos.x, cx * 16), x1 = Math.Min(pos.x + prefab.size.x, cx * 16 + 16);
                        int z0 = Math.Max(pos.z, cz * 16), z1 = Math.Min(pos.z + prefab.size.z, cz * 16 + 16);
                        DecoManager.Instance?.ClearDecoObjectsInArea(new Vector3i(x0, 0, z0), new Vector3i(x1 - x0, 256, z1 - z0));
                    }
                }
                deco.AddWorldPrefab(inst, true);
            }
            var center = new Vector3(x + prefab.size.x / 2f, ground, z + prefab.size.z / 2f);
            Anchors.Anchor anchor = Anchors.Add(center, Mathf.Clamp(Mathf.Max(prefab.size.x, prefab.size.z) / 16 + 3, 4, 10), Mathf.Max(prefab.size.x, prefab.size.z));
            return new JObject
            {
                ["placed"] = name,
                ["from"] = loc.FullPath,
                ["min"] = Vec(inst.boundingBoxPosition),
                ["size"] = Vec(inst.boundingBoxSize),
                ["rotation"] = rot,
                ["ground"] = ground,
                ["y_offset"] = prefab.yOffset,
                ["anchor"] = anchor.Id,
                ["existing_chunks"] = existing,
                ["warning"] = existing > 0 ? "Some of the lot's chunks already exist, so the prefab will be missing there: restart the instance with --fresh and place it before reading heights or blocks near the spot." : null,
                ["note"] = "Chunks load over the next seconds; read blocks once blocks_get stops reporting unloaded cells. Trees and rocks are cleared from the chunks it will be stamped into. Placing over an earlier placement leaves the old blocks: use a fresh save or a new spot.",
            };
        }

        private static JToken PrefabsNear(JObject p)
        {
            Vector3 pos = ParseVec(p["pos"]);
            float radius = (float?)p["radius"] ?? 100f;
            var all = new List<PrefabInstance>();
            GameManager.Instance.GetDynamicPrefabDecorator().GetAllPrefabs(all);
            return new JArray(all
                .Select(pi => (pi, d: Vector2.Distance(new Vector2(pos.x, pos.z), new Vector2(pi.boundingBoxPosition.x + pi.boundingBoxSize.x / 2f, pi.boundingBoxPosition.z + pi.boundingBoxSize.z / 2f))))
                .Where(t => t.d <= radius).OrderBy(t => t.d).Take(50)
                .Select(t => new JObject
                {
                    ["name"] = t.pi.location.Name,
                    ["min"] = Vec(t.pi.boundingBoxPosition),
                    ["size"] = Vec(t.pi.boundingBoxSize),
                    ["rotation"] = t.pi.rotation,
                    ["distance"] = Math.Round(t.d, 1),
                }));
        }

        private static JToken Screenshot(JObject p)
        {
            if (GameManager.IsDedicatedServer)
            {
                throw new InvalidOperationException("screenshots need the game client (a dedicated server renders nothing)");
            }
            string path = (string)p["path"];
            if (string.IsNullOrEmpty(path))
            {
                string dir = Path.Combine(GameIO.GetUserGameDataDir(), "AgentBridge", "shots");
                Directory.CreateDirectory(dir);
                path = Path.Combine(dir, $"shot-{DateTime.Now:yyyyMMdd-HHmmss-fff}.png");
            }
            ScreenCapture.CaptureScreenshot(path, (int?)p["scale"] ?? 1);
            return new JObject { ["path"] = path, ["note"] = "Written at the end of this frame; the file appears within a second." };
        }

        private static JToken LogMarker(JObject p)
        {
            string text = (string)p["text"] ?? "";
            Log.Out("[AgentBridge] MARK " + text);
            return true;
        }
    }
}
