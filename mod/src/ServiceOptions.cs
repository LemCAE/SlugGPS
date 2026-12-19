using System;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Threading;
using Menu.Remix.MixedUI;
using UnityEngine;
using Process = System.Diagnostics.Process;

namespace SlugGPS
{
    internal sealed class ServiceOptions : OptionInterface
    {
        [Serializable] private class Install { public string project = ""; }
        private readonly Configurable<bool> auto, lan, close, recover;
        private readonly Configurable<int> port;
        private readonly Configurable<string> address;
        private readonly int udp;
        private readonly string game, stamp;
        private volatile string status = "未启动", url = "", bits = "", clients = "";
        private volatile bool stop, restart, detach;
        private bool activeLan;
        private int activePort;
        private string activeAddress;
        private Thread worker;
        private OpLabel state, link;
        private OpImage qr;
        private string shown;

        public ServiceOptions(int udpPort)
        {
            udp = udpPort;
            game = Path.GetDirectoryName(Application.dataPath);
            stamp = Path.Combine(Application.streamingAssetsPath, "mods/sluggps/.sluggps-installed.json");
            auto = config.Bind("autoStart", false);
            lan = config.Bind("allowLan", false);
            close = config.Bind("stopOnExit", true);
            recover = config.Bind("recover", true);
            // OpUpdown computes Abs(min) during initialization. Int32.MinValue overflows.
            port = config.Bind("httpPort", 8765,
                new ConfigurableInfo("HTTP 端口", new ConfigAcceptableRange<int>(1, 65535)));
            address = config.Bind("address", "auto");
        }

        public override void Initialize()
        {
            base.Initialize();
            var tab = new OpTab(this, "SlugGPS");
            Tabs = new[] {tab};
            tab.AddItems(new OpLabel(30, 550, "SlugGPS   /   地图服务", true));
            void Toggle(int y, Configurable<bool> value, string text)
            {
                tab.AddItems(new OpCheckBox(value, 30, y), new OpLabel(70, y + 3, text));
            }
            Toggle(495, auto, "启动游戏时自动启动");
            Toggle(450, lan, "允许局域网访问");
            Toggle(405, close, "退出游戏时关闭自启动服务");
            Toggle(360, recover, "运行中异常退出时重试一次");
            tab.AddItems(new OpLabel(30, 310, "HTTP 端口"), new OpUpdown(port, new Vector2(160, 305), 130),
                new OpLabel(30, 265, "本机 IPv4"), new OpTextBox(address, new Vector2(160, 260), 180),
                new OpLabel(30, 225, "auto 自动选址。应用网络设置后，运行中的服务会自动重启。"),
                state = new OpLabel(30, 180, status), link = new OpLabel(30, 145, url),
                qr = new OpImage(new Vector2(380, 330), new Texture2D(1, 1)));
            shown = null;
            void Button(int x, string text, Action action)
            {
                var button = new OpSimpleButton(new Vector2(x, 70), new Vector2(100, 35), text);
                button.OnClick += _ => action();
                tab.AddItems(button);
            }
            Button(25, "启动", Start);
            Button(137, "停止", () => RequestStop(false));
            Button(249, "重启", () => RequestStop(true));
            Button(361, "复制地址", () => { if (url.Length > 0) GUIUtility.systemCopyBuffer = url; });
            Button(473, "打开地图", () => { if (url.Length > 0) Application.OpenURL(url); });
        }

        public override void Update()
        {
            base.Update();

            if (state == null) return;
            string message = status + clients;
            state.text = message.Length > 58 ? message.Substring(0, 55) + "..." : message;
            state.description = message;
            link.text = url;
            var data = activeLan ? bits : "";
            if (shown == data) return;
            shown = data;
            if (data.Length == 0) { qr.Hide(); return; }
            qr.Show();
            int n = (int)Math.Sqrt(data.Length);
            var texture = new Texture2D(n * 5, n * 5);
            for (int y = 0; y < n * 5; y++)
                for (int x = 0; x < n * 5; x++)
                    texture.SetPixel(x, n * 5 - 1 - y, data[y / 5 * n + x / 5] == '1' ? Color.black : Color.white);
            texture.Apply();
            qr.ChangeImage(texture);
        }

        // Keep polling after Remix closes. The worker may take several frames to stop.
        public void ServiceTick()
        {
            if (worker?.IsAlive != true)
            {
                if (restart) { restart = false; Start(); }
                return;
            }
            if (!stop && (activeLan != lan.Value || activePort != port.Value ||
                (lan.Value && activeAddress != address.Value.Trim())))
            {
                status = "网络设置已改变，正在重启";
                url = bits = clients = "";
                RequestStop(true);
            }
        }

        public void StartIfEnabled() { if (auto.Value) Start(); }
        public void Shutdown()
        {
            restart = false;
            detach = !close.Value;
            RequestStop(false);
        }

        private void RequestStop(bool again)
        {
            if (worker?.IsAlive == true) { restart = again; stop = true; }
            else if (again) Start();
        }

        private void Start()
        {
            if (worker?.IsAlive == true) return;
            string ip = address.Value.Trim();
            if (lan.Value && ip != "auto" && (!IPAddress.TryParse(ip, out var parsed) ||
                parsed.AddressFamily != AddressFamily.InterNetwork))
            { status = "请输入本机 IPv4 或 auto"; return; }
            int http = port.Value;
            if (http < 1 || http > 65535) { status = "端口范围 1–65535"; return; }
            string args = $"-m server.app.main --managed --port {http} --udp-port {udp} --game \"{game}\"" +
                (lan.Value ? " --lan " + ip : "");
            activeLan = lan.Value;
            activePort = http;
            activeAddress = ip;
            bool retry = recover.Value;
            stop = restart = detach = false;
            worker = new Thread(() => Run(args, retry)) { IsBackground = true };
            worker.Start();
        }

        private void Run(string args, bool retry)
        {
            try
            {
                string root = JsonUtility.FromJson<Install>(File.ReadAllText(stamp)).project;
                var info = new ProcessStartInfo(Path.Combine(root, ".venv/Scripts/python.exe"), args) {
                    WorkingDirectory = root, UseShellExecute = false, CreateNoWindow = true,
                    RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true
                };
                do
                {
                    status = "正在启动";
                    url = bits = clients = "";
                    bool ready = false, external = false;
                    string error = "";
                    using (var process = new Process { StartInfo = info })
                    {
                        process.ErrorDataReceived += (_, e) => { if (!string.IsNullOrWhiteSpace(e.Data)) error = e.Data; };
                        process.OutputDataReceived += (_, e) => {
                            var line = e.Data ?? "";
                            if (line.StartsWith("READY http://")) { url = line.Substring(6); ready = true; status = activeLan ? "局域网访问已开启" : "仅本机访问"; }
                            if (line.StartsWith("EXTERNAL http://")) { url = line.Substring(9); external = true; status = "已有独立服务，手动管理"; }
                            if (line.StartsWith("QR ")) bits = line.Substring(3);
                            if (line.StartsWith("CLIENTS ")) clients = "   连接数 " + line.Substring(8);
                        };
                        process.Start();
                        process.BeginErrorReadLine();
                        process.BeginOutputReadLine();
                        while (!stop && !process.WaitForExit(200)) { }
                        if (stop && !process.HasExited)
                        {
                            process.StandardInput.WriteLine(detach ? "detach" : "stop");
                            if (detach) return;
                            if (!process.WaitForExit(8000)) { status = "关闭超时"; return; }
                        }
                        process.WaitForExit();
                    }
                    if (external) return;
                    url = bits = clients = "";
                    if (stop)
                    {
                        status = "已停止";
                        return;
                    }
                    else if (ready && retry) { retry = false; Thread.Sleep(1000); }
                    else { status = "服务退出 " + error; return; }
                } while (!stop);
            }
            catch (Exception ex) { status = "启动失败，请检查安装和环境 " + ex.Message; }
        }
    }
}
