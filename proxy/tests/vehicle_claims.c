/* gcc -O2 -Iproxy proxy/tests/vehicle_claims.c proxy/tests/gameplay_frame.S proxy/repair.S -o claims.exe
   claims.exe supported-unpacked-rva-image.bin */
#include "proxy.c"
#include <assert.h>

#define FIELD(t,p,off) (*(t *)((BYTE *)(p)+(off)))
enum { AX,CX,DX,R8,R9,R10,R11,SI,DI,BP,R12,R13,R14,R15,BX };
Addr frame_gpr[15],frame_entry,frame_roster,frame_manager,claim_fixture_site;
float frame_xmm[16];
BYTE frame_branch,claim_fixture_stack[0x1a0];
extern void run_game_frame(void),claim_fixture_start(void),claim_fixture_yes(void),claim_fixture_no(void);

/* Supply the original stock stack locals in addition to gameplay_frame.S's
   register inputs. Keep its own nonvolatile/XMM saves outside this frame. */
__asm__(
  "claim_fixture_start:\n subq $0x200,%rsp\n movq %rdi,0x1b0(%rsp)\n"
  "movq %rsi,0x1b8(%rsp)\n movq %rcx,0x1c0(%rsp)\n leaq claim_fixture_stack(%rip),%rsi\n"
  "movq %rsp,%rdi\n movl $52,%ecx\n rep movsq\n movq 0x1b0(%rsp),%rdi\n"
  "movq 0x1b8(%rsp),%rsi\n movq 0x1c0(%rsp),%rcx\n jmp *claim_fixture_site(%rip)\n"
  "claim_fixture_yes:\n addq $0x200,%rsp\n jmp frame_yes\n"
  "claim_fixture_no:\n addq $0x200,%rsp\n jmp frame_no\n");

static BYTE player[0x1e00],human[0x1e00],entity[0x200],asset[0x200],seat_rows[2][0x100];
static Addr seats[2]={(Addr)seat_rows[0],(Addr)seat_rows[1]},who_entered;
static unsigned entered_seat,enters;
static const char a7v[]="Gameplay/Vehicles/GER_A7V/GER_A7V";

static void jump(Addr at,Addr dest) {
  memcpy((void *)at,"\xff\x25\0\0\0\0",6);
  memcpy((void *)(at+6),&dest,8);
  assert(FlushInstructionCache(GetCurrentProcess(),(void *)at,14));
}

static BYTE enter(Addr player_arg,Addr hull,unsigned seat) {
  assert(hull==(Addr)entity && seat<2);
  ++enters; who_entered=player_arg; entered_seat=seat;
  FIELD(Addr,seats[seat],0xa8)=player_arg;
  FIELD(Addr,player_arg,0x1d38)=hull;
  FIELD(unsigned,player_arg,0x1d30)=seat;
  return 1;
}

static void load_image(const char *file) {
  repair_mod=(Addr)VirtualAlloc(NULL,0xf00000,MEM_RESERVE|MEM_COMMIT,PAGE_EXECUTE_READWRITE);
  spot_game=(Addr)VirtualAlloc(NULL,0xd50000,MEM_RESERVE|MEM_COMMIT,PAGE_EXECUTE_READWRITE);
  assert(repair_mod && spot_game);
  FILE *f=fopen(file,"rb");
  assert(f && fread((void *)repair_mod,1,0x300000,f)==0x300000);
  fclose(f);
  FIELD(Addr,repair_mod,0xeca360)=spot_game;
  FIELD(Addr,repair_mod,0xbadbe8)=(Addr)entity;
  FIELD(unsigned,repair_mod,MOD_GENERATION)=1;
  FIELD(unsigned,repair_mod,0xbadc18)=255;
  FIELD(Addr,repair_mod,0xbb1c00+254*8)=(Addr)player;
  FIELD(Addr,player,0x38)=UINT64_C(0x42463144000000ff);
  FIELD(Addr,human,0x38)=12345;
  FIELD(unsigned,player,0x1c34)=FIELD(unsigned,human,0x1c34)=1;
  FIELD(Addr,entity,0x1c0)=(Addr)seats;
  FIELD(Addr,entity,0x30)=(Addr)asset;
  FIELD(Addr,asset,0x1d8)=(Addr)a7v;
  jump(spot_game+0xd461d0,(Addr)enter);
  assert(gameplay_install(repair_mod,1,claim_hooks,CLAIM_NHOOK,"vehicle_claims_fixture"));
  claim_active=true;
  for (unsigned i=0;i<CLAIM_NHOOK;++i) {
    jump(repair_mod+claim_hooks[i].continuation[0],(Addr)claim_fixture_yes);
    if (claim_hooks[i].continuation[1]) jump(repair_mod+claim_hooks[i].continuation[1],(Addr)claim_fixture_no);
  }
}

static void setup(unsigned index) {
  memset(frame_gpr,0,sizeof(frame_gpr));
  memset(claim_fixture_stack,0,sizeof(claim_fixture_stack));
  frame_entry=(Addr)claim_fixture_start;
  claim_fixture_site=repair_mod+claim_hooks[index].rva;
  frame_branch=2;
}

static void check_config(void) {
  WCHAR dir[MAX_PATH];
  assert(GetTempPathW(MAX_PATH,dir) && GetTempFileNameW(dir,L"vcl",0,g_tweakpath));
  assert(claim_config() && claim_percent[CLAIM_HEAVY]==50 && claim_percent[CLAIM_HORSE]==100);
  assert(WritePrivateProfileStringW(L"VEHICLE_CLAIMS",L"HEAVY_TANK",L"0 ; reserved for player",g_tweakpath));
  assert(WritePrivateProfileStringW(L"vehicle_claims",L"torpedo_boat",L"37",g_tweakpath));
  assert(WritePrivateProfileStringW(L"vehicle_claims",L"landship",L"101",g_tweakpath));
  assert(claim_config() && !claim_percent[CLAIM_HEAVY] && claim_percent[CLAIM_TORPEDO_BOAT]==37 &&
         claim_percent[CLAIM_LANDSHIP]==50);
  assert(WritePrivateProfileStringW(L"vehicle_claims",L"heavy_tank",L"' 100 ' # all original claims",g_tweakpath));
  assert(claim_setting(L"heavy_tank",50)==100);
  assert(WritePrivateProfileStringW(L"vehicle_claims",L"heavy_tank",L"-1",g_tweakpath));
  assert(claim_setting(L"heavy_tank",50)==50);
  assert(WritePrivateProfileStringW(L"vehicle_claims",L"heavy_tank",L"0xyz",g_tweakpath));
  assert(claim_setting(L"heavy_tank",50)==50);
  for (unsigned i=1;i<CLAIM_KINDS;++i)
    assert(WritePrivateProfileStringW(L"vehicle_claims",claim_types[i].key,L"100",g_tweakpath));
  assert(!claim_config() && DeleteFileW(g_tweakpath));
}

static void check_ranks(void) {
  for (unsigned p=0;p<=100;++p) {
    unsigned allowed=0;
    for (unsigned i=0;i<100;++i) {
      unsigned r=claim_rank(7,p,1,ARMOR_POOL,1+i,0);
      assert(r==claim_rank(7,p,1,ARMOR_POOL,1+i,0));
      allowed+=r<=p;
    }
    assert(allowed==p);
  }
  assert(claim_rank(7,1,1,ARMOR_POOL,5,0)==100 && claim_rank(7,1,1,ARMOR_POOL,9,0)<=50);
  assert(claim_rank(7,1,2,ARMOR_POOL,9,0)==100 && claim_rank(7,1,1,AIR_POOL,9,0)==100);
  assert(claim_rank(7,2,1,ARMOR_POOL,9,0)==100 && claim_rank(8,2,1,ARMOR_POOL,9,0)==100);
  for (unsigned i=1;i<=CLAIM_CAPACITY+64;++i) claim_rank(8,2,1,ARMOR_POOL,i,20);
  unsigned overflow=claim_rank(8,2,1,ARMOR_POOL,8000,1);
  assert(overflow==claim_rank(8,2,1,ARMOR_POOL,8000,1) && claim_rank(8,2,1,ARMOR_POOL,9,0)==100);
}

static void check_models(void) {
  const char *const models[CLAIM_KINDS]={
    "",a7v,"GBR_MarkV","FRA_RenaultFT-17","FRA_Saint-Chamond","GBR_PierceArrowAALorry","RU_PutilovGarford",
    "GBR_RollsRoyceArmoredCar","USA_HarleyDavidsson18J","USA_DodgeScoutCar","GBR_SopwithCamel",
    "GBR_Bristol_F2B","GER_GothaGIV","RU_IlyaMuromets","ITA_MAS","GBR_Y_Lighter","HMS_Lance","AstraTorresAirship",
    "GER_Zeppelin_L30","Horse","GBR_VickersHMG","GBR_QF1","GER_FK_96"
  };
  for (unsigned i=1;i<CLAIM_KINDS;++i) {
    char path[192];
    if (i==CLAIM_HEAVY) strcpy(path,a7v);
    else snprintf(path,sizeof(path),"Gameplay/Vehicles/%s/%s",models[i],models[i]);
    assert(claim_hull_kind(path)==(enum ClaimKind)i);
    if (claim_types[i].deploy) assert(claim_deploy_kind(claim_types[i].deploy)==(enum ClaimKind)i);
  }
  assert(claim_hull_kind("Xpack1/Gameplay/Vehicles/GBR_BL9/GBR_BL9")==CLAIM_GUN);
  assert(claim_hull_kind("Gameplay/Gadgets/Support/Mortar/Mortar_Deployed_HE")==CLAIM_UNKNOWN);
  assert(claim_hull_kind("Gameplay/Vehicles/GER_A7V/GER_A7V_Wreck")==CLAIM_UNKNOWN);
  assert(claim_hull_kind("Gameplay/Vehicles/Unknown/Unmatched")==CLAIM_UNKNOWN);
}

static const char *tank(const ClaimDeployRow *row,const char *const *keys,unsigned count) {
  setup(0);
  frame_gpr[CX]=(Addr)keys; frame_gpr[DX]=count; frame_gpr[R8]=254; frame_gpr[BX]=(Addr)row;
  run_game_frame(); assert(frame_branch==1);
  return (const char *)frame_gpr[AX];
}

static void check_deploy(void) {
  ClaimDeployRow a={.point=0xaa,.team=1}, b={.point=0xbb,.team=1};
  const char *armor[]={"landship","heavytank","assaulttruck"}, *truck[]={"assaulttruck"};
  claim_percent[CLAIM_HEAVY]=claim_percent[CLAIM_LANDSHIP]=50;
  for (unsigned i=0;i<100;++i) assert(!tank(&a,armor,3));
  assert(tank(&b,armor,3)==armor[0] && tank(&a,truck,1)==truck[0]);
  claim_percent[CLAIM_LANDSHIP]=0; claim_percent[CLAIM_HEAVY]=100;
  assert(tank(&a,armor,3)==armor[1]);
  for (unsigned i=1;i<=3;++i) {
    const char *key=i==1?"horse":i==2?"scoutplane":"destroyer";
    enum ClaimKind kind=claim_deploy_kind(key);
    for (unsigned allowed=0;allowed<=1;++allowed) {
      setup(i); claim_percent[kind]=allowed*100;
      frame_gpr[BX]=i==1?(Addr)&a:(Addr)key; frame_gpr[R14]=(Addr)&a; frame_gpr[R15]=(Addr)key;
      frame_gpr[R12]=254; frame_gpr[R13]=254; frame_gpr[SI]=(Addr)key;
      FIELD(unsigned,claim_fixture_stack,0x34)=254;
      run_game_frame(); assert(frame_branch==allowed);
    }
  }
  claim_percent[CLAIM_HEAVY]=0;
  FIELD(Addr,repair_mod,0xbb1c00+254*8)=(Addr)human;
  assert(tank(&a,armor,3)==armor[0]);
  FIELD(Addr,repair_mod,0xbb1c00+254*8)=(Addr)player;
}

static void check_hull_seats(void) {
  for (unsigned i=4;i<=6;++i) for (unsigned seat=0;seat<2;++seat) for (unsigned occupied=0;occupied<2;++occupied) {
    setup(i);
    CrewSnapshot *v=(CrewSnapshot *)(claim_fixture_stack+(i==6?0x30:0x50));
    *v=(CrewSnapshot){.entity=(Addr)entity,.seats=(Addr)seats,.count=2,.team=1};
    strcpy(v->model,a7v);
    Addr current=occupied ? (Addr)human : 0;
    frame_gpr[CX]=(Addr)&current; frame_gpr[DI]=i==6?254:seat; frame_gpr[BX]=seat; frame_gpr[R12]=254;
    run_game_frame();
    assert(frame_branch==1 && frame_gpr[AX]==(current ? current : seat ? 0 : UINTPTR_MAX));
  }
  for (unsigned i=7;i<CLAIM_NHOOK;++i) for (unsigned local=0;local<2;++local) for (unsigned seat=0;seat<2;++seat) {
    setup(i);
    Addr actor=local ? (Addr)human : (Addr)player;
    unsigned before=enters;
    frame_gpr[CX]=frame_gpr[R15]=actor; frame_gpr[DX]=(Addr)entity; frame_gpr[R8]=frame_gpr[R14]=seat;
    run_game_frame();
    assert(frame_branch==1 && (BYTE)frame_gpr[AX]==(local || seat));
    if (local || seat) assert(enters==before+1 && who_entered==actor && entered_seat==seat);
    else assert(enters==before);
  }
  claim_percent[CLAIM_HEAVY]=100; assert(claim_enter((Addr)player,(Addr)entity,0));
}

static void check_refresh(void) {
  BYTE point[0x340]={0};
  Addr reserved=0;
  ++FIELD(unsigned,repair_mod,MOD_GENERATION);
  FIELD(BYTE,point,0x2bc)=1;
  FIELD(Addr,point,0x328)=(Addr)&reserved;
  claim_percent[CLAIM_HEAVY]=50;
  assert(!claim_allowed(CLAIM_HEAVY,1,(Addr)point,0));
  for (unsigned i=1;i<20;++i) {
    observe_vehicle_claims(i*200);
    assert(!claim_allowed(CLAIM_HEAVY,1,(Addr)point,0));
  }
  reserved=(Addr)human;
  observe_vehicle_claims(4000);
  reserved=0;
  assert(claim_allowed(CLAIM_HEAVY,1,(Addr)point,0));
  FIELD(BYTE,point,0x2bc)=0;
  observe_vehicle_claims(4200);
  FIELD(BYTE,point,0x2bc)=1;
  assert(!claim_allowed(CLAIM_HEAVY,1,(Addr)point,0));

  FIELD(Addr,seats[0],0xa8)=0;
  assert(!claim_driver_allowed((Addr)player,(Addr)entity));
  FIELD(Addr,seats[1],0xa8)=(Addr)human;
  observe_vehicle_claims(4400);
  assert(!claim_driver_allowed((Addr)player,(Addr)entity));
  FIELD(Addr,seats[0],0xa8)=(Addr)human;
  observe_vehicle_claims(4600);
  FIELD(Addr,seats[0],0xa8)=0;
  assert(claim_driver_allowed((Addr)player,(Addr)entity));
}

static void check_crew_promotion(void) {
  CrewSnapshot v={.entity=(Addr)entity,.seats=(Addr)seats,.count=2,.team=1};
  strcpy(v.model,a7v);
  FIELD(Addr,seats[0],0xa8)=0;
  FIELD(Addr,seats[1],0xa8)=(Addr)player;
  FIELD(unsigned,player,0x1d30)=1;
  FIELD(Addr,player,0x1d38)=(Addr)entity;
  unsigned before=enters;
  repair_delay_ms=1500;
  claim_percent[CLAIM_HEAVY]=0;
  assert(promote_to_driver(&v,(Addr)player,1000,enter)==CREW_WAIT_DRIVER);
  assert(promote_to_driver(&v,(Addr)player,3000,enter)==CREW_WAIT_DRIVER && enters==before);
  assert(promote_to_driver(&v,(Addr)player,3900,enter)==CREW_NATIVE_EXIT && enters==before);
  claim_percent[CLAIM_HEAVY]=100;
  assert(promote_to_driver(&v,(Addr)player,4000,enter)==CREW_PROMOTED && enters==before+1 && !entered_seat);
}

int main(int argc,char **argv) {
  assert(argc==2);
  check_config();
  load_image(argv[1]);
  check_ranks();
  check_models();
  check_deploy();
  check_hull_seats();
  check_refresh();
  check_crew_promotion();
  puts("PASS 22 claim classes, stock armor selector, 11 AI call sites, refresh/team/round/overflow and passenger/human entries");
  return 0;
}
