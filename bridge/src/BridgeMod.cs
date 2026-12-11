using System;
using System.IO;
using System.Reflection;
using HarmonyLib;
using Newtonsoft.Json.Linq;

namespace AgentBridge
{
    /// <summary>
    /// Starts a localhost HTTP server when the mod loads and writes bridge.json (port + token) into the game's
    /// user data folder so 7dtd-kit can find it. Game work is queued onto the main thread.
    /// </summary>
    public class BridgeMod : IModApi
    {
        public const string Version = "0.1.1";
        internal static HttpServer Server;
        internal static string InfoFile;

        public void InitMod(Mod _modInstance)
        {
            new Harmony("7dtd-agent-kit.agentbridge").PatchAll(Assembly.GetExecutingAssembly());
            ModEvents.UnityUpdate.RegisterHandler(OnUpdate);
            ModEvents.GameShutdown.RegisterHandler(OnShutdown);
            ModEvents.WorldShuttingDown.RegisterHandler(OnWorldShuttingDown);
            ModEvents.GameStartDone.RegisterHandler(OnGameStartDone);
            try
            {
                Server = new HttpServer(Rpc.Handle);
                Server.Start();
                WriteInfo();
                Log.Out($"[AgentBridge] {Version} listening on 127.0.0.1:{Server.Port} (details in {InfoFile})");
            }
            catch (Exception e)
            {
                Log.Error("[AgentBridge] could not start: " + e.Message);
            }
        }

        private static void WriteInfo()
        {
            string dir = Path.Combine(GameIO.GetUserGameDataDir(), "AgentBridge");
            Directory.CreateDirectory(dir);
            InfoFile = Path.Combine(dir, "bridge.json");
            var info = new JObject
            {
                ["port"] = Server.Port,
                ["token"] = Server.Token,
                ["pid"] = System.Diagnostics.Process.GetCurrentProcess().Id,
                ["role"] = GameManager.IsDedicatedServer ? "server" : "client",
                ["version"] = Version,
                ["game_version"] = Constants.cVersionInformation.LongString,
                ["started"] = DateTime.UtcNow.ToString("o"),
            };
            File.WriteAllText(InfoFile, info.ToString());
        }

        private static void OnUpdate(ref ModEvents.SUnityUpdateData _data)
        {
            MainThread.Pump();
            Anchors.Tick();
            ClientControl.Tick();
        }

        private static void OnGameStartDone(ref ModEvents.SGameStartDoneData _data)
        {
            ClientControl.OnGameStartDone();
        }

        private static void OnWorldShuttingDown(ref ModEvents.SWorldShuttingDownData _data)
        {
            Anchors.Clear();
        }

        private static void OnShutdown(ref ModEvents.SGameShutdownData _data)
        {
            Server?.Stop();
            try
            {
                if (InfoFile != null && File.Exists(InfoFile))
                {
                    File.Delete(InfoFile);
                }
            }
            catch (Exception)
            {
                // best effort
            }
        }
    }
}
