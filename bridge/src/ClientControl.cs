using System;
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using HarmonyLib;
using InControl;
using Newtonsoft.Json.Linq;
using Platform;
using UnityEngine;

namespace AgentBridge
{
    /// <summary>
    /// Driving the game client: get into a world, press player actions, walk, look, and work the UI.
    /// Input goes through the game's own actions (InControl), so mod code that reacts to keys runs for real.
    /// Nothing here touches saved key bindings.
    /// </summary>
    internal static class ClientControl
    {
        // --- input injection -------------------------------------------------------------------------

        private class Forced
        {
            public float Value;
            public int UntilFrame;    // inclusive; int.MaxValue = until released
        }

        private static readonly Dictionary<PlayerAction, Forced> forced = new Dictionary<PlayerAction, Forced>();

        /// <summary>Called from the InControl patch after the real bindings ran for this action this frame.</summary>
        internal static void Inject(PlayerAction action, ulong tick, float dt)
        {
            if (forced.Count == 0)
            {
                return;
            }
            Forced f;
            lock (forced)
            {
                if (!forced.TryGetValue(action, out f))
                {
                    return;
                }
            }
            action.UpdateWithValue(f.Value, tick, dt);
        }

        internal static void Tick()
        {
            if (forced.Count == 0)
            {
                return;
            }
            lock (forced)
            {
                foreach (PlayerAction a in forced.Where(kv => kv.Value.UntilFrame < Time.frameCount).Select(kv => kv.Key).ToList())
                {
                    forced.Remove(a);
                }
            }
        }

        /// <summary>All player action sets with their actions, by field name (MoveForward) and InControl name (Forward).</summary>
        private static Dictionary<string, PlayerAction> Actions()
        {
            var map = new Dictionary<string, PlayerAction>(StringComparer.OrdinalIgnoreCase);
            PlayerActionsLocal local = PlatformManager.NativePlatform?.Input?.PrimaryPlayer;
            if (local == null)
            {
                throw new InvalidOperationException("No local player input yet (still starting up?).");
            }
            foreach (PlayerActionSet set in new PlayerActionSet[] { local, local.GUIActions, local.VehicleActions, local.PermanentActions })
            {
                if (set == null)
                {
                    continue;
                }
                string prefix = set.GetType().Name.Replace("PlayerActions", "");
                foreach (PropertyInfo p in set.GetType().GetProperties(BindingFlags.Public | BindingFlags.Instance).Where(p => typeof(PlayerAction).IsAssignableFrom(p.PropertyType)))
                {
                    try
                    {
                        // PropertyInfo.GetValue throws "method arguments are incompatible" on some of these under Mono.
                        Add(map, prefix, p.Name, p.GetGetMethod()?.Invoke(set, null) as PlayerAction);
                    }
                    catch (Exception)
                    {
                        // the action is still reachable by its InControl name below
                    }
                }
                foreach (FieldInfo fi in set.GetType().GetFields(BindingFlags.Public | BindingFlags.Instance).Where(fi => typeof(PlayerAction).IsAssignableFrom(fi.FieldType)))
                {
                    Add(map, prefix, fi.Name, fi.GetValue(set) as PlayerAction);
                }
                foreach (PlayerAction a in set.Actions)
                {
                    Add(map, prefix, a.Name, a);
                }
            }
            return map;
        }

        private static void Add(Dictionary<string, PlayerAction> map, string prefix, string name, PlayerAction a)
        {
            if (a == null)
            {
                return;
            }
            string qualified = prefix.Length > 0 ? prefix + "." + name : name;
            if (!map.ContainsKey(qualified))
            {
                map[qualified] = a;
            }
            if (prefix == "Local" && !map.ContainsKey(name))
            {
                map[name] = a;  // bare names mean the in-game player set
            }
        }

        public static JToken InputActions(JObject p)
        {
            return new JArray(Actions().Keys.Where(k => k.Contains(".")).OrderBy(k => k));
        }

        public static JToken Input(JObject p)
        {
            string name = (string)p["action"] ?? throw new ArgumentException("missing action (see input_actions)");
            if (!Actions().TryGetValue(name, out PlayerAction action))
            {
                throw new ArgumentException($"no action '{name}' (see input_actions)");
            }
            float value = (float?)p["value"] ?? 1f;
            int frames;
            if (p["hold"] != null && (bool)p["hold"])
            {
                frames = int.MaxValue;
            }
            else if (p["seconds"] != null)
            {
                frames = Mathf.Max(2, Mathf.CeilToInt((float)p["seconds"] / Mathf.Max(Time.unscaledDeltaTime, 0.001f)));
            }
            else
            {
                frames = (int?)p["frames"] ?? 2;  // a tap: down for two frames so WasPressed fires once
            }
            lock (forced)
            {
                if (value == 0f)
                {
                    forced.Remove(action);
                }
                else
                {
                    forced[action] = new Forced { Value = value, UntilFrame = frames == int.MaxValue ? int.MaxValue : Time.frameCount + frames };
                }
            }
            return new JObject { ["action"] = name, ["value"] = value, ["frames"] = frames == int.MaxValue ? "until released" : (JToken)frames };
        }

        public static JToken InputRelease(JObject p)
        {
            lock (forced)
            {
                int n = forced.Count;
                if (p["action"] != null && Actions().TryGetValue((string)p["action"], out PlayerAction a))
                {
                    forced.Remove(a);
                }
                else
                {
                    forced.Clear();
                }
                return n - forced.Count;
            }
        }

        // --- getting into a world ----------------------------------------------------------------------

        private static string pendingLoad;

        public static JToken State(JObject p)
        {
            World w = GameManager.Instance?.World;
            var o = new JObject
            {
                ["in_world"] = w != null,
                ["loading"] = pendingLoad,
                ["is_remote_client"] = SingletonMonoBehaviour<ConnectionManager>.Instance?.IsClient ?? false,
                ["cursor_visible"] = Cursor.visible,
                ["fps"] = Math.Round(1f / Mathf.Max(Time.smoothDeltaTime, 0.0001f)),
            };
            LocalPlayerUI ui = LocalPlayerUI.GetUIForPrimaryPlayer() ?? LocalPlayerUI.primaryUI;
            if (ui?.windowManager != null && ui.xui != null)
            {
                o["open_windows"] = OpenWindows(ui);
                o["waiting_for_spawn"] = AllUIs().Any(XUiC_SpawnSelectionWindow.IsOpenInUI);
                o["main_menu_ready"] = MainMenuReady();
                PlayerActionsLocal input = PlatformManager.NativePlatform?.Input?.PrimaryPlayer;
                if (input != null)
                {
                    // false while a window (or a leftover menu) holds the GUI action set: movement keys do nothing then
                    o["player_input_enabled"] = input.Enabled;
                }
            }
            if (w?.GetPrimaryPlayer() is EntityPlayerLocal pl)
            {
                o["player"] = PlayerJson(pl);
            }
            return o;
        }

        /// <summary>Close what the main menu left open. Starting a game from the menu buttons does this; starting it
        /// from code (like the game's AutomationRunner) does not, and a leftover menu window keeps the GUI action set on
        /// top of the input stack, so the player ignores all input.</summary>
        private static void CloseMenu()
        {
            foreach (LocalPlayerUI u in AllUIs().ToList())
            {
                XUiC_MainMenu.CloseGlobalMenuWindows(u.xui);
                foreach (XUiWindowGroup g in u.xui.WindowGroups.ToList())
                {
                    if (g.Id != "toolTip" && g.Id != "saveIndicator" && u.windowManager.IsWindowOpen(g.Id))
                    {
                        u.windowManager.Close(g.Id);
                    }
                }
            }
        }

        /// <summary>The menu is up (start-up loading is done). Starting a game before this hangs the client.</summary>
        private static bool MainMenuReady()
        {
            if (GameManager.Instance?.World != null)
            {
                return false;
            }
            return AllUIs().Any(u => (!string.IsNullOrEmpty(XUiC_MainMenu.ID) && u.windowManager.IsWindowOpen(XUiC_MainMenu.ID))
                                     || u.windowManager.IsWindowOpen("menuBackground"));
        }

        private static void RequireMenu()
        {
            if (GameManager.Instance.World != null)
            {
                throw new InvalidOperationException("A world is already loaded; game_exit first.");
            }
            if (!MainMenuReady())
            {
                throw new InvalidOperationException("The game is still starting up (no main menu yet); wait for client_state.main_menu_ready.");
            }
        }

        public static JToken GameLoad(JObject p)
        {
            RequireMenu();
            string world = (string)p["world"] ?? "Navezgane";
            string name = (string)p["name"] ?? "AgentTest";
            if ((bool?)p["fresh"] ?? false)
            {
                string dir = GameIO.GetSaveGameDir(world, name, PlatformManager.MultiPlatform.UserDataRoaming.DefaultSaveStorage);
                if (SdDirectory.Exists(dir))
                {
                    SdDirectory.Delete(dir, recursive: true);
                    SaveDataUtils.SaveDataManager.CommitSync();
                }
            }
            CloseMenu();
            // `poi mesh` leaves the Prefab Editor's mode in the settings, and a world in it stands still.
            GamePrefs.Set(EnumGamePrefs.GameMode, GameModeSurvival.TypeName);
            // Same steps as the game's own AutomationRunner LoadGame step.
            GamePrefs.Set(EnumGamePrefs.GameWorld, world);
            GamePrefs.Set(EnumGamePrefs.GameName, name);
            GamePrefs.Set(EnumGamePrefs.GameSaveStorageType, (int)PlatformManager.MultiPlatform.UserDataRoaming.DefaultSaveStorage);
            GamePrefs.Instance.Load(GameIO.GetSaveGameDir() + "/gameOptions.sdf");
            GameManager.Instance.showOpenerMovieOnLoad = false;
            // Online, the game opens a lobby on the player's Steam account that their friends can see and join.
            bool online = (bool?)p["online"] ?? false;
            if (online && GamePrefs.GetInt(EnumGamePrefs.ServerMaxPlayerCount) < 2)
            {
                GamePrefs.Set(EnumGamePrefs.ServerMaxPlayerCount, 8);       // an offline game leaves it at 1
            }
            NetworkConnectionError err = SingletonMonoBehaviour<ConnectionManager>.Instance.StartServers(GamePrefs.GetString(EnumGamePrefs.ServerPassword), _offline: !online);
            if (err != NetworkConnectionError.NoError)
            {
                throw new InvalidOperationException("StartServers failed: " + err);
            }
            pendingLoad = $"{world}/{name}";
            return new JObject { ["loading"] = pendingLoad, ["note"] = "Poll client_state until in_world and player.spawned (load takes ~30-90 s)." };
        }

        public static JToken GameConnect(JObject p)
        {
            RequireMenu();
            string host = (string)p["host"] ?? "127.0.0.1";
            int port = (int?)p["port"] ?? 26900;
            var info = new GameServerInfo();
            info.SetValue(GameInfoString.IP, host);
            info.SetValue(GameInfoInt.Port, port);
            if (p["password"] != null)
            {
                ServerInfoCache.Instance.SavePassword(info, (string)p["password"]);
            }
            GameManager.Instance.showOpenerMovieOnLoad = false;
            CloseMenu();
            ConnectionManager cm = SingletonMonoBehaviour<ConnectionManager>.Instance;
            cm.LastGameServerInfo = info;
            cm.LastJoinSource = "Direct Connection";
            cm.Connect(info);
            pendingLoad = $"{host}:{port}";
            return new JObject { ["connecting"] = pendingLoad, ["note"] = "Poll client_state until in_world and player.spawned." };
        }

        /// <summary>Answer the "ready to spawn" screen a new or rejoined game shows.</summary>
        public static JToken Spawn(JObject p)
        {
            LocalPlayerUI ui = AllUIs().FirstOrDefault(XUiC_SpawnSelectionWindow.IsOpenInUI)
                ?? throw new InvalidOperationException("The spawn screen is not open.");
            XUiC_SpawnSelectionWindow w = XUiC_SpawnSelectionWindow.GetWindow(ui);
            string how = ((string)p["method"] ?? "random").ToLowerInvariant();
            SpawnMethod m = how switch
            {
                "bedroll" => SpawnMethod.OnBedRoll,
                "near_bedroll" => SpawnMethod.NearBedroll,
                "backpack" => SpawnMethod.NearBackpack,
                "death" => SpawnMethod.NearDeath,
                _ => SpawnMethod.NewRandomSpawn,
            };
            w.SpawnButtonPressed(m);
            GameManager.Instance.StartCoroutine(CloseMenuLeftoversAfterSpawn());
            return new JObject { ["spawn"] = m.ToString() };
        }

        /// <summary>The main menu's background and Discord windows can reopen while a world loads, keeping the GUI
        /// action set on top of the input stack. Close them once the player is in.</summary>
        private static IEnumerator CloseMenuLeftoversAfterSpawn()
        {
            for (int i = 0; i < 600; i++)
            {
                EntityPlayerLocal pl = GameManager.Instance?.World?.GetPrimaryPlayer() as EntityPlayerLocal;
                if (pl != null && pl.Spawned)
                {
                    break;
                }
                yield return null;
            }
            foreach (LocalPlayerUI u in AllUIs().ToList())
            {
                XUiC_MainMenu.CloseGlobalMenuWindows(u.xui);
                foreach (string id in new[] { "menuBackground", "mainMenuDiscordButton", "discordInfo", XUiC_MainMenu.ID })
                {
                    if (!string.IsNullOrEmpty(id) && u.windowManager.IsWindowOpen(id))
                    {
                        u.windowManager.Close(id);
                    }
                }
            }
        }

        public static JToken GameExit(JObject p)
        {
            pendingLoad = null;
            lock (forced)
            {
                forced.Clear();
            }
            GameManager.Instance.Disconnect();
            return true;
        }

        /// <summary>Master volume (0-1) for this profile; saved with its game options.</summary>
        public static JToken Audio(JObject p)
        {
            float v = Mathf.Clamp01((float?)p["volume"] ?? 0f);
            GamePrefs.Set(EnumGamePrefs.OptionsOverallAudioVolumeLevel, v);
            AudioListener.volume = v;
            GamePrefs.Instance.Save();
            return new JObject { ["volume"] = v };
        }

        public static JToken Quit(JObject p)
        {
            Application.Quit();
            return true;
        }

        internal static void OnGameStartDone()
        {
            pendingLoad = null;
        }

        // --- player ------------------------------------------------------------------------------------

        private static EntityPlayerLocal Player()
        {
            return GameManager.Instance?.World?.GetPrimaryPlayer() as EntityPlayerLocal
                ?? throw new InvalidOperationException("No local player (not in a world yet?).");
        }

        private static JObject PlayerJson(EntityPlayerLocal pl)
        {
            var o = new JObject
            {
                ["id"] = pl.entityId,
                ["spawned"] = pl.Spawned,
                ["pos"] = Rpc.Vec(pl.position),
                ["rotation"] = Rpc.Vec(pl.rotation),
                ["health"] = pl.Health,
                ["stamina"] = Math.Round(pl.Stamina, 1),
                ["holding"] = pl.inventory?.holdingItem?.Name,
                ["first_person"] = pl.bFirstPersonView,
                ["auto_move"] = pl.autoMove != null,
            };
            try
            {
                WorldRayHitInfo hit = pl.HitInfo;
                if (hit != null && hit.bHitValid)
                {
                    var h = new JObject { ["pos"] = Rpc.Vec(hit.hit.pos), ["distance"] = Math.Round(hit.hit.distanceSq > 0 ? Mathf.Sqrt(hit.hit.distanceSq) : 0, 2) };
                    if (hit.tag != null && hit.tag.StartsWith("E_") && hit.transform != null)
                    {
                        Entity e = hit.transform.GetComponentInParent<Entity>();
                        if (e != null)
                        {
                            h["entity"] = e.entityId;
                            h["entity_class"] = EntityClass.list.TryGetValue(e.entityClass, out EntityClass c) ? c.entityClassName : e.GetType().Name;
                        }
                    }
                    else
                    {
                        h["block"] = hit.hit.blockValue.Block?.GetBlockName();
                        h["block_pos"] = Rpc.Vec(hit.hit.blockPos);
                    }
                    o["looking_at"] = h;
                }
            }
            catch (Exception)
            {
                // hit info is best effort
            }
            return o;
        }

        public static JToken PlayerInfo(JObject p)
        {
            JObject o = PlayerJson(Player());
            o["walk_result"] = WalkResult;
            return o;
        }

        public static JToken LookAt(JObject p)
        {
            EntityPlayerLocal pl = Player();
            Vector3 target = Rpc.ParseVec(p["pos"]);
            Vector3 eye = pl.getHeadPosition();
            Vector3 e = Quaternion.LookRotation(target - eye, Vector3.up).eulerAngles;
            e.x = -NormalizeAngle(e.x);   // the player's pitch sign is the opposite of Unity's
            pl.SetRotation(new Vector3(e.x, e.y, 0f));
            return PlayerJson(pl);
        }

        public static JToken Look(JObject p)
        {
            EntityPlayerLocal pl = Player();
            float yaw = (float?)p["yaw"] ?? pl.rotation.y;
            float pitch = (float?)p["pitch"] ?? pl.rotation.x;
            pl.SetRotation(new Vector3(Mathf.Clamp(pitch, -89f, 89f), yaw, 0f));
            return PlayerJson(pl);
        }

        private static float NormalizeAngle(float a) => a > 180f ? a - 360f : a;

        /// <summary>Walk with real movement (collisions, stairs, doors) by facing the target and holding forward.</summary>
        public static JToken WalkTo(JObject p)
        {
            EntityPlayerLocal pl = Player();
            Vector3 target = Rpc.ParseVec(p["pos"]);
            float timeout = (float?)p["timeout"] ?? 20f;
            float within = (float?)p["within"] ?? 1.2f;
            bool run = (bool?)p["run"] ?? false;
            Dictionary<string, PlayerAction> acts = Actions();
            GameManager.Instance.StartCoroutine(Walk(pl, target, timeout, within, run, acts["MoveForward"], acts["Run"], acts["Jump"]));
            return new JObject { ["walking_to"] = Rpc.Vec(target), ["note"] = "Poll player: walk_result says arrived/blocked when done." };
        }

        internal static string WalkResult = "";

        private static IEnumerator Walk(EntityPlayerLocal pl, Vector3 target, float timeout, float within, bool run,
                                        PlayerAction fwd, PlayerAction sprint, PlayerAction jump)
        {
            WalkResult = "walking";
            float t0 = Time.time, lastProgress = Time.time;
            float best = float.MaxValue;
            while (pl != null && !pl.IsDead())
            {
                Vector3 flat = target - pl.position;
                flat.y = 0f;
                float d = flat.magnitude;
                if (d <= within)
                {
                    WalkResult = "arrived";
                    break;
                }
                if (Time.time - t0 > timeout)
                {
                    WalkResult = $"timed out {d:0.0} m away";
                    break;
                }
                if (d < best - 0.2f)
                {
                    best = d;
                    lastProgress = Time.time;
                }
                else if (Time.time - lastProgress > 1.5f)
                {
                    lock (forced)
                    {
                        forced[jump] = new Forced { Value = 1f, UntilFrame = Time.frameCount + 2 };
                    }
                    if (Time.time - lastProgress > 5f)
                    {
                        WalkResult = $"blocked {d:0.0} m away at {pl.position}";
                        break;
                    }
                }
                float yaw = Quaternion.LookRotation(flat, Vector3.up).eulerAngles.y;
                pl.SetRotation(new Vector3(pl.rotation.x, yaw, 0f));
                lock (forced)
                {
                    forced[fwd] = new Forced { Value = 1f, UntilFrame = Time.frameCount + 2 };
                    if (run)
                    {
                        forced[sprint] = new Forced { Value = 1f, UntilFrame = Time.frameCount + 2 };
                    }
                }
                yield return null;
            }
        }

        public static JToken Teleport(JObject p)
        {
            EntityPlayerLocal pl = Player();
            Vector3 pos = Rpc.ParseVec(p["pos"]);
            Vector3? look = p["look"] != null ? Rpc.ParseVec(p["look"], "look") : (Vector3?)null;
            pl.TeleportToPosition(pos, _onlyIfNotFlying: false, look);
            return new JObject { ["teleporting_to"] = Rpc.Vec(pos) };
        }

        public static JToken Glide(JObject p)
        {
            // Scripted straight-line move ignoring collisions (the game's AutoMove; good for camera paths).
            EntityPlayerLocal pl = Player();
            if (p["stop"] != null && (bool)p["stop"])
            {
                pl.EnableAutoMove(false);
                return false;
            }
            Vector3 to = Rpc.ParseVec(p["pos"]);
            EntityPlayerLocal.AutoMove am = pl.EnableAutoMove(true);
            if (p["look_at"] != null)
            {
                am.SetLookAt(Rpc.ParseVec(p["look_at"], "look_at"));
            }
            am.StartLine((float?)p["seconds"] ?? 3f, 0, to, () => pl.EnableAutoMove(false));
            return true;
        }

        public static JToken PlayerMode(JObject p)
        {
            EntityPlayerLocal pl = Player();
            if (p["god"] != null)
            {
                pl.IsGodMode.Value = (bool)p["god"];
            }
            if (p["fly"] != null)
            {
                pl.IsFlyMode.Value = (bool)p["fly"];
            }
            if (p["noclip"] != null)
            {
                pl.IsNoCollisionMode.Value = (bool)p["noclip"];
            }
            if (p["first_person"] != null)
            {
                pl.SetFirstPersonView((bool)p["first_person"], _bLerpPosition: false);
            }
            return new JObject { ["god"] = pl.IsGodMode.Value, ["fly"] = pl.IsFlyMode.Value, ["noclip"] = pl.IsNoCollisionMode.Value, ["first_person"] = pl.bFirstPersonView };
        }

        // --- UI ----------------------------------------------------------------------------------------

        // In the main menu there is no player yet; the menu runs on the primary UI.
        private static LocalPlayerUI UI() => LocalPlayerUI.GetUIForPrimaryPlayer() ?? LocalPlayerUI.primaryUI
            ?? throw new InvalidOperationException("No UI yet (still starting up?).");

        // The game keeps two UIs once in a world (menu + player); windows like the spawn prompt live on the menu one.
        private static IEnumerable<LocalPlayerUI> AllUIs() => LocalPlayerUI.PlayerUIs.Where(u => u != null && u.xui != null && u.windowManager != null);

        private static JArray OpenWindows(LocalPlayerUI _ = null)
        {
            var list = new JArray();
            foreach (LocalPlayerUI ui in AllUIs())
            {
                foreach (XUiWindowGroup g in ui.xui.WindowGroups)
                {
                    if (ui.windowManager.IsWindowOpen(g.Id) && !list.Any(t => (string)t == g.Id))
                    {
                        list.Add(g.Id);
                    }
                }
            }
            return list;
        }

        public static JToken UiWindows(JObject p)
        {
            return new JObject
            {
                ["open"] = OpenWindows(),
                ["all"] = (bool?)p["all"] ?? false ? new JArray(AllUIs().SelectMany(u => u.xui.WindowGroups).Select(g => g.Id).Distinct().OrderBy(x => x)) : null,
            };
        }

        public static JToken UiOpen(JObject p)
        {
            string id = (string)p["window"] ?? throw new ArgumentException("missing window (a window group id, see ui_windows all:true)");
            if ((bool?)p["close"] ?? false)
            {
                foreach (LocalPlayerUI u in AllUIs().Where(u => u.windowManager.IsWindowOpen(id)).ToList())
                {
                    u.windowManager.Close(id);
                }
            }
            else
            {
                UI().windowManager.Open(id, (bool?)p["modal"] ?? true);
            }
            return OpenWindows();
        }

        private static XUiWindowGroup Group(string id)
        {
            XUiWindowGroup first = null;
            foreach (LocalPlayerUI ui in AllUIs())
            {
                XUiWindowGroup g = ui.xui.WindowGroups.FirstOrDefault(x => string.Equals(x.Id, id, StringComparison.OrdinalIgnoreCase));
                if (g == null)
                {
                    continue;
                }
                if (ui.windowManager.IsWindowOpen(g.Id))
                {
                    return g;  // prefer the UI where it is actually showing
                }
                first = first ?? g;
            }
            return first ?? throw new ArgumentException($"no window group '{id}'");
        }

        /// <summary>The controller tree of an open window: ids, controller types, visible text, and what can be pressed.</summary>
        public static JToken UiTree(JObject p)
        {
            XUiWindowGroup g = Group((string)p["window"] ?? throw new ArgumentException("missing window"));
            int max = (int?)p["max"] ?? 400;
            bool all = (bool?)p["include_hidden"] ?? false;
            var rows = new JArray();
            void Walk(XUiController c, string path, int depth)
            {
                if (c == null || rows.Count >= max)
                {
                    return;
                }
                XUiView v = c.ViewComponent;
                bool visible = v == null || v.IsVisible;
                if (!visible && !all)
                {
                    return;
                }
                string id = v?.ID ?? "";
                string here = id.Length > 0 ? (path.Length > 0 ? path + "/" + id : id) : path;
                string text = null;
                if (v is XUiV_Label label)
                {
                    text = label.Text;
                }
                bool pressable = v is XUiV_Button || (v != null && v.EventOnPress) || c.GetType().Name.Contains("Button");
                if (id.Length > 0 || text != null)
                {
                    var row = new JObject { ["path"] = here, ["type"] = c.GetType().Name };
                    if (!string.IsNullOrEmpty(text))
                    {
                        row["text"] = text.Length > 120 ? text.Substring(0, 120) + "..." : text;
                    }
                    if (pressable)
                    {
                        row["pressable"] = true;
                    }
                    if (v != null && !v.Enabled)
                    {
                        row["disabled"] = true;
                    }
                    if (v is XUiV_ScrollBar sb)
                    {
                        row["scroll"] = Math.Round(sb.ScrollPosition, 3);
                    }
                    if (c is XUiC_TextInput ti)
                    {
                        row["value"] = ti.Text;
                    }
                    if (c is XUiC_ToggleButton tb)
                    {
                        row["value"] = tb.Value;
                    }
                    if (!visible)
                    {
                        row["hidden"] = true;
                    }
                    rows.Add(row);
                }
                foreach (XUiController child in c.Children)
                {
                    Walk(child, here, depth + 1);
                }
            }
            Walk(g.Controller, "", 0);
            return new JObject { ["window"] = g.Id, ["showing"] = g.isShowing, ["elements"] = rows, ["truncated"] = rows.Count >= max };
        }

        private static XUiController FindElement(XUiWindowGroup g, string target)
        {
            XUiController found = null;
            void Find(XUiController c, string path)
            {
                if (c == null || found != null)
                {
                    return;
                }
                string id = c.ViewComponent?.ID ?? "";
                string here = id.Length > 0 ? (path.Length > 0 ? path + "/" + id : id) : path;
                if (id.Length > 0 && (here == target || here.EndsWith("/" + target)))
                {
                    found = c;
                    return;
                }
                foreach (XUiController child in c.Children)
                {
                    Find(child, here);
                }
            }
            Find(g.Controller, "");
            return found ?? throw new ArgumentException($"no element '{target}' in {g.Id} (see ui_tree)");
        }

        /// <summary>Press a UI element by its path from ui_tree (or the last segments of it).</summary>
        public static JToken UiPress(JObject p)
        {
            XUiWindowGroup g = Group((string)p["window"] ?? throw new ArgumentException("missing window"));
            string target = (string)p["path"] ?? throw new ArgumentException("missing path (from ui_tree)");
            XUiController found = FindElement(g, target);
            var o = new JObject { ["pressed"] = target, ["type"] = found.GetType().Name };
            if (found.ViewComponent != null && !found.ViewComponent.Enabled)
            {
                o["warning"] = "the element is disabled, so the game probably ignored the press";
            }
            found.Pressed((int?)p["mouse_button"] ?? -1);
            o["open_windows"] = OpenWindows(UI());
            return o;
        }

        /// <summary>Set a scrollbar position (0-1), a text box's text, or a toggle's value.</summary>
        public static JToken UiSet(JObject p)
        {
            XUiWindowGroup g = Group((string)p["window"] ?? throw new ArgumentException("missing window"));
            XUiController c = FindElement(g, (string)p["path"] ?? throw new ArgumentException("missing path (from ui_tree)"));
            JToken value = p["value"] ?? throw new ArgumentException("missing value");
            switch (c)
            {
                case XUiC_TextInput ti:
                    ti.Text = (string)value;
                    break;
                case XUiC_ToggleButton tb:
                    tb.Value = (bool)value;
                    break;
                default:
                    if (c.ViewComponent is XUiV_ScrollBar sb)
                    {
                        sb.ScrollPosition = (float)value;
                        break;
                    }
                    XUiV_ScrollBar inner = c.Children.Select(x => x.ViewComponent).OfType<XUiV_ScrollBar>().FirstOrDefault();
                    if (inner != null)
                    {
                        inner.ScrollPosition = (float)value;
                        break;
                    }
                    throw new ArgumentException($"don't know how to set a {c.GetType().Name} ({c.ViewComponent?.GetType().Name}); use ui_press or call");
            }
            return new JObject { ["set"] = (string)p["path"], ["value"] = value };
        }
    }

    /// <summary>
    /// PlayerAction.UpdateBindings feeds every binding's value in, then calls Commit() to make it this frame's state.
    /// Add the bridge's forced value right before that commit (a postfix on UpdateBindings would be one commit late
    /// and get overwritten next frame).
    /// </summary>
    [HarmonyPatch(typeof(OneAxisInputControl), nameof(OneAxisInputControl.Commit))]
    internal static class PatchInjectInput
    {
        private static void Prefix(OneAxisInputControl __instance)
        {
            if (__instance is PlayerAction action)
            {
                ClientControl.Inject(action, InputManager.CurrentTick, Time.deltaTime);
            }
        }
    }
}
