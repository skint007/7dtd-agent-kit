using System;
using System.Collections.Generic;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Security.Cryptography;
using System.Text;
using System.Threading;

namespace AgentBridge
{
    /// <summary>
    /// A deliberately tiny HTTP/1.1 server on 127.0.0.1 (raw TcpListener: no URL ACLs on Windows, works under
    /// Mono and Proton). Every request except GET /health needs "Authorization: Bearer &lt;token&gt;".
    /// </summary>
    internal class HttpServer
    {
        private readonly Func<string, string, string> handler; // (path, body) -> json
        private TcpListener listener;
        private Thread thread;
        private volatile bool running;
        private const int MaxBody = 4 * 1024 * 1024;
        private readonly SemaphoreSlim slots = new SemaphoreSlim(16);

        public int Port { get; private set; }
        public string Token { get; }

        public HttpServer(Func<string, string, string> _handler)
        {
            handler = _handler;
            byte[] bytes = new byte[24];
            using (var rng = RandomNumberGenerator.Create())
            {
                rng.GetBytes(bytes);
            }
            Token = BitConverter.ToString(bytes).Replace("-", "").ToLowerInvariant();
        }

        public void Start()
        {
            int wanted = 0;
            string env = Environment.GetEnvironmentVariable("AGENTBRIDGE_PORT");
            if (!string.IsNullOrEmpty(env))
            {
                int.TryParse(env, out wanted);
            }
            listener = new TcpListener(IPAddress.Loopback, wanted);
            listener.Start();
            Port = ((IPEndPoint)listener.LocalEndpoint).Port;
            running = true;
            thread = new Thread(Loop) { IsBackground = true, Name = "AgentBridgeHttp" };
            thread.Start();
        }

        public void Stop()
        {
            running = false;
            try
            {
                listener?.Stop();
            }
            catch (Exception)
            {
                // closing
            }
        }

        private void Loop()
        {
            while (running)
            {
                TcpClient client;
                try
                {
                    client = listener.AcceptTcpClient();
                }
                catch (Exception)
                {
                    if (!running)
                    {
                        return;
                    }
                    continue;
                }
                // A thread per request (a slow main-thread job must not block another caller), at most 16 at once.
                if (!slots.Wait(0))
                {
                    client.Close();
                    continue;
                }
                new Thread(() =>
                {
                    try
                    {
                        Serve(client);
                    }
                    finally
                    {
                        slots.Release();
                    }
                }) { IsBackground = true, Name = "AgentBridgeReq" }.Start();
            }
        }

        private void Serve(TcpClient client)
        {
            using (client)
            {
                try
                {
                    client.ReceiveTimeout = 30000;
                    NetworkStream stream = client.GetStream();
                    string requestLine = ReadLine(stream);
                    if (string.IsNullOrEmpty(requestLine))
                    {
                        return;
                    }
                    string[] parts = requestLine.Split(' ');
                    string method = parts[0];
                    string path = parts.Length > 1 ? parts[1] : "/";
                    var headers = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
                    string line;
                    while (!string.IsNullOrEmpty(line = ReadLine(stream)))
                    {
                        int i = line.IndexOf(':');
                        if (i > 0)
                        {
                            headers[line.Substring(0, i).Trim()] = line.Substring(i + 1).Trim();
                        }
                    }
                    int status = 200;
                    string json;
                    if (method == "GET" && path == "/health")
                    {
                        json = "{\"ok\":true,\"bridge\":\"" + BridgeMod.Version + "\"}";
                    }
                    else if (!headers.TryGetValue("Authorization", out string auth) || auth != "Bearer " + Token)
                    {
                        status = 401;
                        json = "{\"ok\":false,\"error\":\"missing or wrong bearer token (see bridge.json)\"}";
                    }
                    else if (method != "POST")
                    {
                        status = 405;
                        json = "{\"ok\":false,\"error\":\"use POST /rpc\"}";
                    }
                    else if (!headers.TryGetValue("Content-Length", out string len) || !int.TryParse(len, out int n) || n < 0 || n > MaxBody)
                    {
                        status = 413;
                        json = "{\"ok\":false,\"error\":\"Content-Length missing or over 4 MB\"}";
                    }
                    else
                    {
                        // Only read the body once the caller has proved it holds the token.
                        byte[] buf = new byte[n];
                        int read = 0;
                        while (read < n)
                        {
                            int r = stream.Read(buf, read, n - read);
                            if (r <= 0)
                            {
                                break;
                            }
                            read += r;
                        }
                        json = handler(path, Encoding.UTF8.GetString(buf, 0, read));
                    }
                    Write(stream, status, json);
                }
                catch (Exception e)
                {
                    try
                    {
                        Write(client.GetStream(), 500, "{\"ok\":false,\"error\":" + Newtonsoft.Json.JsonConvert.ToString(e.Message) + "}");
                    }
                    catch (Exception)
                    {
                        // client gone
                    }
                }
            }
        }

        private static string ReadLine(Stream s)
        {
            var sb = new StringBuilder();
            int c;
            while ((c = s.ReadByte()) != -1)
            {
                if (c == '\n')
                {
                    break;
                }
                if (c != '\r')
                {
                    sb.Append((char)c);
                }
                if (sb.Length > 16384)
                {
                    break;
                }
            }
            return sb.ToString();
        }

        private static void Write(Stream s, int status, string json)
        {
            byte[] payload = Encoding.UTF8.GetBytes(json);
            string head = $"HTTP/1.1 {status} {(status == 200 ? "OK" : "Error")}\r\nContent-Type: application/json\r\nContent-Length: {payload.Length}\r\nConnection: close\r\n\r\n";
            byte[] h = Encoding.ASCII.GetBytes(head);
            s.Write(h, 0, h.Length);
            s.Write(payload, 0, payload.Length);
            s.Flush();
        }
    }
}
