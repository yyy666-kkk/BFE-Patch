using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using Frosty.Core;
using Frosty.Core.Mod;
using FrostySdk.Attributes;
using FrostySdk.Ebx;
using FrostySdk.IO;
using FrostySdk.Managers;
using FrostySdk.Resources;
using NativeMeshSet = MeshSetPlugin.Resources.MeshSet;
using NativeAtlas = AtlasTexturePlugin.AtlasTexture;

namespace BF1EliteDeploy {
internal static partial class Deploy {
    // A stock asset already present in a bundle brings its original dependencies with it.
    // Follow real EBX fields only when moving an asset into a bundle for the first time.
    internal static Dictionary<AssetEntry,List<int>> StockAdditions(IEnumerable<AssetEntry> roots,IEnumerable<int> bundles,
        Func<AssetEntry,IEnumerable<AssetEntry>> children,Dictionary<int,HashSet<Guid>> authorized) {
        var result=new Dictionary<AssetEntry,List<int>>();
        var cache=new Dictionary<AssetEntry,AssetEntry[]>();
        var seeds=roots.ToArray();
        foreach(int id in bundles.Distinct()) {
            var visited=new HashSet<AssetEntry>();
            var pending=new Stack<AssetEntry>(seeds);
            while(pending.Count>0) {
                var entry=pending.Pop();
                if(!visited.Add(entry) || entry.IsInBundle(id)) continue;
                var chunk=entry as ChunkAssetEntry;
                if(chunk!=null && chunk.IsTocChunk) continue;
                var ebx=entry as EbxAssetEntry;
                if(ebx!=null && authorized.ContainsKey(id) && authorized[id].Contains(ebx.Guid)) continue;
                if(!result.ContainsKey(entry)) result.Add(entry,new List<int>());
                result[entry].Add(id);
                if(!cache.ContainsKey(entry)) cache.Add(entry,children(entry).Distinct().ToArray());
                foreach(var child in cache[entry]) pending.Push(child);
            }
        }
        return result;
    }

    sealed class StockAssets {
        readonly AssetManager am;
        readonly Dictionary<Type,PropertyInfo[]> fields=new Dictionary<Type,PropertyInfo[]>();
        internal StockAssets(AssetManager manager) { am=manager; }

        internal IEnumerable<AssetEntry> Children(AssetEntry entry) {
            var result=new HashSet<AssetEntry>();
            var ebx=entry as EbxAssetEntry;
            if(ebx!=null) {
                var asset=Read(am,ebx);
                foreach(var obj in asset.Objects) InspectObject(obj,result);
                var companion=am.GetResEntry(ebx.Name);
                if(companion!=null) result.Add(companion);
                if(asset.RootObject is MeshAsset) {
                    var blocks=am.GetResEntry(ebx.Name.ToLowerInvariant()+"_mesh/blocks");
                    if(blocks!=null) result.Add(blocks);
                }
            }
            var res=entry as ResAssetEntry;
            if(res!=null) {
                switch((ResourceType)res.ResType) {
                    case ResourceType.Texture:
                        using(var texture=am.GetResAs<Texture>(res)) AddChunk(texture.ChunkId,result);
                        break;
                    case ResourceType.AtlasTexture: AddChunk(am.GetResAs<NativeAtlas>(res).ChunkId,result); break;
                    case ResourceType.MeshSet:
                        foreach(var lod in am.GetResAs<NativeMeshSet>(res).Lods) AddChunk(lod.ChunkId,result);
                        break;
                }
            }
            return result;
        }

        void AddChunk(Guid id,HashSet<AssetEntry> result) {
            if(id==Guid.Empty) return;
            var chunk=am.GetChunkEntry(id);
            Need(chunk!=null,"当前安装缺少原版贴图或网格数据块："+id);
            if(!chunk.IsTocChunk) result.Add(chunk);
        }

        void InspectObject(object obj,HashSet<AssetEntry> result) {
            var type=obj.GetType();
            if(!fields.ContainsKey(type))
                fields.Add(type,type.GetProperties().Where(p=>p.IsDefined(typeof(EbxFieldMetaAttribute),true) &&
                    !p.IsDefined(typeof(IsReferenceAttribute),true)).ToArray());
            foreach(var p in fields[type]) InspectValue(p.GetValue(obj,null),result);
        }

        void InspectValue(object value,HashSet<AssetEntry> result) {
            if(value==null) return;
            if(value is PointerRef) {
                var ptr=(PointerRef)value;
                if(ptr.Type!=PointerRefType.External) return;
                var e=am.GetEbxEntry(ptr.External.FileGuid);
                Need(e!=null,"当前安装缺少精英装备的原版 EBX 依赖："+ptr.External.FileGuid);
                result.Add(e);
            } else if(value is ResourceRef) {
                ulong id=(ResourceRef)value;
                if(id==0) return;
                var res=am.GetResEntry(id);
                Need(res!=null,"当前安装缺少精英装备的原版 RES 依赖："+id.ToString("X16"));
                result.Add(res);
            } else if(value is Guid) {
                var chunk=am.GetChunkEntry((Guid)value);
                if(chunk!=null && !chunk.IsTocChunk) result.Add(chunk);
            } else if(value is IList) {
                var args=value.GetType().GetGenericArguments();
                if(args.Length==1 && (args[0].IsPrimitive || args[0].IsEnum)) return;
                foreach(var item in (IList)value) InspectValue(item,result);
            } else if(value.GetType().Assembly==typeof(SoldierBlueprint).Assembly && !value.GetType().IsEnum) {
                InspectObject(value,result);
            }
        }
    }

    // The source faction kit and its selectable weapons use strong BF1 SDK references.
    // Avoid transplanting a stock weapon, or its original streaming data, into a second
    // bundle when that exact target already contains a team or kit authorizing it.
    static Dictionary<int,HashSet<Guid>> ResidentWeapons(AssetManager am,int[] targets) {
        var known=targets.ToDictionary(id=>id,id=>new HashSet<Guid>());
        var kitBundles=new Dictionary<EbxAssetEntry,HashSet<int>>();
        var teams=am.EnumerateEbx("BFTeamData").Where(e=>!e.IsAdded);
        foreach(var entry in teams) {
            var ids=entry.EnumerateBundles().Where(known.ContainsKey).ToArray();
            if(ids.Length==0) continue;
            var team=(BFTeamData)Read(am,entry).RootObject;
            foreach(var ptr in team.SoldierCustomization.Where(p=>p.Type==PointerRefType.External)) {
                var kit=am.GetEbxEntry(ptr.External.FileGuid);
                if(kit==null || kit.Type!="VeniceSoldierCustomizationAsset") continue;
                if(!kitBundles.ContainsKey(kit)) kitBundles.Add(kit,new HashSet<int>());
                kitBundles[kit].UnionWith(ids);
            }
        }
        foreach(var kit in am.EnumerateEbx("VeniceSoldierCustomizationAsset").Where(e=>!e.IsAdded)) {
            var ids=kit.EnumerateBundles().Where(known.ContainsKey).ToArray();
            if(ids.Length==0) continue;
            if(!kitBundles.ContainsKey(kit)) kitBundles.Add(kit,new HashSet<int>());
            kitBundles[kit].UnionWith(ids);
        }
        foreach(var pair in kitBundles) {
            var kit=(VeniceSoldierCustomizationAsset)Read(am,pair.Key).RootObject;
            var table=kit.WeaponTable.Internal as CustomizationTable;
            if(table==null) continue;
            var choices=table.UnlockParts.Where(p=>p.Internal is CustomizationUnlockParts)
                .SelectMany(p=>((CustomizationUnlockParts)p.Internal).SelectableUnlocks)
                .Where(p=>p.Type==PointerRefType.External).Select(p=>p.External.FileGuid).Distinct().ToArray();
            foreach(int id in pair.Value) known[id].UnionWith(choices);
        }
        return known;
    }

    static Dictionary<AssetEntry,List<int>> PlanEquipment(AssetManager am,IEnumerable<EbxAssetEntry> roots,int[] targets) {
        var assets=new StockAssets(am);
        return StockAdditions(roots,targets,assets.Children,ResidentWeapons(am,targets));
    }

    static ModResourceType StockType(AssetEntry entry) {
        if(entry is EbxAssetEntry) return ModResourceType.Ebx;
        return entry is ResAssetEntry ? ModResourceType.Res : ModResourceType.Chunk;
    }

    static void CheckStockRow(AssetManager am,BaseModResource r,AssetEntry e,IEnumerable<int> bundles) {
        Need(r.Type==StockType(e) && !r.IsAdded && !r.HasHandler && r.ResourceIndex<0 &&
            r.AddedBundles.OrderBy(x=>x).SequenceEqual(BundleHashes(am,bundles).OrderBy(x=>x)),
            "原版装备的分包索引或数据发生改变："+e.Name);
    }

    internal static byte[] Canonical(EbxAsset asset) {
        using(var writer=EbxBaseWriter.CreateWriter(new MemoryStream())) {
            writer.WriteAsset(asset);
            return writer.ToByteArray();
        }
    }

    // Frosty's EBX writer can reorder the type/instance tables even on a vanilla
    // round trip. Compare originals and edits after the same number of SDK reads.
    static byte[] RoundTripBaseline(EbxAsset asset) {
        using(var stream=new MemoryStream(Canonical(asset)))
        using(var reader=EbxReader.CreateReader(stream,App.FileSystem)) return Canonical(reader.ReadAsset<EbxAsset>());
    }

    internal static void CheckOriginalSoldier(EbxAsset got,byte[] baseline) {
        var fields=Face((SoldierBlueprint)got.RootObject).Fields;
        var extra=fields.Where(f=>Kinds.Any(k=>f.Id==Port(k))).ToArray();
        Need(extra.Length==Kinds.Length,"普通士兵的新增字段数目不符。");
        foreach(var field in extra) fields.Remove(field);
        try {
            Need(Canonical(got).SequenceEqual(baseline),"去除五个专属字段后，普通士兵的原版导出、组件或图连接发生变化。");
        } finally { fields.AddRange(extra); }
    }
}
}
