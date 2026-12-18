using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.CompilerServices;
using System.Text;
using Frosty.Core;
using FrostySdk;
using FrostySdk.Interfaces;
using FrostySdk.Managers;

namespace BF1ElitePrepare {
internal static class Program {
    const string Usage = "BF1ElitePrepare.exe --frosty <Frosty Editor 1.0.6.3> --game <BF1 directory> --output <directory> [--force]";
    internal const string AiFile = "BF1-Bot-Elite-Deploy.fbmod", PlayerFile = "BF1-Player-Elite-Menu.fbmod";
    const string WorkerPrefix = "BF1ELITE_PREPARE_";

    [STAThread]
    static int Main(string[] args) {
        Console.OutputEncoding = new UTF8Encoding(false);
        try {
            if (args.Length == 1 && args[0] == "--worker") return Worker();
            if (args.Length == 1 && (args[0] == "--help" || args[0] == "-h")) { Console.WriteLine(Usage); return 0; }
            string editor = null, game = null, output = null;
            bool force = false;
            for (int i = 0; i < args.Length; i++) {
                string key = args[i];
                if (key == "--force" && !force) { force = true; continue; }
                if (i + 1 >= args.Length || String.IsNullOrWhiteSpace(args[i + 1]) || args[i + 1].StartsWith("--"))
                    throw new ArgumentException(Usage);
                string value = Path.GetFullPath(args[++i]);
                if (key == "--frosty" && editor == null) editor = value;
                else if (key == "--game" && game == null) game = value;
                else if (key == "--output" && output == null) output = value;
                else throw new ArgumentException(Usage);
            }
            if (editor == null || game == null || output == null) throw new ArgumentException(Usage);
            string exe = RequireFile(editor, "FrostyEditor.exe");
            if (AssemblyName.GetAssemblyName(exe).Version != new Version(1, 0, 6, 3))
                throw new InvalidDataException("请选择已解压的 Frosty Editor 1.0.6.3 目录。");
            RequireFile(game, @"Data\layout.toc");
            RequireFile(game, @"Patch\layout.toc");
            foreach (string assetFolder in new[] { "Data", "Patch", "Update" }) {
                string root = Path.Combine(game, assetFolder).TrimEnd('\\') + "\\";
                if ((output.TrimEnd('\\') + "\\").StartsWith(root, StringComparison.OrdinalIgnoreCase))
                    throw new ArgumentException("输出目录需要位于 BF1 原始数据目录之外。");
            }
            if (!force && (File.Exists(Path.Combine(output, AiFile)) || File.Exists(Path.Combine(output, PlayerFile))))
                throw new IOException("输出目录已有精英兵资源包。请选择新目录，或使用 --force 确认重新导出。");

            string own = Assembly.GetExecutingAssembly().Location;
            string tools = Path.GetDirectoryName(own);
            string plugin = Path.Combine(tools, "BF1EliteDeploy.dll");
            if (!File.Exists(plugin)) plugin = RequireFile(Path.Combine(tools, "..", "Plugins"), "BF1EliteDeploy.dll");
            string work = Directory.CreateDirectory(Path.Combine(Path.GetTempPath(), "BF1ElitePrepare-" + Guid.NewGuid().ToString("N"))).FullName;
            try {
                // A separate process releases Frosty/native DLL handles before its private caches are removed.
                var start = new ProcessStartInfo(own, "--worker") { UseShellExecute = false, WorkingDirectory = work };
                start.EnvironmentVariables[WorkerPrefix + "EDITOR"] = editor;
                start.EnvironmentVariables[WorkerPrefix + "GAME"] = game;
                start.EnvironmentVariables[WorkerPrefix + "OUTPUT"] = output;
                start.EnvironmentVariables[WorkerPrefix + "PLUGIN"] = Path.GetFullPath(plugin);
                using (var child = Process.Start(start)) { child.WaitForExit(); return child.ExitCode; }
            } finally {
                try { Directory.Delete(work, true); }
                catch (IOException ex) { Console.Error.WriteLine("清理本次临时索引失败。" + ex.Message); }
                catch (UnauthorizedAccessException ex) { Console.Error.WriteLine("清理本次临时索引失败。" + ex.Message); }
            }
        } catch (Exception ex) {
            Console.Error.WriteLine("准备失败。" + ex.Message);
            return 1;
        }
    }

    static string RequireFile(string directory, string name) {
        string path = Path.Combine(directory, name);
        if (!File.Exists(path)) throw new FileNotFoundException("缺少所需文件 " + path);
        return path;
    }

    static int Worker() {
        string editor = Environment.GetEnvironmentVariable(WorkerPrefix + "EDITOR");
        string game = Environment.GetEnvironmentVariable(WorkerPrefix + "GAME");
        string output = Environment.GetEnvironmentVariable(WorkerPrefix + "OUTPUT");
        string plugin = Environment.GetEnvironmentVariable(WorkerPrefix + "PLUGIN");
        if (editor == null || game == null || output == null || plugin == null) throw new ArgumentException(Usage);
        foreach (string file in new[] { "FrostyCore.dll", "FrostySdk.dll", "FrostyHash.dll", "FrostyControls.dll",
                                       @"ThirdParty\Newtonsoft.Json.dll", @"Plugins\MeshSetPlugin.dll", @"Plugins\AtlasTexturePlugin.dll" })
            RequireFile(editor, file);
        foreach (string file in new[] { @"Profiles\BF1SDK.dll", @"ThirdParty\liblz4.so.1.8.0.dll", @"ThirdParty\zlibwapi.dll" }) {
            Directory.CreateDirectory(Path.GetDirectoryName(file));
            File.Copy(RequireFile(editor, file), file);
        }
        // Only SDK providers needed by the packaged exporter participate in this private project.
        Directory.CreateDirectory("Plugins");
        AppDomain.CurrentDomain.AssemblyResolve += delegate(object unused, ResolveEventArgs eventArgs) {
            string name = new AssemblyName(eventArgs.Name).Name;
            if (name == "BF1EliteDeploy") return Assembly.LoadFrom(plugin);
            if (name == "EbxClasses") return Assembly.LoadFrom(Path.Combine(editor, @"Profiles\BF1SDK.dll"));
            foreach (string dir in new[] { editor, Path.Combine(editor, "ThirdParty"), Path.Combine(editor, "Plugins") }) {
                string candidate = Path.Combine(dir, name + ".dll");
                if (File.Exists(candidate)) return Assembly.LoadFrom(candidate);
            }
            return null;
        };
        Sdk.ExportGame(game, output);
        return 0;
    }
}

internal static class Sdk {
    sealed class Logger : ILogger {
        public void Log(string text, params object[] args) { Console.WriteLine(text, args); }
        public void LogWarning(string text, params object[] args) { Console.Error.WriteLine(text, args); }
        public void LogError(string text, params object[] args) { Console.Error.WriteLine(text, args); }
    }

    [MethodImpl(MethodImplOptions.NoInlining)]
    internal static void ExportGame(string game, string output) {
        var logger = new Logger();
        App.Logger = logger;
        App.PluginManager = new PluginManager(logger, PluginManagerType.Editor);
        ProfilesLibrary.Initialize(App.PluginManager.Profiles);
        if (!ProfilesLibrary.Initialize("bf1") || !ProfilesLibrary.IsLoaded(ProfileVersion.Battlefield1))
            throw new InvalidDataException("所选 Editor 的 SDK 无法载入 Battlefield 1 配置。");
        File.WriteAllText("prepare-config.json", "{}");
        Config.Load("prepare-config.json");
        Console.WriteLine("正在读取 BF1 的 Data 和 Patch，并建立本次导出使用的临时索引。");
        App.FileSystem = new FileSystem(game);
        foreach (var source in ProfilesLibrary.Sources) App.FileSystem.AddSource(source.Path, source.SubDirs);
        try { App.FileSystem.Initialize(); }
        catch (Exception ex) { throw new InvalidDataException("Frosty 无法读取所选游戏的 Data/Patch 布局或 initfs。" + ex.Message, ex); }
        if (!App.FileSystem.SuperBundles.Any())
            throw new InvalidDataException("游戏布局没有列出 BF1 资源包，请选择含完整 Data、Patch 和 DLC 的游戏目录。");
        App.ResourceManager = new ResourceManager(App.FileSystem);
        App.ResourceManager.SetLogger(logger);
        App.ResourceManager.Initialize();
        App.AssetManager = new AssetManager(App.FileSystem, App.ResourceManager);
        TypeLibrary.Initialize();
        App.PluginManager.Initialize();
        Console.WriteLine("BF1 游戏 head={0}，Editor SDK head={1}", App.FileSystem.Head, TypeLibrary.GetSdkVersion());
        App.AssetManager.SetLogger(logger);
        try { App.AssetManager.Initialize(true); }
        catch (Exception ex) { throw new InvalidDataException("Frosty 无法建立 BF1 的原版资源索引，请核对 CAS、CAT、SB 和 TOC 文件。" + ex.Message, ex); }
        if (App.AssetManager.GetEbxEntry("Gameplay/Characters/Soldiers/MpSoldier") == null)
            throw new InvalidDataException("没有从原版资源索引读到多人士兵数据，请核对所选目录及完整游戏文件。");
        ExportLoaded(output);
    }

    internal static void ExportLoaded(string output) {
        Directory.CreateDirectory(output);
        BF1EliteDeploy.Menu.ExportPair(Path.Combine(output, Program.AiFile), Path.Combine(output, Program.PlayerFile),
            delegate(string message, double percent) { Console.WriteLine("{0:0}% {1}", percent, message); });
        Console.WriteLine("两份资源包均已导出并回读：" + output);
    }
}
}
