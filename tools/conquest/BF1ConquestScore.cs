using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Threading;
using System.Windows.Forms;
using Frosty.Core;
using Frosty.Core.Attributes;
using Frosty.Core.Mod;
using Frosty.Core.Windows;
using FrostySdk;
using FrostySdk.Ebx;
using FrostySdk.IO;
using FrostySdk.Managers;

[assembly: PluginDisplayName("BF1 Conquest Score")]
[assembly: PluginAuthor("BF1 Bot Patch")]
[assembly: PluginVersion(BF1Bot.ReleaseInfo.Version)]
[assembly: PluginValidForProfile((int)ProfileVersion.Battlefield1)]
[assembly: RegisterMenuExtension(typeof(BF1ConquestScore.Menu))]

namespace BF1ConquestScore {
public sealed class Menu : MenuExtension {
    public override string TopLevelMenuName { get { return "Tools"; } }
    public override string MenuItemName { get { return "Export BF1 conquest score..."; } }
    public override RelayCommand MenuItemClicked { get { return new RelayCommand(delegate(object unused) { Open(); }); } }

    static void Open() {
        try {
            using (var dialog = new Form { Text = "BF1 征服基础胜分", Width = 375, Height = 155,
                FormBorderStyle = FormBorderStyle.FixedDialog, MaximizeBox = false, MinimizeBox = false,
                StartPosition = FormStartPosition.CenterScreen })
            using (var number = new NumericUpDown { Left = 15, Top = 36, Width = 155, Minimum = 1, Maximum = 100000,
                Value = Score.Initial() })
            using (var export = new Button { Left = 206, Top = 68, Width = 130, Text = "选择导出位置…", DialogResult = DialogResult.OK })
            using (var save = new SaveFileDialog { Filter = "Frosty Mod (*.fbmod)|*.fbmod", DefaultExt = "fbmod", AddExtension = true }) {
                dialog.Controls.Add(new Label { Left = 15, Top = 10, Width = 325, Text = "基础胜分（原版服务器倍率 1 时即为最终胜分）" });
                dialog.Controls.Add(number); dialog.Controls.Add(export); dialog.AcceptButton = export;
                if (dialog.ShowDialog() != DialogResult.OK) return;
                int score = (int)number.Value;
                save.FileName = "BF1-Conquest-" + score + ".fbmod";
                if (save.ShowDialog() != DialogResult.OK) return;
                Exception failure = null;
                FrostyTaskWindow.Show("BF1 征服基础胜分", "校验原版布局、导出并回读", delegate(FrostyTaskWindow task) {
                    try { Score.Export(save.FileName, score); } catch (Exception ex) { failure = ex; }
                });
                if (failure != null) throw failure;
                MessageBox.Show("已回读验证两份征服布局。请用 Frosty Mod Manager 加载此包。\r\n" + save.FileName, dialog.Text);
            }
        } catch (Exception ex) { App.Logger.Log("BF1 Conquest Score: {0}", ex.ToString()); MessageBox.Show(ex.Message,"BF1 征服导出"); }
    }
}

internal static class Score {
    internal const string Core = "Gameplay/GameModes/Conquest/Conquest";
    const string Domination = "Gameplay/GameModes/Domination/Domination_Layout";
    internal static readonly string[] Layouts = { Core + "_Layout", Core + "Small_Layout" };
    internal static readonly Guid CoreFile = new Guid("18b74a48-744d-494a-b96f-da80c000962c");
    internal static readonly Guid CoreRoot = new Guid("0dc484d5-563d-44c3-a42d-ba55afb822d2");
    const int Target = unchecked((int)0x85694abc), Scale = unchecked((int)0xc560e11a), Out = 0x0b87df4b;
    // Private layout input. Each outer map keeps all of its original public ports.
    internal static readonly int PrivatePort = PortHash("BF1BotPatchConquestBaseScore");
    static int PortHash(string name) { uint h = 5381; foreach (char c in name) h = unchecked(h * 33 ^ c); return (int)h; }
    static void Need(bool ok, string message) { if (!ok) throw new InvalidDataException(message); }
    static bool Is(object o, string name) { return o != null && o.GetType().Name == name; }
    static string Literal(int score) { return "Int32 " + score.ToString(CultureInfo.InvariantCulture); }
    static object Make(object exemplar, string type) {
        return Activator.CreateInstance(exemplar.GetType().Assembly.GetType("FrostySdk.Ebx." + type, true));
    }
    static IEnumerable<dynamic> List(object list) { return ((IEnumerable)list).Cast<dynamic>(); }
    static bool Matches(PointerRef p, Guid file, Guid root) {
        return p.Type == PointerRefType.External && p.External.FileGuid == file && p.External.ClassGuid == root;
    }
    static bool Refers(object obj, Guid file, Guid root) {
        var p = obj.GetType().GetProperty("Blueprint");
        return p != null && p.PropertyType == typeof(PointerRef) && Matches((PointerRef)p.GetValue(obj,null), file, root);
    }
    internal static int Initial() {
        string file = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "BF1BotPatch", "conquest-target.txt");
        if (!File.Exists(file)) return 1000;
        int v; string s = File.ReadAllText(file).Trim();
        Need(Int32.TryParse(s, NumberStyles.None, CultureInfo.InvariantCulture, out v) && v >= 1 && v <= 100000,
            "GUI 征服分数必须为 1–100000 的十进制整数。\r\n" + file);
        return v;
    }
    internal static void Authority(EbxAsset asset) {
        Need(asset != null && asset.FileGuid == CoreFile && asset.RootInstanceGuid == CoreRoot, "征服资源 GUID 不匹配。");
        dynamic root = asset.RootObject;
        dynamic face = ((PointerRef)root.Interface).Internal;
        var input = List((object)face.Fields).Single(f => (int)f.Id == Target);
        Need(input.Value.ToString() == "Int32 1000" && input.AccessType.ToString() == "FieldAccessType_Target", "原版 TargetScore 输入不匹配。");
        var edges = List((object)root.PropertyConnections).ToList();
        dynamic math = edges.Single(e => Object.ReferenceEquals(e.Source.Internal,face) && (int)e.SourceFieldId == Target && (int)e.TargetFieldId == 0x686d1281).Target.Internal;
        Need(Is(math,"MathEntityData") && math.Realm.ToString() == "Realm_Server", "缺少服务端胜分计算。");
        Need(edges.Count(e => Object.ReferenceEquals(e.Target.Internal, math) && Is(e.Source.Internal,"SchematicChannelEntityData") && (int)e.SourceFieldId == Scale && (int)e.TargetFieldId == 0x0bab517d && e.Source.Internal.Channel.External.ClassGuid == new Guid("68900e36-bbd2-c027-2ab9-5af706bcf3dd")) == 1, "缺少服务器倍率输入。");
        var consumers = edges.Where(e => Object.ReferenceEquals(e.Source.Internal,math) && (int)e.SourceFieldId == Out && (int)e.TargetFieldId == Target).ToList();
        var teams = consumers.Where(e => Is(e.Target.Internal,"FlagScoreCounterEntityData")).Select(e => (Guid)e.Target.Internal.GetInstanceGuid().ExportedGuid).OrderBy(g => g).ToArray();
        var teamGuids = new[] {new Guid("2a9d6551-368f-47fa-9168-a9e2be4dc0f5"), new Guid("a2f0f89f-31a0-4dde-b46a-6bd083ac7687")}.OrderBy(g => g);
        Need(teams.SequenceEqual(teamGuids) && consumers.Any(e => Is(e.Target.Internal,"LogicPrefabReferenceObjectData") && (uint)e.Flags == 0x13 && e.Target.Internal.Blueprint.External.ClassGuid == new Guid("e6658e5d-861b-9644-d3c3-e45a32c462b9")), "两队胜分或结算输入不匹配。");
    }

    static List<object> Instances(EbxAsset asset, string name) {
        dynamic root = asset.RootObject;
        Need(Layouts.Contains(name,StringComparer.OrdinalIgnoreCase) && String.Equals(root.Name.ToString(),name,StringComparison.OrdinalIgnoreCase), "布局范围或资源名不匹配。");
        var refs = asset.Objects.Where(o => Refers(o,CoreFile,CoreRoot)).ToList();
        Need(refs.Count > 0 && refs.All(o => Is(o,"SpatialPrefabReferenceObjectData") || Is(o,"LogicPrefabReferenceObjectData")), "布局中没有确认的征服预制体实例：" + name);
        var owned = List((object)root.Objects).Select(p => (object)p.Internal).ToList();
        Need(refs.All(o => owned.Contains(o)), "征服实例不属于布局的根对象列表：" + name);
        return refs;
    }
    internal static void Set(EbxAsset asset, string name, int score) {
        Need(score >= 1 && score <= 100000, "基础胜分超出 1–100000。");
        var refs = Instances(asset,name);
        dynamic root = asset.RootObject;
        PointerRef ptr = root.Interface;
        dynamic face = ptr.Internal;
        Need(ptr.Type == PointerRefType.Internal && Is(face,"InterfaceDescriptorData"), "原版布局缺少内部属性接口。");
        var fields = List((object)face.Fields).ToList();
        Need(!fields.Any(f => (int)f.Id == PrivatePort), "布局的私有端口已被占用。");
        var original = fields.Single(f => (int)f.Id == Target);
        string value = original.Value.ToString(); int previous;
        Need(original.AccessType.ToString() == "FieldAccessType_Target" && ((PointerRef)original.ValueRef).Type == PointerRefType.Null &&
            value.StartsWith("Int32 ",StringComparison.Ordinal) && Int32.TryParse(value.Substring(6),NumberStyles.Integer,CultureInfo.InvariantCulture,out previous), "原版布局缺少整型 TargetScore 默认值。");
        var all = List((object)root.PropertyConnections).ToList();
        Need(!all.Any(e => (int)e.SourceFieldId == PrivatePort || (int)e.TargetFieldId == PrivatePort), "布局已有同名属性连接。");
        // Both shipped layouts forward their public TargetScore to the child. A map may
        // override that public value. Keep the port and its other consumers intact.
        var incoming = refs.Select(target => all.Single(e => Object.ReferenceEquals(e.Target.Internal,target) && (int)e.TargetFieldId == Target)).ToList();
        Need(incoming.All(e => Object.ReferenceEquals(e.Source.Internal,face) && (int)e.SourceFieldId == Target && (uint)e.Flags == 0x13), "实例 TargetScore 的原版连接与核验样本不同。");
        dynamic field = Make(root,"DataField");
        field.Id = PrivatePort; field.Value = new CString(Literal(score));
        field.AccessType = original.AccessType;
        face.Fields.Add(field);
        foreach (var edge in incoming) edge.SourceFieldId = PrivatePort;
        Verify(asset,name,score);
    }
    internal static void Verify(EbxAsset asset, string name, int score) {
        var refs = Instances(asset,name);
        dynamic root = asset.RootObject, face = root.Interface.Internal;
        var f = List((object)face.Fields).Single(x => (int)x.Id == PrivatePort);
        Need(f.Value.ToString() == Literal(score) && f.AccessType.ToString() == "FieldAccessType_Target" && ((PointerRef)f.ValueRef).Type == PointerRefType.Null, "回读分数不匹配。");
        var edges = List((object)root.PropertyConnections).ToList();
        foreach (object target in refs) {
            var e = edges.Single(x => Object.ReferenceEquals(x.Target.Internal,target) && (int)x.TargetFieldId == Target);
            Need(Object.ReferenceEquals(e.Source.Internal,face) && (int)e.SourceFieldId == PrivatePort && (uint)e.Flags == 0x13, "回读分数连接不匹配。");
        }
        Need(edges.Count(e => Object.ReferenceEquals(e.Source.Internal,face) && (int)e.SourceFieldId == PrivatePort) == refs.Count, "私有分数端口存在额外使用者。");
    }

    internal static void Export(string path, int score) {
        var am = App.AssetManager;
        Need(am.GetModifiedCount() == 0 && !am.EnumerateBundles(modifiedOnly:true).Any(), "请在新的空白 Frosty 工程中导出，以保留当前工程的修改。");
        var core = am.GetEbxEntry(Core);
        Need(core != null && core.Sha1.ToString().Equals("eb6c4d941cb7c96419f2935050299b35106b1b78",StringComparison.OrdinalIgnoreCase), "当前征服资产版本与已核验的样本不同。");
        Authority(am.GetEbx(core,true));
        var layouts = Layouts.Select(n => am.GetEbxEntry(n)).ToList();
        var dom = am.GetEbxEntry(Domination);
        Need(dom != null && layouts.All(e => e != null && e.Guid != Guid.Empty && e.DependentAssets.Contains(CoreFile)) && layouts.Select(e => e.Guid).Distinct().Count() == 2, "原版两种征服布局引用缺失。");
        Need(!layouts.Any(e => dom.DependentAssets.Contains(e.Guid)), "Domination 也引用此征服布局，无法隔离。");
        foreach (var e in layouts) {
            var modes = e.EnumerateBundles().Select(b => am.GetBundleEntry(b).Name.ToLowerInvariant().Split('/').Last()).ToList();
            Need(modes.Any(m => m.StartsWith("conquest")) && !modes.Any(m => m.StartsWith("domination") || m.StartsWith("dominiation") || m.StartsWith("zonecontrol")), "布局包的模式范围不匹配：" + e.Name);
        }
        var copies = layouts.Select(e => am.GetEbx(e,true)).ToList();
        for (int i=0; i<copies.Count; ++i) Set(copies[i], layouts[i].Name, score);
        WriteAndVerify(path,score,layouts,copies);
    }
    internal static void WriteAndVerify(string path, int score, List<EbxAssetEntry> layouts, List<EbxAsset> copies) {
        var am = App.AssetManager;
        string tmp = path + "." + Guid.NewGuid().ToString("N") + ".partial";
        var staged = new List<EbxAssetEntry>();
        try {
            for (int i=0; i<copies.Count; ++i) { staged.Add(layouts[i]); am.ModifyEbx(layouts[i].Name,copies[i]); }
            var settings = new ModSettings {Title = "BF1 Conquest " + score, Author = "BF1 Bot Patch", Category = "Gameplay", Version = BF1Bot.ReleaseInfo.Version, Description = "Conquest base TargetScore " + score + ", with native server ticket scale."};
            new FrostyProject().WriteToMod(tmp, settings, false, CancellationToken.None);
            var mod = new FrostyMod(tmp);
            Need(mod.NewFormat && mod.GameVersion == App.FileSystem.Head && mod.ModDetails.Version == BF1Bot.ReleaseInfo.Version, "生成的 Frosty 包版本不匹配。");
            var files = mod.Resources.Where(e => e.Type != ModResourceType.Embedded).ToList();
            Need(files.Count == 2 && files.All(e => e.Type == ModResourceType.Ebx && e.IsModified && !e.IsAdded && !e.HasHandler && !e.AddedBundles.Any()), "生成包包含额外资源。");
            foreach (var layout in layouts) {
                var file = files.Single(r => String.Equals(r.Name,layout.Name,StringComparison.OrdinalIgnoreCase));
                using (var cas = new CasReader(new MemoryStream(mod.GetResourceData(file))))
                using (var reader = EbxReader.CreateReader(new MemoryStream(cas.Read()), App.FileSystem)) {
                    var asset = reader.ReadAsset<EbxAsset>();
                    Need(asset.FileGuid == layout.Guid && asset.RootInstanceGuid == copies[layouts.IndexOf(layout)].RootInstanceGuid, "布局 GUID 回读不一致。");
                    Verify(asset,layout.Name,score);
                }
            }
            if (File.Exists(path)) File.Replace(tmp,path,null); else File.Move(tmp,path);
        } finally {
            try { foreach (var e in staged) { am.RevertAsset(e,dataOnly:true); e.IsDirty = false; } } finally { if (File.Exists(tmp)) File.Delete(tmp); }
        }
    }
}
}
