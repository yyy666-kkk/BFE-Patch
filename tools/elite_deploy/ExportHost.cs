using System;
using System.IO;
using System.Reflection;
using Frosty.Core;
using FrostySdk;
using FrostySdk.Managers;
using FrostySdk.Interfaces;

namespace BF1EliteDeploy {
// 无头导出宿主：BF1EliteExportHost2.exe <游戏目录> <输出.fbmod>
public class ExportHost : ILogger {
    public void Log(string s, params object[] a) { Console.WriteLine(s, a); }
    public void LogWarning(string s, params object[] a) { Log(s, a); }
    public void LogError(string s, params object[] a) { Console.Error.WriteLine(s, a); }

    [STAThread] static int Main(string[] a) {
        Directory.SetCurrentDirectory(AppDomain.CurrentDomain.BaseDirectory);
        AppDomain.CurrentDomain.AssemblyResolve += (s, e) => {
            string n = new AssemblyName(e.Name).Name;
            string p = n == "EbxClasses" ? Path.Combine("Profiles", "BF1SDK.dll") : Path.Combine("ThirdParty", n + ".dll");
            return File.Exists(p) ? Assembly.LoadFrom(p) : null;
        };
        try { Run(a); return 0; } catch (Exception e) { Console.Error.WriteLine(e); return 1; }
    }

    static void Run(string[] a) {
        if (a.Length < 2) throw new ArgumentException("用法: BF1EliteExportHost2.exe <游戏目录> <输出.fbmod>");
        var l = new ExportHost(); App.Logger = l;
        TypeLibrary.Initialize(false);
        App.PluginManager = new PluginManager(l, PluginManagerType.ModManager);
        ProfilesLibrary.Initialize(App.PluginManager.Profiles);
        ProfilesLibrary.Initialize("bf1");
        App.FileSystem = new FileSystem(a[0]);
        foreach (var src in ProfilesLibrary.Sources) App.FileSystem.AddSource(src.Path, src.SubDirs);
        App.FileSystem.Initialize(null);
        App.ResourceManager = new ResourceManager(App.FileSystem); App.ResourceManager.Initialize();
        App.AssetManager = new AssetManager(App.FileSystem, App.ResourceManager);
        TypeLibrary.Initialize();
        Config.Load();
        App.AssetManager.Initialize(true, null);
        Console.WriteLine("[host] 游戏数据已加载，开始导出");
        Deploy.Export(a[1], (name, pct) => Console.WriteLine("[{0:F1}%] {1}", pct, name));
        Console.WriteLine("[host] 已写出: " + a[1] + "  " + new FileInfo(a[1]).Length + " B");
    }
}
}
