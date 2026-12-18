/* gcc -O2 -Iproxy proxy/tests/fixed_takeover.c proxy/repair.S -o fixed_takeover.exe
   fixed_takeover.exe unpacked-rva-image.bin */
#include "proxy.c"
#include <assert.h>
#define AT(t,p,n) (*(t *)((BYTE *)(p)+(n)))
static BYTE players[3][0x2000],bodies[3][0x250],hp[3][0x38],guns[2][0x300],seats[2][0xc0];
static Addr entries[2],world=0x70000;
static CrewSnapshot live[2],*rows;
static bool blocked[2],defer[2],missing,confirm;
static int offered;
static unsigned exits,enters,casts;
static SpotVec feet;
#define HUMAN ((Addr)players[0])
#define BOT ((Addr)players[1])
#define GUEST ((Addr)players[2])

static void bind_service(Addr addr,Addr fn) {
  memcpy((void *)addr,"\xff\x25\0\0\0\0",6);
  memcpy((void *)(addr+6),&fn,sizeof(fn));
}
static BYTE pos(Addr body,SpotVec *out) { assert(body==(Addr)bodies[0]); *out=feet; return 1; }
static BYTE snapshot(Addr v,CrewSnapshot *out) {
  unsigned i=(v==(Addr)guns[1]);
  assert(v==(Addr)guns[i]); *out=live[i]; return !missing;
}
static bool sight(const SpotVec *eye,const SpotVec *aim,Addr owner,Addr target,float tolerance) {
  unsigned i=target==(Addr)guns[1];
  assert(owner==(Addr)bodies[0] && target==(Addr)guns[i] && tolerance==0 &&
         eye->x==feet.x && aim->z==live[i].pos.z);
  ++casts; AT(BYTE,p1_mod,MOD_SIGHT_DEFERRED)=defer[i];
  return !blocked[i];
}
static int offer(Addr body,Addr gun) { assert(body==(Addr)bodies[0] && gun==(Addr)guns[0]); return offered; }
static void leave(unsigned bot,unsigned action) { assert(!bot && action==0x5bdca916); ++exits; }
static BYTE enter(Addr player,Addr gun,unsigned seat) {
  assert(player==HUMAN && gun==(Addr)guns[0] && !seat && !AT(Addr,seats[0],0xa8));
  ++enters;
  if (confirm) {
    AT(Addr,seats[0],0xa8)=player; AT(Addr,player,0x1d38)=gun; AT(unsigned,player,0x1d30)=0;
  }
  return 1;
}
static void setup(const char *path) {
  p1_mod=repair_mod=(Addr)VirtualAlloc(NULL,0x1000000,MEM_COMMIT|MEM_RESERVE,PAGE_EXECUTE_READWRITE);
  spot_game=(Addr)VirtualAlloc(NULL,0x6400000,MEM_RESERVE,PAGE_NOACCESS);
  assert(p1_mod && spot_game);
  FILE *f=fopen(path,"rb");
  assert(f && fread((void *)p1_mod,1,0x305000,f)==0x305000); fclose(f);
  const unsigned funcs[]={0x62f5a20,0xd461d0,SERVER_WORLD};
  for (unsigned i=0;i<3;++i) assert(VirtualAlloc((void *)((spot_game+funcs[i])&~(Addr)4095),
                                                       4096,MEM_COMMIT,PAGE_EXECUTE_READWRITE));
  bind_service(spot_game+0x62f5a20,(Addr)offer); bind_service(spot_game+0xd461d0,(Addr)enter);
  bind_service(p1_mod+0x413e0,(Addr)spot_ptr); bind_service(p1_mod+0x40dd0,(Addr)spot_int);
  bind_service(p1_mod+0xf3220,(Addr)pos); bind_service(p1_mod+MOD_RAY,(Addr)sight);
  bind_service(p1_mod+MOD_VEHICLE,(Addr)snapshot); bind_service(p1_mod+0xa5820,(Addr)leave);
  rows=(CrewSnapshot *)(p1_mod+0xb85060);
  AT(Addr,p1_mod,0xeca360)=spot_game;
  AT(Addr,spot_game,SERVER_WORLD)=world;
  seat_ready_cached=1;
}
static void reset(void) {
  memset(&fixed_request,0,sizeof(fixed_request));
  feet=(SpotVec){0}; offered=-1; casts=enters=exits=0;
  blocked[0]=blocked[1]=defer[0]=defer[1]=missing=false; confirm=true;
  for (unsigned i=0;i<3;++i) {
    memset(players[i],0,sizeof(players[i]));
    AT(Addr,players[i],0)=spot_game+PLAYER_VT;
    AT(Addr,players[i],0x1d18)=AT(Addr,players[i],0x1d58)=(Addr)bodies[i];
    AT(Addr,bodies[i],0)=spot_game+SOLDIER_VT;
    AT(Addr,bodies[i],0x210)=(Addr)hp[i]; AT(Addr,hp[i],0)=spot_game+SOLDIER_HP_VT;
    AT(float,hp[i],0x20)=100; AT(unsigned,players[i],0x1c34)=1;
  }
  AT(Addr,HUMAN,0x38)=AT(Addr,p1_mod,MOD_LOCAL_ID)=17;
  AT(Addr,GUEST,0x38)=18;
  AT(Addr,BOT,0x38)=UINT64_C(0x4246314400000001);
  AT(Addr,p1_mod,0xbb1c00)=BOT; AT(unsigned,p1_mod,0xbadc18)=1;
  for (unsigned i=0;i<2;++i) {
    entries[i]=(Addr)seats[i]; AT(Addr,seats[i],0xa8)=i ? GUEST : BOT;
    AT(Addr,guns[i],0x1c0)=(Addr)&entries[i]; AT(unsigned,guns[i],0x18)=0x800000;
    live[i]=(CrewSnapshot){.entity=(Addr)guns[i],.seats=(Addr)&entries[i],.count=1,.team=1,
                           .pos={(float)(2+i),0,0},.model="Gameplay/Vehicles/GER_FK_96/GER_FK_96"};
    rows[i]=live[i];
  }
  AT(Addr,BOT,0x1d38)=(Addr)guns[0];
  AT(unsigned,p1_mod,0xb80498)=1;
}
static void step(ULONGLONG ms,bool press) {
  fixed_takeover(HUMAN,(Addr)bodies[0],world,1,ms,press);
}
static void press(void) { step(100,false); step(130,true); step(280,true); }
static void vacant(void) { AT(Addr,seats[0],0xa8)=0; AT(Addr,BOT,0x1d38)=0; }
static void eligibility(void) {
  reset(); feet.x=8; press(); assert(!exits);
  reset(); feet.y=4; press(); assert(!exits);
  reset(); blocked[0]=true; press(); assert(!exits && casts==1);
  blocked[0]=false; step(390,true); assert(exits==1);
  reset(); defer[0]=true; press(); assert(!exits);
  reset(); missing=true; press(); assert(!exits);
  reset(); AT(unsigned,p1_mod,0xb80498)=2; press(); assert(!exits);
  blocked[1]=true; step(390,true); assert(exits==1);
  reset(); strcpy(live[0].model,"Gameplay/Vehicles/GER_A7V/GER_A7V"); press(); assert(!exits);
  reset(); AT(Addr,seats[0],0xa8)=GUEST; press(); assert(!exits);
  reset(); AT(unsigned,BOT,0x1c34)=2; press(); assert(!exits);
  reset(); live[0].team=2; press(); assert(!exits);
  reset(); AT(Addr,p1_mod,0xbb1c00)=GUEST; press(); assert(!exits);
  reset(); AT(Addr,BOT,0x1d38)=(Addr)guns[1]; press(); assert(!exits);
  reset(); AT(float,hp[0],0x20)=0; press(); assert(!exits);
  reset(); AT(Addr,HUMAN,0x1d58)=(Addr)guns[1]; press(); assert(!exits);
  reset(); offered=1; press(); assert(!exits); /* normal free alternative */
}
static void timing(void) {
  const char *types[]={"Gameplay/Vehicles/GBR_QF1/GBR_QF1","StationaryMG","FRA_FortressTurret",
                       "Xpack1/Gameplay/Vehicles/GBR_BL9/GBR_BL9"};
  for (unsigned i=0;i<sizeof(types)/sizeof(*types);++i) {
    reset(); strcpy(live[0].model,types[i]); press(); assert(exits==1);
  }
  reset(); press(); step(390,true); assert(exits==1 && !enters);
  vacant(); step(500,true); assert(!enters); /* the game still refuses the seat */
  offered=0; confirm=false; step(610,true); assert(enters==1 && !fixed_request.finished);
  confirm=true; step(720,true); assert(enters==2 && fixed_request.finished && AT(Addr,seats[0],0xa8)==HUMAN);
  reset(); press(); vacant(); offered=0; step(390,false); assert(!enters);
  reset(); press(); vacant(); offered=0; feet.x=20; step(390,true); assert(!enters);
  reset(); press(); vacant(); offered=0; step(1500,true); assert(!enters && fixed_request.finished);
  reset(); press(); AT(Addr,seats[0],0xa8)=GUEST; step(390,true);
  assert(!enters && fixed_request.finished && AT(Addr,seats[0],0xa8)==GUEST);
  reset(); press(); vacant(); offered=0;
  fixed_takeover(HUMAN,(Addr)bodies[0],world,2,390,true); assert(!enters && fixed_request.finished);
}
static unsigned input_scan;
static UINT WINAPI mapped(UINT key,UINT how) { assert(how==MAPVK_VSC_TO_VK_EX); return key; }
static SHORT WINAPI pressed(int vk) { return (unsigned)vk==input_scan ? (SHORT)0x8000 : 0; }
static void bindings(void) {
  fixed_key_map=mapped; key_state=pressed;
  FILE *f=tmpfile(); assert(f);
  fputs("GstKeyBinding.infantry.ConceptInteract.0.button 18\n"
        "GstKeyBinding.infantry.ConceptChangeVehicle.0.button 19\n"
        "GstKeyBinding.infantry.ConceptChangeVehicle.0.type 0\n"
        "GstKeyBinding.infantry.ConceptChangeVehicle.2.type 1\n"
        "GstKeyBinding.infantry.ConceptChangeVehicle.2.button 3\n",f);
  rewind(f); load_fixed_bindings(f); fclose(f);
  input_scan=18; assert(!fixed_action_down(1));
  input_scan=19; assert(fixed_action_down(2));
  input_scan=VK_XBUTTON1; assert(fixed_action_down(3));
  default_fixed_bindings(); input_scan=18; assert(fixed_action_down(4));
}
static unsigned cursor_queries,pad_queries;
static HWND WINAPI active_window(void) { return (HWND)1; }
static DWORD WINAPI local_process(HWND window,LPDWORD pid) { assert(window); *pid=GetCurrentProcessId(); return 1; }
static BOOL WINAPI cursor_state(PCURSORINFO info) { ++cursor_queries; info->flags=0; return TRUE; }
static DWORD WINAPI no_controller(DWORD slot,XINPUT_STATE *state) {
  assert(!slot && state); ++pad_queries; return ERROR_DEVICE_NOT_CONNECTED;
}
static void background_input(void) {
  reset();
  foreground=active_window; window_process=local_process;
  fixed_cursor_info=cursor_state; fixed_pad_state=no_controller; fixed_profile_check=UINT64_MAX;
  p1_features=P1_SEAT; input_scan=0;
  fixed_takeover_input(HUMAN,(Addr)bodies[0],0,world,1,GetTickCount64());
  assert(fixed_input_needed && !cursor_queries && !pad_queries);
  fixed_input_wait(2);
  assert((fixed_input_sample&3)==GUN_RELEASED && cursor_queries && pad_queries==1);
  input_scan=18; fixed_input_wait(2);
  assert((fixed_input_sample&3)==GUN_PRESSED && pad_queries==1);
  unsigned reads=cursor_queries;
  fixed_takeover_input(HUMAN,(Addr)bodies[0],0,world,1,(fixed_input_sample>>2)+180);
  assert(!fixed_request.player && !exits && cursor_queries==reads && pad_queries==1);
}
int main(int argc,char **argv) {
  assert(argc==2); setup(argv[1]); bindings(); eligibility(); timing(); background_input();
  puts("PASS mapped ChangeVehicle input, visible emplacement, exact friendly gunner, native offer and confirmed transfer");
  return 0;
}
