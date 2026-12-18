using System;
using System.Collections.Generic;
using System.IO;
using System.Globalization;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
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

[assembly: PluginDisplayName("BF1 Elite Deployment")]
[assembly: PluginAuthor("BF1 Bot Patch")]
[assembly: PluginVersion(BF1Bot.ReleaseInfo.Version)]
[assembly: PluginValidForProfile((int)ProfileVersion.Battlefield1)]
[assembly: RegisterMenuExtension(typeof(BF1EliteDeploy.Menu))]

namespace BF1EliteDeploy {
public sealed class Menu : MenuExtension {
    public static void ExportPair(string aiPath,string playerPath,Action<string,double> progress) {
        Deploy.ExportPair(aiPath,playerPath,progress);
    }

    public override string TopLevelMenuName { get { return "Tools"; } }
    public override string MenuItemName { get { return "Export BF1 bot elite deployment..."; } }
    public override RelayCommand MenuItemClicked { get { return new RelayCommand(delegate(object arg) {
        using (var save = new SaveFileDialog { Filter="Frosty Mod (*.fbmod)|*.fbmod", DefaultExt="fbmod", AddExtension=true, FileName="BF1-Bot-Elite-Deploy.fbmod" }) {
            if (save.ShowDialog() != DialogResult.OK) return;
            string playerFile=Path.Combine(Path.GetDirectoryName(save.FileName), "BF1-Player-Elite-Menu.fbmod");
            if(String.Equals(save.FileName,playerFile,StringComparison.OrdinalIgnoreCase)) {
                MessageBox.Show("人机资源包和玩家菜单包需要使用不同的文件名。"); return;
            }
            if(File.Exists(playerFile) && MessageBox.Show("同时替换玩家菜单包？\r\n"+playerFile,
                "BF1 精英兵导出",MessageBoxButtons.YesNo)!=DialogResult.Yes) return;
            Exception failure = null;
            FrostyTaskWindow.Show("BF1 精英兵出生配装","读取当前游戏的多人蓝图和精英职业", delegate(FrostyTaskWindow task) {
                try { ExportPair(save.FileName,playerFile,(name,pct) => task.Update(name,pct)); } catch(Exception ex) { failure=ex; }
            });
            if (failure != null) {
                App.Logger.Log("BF1 Elite Deployment: {0}", failure.ToString());
                MessageBox.Show(failure.Message, "BF1 精英兵导出"); return;
            }
            MessageBox.Show("已导出人机出生包和玩家部署菜单包。\r\n"+save.FileName, "BF1 精英兵导出");
        }
    }); } }
}

internal static partial class Deploy {
    internal const string Version = BF1Bot.ReleaseInfo.Version;
    internal const string ResourceCategory = "BF1BOT Elite Resources";
    internal const string Soldier = "Gameplay/Characters/Soldiers/MpSoldier";
    internal const string PostSpawn = "Gameplay/Characters/Soldiers/MPSoldier_PostSpawnInputRestriction";
    internal const string Gameplay = "Gameplay/Characters/Soldiers/MPSoldier_GameplayPrefab";
    internal const string Prefix = "BF1Bot/EliteDeploy/";
    internal static readonly string[] Kinds = {"Sentry","Flamethrower","AntiTank","Raider","Runner"};
    static readonly string[] PickupDirectories = {"Gameplay/Weapons/FieldKits/","Gameplay/Weapons/FieldKits/","Gameplay/Weapons/FieldKits/","Xpack1/Gameplay/FieldKits/","Xpack3/Gameplay/FieldKits/"};
    static readonly string[] PayloadNames = {"Sentry","FlameThrower","AntiTank","Raider","Runner"};
    static readonly string[] PrimaryNames = {"U_MaximMG0815","U_FlameThrower","U_TankGewehr","U_RoyalClub","U_MartiniGrenadeLauncher"};
    internal const int OnSpawned = -1036968738, OnPickup = -1836726032, Apply = 206074481;
    const EventConnectionTargetType Server = EventConnectionTargetType.EventConnectionTargetType_Server;
    static readonly StringComparer Names = StringComparer.OrdinalIgnoreCase;

    internal static int Hash(string name) { uint h=5381; foreach(char c in name) h=unchecked(h*33 ^ c); return (int)h; }
    internal static int Port(string kind) { return Hash("BF1BotEliteSpawn"+kind); }
    internal static void Need(bool v,string msg) { if (!v) throw new InvalidDataException(msg); }
    internal static PointerRef Ext(Guid file,Guid obj) { return new PointerRef(new EbxImportReference { FileGuid=file,ClassGuid=obj }); }
    internal static bool Match(PointerRef p, Guid file, Guid obj) { return p.Type==PointerRefType.External && p.External.FileGuid==file && p.External.ClassGuid==obj; }
    static bool Eq(PointerRef p,object o) {return p.Type==PointerRefType.Internal && Object.ReferenceEquals(p.Internal,o);}
    static bool HasWire(EntityBusData bp,object from,int src,object to,int dst) {
        return bp.EventConnections.Any(e=>Eq(e.Source,from) && e.SourceEvent.Id==src && Eq(e.Target,to) && e.TargetEvent.Id==dst &&
            (e.TargetType==Server || e.TargetType==EventConnectionTargetType.EventConnectionTargetType_ClientAndServer));
    }
    static void Wire(EntityBusData bp,object from,int src,object to,int dst) {
        bp.EventConnections.Add(new EventConnection { Source=new PointerRef(from), Target=new PointerRef(to),
            SourceEvent=new EventSpec{Id=src}, TargetEvent=new EventSpec{Id=dst}, TargetType=Server });
    }
    static InterfaceDescriptorData Face(EntityBusData root) { return (InterfaceDescriptorData)root.Interface.Internal; }
    internal static Guid PrivateId(string key) {
        using(var sha=SHA256.Create()) {
            var bytes=sha.ComputeHash(Encoding.UTF8.GetBytes("BF1Bot.EliteDeploy.v1/"+key.ToLowerInvariant()));
            return new Guid(bytes.Take(16).ToArray());
        }
    }

    internal sealed class Copy {
        internal EbxAsset Asset;
        internal string Name;
        internal Guid Original;
        internal readonly Dictionary<Guid,Guid> Ids = new Dictionary<Guid,Guid>();
        internal PointerRef Ref {get {return Ext(Asset.FileGuid,Asset.RootInstanceGuid);}}
    }

    internal static Copy Rename(EbxAsset fresh,string name) {
        var copy=new Copy {Asset=fresh,Name=name,Original=fresh.FileGuid};
        fresh.SetFileGuid(PrivateId(name));
        foreach(DataContainer obj in fresh.ExportedObjects) {
            var id=obj.GetInstanceGuid();
            Guid replacement=PrivateId(name+"/"+id.ExportedGuid.ToString("N"));
            copy.Ids.Add(id.ExportedGuid,replacement);
            obj.SetInstanceGuid(new AssetClassGuid(replacement,id.InternalId));
        }
        ((Asset)fresh.RootObject).Name=new CString(name);
        return copy;
    }

    internal static void CheckPickup(EbxAsset pickup,BFCustomizeSoldierEntityData apply,EbxAsset payload,
                                     EbxAssetEntry primary,int k) {
        var root=pickup.RootObject as SpatialPrefabBlueprint;
        var item=pickup.Objects.OfType<WeaponUnlockPickupEntityData>().Single();
        Need(root!=null && HasWire(root,item,OnPickup,apply,Apply),"原版拾取图缺少对应的服务器配发事件："+Kinds[k]);
        Need(apply.Realm==Realm.Realm_Server && Names.Equals(apply.KitOverride.ToString(),Kinds[k]) &&
             Match(apply.CustomizeSoldierData,payload.FileGuid,payload.RootInstanceGuid),"职业或配发资源不匹配："+Kinds[k]);
        var data=(CustomizeSoldierData)payload.RootObject;
        Need(data.RemoveAllExistingWeapons && data.DisableDeathPickup && data.Weapons.Count>=1 &&
             data.Weapons.Count<=10 && data.Weapons.Select(x=>x.Slot).Distinct().Count()==data.Weapons.Count,"职业配装槽无效："+Kinds[k]);
        var row=data.Weapons.Single(w=>w.Slot==WeaponSlot.WeaponSlot_0);
        Need(row.Weapon.Type==PointerRefType.External && primary!=null && row.Weapon.External.FileGuid==primary.Guid &&
             Names.Equals(primary.Name.Split('/').Last(),PrimaryNames[k]),"原版精英主武器不匹配："+Kinds[k]);
    }

    internal static void MakeGrant(Copy copy,BFCustomizeSoldierEntityData stock, uint gateFlags) {
        var bp=(LogicPrefabBlueprint)copy.Asset.RootObject;
        var face=Face(bp);
        var restriction=copy.Asset.Objects.OfType<InputRestrictionEntityData>().Single();
        Need(restriction.ApplyRestrictionsToSpecificPlayer && face.InputEvents.Any(e=>e.Id==OnSpawned) &&
             bp.EventConnections.Any(e=>Eq(e.Source,face) && e.SourceEvent.Id==OnSpawned && Eq(e.Target,restriction) && e.TargetType==Server),
             "原版出生子图没有当前玩家的服务器限制事件。");
        var gate=new EventGateEntityData {Realm=Realm.Realm_Server, Default=true, Flags=gateFlags};
        var apply=new BFCustomizeSoldierEntityData {Realm=stock.Realm, KitOverride=stock.KitOverride,
            CustomizeSoldierData=stock.CustomizeSoldierData, AutoPreloadOnCreation=stock.AutoPreloadOnCreation, Flags=stock.Flags};
        Need(gate.Flags!=apply.Flags && !copy.Asset.Objects.OfType<DataBusPeer>().Any(o=>o.Flags==apply.Flags||o.Flags==gate.Flags),"原版事件节点标识重复。");
        copy.Asset.AddObject(gate); copy.Asset.AddObject(apply);
        bp.Objects.Add(new PointerRef(gate)); bp.Objects.Add(new PointerRef(apply));
        // The stock post-spawn path targets the newly spawned player.
        Wire(bp,face,OnSpawned,gate,Hash("In"));
        Wire(bp,gate,Hash("Out"),apply,Apply);
        Wire(bp,gate,Hash("Out"),gate,Hash("Close"));
        copy.Asset.Update();
    }

    internal static void CheckGrant(EbxAsset asset,string kind,PointerRef expected) {
        var bp=(LogicPrefabBlueprint)asset.RootObject; var face=Face(bp);
        var gate=asset.Objects.OfType<EventGateEntityData>().Single();
        var apply=asset.Objects.OfType<BFCustomizeSoldierEntityData>().Single();
        Need(String.Equals(bp.Name.ToString(),Prefix+kind+"_OnOwner",StringComparison.Ordinal) && gate.Default && gate.Realm==Realm.Realm_Server &&
             Names.Equals(apply.KitOverride.ToString(),kind) && apply.Realm==Realm.Realm_Server &&
             Match(apply.CustomizeSoldierData,expected.External.FileGuid,expected.External.ClassGuid) &&
             bp.Objects.Count(p=>Eq(p,gate))==1 && bp.Objects.Count(p=>Eq(p,apply))==1 &&
             face.InputEvents.Count(e=>e.Id==OnSpawned)==1 && HasWire(bp,face,OnSpawned,gate,Hash("In")) &&
             HasWire(bp,gate,Hash("Out"),gate,Hash("Close")) && HasWire(bp,gate,Hash("Out"),apply,Apply) &&
             bp.EventConnections.Count(e=>Eq(e.Target,apply))==1 && bp.EventConnections.Count(e=>Eq(e.Target,gate))==2 &&
             !asset.Objects.OfType<PickupEntityData>().Any() && !asset.Objects.OfType<PlayerIteratorEntityData>().Any(),
             "服务器一次性配发子图回读失败："+kind);
    }

    internal static void SetSoldier(Copy soldier,Copy logic,EbxAsset sourceLogic) {
        var bp=(SoldierBlueprint)soldier.Asset.RootObject;
        var grant=soldier.Asset.Objects.OfType<LogicPrefabReferenceObjectData>().Single(n=>Match(n.Blueprint,sourceLogic.FileGuid,sourceLogic.RootInstanceGuid));
        Need(HasSpawnEvent(bp,grant),"找不到原版出生子图的服务器连接。");
        grant.Blueprint=logic.Ref;
        soldier.Asset.Update();
    }

    static bool HasSpawnEvent(SoldierBlueprint bp,LogicPrefabReferenceObjectData grant) {
        return bp.EventConnections.Any(e=>e.Source.Type==PointerRefType.Internal && e.Source.Internal is BFSoldierHealthComponentData &&
             Eq(e.Target,grant) && e.TargetEvent.Id==OnSpawned && e.TargetType==Server);
    }

    internal static void CheckSoldier(EbxAsset asset,string kind,Copy logic) {
        var bp=(SoldierBlueprint)asset.RootObject;
        var grant=asset.Objects.OfType<LogicPrefabReferenceObjectData>().Single(n=>Match(n.Blueprint,logic.Asset.FileGuid,logic.Asset.RootInstanceGuid));
        Need(String.Equals(bp.Name.ToString(),Prefix+kind,StringComparison.Ordinal) && HasSpawnEvent(bp,grant) &&
             !asset.Objects.OfType<BFCustomizeSoldierEntityData>().Any(),"专属蓝图持有人回读失败："+kind);
    }

    internal static void Link(EbxAsset original,string kind,Copy soldier) {
        var face=Face((SoldierBlueprint)original.RootObject);
        Need(!face.Fields.Any(f=>f.Id==Port(kind)),"发现重名的士兵蓝图引用："+kind);
        face.Fields.Add(new DataField {Id=Port(kind),ValueRef=soldier.Ref, AccessType=FieldAccessType.FieldAccessType_Source});
    }
    internal static void CheckCarrier(EbxAsset original,IList<Copy> soldiers,int normalEdges) {
        var bp=(SoldierBlueprint)original.RootObject; var face=Face(bp);
        Need(Names.Equals(bp.Name.ToString(),Soldier) && bp.EventConnections.Count==normalEdges &&
             !original.Objects.OfType<BFCustomizeSoldierEntityData>().Any(),
             "普通士兵蓝图的原版配发图已更改。");
        for(int k=0;k<Kinds.Length;k++) {
            var f=face.Fields.Single(x=>x.Id==Port(Kinds[k]));
            Need(f.AccessType==FieldAccessType.FieldAccessType_Source && Match(f.ValueRef,soldiers[k].Asset.FileGuid,soldiers[k].Asset.RootInstanceGuid),
                 "普通蓝图的只读引用无法解析："+Kinds[k]);
        }
    }

    internal sealed class Plan {
        internal readonly List<Copy> Soldiers = new List<Copy>();
        internal readonly List<Copy> Graphs = new List<Copy>();
        internal readonly List<PointerRef> Payloads = new List<PointerRef>();
        internal readonly List<PointerRef> Primaries = new List<PointerRef>();
        internal readonly Dictionary<EbxAssetEntry,EbxAsset> OriginalEdits = new Dictionary<EbxAssetEntry,EbxAsset>();
        internal readonly Dictionary<EbxAssetEntry,List<PointerRef>> RegistryRows = new Dictionary<EbxAssetEntry,List<PointerRef>>();
        internal readonly HashSet<EbxAssetEntry> PayloadEntries = new HashSet<EbxAssetEntry>();
        internal Dictionary<AssetEntry,List<int>> Stock = new Dictionary<AssetEntry,List<int>>();
        internal EbxAssetEntry Base;
        internal byte[] OriginalSoldier;
        internal int BaseEdges;
        internal int[] Bundles;
    }

    static EbxAssetEntry Entry(AssetManager am,string name) {
        var e=am.GetEbxEntry(name);
        Need(e!=null && !e.IsAdded,"当前安装缺少原版资源："+name);
        return e;
    }

    static EbxAsset Read(AssetManager am,EbxAssetEntry entry) {
        using(var data=am.GetEbxStream(entry)) {
            Need(data!=null,"无法读取原版资源："+entry.Name);
            using(var reader=EbxReader.CreateReader(data,App.FileSystem)) return reader.ReadAsset<EbxAsset>();
        }
    }

    static IEnumerable<int> BundleHashes(AssetManager am,IEnumerable<int> ids) {
        foreach(int id in ids) {
            string name=am.GetBundleEntry(id).Name;
            int hash;
            if(name.Length!=8 || !Int32.TryParse(name,NumberStyles.HexNumber,CultureInfo.InvariantCulture,out hash))
                hash=Frosty.Hash.Fnv1.HashString(name.ToLowerInvariant());
            yield return hash;
        }
    }

    // Network table indices are used by vanilla objects. Append matching copies after every
    // existing row. The editor treats these registry references as weak imports.
    internal static List<PointerRef> Registry(EbxAsset registry,IEnumerable<Copy> copies) {
        var root=(NetworkRegistryAsset)registry.RootObject;
        var added=new List<PointerRef>();
        foreach(var original in root.Objects.ToArray()) {
            if (original.Type!=PointerRefType.External) continue;
            foreach(var copy in copies.Where(c=>c.Original==original.External.FileGuid)) {
                Guid newId;
                Need(copy.Ids.TryGetValue(original.External.ClassGuid,out newId),"网络登记引用了源蓝图中不存在的导出对象。");
                var mapped=Ext(copy.Asset.FileGuid,newId);
                if (!added.Any(p=>Match(p,mapped.External.FileGuid,mapped.External.ClassGuid))) added.Add(mapped);
            }
        }
        foreach(var p in added) {root.Objects.Add(p);registry.AddDependency(p.External.FileGuid);}
        return added;
    }

    internal static void CheckPrimary(EbxAsset soldier,PointerRef primary) {
        var f=Face((SoldierBlueprint)soldier.RootObject).Fields.Single(v=>v.Id==Hash("BF1BotElitePrimary"));
        Need(f.AccessType==FieldAccessType.FieldAccessType_Source && Match(f.ValueRef,primary.External.FileGuid,primary.External.ClassGuid),
             "主武器引用与原版配发槽 0 不符。");
    }

    internal static void LinkPrimary(EbxAsset soldier,PointerRef primary) {
        var f=Face((SoldierBlueprint)soldier.RootObject);
        int id=Hash("BF1BotElitePrimary");
        Need(!f.Fields.Any(v=>v.Id==id),"主武器引用重名。");
        f.Fields.Add(new DataField {Id=id, ValueRef=primary, AccessType=FieldAccessType.FieldAccessType_Source});
        soldier.AddDependency(primary.External.FileGuid);
    }

    static EbxAssetEntry Equipment(AssetManager am,PointerRef p,ISet<Guid> equipmentFiles=null) {
        Need(p.Type==PointerRefType.External,"原版精英装备中有无法解析的资源引用。");
        var entry=am.GetEbxEntry(p.External.FileGuid);
        Need(entry!=null && !entry.IsAdded,"当前游戏安装缺失精英装备资源："+p.External.FileGuid);
        if(equipmentFiles!=null) equipmentFiles.Add(entry.Guid);
        return entry;
    }

    static void CollectEquipmentFiles(AssetManager am,CustomizeSoldierData kit,ISet<Guid> equipmentFiles) {
        foreach(var row in kit.Weapons) {
            if(row.Weapon.Type==PointerRefType.Null) continue;
            var entry=Equipment(am,row.Weapon,equipmentFiles);
            var weapon=Read(am,entry).GetObject(row.Weapon.External.ClassGuid) as SoldierWeaponUnlockAsset;
            Need(weapon!=null,"当前游戏的武器解锁资源类型不匹配："+entry.Name);
            if(weapon.NonStreamedBlueprint.Type!=PointerRefType.Null) {
                var blueprint=Equipment(am,weapon.NonStreamedBlueprint,equipmentFiles);
                Need(Read(am,blueprint).GetObject(weapon.NonStreamedBlueprint.External.ClassGuid) is SoldierWeaponBlueprint,
                     "武器蓝图无法解析："+entry.Name);
            } else Need(row.Slot!=WeaponSlot.WeaponSlot_0,"精英主武器缺少实体蓝图："+entry.Name);
            foreach(var attachment in row.CustomizationUnlockAssets.Concat(row.UnlockAssets))
                if(attachment.Type!=PointerRefType.Null) Equipment(am,attachment,equipmentFiles);
        }
    }

    static Plan Prepare(AssetManager am,Action<string,double> progress) {
        var p=new Plan();
        var equipmentFiles=new HashSet<Guid>();
        p.Base=Entry(am,Soldier);
        var normal=Read(am,p.Base);
        p.OriginalSoldier=RoundTripBaseline(normal);
        var sourceLogic=Entry(am,PostSpawn);
        var template=Read(am,sourceLogic);
        var gateSource=Read(am,Entry(am,"Gameplay/Weapons/FieldKits/FieldKit_SpawnRequest"));
        var gate=gateSource.Objects.OfType<EventGateEntityData>().First(g=>g.Realm==Realm.Realm_Server && g.Flags!=0);
        p.Bundles=p.Base.EnumerateBundles().Distinct().ToArray();
        Need(p.Bundles.Length>0,"多人士兵缺少可部署的游戏包。");
        p.BaseEdges=((SoldierBlueprint)normal.RootObject).EventConnections.Count;
        for(int k=0;k<Kinds.Length;k++) {
            string kind=Kinds[k];
            progress(kind,5+k*9);
            string payloadName=PickupDirectories[k]+PayloadNames[k];
            var payloadEntry=Entry(am,payloadName);
            var payload=Read(am,payloadEntry);
            var pickup=Read(am,Entry(am,PickupDirectories[k]+"fieldkit_"+kind.ToLowerInvariant()+"_nongroupable_autogen_gen4"));
            var stock=pickup.Objects.OfType<BFCustomizeSoldierEntityData>().Single();
            var row=((CustomizeSoldierData)payload.RootObject).Weapons.Single(w=>w.Slot==WeaponSlot.WeaponSlot_0).Weapon;
            CheckPickup(pickup,stock,payload,am.GetEbxEntry(row.External.FileGuid),k);
            p.PayloadEntries.Add(payloadEntry);
            equipmentFiles.Add(payloadEntry.Guid);
            CollectEquipmentFiles(am,(CustomizeSoldierData)payload.RootObject,equipmentFiles);
            var g=Rename(Read(am,sourceLogic),Prefix+kind+"_OnOwner");
            MakeGrant(g,stock,gate.Flags);
            CheckGrant(g.Asset,kind,stock.CustomizeSoldierData);
            var s=Rename(Read(am,p.Base),Prefix+kind);
            SetSoldier(s,g,template);
            LinkPrimary(s.Asset,row);
            CheckSoldier(s.Asset,kind,g); CheckPrimary(s.Asset,row);
            p.Soldiers.Add(s);p.Graphs.Add(g);p.Payloads.Add(stock.CustomizeSoldierData);p.Primaries.Add(row);
            Link(normal,kind,s);normal.AddDependency(s.Asset.FileGuid);
        }
        CheckCarrier(normal,p.Soldiers,p.BaseEdges);
        p.OriginalEdits.Add(p.Base,normal);
        var all=p.Soldiers.Concat(p.Graphs).ToList();
        foreach(var copy in all)
            Need(am.GetEbxEntry(copy.Name)==null && am.GetEbxEntry(copy.Asset.FileGuid)==null,"当前工程已有同名或同标识的专属资产："+copy.Name);
        var registries=am.EnumerateEbx("NetworkRegistryAsset").Where(e=>!e.IsAdded).ToList();
        var registeredEquipment=new HashSet<EbxImportReference>();
        var relevant=new Dictionary<EbxAssetEntry,EbxAsset>();
        for(int i=0;i<registries.Count;i++) {
            var e=registries[i];
            if ((i&63)==0) progress("检查原版网络登记 "+(i+1)+"/"+registries.Count,52+34.0*i/Math.Max(1,registries.Count));
            var reg=Read(am,e);
            var rows=((NetworkRegistryAsset)reg.RootObject).Objects;
            foreach(var row in rows.Where(v=>v.Type==PointerRefType.External && equipmentFiles.Contains(v.External.FileGuid)))
                registeredEquipment.Add(row.External);
            // 前端部署界面的职业注册表不参与改写：实测登记新士兵蓝图会让部署界面停在
            // 「足够玩家就绪后开始回合」。人机出生只依赖各张地图的 NetworkRegistry。
            if((e.Name??String.Empty).StartsWith("levels/frontend/",StringComparison.OrdinalIgnoreCase)) continue;
            if(rows.Any(x=>x.Type==PointerRefType.External && (x.External.FileGuid==p.Base.Guid || x.External.FileGuid==sourceLogic.Guid)))
                relevant.Add(e,reg);
        }
        foreach(var pair in relevant) {
            var reg=pair.Value; var rows=((NetworkRegistryAsset)reg.RootObject).Objects;
            bool hasSoldier=rows.Any(x=>x.Type==PointerRefType.External && x.External.FileGuid==p.Base.Guid);
            Registry(reg,all);
            if(hasSoldier) {
                var existing=new HashSet<EbxImportReference>(rows.Where(x=>x.Type==PointerRefType.External).Select(x=>x.External));
                foreach(var item in registeredEquipment.OrderBy(x=>x.FileGuid).ThenBy(x=>x.ClassGuid)) {
                    if(!existing.Add(item)) continue;
                    rows.Add(new PointerRef(item));reg.AddDependency(item.FileGuid);
                }
            }
            p.OriginalEdits.Add(pair.Key,reg);p.RegistryRows.Add(pair.Key,rows.ToList());
        }
        p.Stock=PlanEquipment(am,p.PayloadEntries,p.Bundles);
        return p;
    }

    internal static void Export(string path,Action<string,double> progress) {
        var am=App.AssetManager;
        Need(am.GetModifiedCount()==0 && !am.EnumerateBundles(modifiedOnly:true).Any(),"请在空白 BF1 工程中导出，以免把当前工程的修改打入精英兵包。");
        var plan=Prepare(am,progress);
        WriteAndVerify(am,plan,path,progress);
    }

    internal static void WriteAndVerify(AssetManager am,Plan p,string path,Action<string,double> progress) {
        string tmp=path+"."+Guid.NewGuid().ToString("N")+".partial";
        var staged=new List<AssetEntry>();
        var bundleOnly=p.Stock;
        var copies=p.Soldiers.Concat(p.Graphs).ToArray();
        try {
            foreach(var c in copies) {
                var e=am.AddEbx(c.Name,c.Asset,p.Bundles);
                staged.Add(e); e.ModifiedEntry.DependentAssets.AddRange(c.Asset.Dependencies);
                Need(e.IsAdded && e.Guid==c.Asset.FileGuid,"无法新增专属蓝图："+c.Name);
            }
            foreach(var x in p.OriginalEdits) {
                staged.Add(x.Key);am.ModifyEbx(x.Key.Name,x.Value);
            }
            foreach(var pair in bundleOnly) {
                staged.Add(pair.Key);
                foreach(int id in pair.Value) pair.Key.AddToBundle(id);
            }
            progress("导出 BF1 模组资源",90);
            var settings=new ModSettings {Title="BF1 Bot Elite Deployment",Author="BF1 Bot Patch",Category=ResourceCategory,Version=Version,
                Description="Server field-kit equipment from the owning bot's private post-spawn graph."};
            new FrostyProject().WriteToMod(tmp,settings,false,CancellationToken.None);
            var mod=new FrostyMod(tmp);
            Need(mod.NewFormat && mod.GameVersion==App.FileSystem.Head && mod.ModDetails.Version==Version && mod.ModDetails.Category==ResourceCategory,"精英兵包不是当前游戏或导出器版本。");
            var files=mod.Resources.Where(r=>r.Type!=ModResourceType.Embedded).ToList();
            Need(files.Count==copies.Length+p.OriginalEdits.Count+bundleOnly.Count && files.All(r=>!r.HasHandler),"精英兵包资源列表与原版改动范围不符。");
            foreach(var e in bundleOnly.Keys) {
                var r=files.Single(v=>v.Type==StockType(e) && Names.Equals(v.Name,e.Name));
                CheckStockRow(am,r,e,bundleOnly[e]);
            }
            for(int i=0;i<files.Count;i++) {
                var res=files[i];
                if(bundleOnly.Keys.Any(e=>res.Type==StockType(e) && Names.Equals(e.Name,res.Name))) continue;
                Need(res.Type==ModResourceType.Ebx,"出现了非原版的内容文件："+res.Name);
                var created=copies.SingleOrDefault(c=>Names.Equals(c.Name,res.Name));
                using(var cas=new CasReader(new MemoryStream(mod.GetResourceData(res))))
                using(var reader=EbxReader.CreateReader(new MemoryStream(cas.Read()),App.FileSystem)) {
                    var got=reader.ReadAsset<EbxAsset>();
                    if(created!=null) {
                        Need(res.IsAdded&&got.FileGuid==created.Asset.FileGuid&&got.RootInstanceGuid==created.Asset.RootInstanceGuid &&
                             res.AddedBundles.OrderBy(x=>x).SequenceEqual(BundleHashes(am,p.Bundles).OrderBy(x=>x)),"专属蓝图包位置或标识错误："+res.Name);
                        int k=p.Soldiers.IndexOf(created);
                        if(k>=0) {CheckSoldier(got,Kinds[k],p.Graphs[k]);CheckPrimary(got,p.Primaries[k]);}
                        else {k=p.Graphs.IndexOf(created);CheckGrant(got,Kinds[k],p.Payloads[k]);}
                    } else {
                        var entry=p.OriginalEdits.Keys.Single(e=>Names.Equals(e.Name,res.Name));
                        Need(!res.IsAdded&&got.FileGuid==entry.Guid,"原版资源标识不一致："+res.Name);
                        if(entry==p.Base) {CheckCarrier(got,p.Soldiers,p.BaseEdges); CheckOriginalSoldier(got,p.OriginalSoldier);}
                        else {
                            var rows=((NetworkRegistryAsset)got.RootObject).Objects;
                            Need(rows.SequenceEqual(p.RegistryRows[entry]),"网络登记序列回读失败："+res.Name);
                        }
                    }
                }
            }
            if(File.Exists(path)) File.Replace(tmp,path,null); else File.Move(tmp,path);
            progress("已回读五种私有士兵和原版网络登记",100);
        } finally {
            try {for(int i=staged.Count-1;i>=0;i--) am.RevertAsset(staged[i]);}
            finally {if(File.Exists(tmp)) File.Delete(tmp);}
        }
    }
}
}
