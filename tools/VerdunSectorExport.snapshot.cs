using System;
using System.IO;
using System.Reflection;
using Frosty.Core;
using FrostySdk;
using FrostySdk.Managers;
using FrostySdk.Interfaces;
public class ExportHost : ILogger {
 static System.Threading.CancellationTokenSource stop=new System.Threading.CancellationTokenSource(); public void Log(string s,params object[] a){if(s.StartsWith("Applied Mods in") || s=="Launching with previously generated data.") stop.Cancel();if(!s.Contains("progress")) Console.WriteLine(s,a);}
 public void LogWarning(string s,params object[] a){Log(s,a);}
 public void LogError(string s,params object[] a){Log(s,a);}
 [STAThread] static int Main(string[] args){
 Directory.SetCurrentDirectory(AppDomain.CurrentDomain.BaseDirectory);
 AppDomain.CurrentDomain.AssemblyResolve+=(s,e)=>{string n=new AssemblyName(e.Name).Name;string p=n=="EbxClasses"?"Profiles/BF1SDK.dll":"ThirdParty/"+n+".dll";return File.Exists(p)?Assembly.LoadFrom(p):(App.PluginManager==null?null:App.PluginManager.GetPluginAssembly(n));};
 try{Run(args);return 0;}catch(Exception e){Console.Error.WriteLine(e);return 1;}
 }
 static void Run(string[] a){
 var l=new ExportHost(); App.Logger=l;
 TypeLibrary.Initialize(false);App.PluginManager=new PluginManager(l, PluginManagerType.ModManager);
 ProfilesLibrary.Initialize(App.PluginManager.Profiles); ProfilesLibrary.Initialize("bf1");
 App.FileSystem=new FileSystem(a[0]); foreach(var src in ProfilesLibrary.Sources) App.FileSystem.AddSource(src.Path,src.SubDirs);
 App.FileSystem.Initialize(null); App.ResourceManager=new ResourceManager(App.FileSystem);App.ResourceManager.Initialize();
 App.AssetManager=new AssetManager(App.FileSystem,App.ResourceManager);TypeLibrary.Initialize();
 Config.Load();App.AssetManager.Initialize(true,null);
 var am=App.AssetManager; var e=am.GetEbxEntry("Xpack1/Levels/MP_Verdun/Breakthrough0/Layer3_Breakthrough0_Sector3");
 var ebx=am.GetEbx(e);
 // Ground samples on defender routes which subsequently reached x < 90 in the final sector.
 float[,] pts={{179.884f,-322.820f,135.075f,109.259f,-320.457f},{186.406f,-337.926f,142.741f,108.380f,-335.542f},
 {178.350f,-371.436f,139.507f,107.373f,-379.094f},{188.502f,-346.178f,132.542f,108.550f,-343.105f}};
 int edits=0;
 foreach(dynamic obj in ebx.Objects){
 if(obj.GetType().Name!="AlternateSpawnEntityData")continue;
 dynamic tr=obj.Transform;dynamic v=tr.trans;
 for(int i=0;i<4;i++)if(Math.Abs(v.x-pts[i,0])<0.01f && Math.Abs(v.z-pts[i,1])<0.01f){
 v.x=pts[i,2];v.y=pts[i,3];v.z=pts[i,4];tr.trans=v;obj.Transform=tr;edits++;break;}
 }
 if(edits!=4)throw new InvalidDataException("Unexpected spawn layout: "+edits);
 am.ModifyEbx(e.Name,ebx);
 new FrostyProject().WriteToMod(a[1],new Frosty.Core.Mod.ModSettings{Title="BF1 Verdun Frontline Spawns",Author="BF1 Bot Patch",Version="1.0",Category="Gameplay"},false,System.Threading.CancellationToken.None);
 var mod=new Frosty.Core.Mod.FrostyMod(a[1]);var row=System.Linq.Enumerable.Single(mod.Resources,r=>r.Type!=Frosty.Core.Mod.ModResourceType.Embedded);
 if(!String.Equals(row.Name,e.Name,StringComparison.OrdinalIgnoreCase))throw new InvalidDataException(row.Name);
 using(var cas=new FrostySdk.IO.CasReader(new MemoryStream(mod.GetResourceData(row))))
 using(var rd=FrostySdk.IO.EbxReader.CreateReader(new MemoryStream(cas.Read()),App.FileSystem)){
 var actual=rd.ReadAsset<FrostySdk.IO.EbxAsset>();int found=0;
 foreach(dynamic obj in actual.Objects)if(obj.GetType().Name=="AlternateSpawnEntityData"){dynamic v=obj.Transform.trans;for(int i=0;i<4;i++){
 if(Math.Abs(v.x-pts[i,0])<0.01f && Math.Abs(v.z-pts[i,1])<0.01f)throw new InvalidDataException("Original spawn retained");
 if(Math.Abs(v.x-pts[i,2])<0.01f && Math.Abs(v.z-pts[i,4])<0.01f)found|=1<<i;}}
 if(found!=15)throw new InvalidDataException("Round-trip failed");
 }
 Console.WriteLine("Verified Verdun sector 3, four replacement positions.");
 } }
