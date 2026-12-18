/* gcc -O2 -Iproxy proxy/tests/respawn_observer.c proxy/tests/gameplay_frame.S proxy/repair.S -o observer.exe
   observer.exe path/to/unpacked-rva-image.bin [both] */
#include "proxy.c"
#include <assert.h>
#include <stdarg.h>

#define FIELD(type,base,offset) (*(type *)((BYTE *)(base)+(offset)))
static BYTE people[3][0x1e00],bodies[3][0x230],health[3][0x30],manager[0x300],context[0x90];
static Addr roster[3],native_tls,expected_tls;
static unsigned events,stock_logs,raw_dispatches,native_permits;
static char last[384];
Addr frame_gpr[15],frame_entry,frame_roster,frame_manager;
float frame_xmm[16];
BYTE frame_branch;
extern void run_game_frame(void),frame_yes(void),frame_no(void);

static void log_event(const char *fmt,...) {
  if (strncmp(fmt,"respawn_observation ",20)) { ++stock_logs; return; }
  va_list args;
  va_start(args,fmt); vsnprintf(last,sizeof(last),fmt,args); va_end(args);
  ++events;
}
static unsigned read_u32(Addr address) { return FIELD(unsigned,address,0); }
static Addr read_ptr(Addr address) { return FIELD(Addr,address,0); }
static Addr dispatch_original(Addr receiver,Addr message) {
  assert(receiver==0x7700 && message && native_tls==expected_tls);
  ++raw_dispatches;
  return 0xabc123;
}
static BYTE permitted(Addr status,Addr player) {
  assert(player==(Addr)people[1]); ++native_permits;
  return (BYTE)status;
}
static void stub(Addr where,Addr target) {
  memcpy((void *)where,"\xff\x25\0\0\0\0",6); memcpy((void *)(where+6),&target,sizeof(target));
}
static void fixture(const char *image) {
  p1_mod=(Addr)VirtualAlloc(NULL,0xf00000,MEM_RESERVE|MEM_COMMIT,PAGE_EXECUTE_READWRITE);
  spot_game=(Addr)VirtualAlloc(NULL,SERVER_WORLD+0x1000,MEM_RESERVE|MEM_COMMIT,PAGE_READWRITE);
  assert(p1_mod && spot_game);
  FILE *f=fopen(image,"rb");
  assert(f && fread((void *)p1_mod,1,0x300000,f)==0x300000); fclose(f);
  assert(observer_dispatch_supported(p1_mod));
  /* Only the mod's TLS lookup is supplied by the host. Run its original hash
     check, player read, original dispatch and restoration from the entry. */
  BYTE *tls_lookup=(BYTE *)(p1_mod+0x13688b);
  memset(tls_lookup,0x90,0x1368a7-0x13688b);
  tls_lookup[0]=0x48; tls_lookup[1]=0xbb; FIELD(Addr,tls_lookup,2)=(Addr)&native_tls;
  FIELD(Addr,p1_mod,0xde7b68)=(Addr)dispatch_original;
  stub(p1_mod+0x40dd0,(Addr)read_u32); stub(p1_mod+0x413e0,(Addr)read_ptr);
  stub(p1_mod+0xc57e0,(Addr)log_event);
  FIELD(Addr,spot_game,GAME_CONTEXT)=(Addr)context; FIELD(Addr,spot_game,SERVER_WORLD)=0x123400;
  FIELD(Addr,context,0x68)=(Addr)manager;
  FIELD(Addr,manager,0x2c0)=(Addr)roster; FIELD(unsigned,manager,0x10)=3;
  for (unsigned i=0;i<3;i++) {
    roster[i]=(Addr)people[i];
    FIELD(Addr,people[i],0)=spot_game+PLAYER_VT;
    FIELD(Addr,people[i],0x1d18)=(Addr)bodies[i];
    FIELD(unsigned,people[i],0x1c34)=1; FIELD(unsigned,people[i],0x1d08)=i;
    FIELD(Addr,bodies[i],0)=spot_game+SOLDIER_VT; FIELD(Addr,bodies[i],0x210)=(Addr)health[i];
    FIELD(Addr,health[i],0)=spot_game+SOLDIER_HP_VT; FIELD(float,health[i],0x20)=100;
  }
  FIELD(Addr,p1_mod,MOD_LOCAL_ID)=FIELD(Addr,people[0],0x38)=0x112233;
  FIELD(Addr,people[1],0x38)=UINT64_C(0x4246314400000001); FIELD(Addr,people[2],0x38)=0x998877;
  FIELD(unsigned,p1_mod,0xbadc18)=1; FIELD(Addr,p1_mod,0xbb1c00)=(Addr)people[1];
  FIELD(unsigned,p1_mod,0xebf410)=1;
}

static void run_dispatch(unsigned hash,Addr player) {
  BYTE message[0x80]={0};
  FIELD(unsigned,message,0xc)=hash; FIELD(Addr,message,0x30)=player;
  native_tls=0x11111; expected_tls=hash==0xc935a574 ? player : native_tls;
  unsigned before=raw_dispatches;
  assert(((Addr (*)(Addr,Addr))(p1_mod+0x136870))(0x7700,(Addr)message)==0xabc123);
  assert(raw_dispatches==before+1 && native_tls==0x11111);
}
static void expect(const char *event,const char *role) {
  assert(strstr(last,event) && strstr(last,role) && strstr(last,"timing=event_only"));
}
static void test_syringe(void) {
  BYTE task[0x18]={0};
  FIELD(Addr,task,8)=roster[0];
  frame_gpr[8]=(Addr)task; frame_gpr[12]=(Addr)bodies[0]; /* RDI, R14 */
  stub(p1_mod+0xa6509,(Addr)frame_yes); stub(p1_mod+0xa6423,(Addr)frame_no);
  frame_entry=p1_mod+0xa6408; frame_xmm[6]=0; frame_xmm[7]=0; frame_xmm[9]=0;
  unsigned before=events;
  run_game_frame(); assert(!frame_branch && events==before);
  frame_xmm[6]=25; frame_xmm[9]=100;
  run_game_frame(); assert(!frame_branch && events==before);
  FIELD(float,health[0],0x20)=100; frame_xmm[6]=0; frame_xmm[9]=100;
  run_game_frame(); assert(frame_branch && events==before+1);
  expect("event=native_syringe_hp_restored","role=local subject=1");
}
int main(int argc,char **argv) {
  assert(argc==2 || argc==3);
  fixture(argv[1]);
  WCHAR dir[MAX_PATH],ini[MAX_PATH];
  assert(GetTempPathW(MAX_PATH,dir) && GetTempFileNameW(dir,L"rso",0,ini));
  configure_bot_respawn(ini);
  assert(!bot_respawn_mask && !bot_extra_ms);
  run_dispatch(0xc935a574,roster[0]); assert(!events);
  assert(WritePrivateProfileStringW(L"respawn",L"observe_events",L"1",ini));
  BYTE *hash_byte=(BYTE *)(p1_mod+0x1368b9);
  *hash_byte^=1;
  configure_bot_respawn(ini);
  assert(!bot_respawn_mask && *(BYTE *)(p1_mod+0x1368b3)==0xe8);
  *hash_byte^=1;
  if (argc==3) assert(WritePrivateProfileStringW(L"respawn",L"bot_extra_seconds",L"2",ini));
  configure_bot_respawn(ini);
  assert(bot_respawn_mask==(argc==3 ? 3u : 2u));
  DeleteFileW(ini);
  run_dispatch(0xdeadbeef,roster[0]); assert(!events);
  run_dispatch(0xc935a574,roster[0]); assert(events==1);
  expect("event=ServerPlayerRespawnMessage","role=local subject=1 slot=0");
  assert(strstr(last,"body_state=positive_hp") && strstr(last,"caller_game_rva=0 "));
  run_dispatch(0xc935a574,roster[1]); expect("event=ServerPlayerRespawnMessage","role=bot subject=2 slot=1 bot=0");
  run_dispatch(0xc935a574,roster[2]); expect("event=ServerPlayerRespawnMessage","role=unknown subject=0 slot=-1");
  run_dispatch(0xc7abb9db,roster[0]); expect("event=ServerPlayerKilledMessage","role=unknown");
  run_dispatch(0x942685a2,roster[0]); expect("event=ServerPlayerReviveAcceptedMessage","role=unknown");
  FIELD(float,health[0],0x20)=0;
  observer_kill("native kill",-1,-1,(Addr)bodies[0]); expect("event=native_hp_crossed_zero","role=local subject=1");
  assert(strstr(last,"body_state=nonpositive_hp"));
  observer_kill("native kill",-1,-1,(Addr)bodies[2]); expect("event=native_hp_crossed_zero","role=unknown");
  observer_kill("native kill",-1,0,(Addr)bodies[1]); expect("event=native_hp_crossed_zero","role=bot subject=2");
  unsigned before=events;
  observer_revive("native revive",0,1,(Addr)bodies[1],1,0,0x10,100);
  assert(events==before);
  observer_revive("native revive",0,1,(Addr)bodies[1],1,1,0x10,100);
  expect("event=native_bot_revive_transition","role=bot subject=2");
  assert(stock_logs==5);
  test_syringe();
  assert(!observer_permission(0,roster[1],permitted,0)); expect("event=native_spawn_permission_denied","role=bot");
  before=events; assert(!observer_permission(0,roster[1],permitted,0) && events==before);
  assert(observer_permission(2,roster[1],permitted,0)==2 && native_permits==3);
  expect("event=native_spawn_permission_allowed","role=bot");
  ++FIELD(unsigned,p1_mod,MOD_GENERATION);
  run_dispatch(0xc935a574,roster[0]); expect("event=ServerPlayerRespawnMessage","role=local subject=3");
  for (unsigned i=0;i<100;i++) run_dispatch(0xc935a574,roster[0]);
  assert(observer_counts[OBS_LOCAL][OBS_SPAWN]==24);
  before=events; run_dispatch(0xc935a574,roster[0]); assert(events==before);
  run_dispatch(0xc935a574,roster[1]); assert(events==before+1);
  Addr host=spot_game; spot_game=(Addr)GetModuleHandleW(NULL);
  assert(observer_caller_rva((Addr)main)==(unsigned)((Addr)main-spot_game));
  IMAGE_NT_HEADERS64 nt;
  assert(mapped_pe((HMODULE)spot_game,&nt));
  assert(!observer_caller_rva(spot_game+nt.OptionalHeader.SizeOfImage));
  assert(!observer_caller_rva((Addr)GetProcAddress(GetModuleHandleW(L"kernel32.dll"),"GetTickCount64")));
  assert(!observer_caller_rva((Addr)&events)); spot_game=host;
  puts("PASS stock server dispatch and original return, explicit enable, strict roles, scoped HP/revive, native permission edges and bounded event-only output");
  return 0;
}
