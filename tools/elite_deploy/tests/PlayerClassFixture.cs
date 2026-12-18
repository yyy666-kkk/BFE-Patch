using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Frosty.Core;
using Frosty.Core.Mod;
using FrostySdk;
using FrostySdk.Ebx;
using FrostySdk.IO;
using FrostySdk.Managers;

namespace BF1EliteDeploy {
internal static partial class Deploy {
    static T FixtureObject<T>(EbxAsset asset,T value) where T:DataContainer {
        value.SetInstanceGuid(new AssetClassGuid(Guid.Empty,asset.Objects.Count()));
        asset.AddObject(value);
        return value;
    }

    static EbxAsset FixtureRoundTrip(EbxAsset asset) {
        using(var reader=EbxReader.CreateReader(new MemoryStream(Canonical(asset)),App.FileSystem))
            return reader.ReadAsset<EbxAsset>();
    }

    static void RejectFixtureChange(Action action) {
        try { action(); }
        catch(InvalidDataException) { return; }
        throw new Exception("The verifier accepted altered class data.");
    }

    static void CheckFixture(bool authority) {
        var root=new VeniceSoldierCustomizationAsset {Name=new CString("Fixture/Sentry"),KitId=new CString("sentry"),
            LabelSid=new CString("ID_M_SENTRY"),ShortName=new CString("ID_M_SENTRY"),UIKitIconId=new CString("kit.sentry"),
            Category=PlayerKitCategory.PlayerKitCategory_Hero,AllowedAsClientAuthorative=authority};
        var asset=new EbxAsset(root);
        asset.SetFileGuid(PrivateId("fixture/class"));
        root.SetInstanceGuid(new AssetClassGuid(PrivateId("fixture/class/root"),0));
        var table=FixtureObject(asset,new CustomizationTable());
        root.WeaponTable=new PointerRef(table);
        root.VisualTable=new PointerRef(FixtureObject(asset,new CustomizationTable()));
        root.SpecializationTable=new PointerRef(FixtureObject(asset,new CustomizationTable()));
        root.ClassSpecializationTable=new PointerRef(FixtureObject(asset,new CustomizationTable()));
        var empty=Ext(PrivateId("fixture/empty"),PrivateId("fixture/empty/root"));
        var first=Ext(PrivateId("fixture/maxim"),PrivateId("fixture/maxim/root"));
        var second=Ext(PrivateId("fixture/villar"),PrivateId("fixture/villar/root"));
        var primary=FixtureObject(asset,new CustomizationUnlockParts {UICategorySid=new CString("ID_M_SOLDIER_PRIMARY"),
            DefaultSelectionIndex=1});
        primary.SelectableUnlocks.AddRange(new[]{empty,first,second});
        table.UnlockParts.Add(new PointerRef(primary));
        for(int i=1;i<8;i++) table.UnlockParts.Add(new PointerRef(FixtureObject(asset,new CustomizationUnlockParts())));
        var source=FixtureRoundTrip(asset);
        var kit=(VeniceSoldierCustomizationAsset)source.RootObject;
        var role=new RoleWeapons {Primary=first,Recognized=new HashSet<Guid>{first.External.ClassGuid,second.External.ClassGuid}};
        CheckNativeClass(kit,"Sentry",role,empty);
        role.Recognized.Remove(second.External.ClassGuid);
        RejectFixtureChange(()=>CheckNativeClass(kit,"Sentry",role,empty));
        var original=new PlayerClass {Entry=new EbxAssetEntry{Name=kit.Name.ToString(),Guid=source.FileGuid},
            RootId=source.RootInstanceGuid,ClientAuthority=authority,Original=RoundTripBaseline(source)};
        kit.Category=PlayerKitCategory.PlayerKitCategory_Default;
        var exported=FixtureRoundTrip(source);
        CheckPlayerClass(original,exported);
        var card=(VeniceSoldierCustomizationAsset)exported.RootObject;
        card.AllowedAsClientAuthorative=!authority;
        RejectFixtureChange(()=>CheckPlayerClass(original,exported));
        card.AllowedAsClientAuthorative=authority;
        PrimaryMenu(card).SelectableUnlocks.RemoveAt(2);
        RejectFixtureChange(()=>CheckPlayerClass(original,exported));
    }

    static Guid DefaultWeapon(VeniceSoldierCustomizationAsset kit,int index) {
        var table=(CustomizationTable)kit.WeaponTable.Internal;
        var slot=(CustomizationUnlockParts)table.UnlockParts[index].Internal;
        return slot.SelectableUnlocks[(int)slot.DefaultSelectionIndex].External.ClassGuid;
    }

    // Optional independent read of a completed package. These are native BF1 unlock
    // instance IDs, distinct from the synthetic test above.
    static void CheckRealPlayerMod(string path) {
        var mod=new FrostyMod(path);
        var rows=mod.Resources.Where(r=>r.Type!=ModResourceType.Embedded).ToDictionary(r=>r.Name,Names);
        // The optional readback also covers player packages from the previous exporter.
        bool current=mod.ModDetails.Category==ResourceCategory && mod.ModDetails.Version==Version;
        bool previous=mod.ModDetails.Category=="Gameplay" && mod.ModDetails.Version=="1.2.0";
        Need((current || previous) && mod.ModDetails.Title=="BF1 Player Elite Menu" &&
            rows.Count==Factions.Length*Kinds.Length,"Unexpected player package or class count.");
        var ids=new Dictionary<string,Guid>(Names) {
            {"Sentry",new Guid("0b575357-b536-45ff-bc1b-386560ae2163")},
            {"Flamethrower",new Guid("d4a1023a-6c3b-48df-9515-c35a9463794d")},
            {"AntiTank",new Guid("a9dbbcbd-e028-4ee9-8123-252b983d8cd6")},
            {"Raider",new Guid("8a849edd-ae9f-4f9d-b872-7728067e4e9f")},
            {"Runner",new Guid("1b74e3e0-2484-3bf0-af8f-25bfa008b6f0")}
        };
        foreach(string faction in Factions) foreach(string kind in Kinds) {
            string name="Gameplay/Kits/"+faction+kind;
            var row=rows[name];
            Need(row.Type==ModResourceType.Ebx && row.IsModified && !row.IsAdded &&
                !row.HasHandler && !row.AddedBundles.Any(),name);
            using(var cas=new CasReader(new MemoryStream(mod.GetResourceData(row))))
            using(var reader=EbxReader.CreateReader(new MemoryStream(cas.Read()),App.FileSystem)) {
                var kit=(VeniceSoldierCustomizationAsset)reader.ReadAsset<EbxAsset>().RootObject;
                Need(Names.Equals(kit.Name.ToString(),name) && kit.Category==PlayerKitCategory.PlayerKitCategory_Default &&
                    Names.Equals(kit.KitId.ToString(),kind) && Names.Equals(kit.UIKitIconId.ToString(),"kit."+kind) &&
                    Names.Equals(kit.LabelSid.ToString(),"ID_M_"+kind) && Names.Equals(kit.ShortName.ToString(),kit.LabelSid.ToString()) &&
                    ((CustomizationTable)kit.WeaponTable.Internal).UnlockParts.Count==8 && DefaultWeapon(kit,0)==ids[kind],name);
                if(kind=="Sentry")
                    Need(PrimaryMenu(kit).SelectableUnlocks.Any(p=>p.External.ClassGuid==new Guid("bcf1dddf-c812-43e6-9f5a-f08109bab746")),name);
                if(kind=="Raider")
                    Need(DefaultWeapon(kit,1)==new Guid("87643e53-cd17-ffc4-167b-aa72301a323a") &&
                        DefaultWeapon(kit,2)==new Guid("670f817e-89a6-4048-b8b2-d9997dd97982") &&
                        DefaultWeapon(kit,5)==new Guid("04cdc06b-f4b6-4696-be9c-08e1d0d36347"),name);
            }
        }
    }

    static int Main(string[] args) {
        try {
            ProfilesLibrary.Initialize(new Profile[0]);
            ProfilesLibrary.Initialize("bf1");
            TypeLibrary.Initialize();
            App.FileSystem=new FileSystem(Environment.CurrentDirectory);
            CheckFixture(false);
            CheckFixture(true);
            Console.WriteLine("PASS both source permissions and alternate-weapon regression checks");
            if(args.Length!=0) {
                CheckRealPlayerMod(args[0]);
                Console.WriteLine("PASS 60 stock classes, 480 slots, native primaries, Sentry alternatives and Raider defaults");
            }
            return 0;
        } catch(Exception ex) {Console.Error.WriteLine(ex);return 1;}
    }
}
}
