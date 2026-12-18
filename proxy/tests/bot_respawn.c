/* gcc -O2 -Iproxy proxy/tests/bot_respawn.c proxy/tests/gameplay_frame.S proxy/repair.S */
#include <windows.h>
static ULONGLONG now_ms;
static ULONGLONG test_millis(void) { return now_ms; }
#define GetTickCount64 test_millis
#include "proxy.c"
#include <assert.h>

Addr frame_gpr[15], frame_entry, frame_roster, frame_manager;
float frame_xmm[16];
BYTE frame_branch;
extern void run_game_frame(void), frame_yes(void), frame_no(void);
enum { AX,CX,DX,R8,R9,R10,R11,SI,DI,BP,R12,R13,R14,R15,BX };

static BYTE players[2][0x1e00], bodies[2][0x230], health[2][0x30];
static BYTE native_result;
static unsigned permission_calls, stock_logs;
static const Addr controller=0x70500;
#define FIELD(type,base,offset) (*(type *)((BYTE *)(base)+(offset)))

static BYTE native_permission(Addr service, Addr player) {
  assert(service==controller && (player==(Addr)players[0] || player==(Addr)players[1]));
  ++permission_calls;
  return native_result;
}
static float read_hp(Addr at) { return FIELD(float,at,0); }
static void original_log(const char *fmt, ...) { assert(fmt); ++stock_logs; }
static void stub(Addr at, Addr target) {
  memcpy((void *)at,"\xff\x25\0\0\0\0",6);
  memcpy((void *)(at+6),&target,sizeof(target));
}

/* Stock v0.3 instructions at each narrow call, independently of the installer's
   table. The permission JZ leads to the stock defer branch after the hook. */
static const struct { unsigned at; BYTE bytes[11]; size_t n; } stock[]={
  {0x13225b,{0xe8,0xf0,0xeb,0xf0,0xff},5}, {0x6af0c,{0xe8,0xcf,0xa8,0x05,0x00},5},
  {0x134533,{0xe8,0xa8,0x12,0xf9,0xff},5},
  {0x135d48,{0xe8,0x93,0xfa,0xf8,0xff},5}, {0x149c1a,{0xe8,0xc1,0xbb,0xf7,0xff},5},
  {0x46514,{0xe8,0xc7,0xf2,0x07,0x00},5}, {0x59b24,{0xe8,0xb7,0xbc,0x06,0x00},5},
  {0x136160,{0x41,0xff,0xd0,0x84,0xc0,0x0f,0x84,0x7f,0x06,0x00,0x00},11}
};

static void setup(const char *image) {
  p1_mod=(Addr)VirtualAlloc(NULL,0x1000000,MEM_RESERVE|MEM_COMMIT,PAGE_EXECUTE_READWRITE);
  spot_game=(Addr)VirtualAlloc(NULL,SERVER_WORLD+0x1000,MEM_RESERVE|MEM_COMMIT,PAGE_READWRITE);
  assert(p1_mod && spot_game);
  FIELD(Addr,spot_game,SERVER_WORLD)=0x170000;
  FIELD(unsigned,p1_mod,MOD_GENERATION)=24;
  FIELD(unsigned,p1_mod,0xbadc18)=2;
  for (unsigned i=0;i<2;++i) {
    FIELD(Addr,p1_mod,0xbb1c00+8*i)=(Addr)players[i];
    FIELD(Addr,players[i],0)=spot_game+PLAYER_VT;
    FIELD(Addr,players[i],0x38)=UINT64_C(0x4246314400000001)+i;
    FIELD(unsigned,players[i],0x1c34)=i+1;
    FIELD(Addr,bodies[i],0)=spot_game+SOLDIER_VT;
    FIELD(Addr,bodies[i],0x210)=(Addr)health[i];
    FIELD(Addr,health[i],0)=spot_game+SOLDIER_HP_VT;
    FIELD(float,health[i],0x20)=100;
  }
  FILE *source=image ? fopen(image,"rb") : NULL;
  assert(!image || source);
  for (unsigned i=0;i<sizeof(stock)/sizeof(*stock);++i) {
    BYTE *site=(BYTE *)(p1_mod+stock[i].at);
    if (source) {
      assert(!fseek(source,stock[i].at,SEEK_SET));
      assert(fread(site,1,stock[i].n,source)==stock[i].n);
      assert(!memcmp(site,stock[i].bytes,stock[i].n));
    } else memcpy(site,stock[i].bytes,stock[i].n);
  }
  if (source) fclose(source);
  stub(p1_mod+0x40e50,(Addr)read_hp);
  stub(p1_mod+0xc57e0,(Addr)original_log);
  stub(p1_mod+0x132260,(Addr)frame_yes);
  stub(p1_mod+0x13616b,(Addr)frame_yes);
  stub(p1_mod+0x1367ea,(Addr)frame_no);
  assert(gameplay_install(p1_mod,1,bot_respawn_hooks,BOT_RESPAWN_NHOOK,"bot_respawn"));
}
static void phase(unsigned value) { respawn_round_phase("phase",0x55000,24,value,0,1,20.0); }
static void spawn_life(unsigned i, unsigned life) {
  FIELD(unsigned,p1_mod,0xebf410+4*i)=life;
  FIELD(Addr,players[i],0x1d18)=(Addr)bodies[i];
  FIELD(float,health[i],0x20)=100;
  respawn_body_change("body",i,(Addr)bodies[i],life,SOLDIER_VT);
  FIELD(Addr,p1_mod,0xebd440+8*i)=(Addr)bodies[i];
}
static void sample(unsigned i, float hp) {
  FIELD(float,health[i],0x20)=hp;
  frame_gpr[CX]=(Addr)health[i]+0x20;
  frame_gpr[SI]=i; frame_gpr[R12]=(Addr)players[i]; frame_gpr[R15]=(Addr)bodies[i];
  frame_entry=p1_mod+0x13225b;
  run_game_frame();
  assert(frame_branch==1 && frame_xmm[0]==hp);
}
static void detach(unsigned i) {
  FIELD(Addr,players[i],0x1d18)=0;
  respawn_body_change("body",i,0,FIELD(unsigned,p1_mod,0xebf410+4*i),0);
  FIELD(Addr,p1_mod,0xebd440+8*i)=0;
}
static bool allowed(unsigned i, BYTE result, ULONGLONG ms) {
  native_result=result; now_ms=ms;
  frame_gpr[CX]=controller; frame_gpr[DX]=(Addr)players[i]; frame_gpr[R8]=(Addr)native_permission;
  frame_gpr[DI]=i; frame_entry=p1_mod+0x136160;
  unsigned calls=permission_calls;
  run_game_frame();
  assert(permission_calls==calls+1);
  if(frame_branch) assert((BYTE)frame_gpr[AX]==result);
  return frame_branch!=0;
}
static void death(unsigned i, unsigned life) {
  spawn_life(i,life); sample(i,0); detach(i);
}
static void settings(void) {
  WCHAR dir[MAX_PATH],path[MAX_PATH];
  assert(GetTempPathW(MAX_PATH,dir) && GetTempFileNameW(dir,L"bt1",0,path));
  static const struct { const WCHAR *text; unsigned ms; } cases[]={
    {L"0",0},{L"3",3000},{L"7 ; note",7000},{L"\"  +7  \" # note",7000},
    {L"'08' ; text",8000},{L"7_0",0},{L"0x0A",0},{L"86400",86400000},{L"86401",0},{L"-1",0},
    {L"2.5",0},{L"15x",0},{L"nan",0},{L"9999999999999999999999",0}
  };
  assert(!respawn_extra_millis(path));
  for(unsigned i=0;i<sizeof(cases)/sizeof(*cases);++i) {
    assert(WritePrivateProfileStringW(L"ReSpAwN",L"BoT_ExTrA_SeConDs",cases[i].text,path));
    assert(respawn_extra_millis(path)==cases[i].ms);
  }
  assert(DeleteFileW(path));
}
int main(int argc, char **argv) {
  setup(argc>1 ? argv[1] : NULL);
  settings();
  phase(0); bot_extra_ms=3000;
  assert(allowed(0,7,0));                                     /* first deployment */
  death(0,1);
  assert(!allowed(0,0,1000) && !allowed(0,0,9000));           /* engine's own wait */
  assert(!allowed(0,7,10000) && allowed(1,7,10000));           /* separate bot */
  phase(0);
  assert(!allowed(0,7,12999) && !allowed(0,0,13000));
  assert(allowed(0,7,13001) && allowed(0,7,14000));           /* original re-checks */
  spawn_life(0,2); sample(0,0); sample(0,100); detach(0);
  assert(allowed(0,7,15000));                                /* revived, no death */
  spawn_life(0,2); sample(0,0);
  respawn_revive("revive",0,2,(Addr)bodies[0],1,1,0x2cc86c0,100);
  FIELD(Addr,bodies[0],0x210)=0; detach(0);
  assert(allowed(0,7,15001));                                /* revive and remove before next HP update */
  FIELD(Addr,bodies[0],0x210)=(Addr)health[0];
  death(0,3); phase(1); phase(0);
  assert(allowed(0,7,16000));                                /* same world, next round */
  spawn_life(0,4); sample(0,0); phase(1); detach(0);
  assert(allowed(0,7,17000));                                /* corpse stripped after phase change */
  death(0,5); respawn_created("created",0,1,1,528);
  assert(allowed(0,7,18000));                                /* replaced roster slot */
  death(0,6); FIELD(unsigned,p1_mod,MOD_GENERATION)++;
  assert(allowed(0,7,19000));                                /* level changed */
  death(0,7); FIELD(Addr,spot_game,SERVER_WORLD)++;
  assert(allowed(0,7,20000));                                /* new server world */
  death(0,8); FIELD(Addr,players[0],0x38)=99;
  assert(allowed(0,7,21000));                                /* human can never inherit bot slot */
  FIELD(Addr,players[0],0x38)=UINT64_C(0x4246314400000001);
  spawn_life(0,9); respawn_kill("kill",-1,0,(Addr)bodies[0]);
  FIELD(Addr,bodies[0],0x210)=0; detach(0);                   /* instantaneous removal of health module */
  bot_extra_ms=86400000;
  assert(!allowed(0,7,50000) && !allowed(0,7,86449999) && allowed(0,7,86450000));
  spawn_life(0,10); detach(0);                                /* missing proof of death */
  assert(allowed(0,7,90000000));
  FIELD(Addr,bodies[0],0x210)=(Addr)health[0];
  bot_extra_ms=0; death(0,11);
  assert(allowed(0,7,90000001) && !allowed(0,0,90000001));    /* zero adds no block */
  /* The last supported bot uses index 253 and one-based identity suffix 254. */
  unsigned last=RESPAWN_BOT_LIMIT-1;
  FIELD(Addr,p1_mod,0xbb1c00+8*last)=(Addr)players[0];
  FIELD(unsigned,p1_mod,0xbadc18)=RESPAWN_BOT_LIMIT;
  FIELD(Addr,players[0],0x38)=UINT64_C(0x4246314400000001)+last;
  FIELD(Addr,players[0],0x1d18)=(Addr)bodies[0];
  FIELD(unsigned,p1_mod,0xebf410+4*last)=12;
  respawn_body_change("body",last,(Addr)bodies[0],12,SOLDIER_VT);
  FIELD(Addr,p1_mod,0xebd440+8*last)=(Addr)bodies[0];
  FIELD(Addr,players[0],0x1d18)=0; FIELD(float,health[0],0x20)=0;
  respawn_body_change("body",last,0,12,0);
  native_result=1; bot_extra_ms=1000;
  assert(!respawn_permission(controller,(Addr)players[0],native_permission,last));
  assert(respawn_permission(controller,(Addr)players[0],native_permission,last+1));
  now_ms+=bot_extra_ms;
  assert(respawn_permission(controller,(Addr)players[0],native_permission,last));
  assert(stock_logs>0);
  puts("bot respawn native permission, lifecycle and INI checks passed");
  return 0;
}
