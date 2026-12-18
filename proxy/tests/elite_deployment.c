/* gcc -O2 -Iproxy proxy/tests/elite_deployment.c proxy/repair.S -o elite.exe
   elite.exe path/to/unpacked-rva-image.bin
   Native f63c0 parses the faction graph, runs both candidate passes, submits
   the kit and weapon messages and verifies the server rows. The second native
   caller advances its own life counter. Engine services and EBX are fixtures. */
#include "proxy.c"
#include <assert.h>

#define AT(T, p, n) (*(T *)((BYTE *)(p) + (n)))

typedef struct {
  unsigned pad, count;
  Addr items[16];
} TestList;

static BYTE person[0x5000], context[0x48], kit[2][0x70], nodes[32][0x50], assets[4][0xd0];
static TestList classes = {.count = 9}, visuals[2], appearances[2], slots[2], candidates[2];
typedef struct { Addr value, reference; unsigned id, access; } DataField;
typedef struct { unsigned pad, count; DataField items[3]; } FieldList;
static FieldList base_fields, private_fields;
static BYTE private_bp[0x50], weapon_bp[0x50], soldier_data[0x50], weapon_data[0x1e0];
static BYTE soldier[0x950], health[0x28], component[0x800], weapon[0x2b0];
static Addr inventory[1], current_kit, appearance, server[12];
static unsigned builds, submits, blocked_checks, selector_calls, selected_private;
static bool refuse_all, recurse, ignore_private, wrong_private, ignore_restore, stale_primary, keep_default;
static Addr ordinary_seed;
static bool menu_run;
static unsigned menu_class, blocked_step, trace_count;
static Addr candidate_trace[600];
static BYTE menu_weapons[43][0x20];

/* Enter the original caller at CALL f63c0. The two bounded exits are reached
   only after its cached-ready store and branch on AL. */
Addr deploy_frame_entry, tick_frame_entry;
BYTE deploy_ready;
extern BYTE run_deploy_frame(Addr, unsigned, Addr), deploy_success(void), deploy_failure(void);
extern void run_tick_frame(Addr, unsigned, Addr), tick_exit(void);
__asm__(".text\n"
        "run_deploy_frame: pushq %r14\n subq $32,%rsp\n leaq deploy_ready(%rip),%r14\n jmp "
        "*deploy_frame_entry(%rip)\n"
        "deploy_success: movl $1,%eax\n jmp 1f\n deploy_failure: xorl %eax,%eax\n"
        "1: addq $32,%rsp\n popq %r14\n ret\n"
        "run_tick_frame: subq $40,%rsp\n jmp *tick_frame_entry(%rip)\n"
        "tick_exit: addq $40,%rsp\n ret\n");

static void replace(Addr at, void *fn) {
  assert(VirtualAlloc((void *)(at & ~(Addr)4095), 4096, MEM_COMMIT, PAGE_EXECUTE_READWRITE));
  memcpy((void *)at, "\xff\x25\0\0\0\0", 6);
  memcpy((void *)(at + 6), &fn, 8);
}

static Addr readptr(Addr a) {
  return *(Addr *)a;
}

static unsigned read32(Addr a) {
  return *(unsigned *)a;
}

static BYTE read8(Addr a) {
  return *(BYTE *)a;
}

static unsigned zero(void) {
  return 0;
}

static Addr empty_specializations(Addr out) {
  memset((void *)out, 0, 48);
  return out;
}

static unsigned plan(void) {
  ++selector_calls;
  return menu_class;
}

static BYTE disallowed(Addr ctx, Addr player, Addr asset, unsigned slot) {
  (void)ctx;
  assert(player == (Addr)person && !slot);
  ++blocked_checks;
  if (menu_run) {
    assert(trace_count < sizeof candidate_trace / sizeof *candidate_trace);
    candidate_trace[trace_count++] = asset;
    size_t i = (asset - (Addr)menu_weapons) / sizeof menu_weapons[0];
    assert(i < 43 && asset == (Addr)menu_weapons[i]);
    return blocked_step && i % blocked_step == 0;
  }
  assert(asset == (Addr)assets[0] || (keep_default && asset == ordinary_seed));
  return refuse_all;
}

static void dispatch(Addr player, Addr message) {
  assert(player == (Addr)person);
  unsigned hash = AT(unsigned, message, 0xc);
  if (hash == 0xf7531939) {
    ++builds;
    current_kit = AT(Addr, message, 0x48);
    assert(current_kit == (Addr)kit[0]);
    appearance = appearances[0].items[0];
    server[1] = ordinary_seed;
    if (recurse) {
      recurse = false;
      assert(!elite_build(player, 0, (Addr)context));
    }
    return;
  }
  assert(hash == 0x0d246688 && !AT(unsigned, message, 0x48));
  ++submits;
  if (!keep_default)
    server[1] = stale_primary ? (Addr)assets[1] : AT(Addr, message, 0x50);
}

static void set_blueprint(Addr player, Addr blueprint) {
  assert(player == (Addr)person);
  if (blueprint == (Addr)private_bp) {
    ++selected_private;
    if (ignore_private) return;
    if (wrong_private) blueprint=(Addr)nodes[30];
  } else {
    assert(blueprint == (Addr)nodes[4]);
    if (ignore_restore && selected_private) return;
  }
  AT(Addr, player, 0x1db0) = blueprint;
}

static void setup_companion(void) {
  AT(Addr, nodes[4], 0) = (Addr)nodes[20];
  AT(Addr, nodes[4], 0x10) = (Addr)"Gameplay/Characters/Soldiers/MpSoldier";
  AT(Addr, nodes[4], 0x28) = (Addr)nodes[21];
  AT(Addr, nodes[4], 0x40) = (Addr)nodes[22];
  AT(Addr, nodes[21], 0x10) = (Addr)base_fields.items;
  base_fields.count = 1;
  base_fields.items[0] = (DataField){.id=elite_fields[0], .reference=(Addr)private_bp};
  AT(Addr, private_bp, 0) = (Addr)nodes[20];
  AT(Addr, private_bp, 0x10) = (Addr)"BF1Bot/EliteDeploy/Sentry";
  AT(Addr, private_bp, 0x28) = (Addr)nodes[23];
  AT(Addr, private_bp, 0x40) = (Addr)soldier_data;
  AT(Addr, nodes[23], 0x10) = (Addr)private_fields.items;
  private_fields.count = 1;
  private_fields.items[0] = (DataField){.id=0x12c41e34,.reference=(Addr)assets[1]};
  AT(Addr, assets[1], 0xc8) = (Addr)weapon_bp;
  AT(Addr, weapon_bp, 0x40) = (Addr)weapon_data;
  AT(Addr, soldier, 0) = spot_game + SOLDIER_VT;
  AT(Addr, soldier, 0x28) = (Addr)soldier_data;
  AT(Addr, soldier, 0x210) = (Addr)health;
  AT(Addr, health, 0) = spot_game + SOLDIER_HP_VT;
  AT(float, health, 0x20) = 100.0f;
  AT(Addr, soldier, 0x8e0) = (Addr)component;
  AT(Addr, component, 0) = spot_game + 0x2c6c788;
  AT(Addr, component, 0x7c0) = (Addr)inventory;
  AT(Addr, component, 0x7c8) = (Addr)(inventory+1);
  inventory[0] = (Addr)weapon;
  AT(Addr, weapon, 0) = spot_game + 0x2c715e0;
  AT(Addr, weapon, 0x28) = (Addr)weapon_data;
}
static void setup_graph(void) {
  AT(Addr, context, 0x30) = (Addr)nodes[0];
  AT(Addr, nodes[0], 0x20) = (Addr)nodes[1];
  AT(Addr, nodes[1], 8) = (Addr)nodes[2];
  AT(Addr, nodes[2], 0x18) = (Addr)nodes[3];
  AT(Addr, nodes[3], 0x18) = (Addr)nodes[4];
  AT(Addr, nodes[3], 0x28) = (Addr)classes.items;
  classes.items[0] = (Addr)kit[0];
  classes.items[8] = (Addr)kit[1];
  for (unsigned i = 0; i < 2; i++) {
    unsigned n = 5 + i * 5;
    AT(Addr, kit[i], 0x30) = (Addr)nodes[n];
    AT(Addr, nodes[n], 0x10) = (Addr)visuals[i].items;
    visuals[i].count = 1;
    visuals[i].items[0] = (Addr)nodes[n + 1];
    AT(Addr, nodes[n + 1], 0x20) = (Addr)appearances[i].items;
    appearances[i].count = 1;
    appearances[i].items[0] = (Addr)assets[2 + i];
    AT(Addr, kit[i], 0x50) = (Addr)nodes[n + 2];
    AT(Addr, nodes[n + 2], 0x10) = (Addr)slots[i].items;
    slots[i].count = 1;
    slots[i].items[0] = (Addr)nodes[n + 3];
    AT(Addr, nodes[n + 3], 0x20) = (Addr)candidates[i].items;
    candidates[i].count = 1;
    candidates[i].items[0] = (Addr)assets[i];
  }
  AT(Addr, kit[1], 0x10) = (Addr) "Gameplay/Kits/GERSentry";
  AT(Addr, assets[0], 0x10) = (Addr) "Gameplay/Weapons/Standard/U_Ordinary";
  AT(Addr, assets[1], 0x10) = (Addr) "Gameplay/Weapons/FieldKits/ArmoredLMG/U_MaximMG0815";
  AT(Addr, person, 0) = spot_game + PLAYER_VT;
  AT(Addr, person, 0x38) = UINT64_C(0x4246314400000001);
  AT(unsigned, person, 0x1c34) = 1;
  AT(Addr, person, 0x2008) = (Addr)&appearance;
  AT(Addr, person, 0x2010) = (Addr)(&appearance + 1);
  AT(Addr, person, 0x2740) = (Addr)server;
  AT(Addr, person, 0x2748) = (Addr)(server + 12);
  AT(Addr, repair_mod, 0xbadbe8) = (Addr)context;
  AT(Addr, repair_mod, 0xbb1c00) = (Addr)person;
}

static void setup_module(const char *file) {
  repair_mod = p1_mod =
      (Addr)VirtualAlloc(NULL, 0xf00000, MEM_RESERVE | MEM_COMMIT, PAGE_EXECUTE_READWRITE);
  spot_game = (Addr)VirtualAlloc(NULL, 0x7000000, MEM_RESERVE, PAGE_NOACCESS);
  assert(repair_mod && spot_game);
  FILE *f = fopen(file, "rb");
  assert(f && fread((void *)repair_mod, 1, 0x300000, f) == 0x300000);
  fclose(f);
  AT(Addr, repair_mod, 0xeca360) = spot_game;
  unsigned offsets[] = {0x3497f10, 0x34a7998, 0x34aa138};
  for (unsigned i = 0; i < 3; i++) {
    Addr a = spot_game + offsets[i];
    assert(VirtualAlloc((void *)(a & ~(Addr)4095), 4096, MEM_COMMIT, PAGE_READWRITE));
    *(unsigned *)a = 0x2000;
  }
#define STUB(r, fn) replace(repair_mod + (r), (void *)(fn))
  deploy_frame_entry = repair_mod + 0x136014;
  tick_frame_entry = repair_mod + 0x12c6f5;
  STUB(0x1fe000, deploy_failure);
  STUB(0x1fe020, deploy_success);
  AT(BYTE, repair_mod, 0x136027) = 0xe9;
  AT(int, repair_mod, 0x136028) = 0x1fe000 - 0x13602c;
  AT(BYTE, repair_mod, 0x136033) = 0xe9;
  AT(int, repair_mod, 0x136034) = 0x1fe020 - 0x136038;
  STUB(0x413e0, readptr);
  STUB(0x40dd0, read32);
  STUB(0x40bd0, read8);
  STUB(0x40c50, read8);
  STUB(0x7c710, plan);
  STUB(0xb5eb0, zero);
  STUB(0xe3750, zero);
  STUB(0x7bd60, empty_specializations);
  STUB(0x148420, zero);
  STUB(0xf8cb0, zero);
  STUB(0x148770, zero);
  STUB(0xb5b30, zero);
  STUB(0xc57e0, zero);
  STUB(0x21ec00, memset);
  STUB(0x21e560, memcpy);
  STUB(0x19c068, strstr);
  replace(spot_game + 0x6364cf0, set_blueprint);
  /* Leave the original 135ca0 entry, life increment, changed-body store,
     instrumentation and epilogue intact. Bound the unrelated AI/spawn work. */
  AT(BYTE, repair_mod, 0x135d55) = 0xe9;
  AT(int, repair_mod, 0x135d56) = 0x13682f - 0x135d5a;
  AT(BYTE, repair_mod, 0x135fbf) = 0xe9;
  AT(int, repair_mod, 0x135fc0) = 0x13682f - 0x135fc4;
  STUB(0x12c7ee, tick_exit);
  replace(spot_game + 0x635c8b0, dispatch);
  replace(spot_game + 0x157ee00, disallowed);
  AT(BYTE, repair_mod, 0x151160) = 0xc3; /* __security_check_cookie preserves return value. */
  assert(gameplay_install(repair_mod, 4, loadout_hooks, LOADOUT_NHOOK, "frame_elite"));
}

static void test_elite_config(void) {
  WCHAR dir[MAX_PATH];
  assert(!elite_data_path_arg(L"\"C:\\games with -dataPath\\bf1.exe\""));
  assert(!elite_data_path_arg(L"-dataPath")); /* argv[0] is the executable */
  assert(!elite_data_path_arg(L"bf1.exe -dataPathExtra -name \"text -dataPath value\""));
  assert(!elite_data_path_arg(L"bf1.exe -note \\\"-dataPath\\\""));
  assert(elite_data_path_arg(L"bf1.exe -daTAPAth \"C:\\Mod Data\\BF1\""));
  assert(elite_data_path_arg(L"\"C:\\Games X\\bf1.exe\"\t\"-DATAPATH\" \"C:\\Mod Data\""));
  assert(elite_data_path_arg(L"bf1.exe -note \"one \\\"two\\\"\" -dataPath x"));
  assert(GetTempPathW(MAX_PATH, dir));
  assert(GetTempFileNameW(dir, L"elk", 0, g_tweakpath));
  assert(!elite_switch_enabled(L"enabled") && !elite_switch_enabled(L"player_enabled"));
  assert(WritePrivateProfileStringW(L"elite_kits", L"enabled", L"1", g_tweakpath));
  assert(
      WritePrivateProfileStringW(L"elite_kits", L"classes", L"AntiTank, Runner ; Sentry", g_tweakpath));
  assert(elite_config(elite_switch_enabled(L"enabled")) == 4 && elite_limit == 1 &&
         elite_mask == 20 && elite_cooldown == 120000);
  assert(WritePrivateProfileStringW(L"elite_kits", L"classes", L"Flamethrower # Runner", g_tweakpath));
  assert(elite_config(elite_switch_enabled(L"enabled")) == 4 && elite_mask == 2);
  assert(WritePrivateProfileStringW(L"elite_kits", L"enabled", L"0", g_tweakpath));
  assert(!elite_config(elite_switch_enabled(L"enabled")) && !elite_mask);
  assert(WritePrivateProfileStringW(L"elite_kits", L"player_enabled", L"1", g_tweakpath));
  assert(elite_switch_enabled(L"player_enabled") && !elite_config(elite_switch_enabled(L"enabled")) && !elite_mask);
  assert(DeleteFileW(g_tweakpath));
}

static HANDLE race_start;

static DWORD WINAPI contend(void *arg) {
  EliteAttempt *a = (EliteAttempt *)arg;
  elite_attempt = a;
  assert(WaitForSingleObject(race_start, 5000) == WAIT_OBJECT_0);
  assert(elite_choose(a->player, a->bot, (Addr)nodes[3], 0, 0) == 0);
  elite_attempt = NULL;
  return a->seat != NULL;
}

static void test_elite_teams(void) {
  static BYTE second[0x5000];
  memcpy(second, person, sizeof second);
  AT(Addr, second, 0x38) = UINT64_C(0x4246314400000002);
  AT(Addr, repair_mod, 0xbb1c08) = (Addr)second;
  ++AT(unsigned, repair_mod, MOD_GENERATION);
  EliteAttempt a[2] = {{.player=(Addr)person, .bot=0}, {.player=(Addr)second, .bot=1}};
  HANDLE h[2];
  race_start = CreateEventW(NULL, TRUE, FALSE, NULL);
  assert(race_start);
  for (unsigned i=0; i<2; i++) {
    h[i] = CreateThread(NULL, 0, contend, a+i, 0, NULL);
    assert(h[i]);
  }
  assert(SetEvent(race_start) && WaitForMultipleObjects(2, h, TRUE, 5000) == WAIT_OBJECT_0);
  DWORD won[2];
  for (unsigned i=0; i<2; i++) {
    assert(GetExitCodeThread(h[i], &won[i]));
    CloseHandle(h[i]);
  }
  CloseHandle(race_start);
  assert(won[0]+won[1] == 1);
  unsigned loser = won[0] ? 1 : 0;
  AT(unsigned, a[loser].player, 0x1c34) = 2;
  elite_attempt = a + loser;
  assert(!elite_choose(a[loser].player, a[loser].bot, (Addr)nodes[3], 0, 0) && a[loser].seat);
  assert(elite_seats[0][0].player && elite_seats[1][0].player);
  AT(unsigned, a[loser].player, 0x1c34) = 1;
  elite_attempt = NULL;
}

static BYTE deploy(void) {
  BYTE result = run_deploy_frame((Addr)person, 0, (Addr)context);
  assert(deploy_ready == result);
  return result;
}

static void tick(void) {
  run_tick_frame((Addr)person, 0, (Addr)context);
}

static void new_map(void) {
  ++AT(unsigned, repair_mod, MOD_GENERATION);
  AT(Addr, person, 0x1d18) = AT(Addr, repair_mod, 0xebd440) = 0;
  AT(unsigned, repair_mod, 0xebf410) = 0;
  AT(unsigned, person, 0x1c34) = 1;
  AT(Addr, person, 0x38) = UINT64_C(0x4246314400000001);
  AT(Addr, person, 0x11a8) = (Addr)kit[0];
  builds = submits = blocked_checks = selector_calls = selected_private = 0;
  refuse_all = ignore_private = wrong_private = ignore_restore = stale_primary = keep_default = false;
  ordinary_seed = 0;
  setup_companion();
}

static void test_five_resources(void) {
  static const char *const paths[] = {
    "Gameplay/Weapons/FieldKits/ArmoredLMG/U_MaximMG0815",
    "Gameplay/Weapons/FieldKits/FlameThrower/U_FlameThrower",
    "Gameplay/Weapons/FieldKits/TankGewehr/U_TankGewehr",
    "Xpack1/Gameplay/Weapons/Gadgets/Melee/SteelClub/U_RoyalClub",
    "Xpack3/Gameplay/Weapons/MartiniGrenadeLauncher/U_MartiniGrenadeLauncher"
  };
  const unsigned ports[] = {0x19a45024,0x9b760fc1,0x9f95e0c1,0x174eed0a,0x1672d733};
  char clone_name[64], kit_name[64];
  for (unsigned k=0; k<5; k++) {
    new_map();
    snprintf(clone_name,sizeof clone_name,"BF1Bot/EliteDeploy/%s",elite_names[k]);
    snprintf(kit_name,sizeof kit_name,"Gameplay/Kits/GER%s",elite_names[k]);
    AT(Addr,private_bp,0x10)=(Addr)clone_name;
    AT(Addr,kit[1],0x10)=(Addr)kit_name;
    AT(Addr,assets[1],0x10)=(Addr)paths[k];
    base_fields.items[0].id=ports[k];
    elite_mask=1u<<k;
    assert(deploy() && elite_watching[0] && elite_pending[0].kind==k && !elite_pending[0].verified);
    AT(Addr,person,0x1d18)=(Addr)soldier;
    tick();
    assert(elite_pending[0].verified && AT(unsigned,repair_mod,0xebf410)==1);
    AT(Addr,person,0x1d18)=0; tick();
  }
  elite_mask=1;
  setup_graph();
}

static BYTE menu_deploy(unsigned bot, bool registered) {
  AT(Addr,person,0x38) = registered ? UINT64_C(0x4246314400000001) + bot : 123;
  AT(Addr,repair_mod,0xbb1c00 + 8 * bot) = (Addr)person;
  trace_count = 0;
  BYTE ready = run_deploy_frame((Addr)person, bot, (Addr)context);
  assert(ready == deploy_ready);
  return ready;
}

static unsigned count_reports(const char *text) {
  FILE *file = _wfopen(g_logpath, L"rb");
  assert(file);
  char line[1024];
  unsigned count = 0;
  while (fgets(line, sizeof line, file)) if (strstr(line, text)) ++count;
  fclose(file);
  return count;
}

static void test_companion_detection(void) {
  WCHAR dir[MAX_PATH];
  assert(GetTempPathW(MAX_PATH, dir) && GetTempFileNameW(dir, L"ebx", 0, g_logpath));
  new_map();
  elite_mask = 31;
  base_fields.count = 0;
  /* As on PID 18528, every ordinary deployment succeeds with the stock carrier. */
  for (unsigned i=0; i<242; i++) assert(menu_deploy(i % 63, true));
  assert(builds == 242 && !selected_private && !elite_resources[0].status.available);
  elite_resources[0].refresh = 0;
  assert(menu_deploy(0, true));
  assert(count_reports("companion_missing_mask=31 ordinary_deployment=1 team=1 carrier_match=1 "
                       "port_mask=0 linked_mask=0 blueprint_mask=0 primary_mask=0 rule_blocked_mask=0 ready_mask=0") == 1);
  for (unsigned i=1; i<63; i++) AT(Addr,repair_mod,0xbb1c00 + 8*i) = 0;

  new_map();
  elite_mask = 1;
  base_fields.items[0].reference = 0;
  assert(deploy() && !selected_private);
  const EliteResourceStatus *stage = &elite_resources[0].status;
  assert(stage->ports == 1 && !stage->linked && !stage->blueprints);
  /* The second faction's unrelated carrier must not evict the first one. */
  elite_resolve(&elite_resources[1], 2, (Addr)nodes[22], GetTickCount64());
  assert(!elite_resources[1].status.carrier_match && stage->ports == 1);
  base_fields.items[0].reference = (Addr)private_bp;
  private_fields.count = 0;
  elite_resources[0].refresh = 0;
  assert(deploy() && !selected_private && stage->linked && stage->blueprints && !stage->primaries);
  private_fields.count = 1;
  strcpy(banned_weapons[0], "U_MaximMG0815"); weapon_count = 1;
  elite_resources[0].refresh = 0;
  assert(deploy() && !selected_private && stage->primaries && stage->rule_blocked && !stage->available);
  weapon_count = 0;
  AT(Addr,weapon_bp,0x40) = 0;
  elite_resources[0].refresh = 0;
  assert(deploy() && !selected_private && stage->primaries && !stage->rule_blocked && !stage->available);
  AT(Addr,weapon_bp,0x40) = (Addr)weapon_data;
  AT(Addr,nodes[4],0x10) = (Addr)"gameplay/characters/soldiers/mpsoldier";
  elite_resources[0].refresh = 0;
  assert(deploy() && selected_private == 1 && stage->available && !elite_pending[0].verified);
  AT(Addr,person,0x1d18) = (Addr)soldier;
  tick();
  assert(elite_pending[0].verified && count_reports("companion_ready_mask=1 team=1") == 1);
  AT(Addr,person,0x1d18) = 0; tick();
  assert(DeleteFileW(g_logpath));
  g_logpath[0] = 0;
  puts("PASS stock-only world, per-team resource discovery, streamed references, weapon rules and native spawn confirmation");
}

static void test_player_menu_candidates(void) {
  static struct { unsigned pad, count; Addr items[261]; } menu;
  static struct MenuSample { Addr primary; unsigned n; BYTE tried[76]; } baseline[2][4][86];
  const char *roles[] = {"assault","medic","support","scout"};
  char paths[38][80];
  new_map();
  elite_mask = 0; /* The player package operates independently of AI elites. */
  menu_run = true;
  for (unsigned cls=0; cls<4; cls++) classes.items[cls] = (Addr)kit[0];
  AT(Addr,nodes[8],0x20) = (Addr)menu.items;
  for (unsigned i = 0; i < 43; i++) {
    menu.items[i] = (Addr)menu_weapons[i];
    if (i < 38) {
      snprintf(paths[i], sizeof paths[i], "Gameplay/Weapons/Test/U_Support%u", i);
      AT(Addr,menu_weapons[i],0x10) = (Addr)paths[i];
    } else {
      AT(Addr,menu_weapons[i],0x10) = (Addr)elite_primary_paths[i - 38];
    }
  }
  /* GERSupport starts with a placeholder followed by the Lewis Suppressive. */
  AT(Addr,menu_weapons[0],0x10) = (Addr)"Gameplay/Weapons/Common/NoPrimaryWeapon";
  AT(Addr,menu_weapons[1],0x10) = (Addr)"Gameplay/Weapons/LMG/LewisMG/U_LewisMG_Wep_Suppression";

  /* Capture the unhooked publisher code, then compare every engine eligibility
     call and the actual gun for the same bots, with and without the player pack. */
  for (unsigned scenario = 0; scenario < 3; scenario++) {
    if (scenario == 1)
      assert(gameplay_install(repair_mod,1,player_menu_hooks,2,"frame_player_menu"));
    for (unsigned pass = 0; pass < 2; pass++) {
      blocked_step = pass ? 3 : 0;
      for (menu_class=0; menu_class<4; menu_class++) {
        AT(Addr,kit[0],0x60) = (Addr)roles[menu_class];
        menu.count = scenario == 2 && menu_class == 2 ? 43 : 38;
        for (unsigned bot=0; bot<86; bot++) {
          struct MenuSample *sample = &baseline[pass][menu_class][bot];
          assert(menu_deploy(bot,true));
          assert(trace_count && trace_count <= sizeof sample->tried);
          if (!scenario) {
            sample->primary = server[1];
            sample->n = trace_count;
          } else {
            assert(sample->primary == server[1] && sample->n == trace_count);
          }
          for (unsigned j=0; j<trace_count; j++) {
            unsigned index = (unsigned)((candidate_trace[j] - (Addr)menu_weapons) / sizeof menu_weapons[0]);
            assert(index < 38);
            if (!scenario) sample->tried[j] = (BYTE)index;
            else assert(sample->tried[j] == index);
          }
        }
      }
    }
  }
  menu_class = 2;
  AT(Addr,kit[0],0x60) = (Addr)"support";
  menu.count = 43;
  blocked_step = 0;
  /* A player/other kit continues to see every authored entry. */
  assert(menu_deploy(38,false) && server[1] == menu.items[38]);
  AT(Addr,kit[0],0x60) = (Addr)"medic";
  assert(menu_deploy(38,true) && server[1] == menu.items[38]);
  AT(Addr,kit[0],0x60) = (Addr)"support";
  menu.items[42] = menu.items[0]; /* An unrelated suffix has native semantics. */
  assert(menu_deploy(38,true) && server[1] == menu.items[38]);
  menu.items[42] = (Addr)menu_weapons[42];
  keep_default = true;
  ordinary_seed = menu.items[38];
  assert(!menu_deploy(0,true)); /* Engine kept a human-only primary on this bot. */
  assert(menu_deploy(0,false)); /* The player remains subject to the native checks. */
  menu.items[7] = ordinary_seed;
  assert(menu_deploy(0,true)); /* Already selectable in the original prefix. */
  menu.items[7] = (Addr)menu_weapons[7];
  keep_default = false;

  for (unsigned i=0; i<5; i++) menu.items[256+i] = menu.items[38+i];
  menu.count = 261;
  assert(player_menu_count((Addr)person,0,(Addr)kit[0],261)==256);
  menu.count = 43;
  elite_mask = 1;
  assert(menu_deploy(0,true) && selected_private==1 && elite_watching[0]);
  assert(server[1] == (Addr)menu_weapons[1]); /* Native skips the placeholder before the private spawn. */
  AT(Addr,person,0x1d18)=(Addr)soldier; tick();
  assert(elite_pending[0].verified);
  AT(Addr,person,0x1d18)=0; tick();
  for (unsigned i = 0; i < 86; i++) AT(Addr,repair_mod,0xbb1c00 + 8 * i) = 0;
  AT(Addr,kit[0],0x60) = 0;
  for (unsigned cls=1; cls<4; cls++) classes.items[cls] = 0;
  menu_run = false;
  menu_class = 0;
  elite_mask = 1;
  setup_graph();
  puts("PASS unhooked/hooked candidate sequences for 86 bots, four ordinary classes, stock and expanded "
       "menus, engine vetoes, human-only options and independently enabled AI elites");
}

int main(int argc, char **argv) {
  assert(argc == 2);
  setup_module(argv[1]);
  setup_graph();
  test_elite_config();
  elite_mask=1; elite_limit=1; elite_cooldown=120000;
  test_five_resources();
  test_player_menu_candidates();
  test_companion_detection();

  /* MP18 Trench is GERAssault's stock default. The same kit offers MP18 Burst. */
  new_map();
  keep_default=true;
  ordinary_seed=(Addr)nodes[17];
  AT(Addr,assets[0],0x10)=(Addr)"Gameplay/Weapons/SMG/MP18/U_MP18_Wep_Burst";
  AT(Addr,ordinary_seed,0x10)=(Addr)"Gameplay/Weapons/SMG/MP18/U_MP18_Wep_Trench";
  candidates[0].items[1]=ordinary_seed;
  candidates[0].count=2;
  elite_mask=0;
  assert(deploy() && server[1]==ordinary_seed && !selected_private);
  assert(AT(Addr,repair_mod,0xeb5540)!=(Addr)ordinary_seed);
  elite_mask=1;
  assert(deploy() && server[1]==ordinary_seed && !selected_private && !elite_watching[0]);
  AT(Addr,ordinary_seed,0x10)=(Addr)"Gameplay/Weapons/Common/NoPrimaryWeapon";
  assert(!deploy() && !selected_private && !elite_watching[0]);
  candidates[0].count=1;

  new_map();
  recurse = true;
  assert(deploy() && builds==1 && selector_calls==1 && submits==1 && blocked_checks);
  assert(current_kit==(Addr)kit[0] && server[1]==(Addr)assets[0] && selected_private==1);
  assert(elite_watching[0] && !elite_pending[0].verified && AT(Addr, person, 0x1db0)==(Addr)private_bp);
  tick();
  assert(!elite_pending[0].verified); /* A selected blueprint alone does not confirm a grant. */
  AT(Addr, person, 0x1d18) = (Addr)soldier;
  appearance = (Addr)assets[3];
  AT(Addr, person, 0x11a8) = (Addr)kit[1];
  tick();
  assert(elite_pending[0].verified && elite_pending[0].body==(Addr)soldier);
  AT(Addr, person, 0x1d18) = 0; tick();
  assert(!elite_watching[0] && !elite_seats[0][0].player);
  stale_primary=true;
  assert(!deploy() && !elite_watching[0]); /* A cooldown spawn must clear the previous hero gun. */
  stale_primary=false; classes.items[1]=(Addr)kit[0];
  assert(deploy() && !elite_watching[0] && AT(Addr, person, 0x1db0)==(Addr)nodes[4]);

  for (unsigned bad=0; bad<9; bad++) {
    new_map();
    if (bad==0) base_fields.count=0;
    if (bad==1) { base_fields.items[1]=base_fields.items[0]; base_fields.count=2; }
    if (bad==2) AT(Addr, private_bp, 0)=(Addr)person;
    if (bad==3) AT(Addr, private_bp, 0x10)=(Addr)"BF1Bot/EliteDeploy/Runner";
    if (bad==4) private_fields.count=0;
    if (bad==5) { private_fields.items[1]=private_fields.items[0]; private_fields.count=2; }
    if (bad==6) { strcpy(banned_weapons[0],"U_MaximMG0815"); weapon_count=1; }
    if (bad==7) base_fields.items[0].access=1;
    if (bad==8) private_fields.items[0].access=2;
    assert(deploy() && builds==1 && !selected_private && !elite_watching[0]);
    assert(!elite_seats[0][0].player && AT(Addr,person,0x1db0)==(Addr)nodes[4]);
    weapon_count=0;
  }

  new_map(); ignore_private=true;
  assert(deploy() && selected_private==1 && !elite_watching[0] && !elite_seats[0][0].player);
  assert(AT(Addr,person,0x1db0)==(Addr)nodes[4] && current_kit==(Addr)kit[0]);

  new_map(); wrong_private=true;
  assert(deploy() && !elite_watching[0] && AT(Addr,person,0x1db0)==(Addr)nodes[4]);
  new_map(); wrong_private=ignore_restore=true;
  assert(!deploy() && !elite_watching[0] && AT(Addr,person,0x1db0)==(Addr)nodes[30]);
  assert(!deploy() && !elite_watching[0]); /* The stale blueprint is still on the player. */
  ignore_restore=false;
  assert(deploy() && !elite_watching[0] && AT(Addr,person,0x1db0)==(Addr)nodes[4]);

  new_map(); base_fields.count=0;
  assert(deploy() && !elite_watching[0] && !elite_resources[0].status.ports);
  base_fields.count=1;
  elite_resources[0].refresh=0;
  assert(deploy() && selected_private==1 && elite_watching[0]);

  new_map(); refuse_all=true;
  assert(!deploy() && !selected_private && !elite_watching[0] && !elite_seats[0][0].player);
  classes.items[1] = (Addr)kit[0];
  ordinary_seed=(Addr)assets[0];
  assert(deploy() && elite_watching[0]); /* Stock builder accepted its actual ordinary default. */

  new_map(); stale_primary=true;
  assert(!deploy() && !selected_private && !elite_watching[0]);
  new_map(); assert(deploy());
  elite_pending[0].deadline=0;
  tick();
  assert(!elite_watching[0] && AT(Addr,person,0x1db0)==(Addr)nodes[4]);

  for (unsigned bad=0; bad<5; bad++) {
    new_map(); assert(deploy());
    if (bad==0) AT(Addr,weapon,0x28)=(Addr)nodes[22];
    if (bad==1) AT(Addr,soldier,0x28)=(Addr)nodes[22];
    if (bad==2) AT(Addr,component,0x7c8)=(Addr)inventory;
    if (bad==3) AT(float,health,0x20)=0.0f;
    if (bad==4) AT(Addr,weapon,0)=spot_game+SOLDIER_VT;
    AT(Addr,person,0x1d18)=(Addr)soldier;
    tick();
    assert(elite_watching[0] && !elite_pending[0].verified);
    elite_pending[0].deadline=0; tick();
    assert(elite_watching[0] && elite_pending[0].expired && !elite_pending[0].verified);
    assert(elite_seats[0][0].player && AT(Addr,person,0x1db0)==(Addr)nodes[4]);
    AT(Addr,person,0x1d18)=0; tick();
    assert(!elite_watching[0] && !elite_seats[0][0].player);
  }
  new_map(); assert(deploy());
  AT(Addr,person,0x38)=123;
  tick();
  assert(!elite_watching[0] && selected_private==1); /* No writes through a reused human identity. */
  assert(deploy() && builds==2 && selected_private==1 && AT(Addr,person,0x1db0)==(Addr)nodes[4]);
  new_map(); assert(deploy()); ++AT(unsigned, repair_mod, MOD_GENERATION); tick();
  assert(!elite_watching[0] && selected_private==1);

  new_map(); test_elite_teams();
  puts("PASS native ordinary loadout, private blueprint contract, delayed server weapon readback, "
       "rejected selections, missing resources, limits, retries, humans and map changes");
}
