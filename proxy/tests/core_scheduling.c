/* Standalone Win64 tests for topology decisions and native core enumeration. */
#include "../proxy.c"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static void base(TopoInput *in, unsigned long long mask) {
  memset(in, 0, sizeof(*in));
  in->group_count = 1;
  in->sys_mask = mask;
  in->proc_mask = mask;
}

/* 1) dual-CCD X3D: 96 MB + 32 MB -> pick the 96 MB group. */
static void case_x3d(void) {
  TopoInput in; base(&in, 0xFFFFFFFFull);
  in.l3_count = 2;
  in.l3[0].size_kb = 96 * 1024; in.l3[0].mask = 0xFFull;
  in.l3[1].size_kb = 32 * 1024; in.l3[1].mask = 0xFF00ull;
  in.core_count = 16;
  for (unsigned i = 0; i < 8; ++i) { in.cores[i].eff = 0; in.cores[i].mask = 1ull << i; }
  for (unsigned i = 0; i < 8; ++i) { in.cores[8+i].eff = 0; in.cores[8+i].mask = 1ull << (8 + i); }
  TopoDecision d = topo_decide(&in);
  printf("dbg x3d applied=%d mode=%s mask=0x%llX phys=%u lps=%u reason=%s\n",
         d.applied, d.mode, (unsigned long long)d.mask, d.phys, d.lps, d.reason);
  assert(d.applied == 1 && !strcmp(d.mode, "l3"));
  assert(d.mask == 0xFFull && d.phys == 8 && d.lps == 8);
  printf("PASS 1/6 x3d mode=%s pick=0x%llX phys=%u lps=%u\n", d.mode, (unsigned long long)d.mask, d.phys, d.lps);
}

/* 2) symmetric dual CCD (32+32 MB, uniform cores) -> do not touch. */
static void case_symmetric(void) {
  TopoInput in; base(&in, 0xFFFFFFFFull);
  in.l3_count = 2;
  in.l3[0].size_kb = 32 * 1024; in.l3[0].mask = 0xFFFFull;
  in.l3[1].size_kb = 32 * 1024; in.l3[1].mask = 0xFFFF0000ull;
  in.core_count = 16;
  for (unsigned i = 0; i < 16; ++i) { in.cores[i].eff = 0; in.cores[i].mask = 1ull << i; }
  TopoDecision d = topo_decide(&in);
  assert(d.applied == 0 && !strcmp(d.reason, "symmetric_l3"));
  printf("PASS 2/6 symmetric reason=%s applied=%d\n", d.reason, d.applied);
}

/* Hybrid topology yields the same P-core candidate for CPU Sets and hard affinity. */
static void case_intel_hybrid(void) {
  TopoInput in; base(&in, 0xFFFFFFull);
  in.l3_count = 1;
  in.l3[0].size_kb = 36 * 1024; in.l3[0].mask = 0xFFFFFFull;
  in.core_count = 24;
  for (unsigned i = 0; i < 8; ++i) { in.cores[i].eff = 2; in.cores[i].mask = 1ull << i; }
  for (unsigned i = 0; i < 16; ++i) { in.cores[8+i].eff = 1; in.cores[8+i].mask = 1ull << (8 + i); }
  TopoDecision d = topo_decide(&in);
  assert(d.applied && d.mask==0xff && d.eff_tiers==2);
  in.mode=TOPO_FORCE;
  d=topo_decide(&in);
  assert(d.applied == 1 && !strcmp(d.mode, "eff"));
  assert(d.mask == 0xFFull && d.phys == 8 && d.lps == 8 && d.eff_tiers == 2);
  printf("PASS 3/6 hybrid mode=%s pick=0x%llX phys=%u lps=%u tiers=%u\n",
         d.mode, (unsigned long long)d.mask, d.phys, d.lps, d.eff_tiers);
}

/* 4) 2P+8E thin laptop: fewer than 4 physical cores -> give up. */
static void case_too_few(void) {
  TopoInput in; base(&in, 0xFFFull);
  in.mode=TOPO_FORCE;
  in.l3_count = 1;
  in.l3[0].size_kb = 12 * 1024; in.l3[0].mask = 0xFFFull;
  in.core_count = 10;
  for (unsigned i = 0; i < 2; ++i) { in.cores[i].eff = 1; in.cores[i].mask = 1ull << i; }
  for (unsigned i = 0; i < 8; ++i) { in.cores[2+i].eff = 0; in.cores[2+i].mask = 1ull << (2 + i); }
  TopoDecision d = topo_decide(&in);
  assert(d.applied == 0 && !strcmp(d.reason, "too_few_cores"));
  printf("PASS 4/6 thin-laptop reason=%s phys=%u lps=%u applied=%d\n", d.reason, d.phys, d.lps, d.applied);
}

/* 5) affinity already restricted by the player/tool -> never override. */
static void case_restricted(void) {
  TopoInput in; base(&in, 0xFFFFFFFFull);
  in.proc_mask = 0xFull;
  in.l3_count = 2;
  in.l3[0].size_kb = 96 * 1024; in.l3[0].mask = 0xFFFFull;
  in.l3[1].size_kb = 32 * 1024; in.l3[1].mask = 0xFFFF0000ull;
  in.core_count = 16;
  for (unsigned i = 0; i < 16; ++i) { in.cores[i].eff = 0; in.cores[i].mask = 1ull << i; }
  TopoDecision d = topo_decide(&in);
  assert(d.applied == 0 && !strcmp(d.reason, "already_restricted"));
  assert(topology_mode(L"FoRcE")==TOPO_FORCE && topology_mode(L"false")==TOPO_OFF &&
         topology_mode(L"off")==TOPO_OFF && topology_mode(L"auto")==TOPO_AUTO);
  in.mode=TOPO_FORCE;
  in.proc_mask=0x100ff;
  d=topo_decide(&in); assert(d.applied && d.mask==0xff);
  in.proc_mask=0x10000;
  d=topo_decide(&in); assert(!d.applied && !strcmp(d.reason,"empty_mask"));
  in.proc_mask=0x10007;
  d=topo_decide(&in); assert(!d.applied && !strcmp(d.reason,"too_few_cores"));
  printf("PASS 5/6 restricted reason=%s applied=%d\n", d.reason, d.applied);
}

static void case_all(void) {
  TopoInput in;
  base(&in,0xffffff);
  in.proc_mask=0x403c03;
  in.mode=topology_mode(L"ALL");
  assert(in.mode==TOPO_ALL);
  TopoDecision d=topo_decide(&in);
  assert(d.applied && d.mask==0xffffff && d.lps==24 && !strcmp(d.mode,"all"));
  in.proc_mask=in.sys_mask;
  d=topo_decide(&in);
  assert(!d.applied && !strcmp(d.reason,"no_change"));
  in.group_count=2;
  d=topo_decide(&in);
  assert(!d.applied && !strcmp(d.reason,"multigroup"));
  TopoInput live;
  if (topo_collect(&live) && live.group_count==1 && live.core_count) {
    ULONGLONG covered=0;
    for (unsigned i=0;i<live.core_count;++i) covered|=live.cores[i].mask;
    assert((covered & live.sys_mask)==live.sys_mask);
    printf("PASS Windows core records cover all %u active logical CPUs\n",topo_popcount(live.sys_mask));
  }
  puts("PASS 6/6 all mode: restricted 7/24 to 24/24, already full, and multiple groups");
}

static void case_mortar(void) {
  WCHAR dir[MAX_PATH];
  GetTempPathW(MAX_PATH,dir);
  assert(GetTempFileNameW(dir,L"p8m",0,g_tweakpath));
  const unsigned rvas[]={0x11dc02,0x11e25a,0x11e262,0x8e715};
  const BYTE bytes[][5]={{0xb9,4},{0xbb,4},{0x83,0xf8,4},{0x48,0x83,0xc0,82}};
  g_npatch=4;
  for (int pass=0;pass<3;++pass) {
    for (int i=0;i<4;++i) {
      g_patches[i].rva=rvas[i]; g_patches[i].len=i<2 ? 5 : i==2 ? 3 : 4;
      memcpy(g_patches[i].repl,bytes[i],5);
    }
    if (pass) {
      WritePrivateProfileStringW(L"mortar",L"enabled",pass==1 ? L"0" : L"1",g_tweakpath);
      WritePrivateProfileStringW(L"mortar",L"post_shot_ticks",pass==1 ? L"128" : L"59",g_tweakpath);
    }
    configure_runtime_tuning();
    unsigned cap=pass==1 ? 0 : 4;
    assert(g_patches[0].repl[1]==cap && g_patches[1].repl[1]==cap && g_patches[2].repl[2]==cap);
    assert(g_patches[3].repl[3]==(pass==0 ? 82 : pass==1 ? 127 : 60));
  }
  DeleteFileW(g_tweakpath);
  puts("PASS mortar inherit, disable, restore, 60..127");
}

static void case_cpu_sets(void) {
  SYSTEM_CPU_SET_INFORMATION entries[5]={0};
  for (unsigned i=0;i<5;++i) {
    entries[i].Size=sizeof(*entries); entries[i].Type=CpuSetInformation;
    entries[i].CpuSet.Id=42+i; entries[i].CpuSet.LogicalProcessorIndex=i;
  }
  entries[1].CpuSet.Allocated=1;
  entries[2].CpuSet.Allocated=entries[2].CpuSet.AllocatedToTargetProcess=1;
  entries[3].CpuSet.Group=1;
  ULONG ids[64];
  assert(cpu_ids((BYTE *)entries,sizeof entries,15,ids)==2 && ids[0]==42 && ids[1]==44);
  assert(topology_mode(L"SOFT")==TOPO_SOFT);
  BYTE writer[]={0x48,0x89,0x5c,0x24,8,0x48,0x89,0x6c,0x24,0x10};
  Addr start=(Addr)writer;
  assert(background_entry(start,start-0x14bcf0) && !background_entry(start,start-0x149dc0));
  writer[7]=0x74;
  assert(background_entry(start,start-0x149dc0) && !background_entry(start,start-0x148bd0));
  DWORD_PTR before,system,after;
  assert(GetProcessAffinityMask(GetCurrentProcess(),&before,&system));
  TopoInput in; base(&in,(ULONGLONG)before);
  TopoDecision d={.mask=before,.lps=topo_popcount(before)};
  if (apply_soft_sets(&d,&in)) {
    ULONG actual[64],n;
    HMODULE k=GetModuleHandleW(L"kernel32.dll");
    assert(((GetDefaultSets)GetProcAddress(k,"GetProcessDefaultCpuSets"))(GetCurrentProcess(),actual,64,&n));
    assert(n==d.lps);
    assert(((SetCpuSets)GetProcAddress(k,"SetProcessDefaultCpuSets"))(GetCurrentProcess(),NULL,0));
    puts("PASS Windows CPU Sets apply/readback on this fixture process");
  } else printf("CPU Sets live readback skipped: %s\n",d.reason);
  assert(GetProcessAffinityMask(GetCurrentProcess(),&after,&system) && before==after);
}
static void case_tick_and_relief(void) {
  record_tick_latency(11,1,100,1000); record_tick_latency(11,1,110,1000);
  record_tick_latency(12,1,120,1000); record_tick_latency(13,1,200,1000);
  record_tick_latency(15,1,300,1000); record_tick_latency(16,2,400,1000);
  assert(tick_latency.count==2 && tick_latency.sum==100 && tick_latency.peak==80 && tick_latency.over50==1);
  WCHAR dir[MAX_PATH];
  GetTempPathW(MAX_PATH,dir); assert(GetTempFileNameW(dir,L"brf",0,g_logpath));
  ReliefOrder order={.bot=7,.home=1,.destination=2};
  for (unsigned i=0;i<130;i++) relief_record(&order,i%2,3);
  WIN32_FILE_ATTRIBUTE_DATA f;
  assert(GetFileAttributesExW(g_logpath,GetFileExInfoStandard,&f) && f.nFileSizeLow==0);
  assert(relief_pending==128 && relief_dropped==2);
  relief_flush(); assert(!relief_pending && !relief_dropped);
  assert(GetFileAttributesExW(g_logpath,GetFileExInfoStandard,&f) && f.nFileSizeLow>0);
  DeleteFileW(g_logpath); g_logpath[0]=0;
}
static void case_support(void) {
  WCHAR dir[MAX_PATH]; GetTempPathW(MAX_PATH,dir);
  assert(GetTempFileNameW(dir,L"bsu",0,g_tweakpath));
  g_npatch=2; memset(g_patches,0,2*sizeof(*g_patches));
  g_patches[0].rva=0x227804; g_patches[0].len=4;
  g_patches[1].rva=0x11f00b; g_patches[1].len=3;
  memcpy(g_patches[1].expect,"\x83\xf8\x0f",3); memcpy(g_patches[1].repl,"\x83\xf8\x28",3);
  assert(WritePrivateProfileStringW(L"support",L"radius_m",L"23.5",g_tweakpath));
  assert(WritePrivateProfileStringW(L"support",L"ammo_threshold",L"100",g_tweakpath)); configure_runtime_tuning();
  float value; memcpy(&value,g_patches[0].repl,4);
  assert(value==23.5f && g_patches[1].repl[2]==100);
  g_patches[1].expect[2]=16;
  assert(WritePrivateProfileStringW(L"support",L"ammo_threshold",L"5",g_tweakpath)); configure_runtime_tuning();
  assert(g_patches[1].repl[2]==100);
  DeleteFileW(g_tweakpath);
}
static TimerPeriod real_end;
static unsigned ended;
static UINT WINAPI counted_end(UINT ms) { assert(ms==1); ++ended; return real_end(ms); }
static void case_timer(void) {
  schedule_background=request_timer=false;
  start_background_scheduling(NULL); assert(!end_period);
  request_timer=true; start_background_scheduling(NULL);
  assert(end_period); real_end=end_period; end_period=counted_end;
  DllMain(NULL,DLL_PROCESS_DETACH,NULL); assert(ended==1);
}
int main(void) {
  case_cpu_sets(); case_tick_and_relief(); case_support();
  case_timer();
  assert(topology_mode(L" All ; player choice")==TOPO_ALL);
  assert(topology_mode(L"force # prior preference")==TOPO_FORCE);
  assert(topology_mode(L"alligator")==TOPO_AUTO);
  case_mortar();
  setvbuf(stdout, NULL, _IONBF, 0);
  case_x3d();
  case_symmetric();
  case_intel_hybrid();
  case_too_few();
  case_restricted();
  case_all();
  puts("TOPOLOGY UNIT OK (6/6)");
  return 0;
}
