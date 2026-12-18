using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading;
using Frosty.Core;
using Frosty.Core.Mod;
using FrostySdk.Ebx;
using FrostySdk.IO;
using FrostySdk.Managers;

namespace BF1EliteDeploy {
internal static partial class Deploy {
    static readonly string[] Factions = {"AHU","UK","GER","USA","OTM","ITA","FRA","RUS","BOL","UKG","OTT","UKM"};
    sealed class PlayerClass {
        internal EbxAssetEntry Entry;
        internal EbxAsset Asset;
        internal Guid RootId;
        internal bool ClientAuthority;
        internal byte[] Original;
    }

    sealed class RoleWeapons {
        internal PointerRef Primary;
        internal HashSet<Guid> Recognized;
    }

    // The stock gameplay prefab already evaluates the spawning holder's selected
    // weapons. The Sentry predicate accepts both native primaries in the same test.
    static RoleWeapons[] NativeRoleWeapons(AssetManager am) {
        var gameplay=Read(am,Entry(am,Gameplay));
        var graph=(LogicPrefabBlueprint)gameplay.RootObject;
        var tests=gameplay.Objects.OfType<UnlockEntityData>().Where(q=>q.ContextPlayer && !q.InvertTest &&
            !q.ServerUsePrevIfNoCurrChar && q.Realm==Realm.Realm_ClientAndServer &&
            q.ContextPlayerQueryType==UnlockEntityPlayerQueryType.UnlockEntityPlayerQueryType_AllWeaponUnlocks).ToArray();
        var roles=new RoleWeapons[Kinds.Length];
        for(int k=0;k<roles.Length;k++) {
            var stock=Read(am,Entry(am,PickupDirectories[k]+PayloadNames[k]));
            var primary=((CustomizeSoldierData)stock.RootObject).Weapons.Single(w=>w.Slot==WeaponSlot.WeaponSlot_0).Weapon;
            var weapon=Equipment(am,primary);
            Need(Names.Equals(weapon.Name.Split('/').Last(),PrimaryNames[k]),"原版职业默认配装的主武器不匹配："+Kinds[k]);
            var test=tests.Single(q=>q.UnlockGuids.Contains(primary.External.ClassGuid));
            var evaluation=graph.EventConnections.Single(e=>Eq(e.Target,test) && e.Source.Internal is EventSplitterEntityData);
            var result=graph.PropertyConnections.Single(p=>Eq(p.Source,test) && p.Target.Internal is CompareBoolEntityData);
            Need(test.Logic==UnlockEntityLogic.UnlockEntityLogic_OR && evaluation.SourceEvent.Id==Hash("OnImpulse") &&
                HasWire(graph,evaluation.Source.Internal,evaluation.SourceEvent.Id,result.Target.Internal,Hash("In")),
                "原版角色缺少读取当前持有人武器的配装判定："+Kinds[k]);
            roles[k]=new RoleWeapons {Primary=primary,Recognized=new HashSet<Guid>(test.UnlockGuids)};
        }
        return roles;
    }

    internal static CustomizationUnlockParts PrimaryMenu(VeniceSoldierCustomizationAsset kit) {
        var table=kit.WeaponTable.Internal as CustomizationTable;
        Need(table!=null && table.UnlockParts.Count>0,"多人职业缺少原版主武器表："+kit.Name);
        var part=table.UnlockParts[0].Internal as CustomizationUnlockParts;
        Need(part!=null && part.UICategorySid.ToString()=="ID_M_SOLDIER_PRIMARY" &&
            part.DefaultSelectionIndex<part.SelectableUnlocks.Count,"多人职业的原版主槽无效："+kit.Name);
        return part;
    }

    static void CheckNativeClass(VeniceSoldierCustomizationAsset kit,string kind,RoleWeapons role,PointerRef placeholder) {
        Need(kit.Category==PlayerKitCategory.PlayerKitCategory_Hero && Names.Equals(kit.KitId.ToString(),kind) &&
            !String.IsNullOrWhiteSpace(kit.LabelSid.ToString()) && !String.IsNullOrWhiteSpace(kit.ShortName.ToString()) &&
            !String.IsNullOrWhiteSpace(kit.UIKitIconId.ToString()) && kit.VisualTable.Internal is CustomizationTable &&
            kit.SpecializationTable.Internal is CustomizationTable && kit.ClassSpecializationTable.Internal is CustomizationTable,
            "阵营精英职业缺少原版名称、图标或配装表："+kit.Name);
        var primary=PrimaryMenu(kit);
        var slots=((CustomizationTable)kit.WeaponTable.Internal).UnlockParts;
        Need(slots.Count==8 && slots.All(p=>p.Internal is CustomizationUnlockParts) &&
            slots.Select(p=>(CustomizationUnlockParts)p.Internal).All(s=>s.SelectableUnlocks.Count==0 ||
                s.DefaultSelectionIndex<s.SelectableUnlocks.Count) &&
            primary.SelectableUnlocks[(int)primary.DefaultSelectionIndex].Equals(role.Primary) &&
            primary.SelectableUnlocks.All(p=>p.Equals(placeholder) ||
                (p.Type==PointerRefType.External && role.Recognized.Contains(p.External.ClassGuid))),
            "精英职业的原版装备栏或可选主武器与持有人配装判定不符："+kit.Name);
    }

    static List<PlayerClass> PlayerClasses(AssetManager am,Action<string,double> progress) {
        var soldier=Read(am,Entry(am,Soldier));
        var empty=Read(am,Entry(am,"Gameplay/Weapons/Common/NoPrimaryWeapon"));
        var placeholder=Ext(empty.FileGuid,empty.RootInstanceGuid);
        var roles=NativeRoleWeapons(am);
        var cards=new List<PlayerClass>();
        var permissions=new Dictionary<PlayerKitCategory,int[]>();
        foreach(string faction in Factions) {
            var team=(BFTeamData)Read(am,Entry(am,"Gameplay/Teams/BFTeamData_"+faction)).RootObject;
            Need(Match(team.Soldier,soldier.FileGuid,soldier.RootInstanceGuid),"阵营的多人士兵引用不匹配："+faction);
            var expected=Kinds.Select((kind,k)=>new {Name="Gameplay/Kits/"+faction+kind,Index=k})
                .ToDictionary(x=>x.Name,x=>x.Index,Names);
            foreach(var reference in team.SoldierCustomization) {
                var entry=Equipment(am,reference);
                if(entry.Type!="VeniceSoldierCustomizationAsset") continue;
                var asset=Read(am,entry);
                var kit=(VeniceSoldierCustomizationAsset)asset.RootObject;
                Need(Match(reference,asset.FileGuid,asset.RootInstanceGuid),"阵营原有的职业引用未指向职业根对象："+entry.Name);
                if(!permissions.ContainsKey(kit.Category)) permissions.Add(kit.Category,new int[2]);
                permissions[kit.Category][kit.AllowedAsClientAuthorative?1:0]++;
                int index;
                if(!expected.TryGetValue(entry.Name,out index)) continue;
                CheckNativeClass(kit,Kinds[index],roles[index],placeholder);
                Need(cards.All(c=>c.Entry.Guid!=entry.Guid),"阵营重复授权同一个精英职业："+entry.Name);
                var card=new PlayerClass {Entry=entry,Asset=asset,RootId=asset.RootInstanceGuid,
                    ClientAuthority=kit.AllowedAsClientAuthorative,Original=RoundTripBaseline(asset)};
                // Category controls the deploy class group. Keep the original server kit
                // identity, permission and every selectable item, including alternate weapons.
                kit.Category=PlayerKitCategory.PlayerKitCategory_Default;
                cards.Add(card);
            }
            Need(cards.Count(c=>expected.ContainsKey(c.Entry.Name))==Kinds.Length,"阵营缺少原版精英职业："+faction);
        }
        string counts=String.Join(", ",permissions.OrderBy(p=>p.Key).Select(p=>
            p.Key.ToString().Replace("PlayerKitCategory_","")+"="+p.Value[1]+"/"+p.Value[0]));
        string audit="原版职业 AllowedAsClientAuthorative (true/false) "+counts;
        if(App.Logger!=null) App.Logger.Log(audit);
        progress(audit,92);
        return cards;
    }

    static void CheckPlayerClass(PlayerClass original,EbxAsset edited) {
        var kit=(VeniceSoldierCustomizationAsset)edited.RootObject;
        Need(edited.FileGuid==original.Entry.Guid && edited.RootInstanceGuid==original.RootId &&
            Names.Equals(kit.Name.ToString(),original.Entry.Name) && kit.Category==PlayerKitCategory.PlayerKitCategory_Default &&
            kit.AllowedAsClientAuthorative==original.ClientAuthority,"玩家职业的原版身份、菜单分组或客户端权限回读失败："+original.Entry.Name);
        kit.Category=PlayerKitCategory.PlayerKitCategory_Hero;
        try {
            Need(original.Original.SequenceEqual(Canonical(edited)),
                "还原菜单分组后，职业图标、配装、外观或其他原版字段发生改变："+original.Entry.Name);
        } finally { kit.Category=PlayerKitCategory.PlayerKitCategory_Default; }
    }

    static void ExportPlayer(string path,Action<string,double> progress) {
        var am=App.AssetManager;
        var cards=PlayerClasses(am,progress);
        var staged=new List<EbxAssetEntry>();
        string tmp=path+"."+Guid.NewGuid().ToString("N")+".partial";
        try {
            foreach(var card in cards) {staged.Add(card.Entry); am.ModifyEbx(card.Entry.Name,card.Asset);}
            new FrostyProject().WriteToMod(tmp,new ModSettings {Title="BF1 Player Elite Menu",Author="BF1 Bot Patch",
                Category=ResourceCategory,Version=Version,Description="Five stock elite classes in the deployment class row, each with its original faction loadout."},
                false,CancellationToken.None);
            var mod=new FrostyMod(tmp);
            var rows=mod.Resources.Where(r=>r.Type!=ModResourceType.Embedded).ToDictionary(r=>r.Name,Names);
            Need(mod.NewFormat && mod.GameVersion==App.FileSystem.Head && mod.ModDetails.Version==Version && mod.ModDetails.Category==ResourceCategory &&
                rows.Count==cards.Count && rows.Values.All(r=>r.Type==ModResourceType.Ebx && r.IsModified &&
                    !r.IsAdded && !r.HasHandler && !r.AddedBundles.Any()),"玩家包应仅含现有阵营的原版精英职业。");
            foreach(var card in cards) {
                BaseModResource row;
                Need(rows.TryGetValue(card.Entry.Name,out row),"玩家部署包中缺少阵营职业："+card.Entry.Name);
                using(var cas=new CasReader(new MemoryStream(mod.GetResourceData(row))))
                using(var reader=EbxReader.CreateReader(new MemoryStream(cas.Read()),App.FileSystem))
                    CheckPlayerClass(card,reader.ReadAsset<EbxAsset>());
            }
            if(File.Exists(path)) File.Replace(tmp,path,null); else File.Move(tmp,path);
        } finally {
            try {for(int i=staged.Count-1;i>=0;i--) am.RevertAsset(staged[i]);}
            finally {if(File.Exists(tmp)) File.Delete(tmp);}
        }
    }

    internal static void ExportPair(string ai,string player,Action<string,double> progress) {
        string suffix="."+Guid.NewGuid().ToString("N");
        string a=ai+suffix+".partial", b=player+suffix+".partial", backup=ai+suffix+".backup";
        try {
            Export(a,(message,pct)=>progress(message,pct*0.75));
            progress("核对原版部署职业、阵营归属与配装",76);
            ExportPlayer(b,progress);
            PublishPair(a,b,ai,player,backup);
            progress("两份精英兵资源均已导出并回读验证",100);
        } finally {
            if(File.Exists(a)) File.Delete(a);
            if(File.Exists(b)) File.Delete(b);
        }
    }

    internal static void PublishPair(string stagedAI,string stagedPlayer,string ai,string player,string backup) {
        // All editor instances exporting into this directory share the same player filename.
        using(new FileStream(player+".publish.lock",FileMode.OpenOrCreate,FileAccess.ReadWrite,FileShare.None,1,FileOptions.DeleteOnClose)) {
            bool hadAI=File.Exists(ai);
            if(hadAI) File.Replace(stagedAI,ai,backup); else File.Move(stagedAI,ai);
            try {
                if(File.Exists(player)) File.Replace(stagedPlayer,player,null); else File.Move(stagedPlayer,player);
            } catch {
                if(hadAI) File.Replace(backup,ai,null); else File.Delete(ai);
                throw;
            }
            if(hadAI) File.Delete(backup);
        }
    }
}
}
