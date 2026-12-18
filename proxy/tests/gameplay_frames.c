/* From the project root, with 64-bit MinGW:
   gcc -O2 -Iproxy proxy/tests/gameplay_frames.c proxy/tests/gameplay_frame.S proxy/repair.S -o frames.exe
   frames.exe path/to/unpacked-rva-image.bin
   The fixture needs the supported bf1bot.dll's unpacked .text and .rdata at
   their RVAs. Production installers and stock instructions run in this process.
   Only engine services and designated block exits are replaced. */
#include "proxy.c"
#include <assert.h>
#include <math.h>

enum { AX,CX,DX,R8,R9,R10,R11,SI,DI,BP,R12,R13,R14,R15,BX };
Addr frame_gpr[15], frame_entry, frame_roster, frame_manager;
float frame_xmm[16];
BYTE frame_branch;
extern void run_game_frame(void), frame_yes(void), frame_no(void);

static BYTE locals[0x1000], human[0x1e00], ally[0x1e00], body[0x230], health[0x40];
static BYTE tasks[2][0x478], inputs[0x20];
static const Addr bp=(Addr)(locals+0x100);
static const float start_pos[3]={0,0,0};
static float player_pos[3];
static BYTE ready, walkable;
static unsigned key_presses, equip_requests;
static Addr equipped;
static float key_strength;
enum { ACTION=0x5103 };
#define FIELD(type,base,off) (*(type *)((BYTE *)(base)+(off)))

static void redirect(Addr at, void (*fn)(void)) {
  memcpy((void *)at,"\xff\x25\0\0\0\0",6);
  memcpy((void *)(at+6),&fn,sizeof(fn));
  assert(FlushInstructionCache(GetCurrentProcess(),(void *)at,14));
}
#define STUB(base,offset,fn) redirect((base)+(offset),(void (*)(void))(fn))

static void reset_frame(void) {
  memset(locals,0,sizeof(locals));
  for (unsigned i=0;i<15;i++) frame_gpr[i]=0x11550000+i;
  for (unsigned i=0;i<16;i++) frame_xmm[i]=100.0f+i;
  frame_gpr[BP]=bp;
}
static bool run(unsigned rva) {
  frame_entry=p1_mod+rva;
  frame_branch=2;
  run_game_frame();
  assert(frame_branch<2);
  return frame_branch!=0;
}
static BYTE can_fire(Addr item) { assert(item==0xcafe); return ready; }
static void enable_action(Addr ctx, unsigned action, BYTE enabled) {
  assert(ctx==p1_mod+0xbb27f0 && action==ACTION && enabled==1);
}
static void analog_action(Addr ctx, unsigned action, float value) {
  assert(ctx==p1_mod+0xbb27f0 && action==ACTION);
  key_strength=value;
}
static void digital_action(Addr ctx, unsigned action, BYTE down) {
  assert(ctx==p1_mod+0xbb27f0 && action==ACTION);
  key_presses=down;
}
static Addr read_ptr(Addr at) { return *(Addr *)at; }
static unsigned read_u32(Addr at) { return *(unsigned *)at; }
static float read_float(Addr at) { return *(float *)at; }
static BYTE location(Addr soldier, float *out) {
  assert(soldier==(Addr)body);
  memcpy(out,player_pos,sizeof(player_pos));
  return 1;
}
static BYTE path_probe(const float *from,const float *to) {
  assert(from[0]==0 && from[2]==0 && to[0]==0 && to[2]==2);
  return walkable;
}
static Addr active_gadget(Addr context) { assert(context==0xbeef); return equipped; }
static void equip_gadget(unsigned bot,unsigned slot,Addr task) {
  assert(bot==4 && slot==5 && (task==(Addr)tasks[0] || task==(Addr)tasks[1]));
  ++equip_requests;
}
static void ignore_log(const char *fmt,...) { (void)fmt; }

static float candidate(BYTE *player, unsigned kind, float distance, float hp,
                       unsigned reserve, float best, bool expected) {
  reset_frame();
  frame_gpr[AX]=reserve;
  frame_gpr[SI]=(Addr)player;
  frame_gpr[DI]=(Addr)body;
  FIELD(unsigned,bp,-0x5c)=kind;
  frame_xmm[6]=hp;
  frame_xmm[7]=distance;
  frame_xmm[11]=0;
  frame_xmm[14]=best;
  assert(run(0x11efd4)==expected);
  assert(frame_gpr[AX]==reserve && frame_gpr[DX]==0x11550000+DX);
  for(unsigned i=2;i<=5;i++) assert(frame_xmm[i]==100.0f+i);
  if (expected) {
    assert(FIELD(unsigned,bp,-0x80)==reserve);
    assert(frame_gpr[R11]==(Addr)player && frame_gpr[R8]==(Addr)body);
  } else {
    assert(frame_gpr[R9]==0x11550000+R9 && frame_gpr[R11]==0x11550000+R11);
  }
  return frame_xmm[14];
}
static void begin_support(unsigned kind) {
  reset_frame();
  BYTE *task=tasks[kind-2];
  frame_gpr[R14]=(Addr)task;
  frame_gpr[SI]=4;
  frame_gpr[R8]=(Addr)body;
  frame_gpr[R11]=(Addr)human;
  FIELD(Addr,bp,8)=((Addr)kind<<32)|5;
  FIELD(unsigned,bp,-0x80)=17;
  FIELD(Addr,p1_mod,MOD_TICK)=100;
  assert(run(0x11f130));
  assert(FIELD(Addr,task,8)==(Addr)human && FIELD(Addr,task,0x10)==(Addr)body);
  assert(FIELD(unsigned,task,0x18)==kind && FIELD(unsigned,task,0xbc)==17);
  assert(!strcmp((const char *)frame_gpr[AX],kind==2?"heal":"ammo"));
}
static void test_supply(void) {
  STUB(p1_mod,0x11f096,frame_no);
  STUB(p1_mod,0x11f0c8,frame_yes);
  STUB(p1_mod,0x11f1bf,frame_yes);
  for (unsigned kind=2;kind<=3;kind++) {
    float best=candidate(ally,kind,1,42,17,999,true);
    best=candidate(human,kind,30,42,17,best,true);
    assert(best<1 && candidate(ally,kind,0,42,17,best,false)==best);
    assert(candidate(ally,kind,15,42,17,999,true)==15);
    candidate(ally,kind,15.01f,42,17,999,false);
    candidate(human,kind,30.01f,42,17,999,false);
    candidate(human,kind,NAN,42,17,999,false);
    candidate(human,kind,1,0,17,999,false);
  }
  candidate(human,2,1,95,17,999,false);
  candidate(human,3,1,42,40,999,true);
  candidate(human,3,1,42,41,999,false);
  assert(!supply_assignment[0] && !supply_assignment[1]);
  begin_support(2);
  candidate(human,2,1,42,17,999,false);
  candidate(human,3,1,42,17,999,true);
  begin_support(3);
  candidate(human,2,1,42,17,999,false);
  candidate(human,3,1,42,17,999,false);
  FIELD(unsigned,tasks[0],0x20)=3;
  candidate(human,2,1,42,17,999,true);
  candidate(human,3,1,42,17,999,false);
  FIELD(Addr,p1_mod,MOD_TICK)=581;
  candidate(human,3,1,42,17,999,true);
  puts("PASS stock eligibility, 15/30 m, ranking, ammo EAX and separate committed reservations");
}

/* Enter the native selector and charge comparison with real provider/recipient
   frame layouts. Only the crate's actual inventory decrease ends its task. */
static bool crate_candidate(unsigned bot,BYTE *player,unsigned reserve,SpotVec target) {
  reset_frame();
  frame_gpr[AX]=reserve; frame_gpr[SI]=(Addr)player; frame_gpr[DI]=(Addr)body;
  frame_gpr[R13]=FIELD(unsigned,player,0x1d08);
  FIELD(unsigned,bp,0x28)=bot; FIELD(unsigned,bp,-0x60)=5; FIELD(unsigned,bp,-0x5c)=3;
  FIELD(SpotVec,bp,-0xc0)=target;
  frame_xmm[6]=100; frame_xmm[7]=2; frame_xmm[11]=0; frame_xmm[14]=999;
  return run(0x11efd4);
}

static void crate_charge(BYTE *task,unsigned bot,unsigned kind,int loaded,int reserve,const SpotVec *from) {
  reset_frame();
  frame_gpr[R14]=(Addr)task; frame_gpr[SI]=bot; frame_gpr[R13]=(Addr)from;
  FIELD(unsigned,bp,-0x5c)=kind; FIELD(int,bp,-0x58)=loaded;
  FIELD(int,bp,-0x54)=reserve; FIELD(unsigned,task,0x18)=kind;
  assert(run(0x11f210));
}

static void drop_cleanup(unsigned bot,unsigned slot,Addr task) {
  (void)bot;
  assert(slot==0 && FIELD(unsigned,task,0x20)==4);
}

static void test_crate_delivery(void) {
  BYTE crate[0x18]={0},pouch[0x18]={0},bag[0x18]={0},task[0x478]={0};
  SpotVec position={12,3,18},other_position={21,3,18};
  FIELD(Addr,crate,0x10)=(Addr)"Gameplay/Gadgets/Support/AmmoCrate/U_AmmoCrate";
  FIELD(Addr,pouch,0x10)=(Addr)"Gameplay/Gadgets/Support/Ammo/U_AmmoPouch";
  FIELD(Addr,bag,0x10)=(Addr)"Gameplay/Gadgets/Support/Ammo/U_AmmoBag";
  Addr *gear=(Addr *)(p1_mod+0xeb5540);
  gear[4*16+5]=gear[5*16+5]=(Addr)crate; gear[6*16+5]=(Addr)pouch; gear[7*16+5]=(Addr)bag;
  FIELD(unsigned,human,0x1d08)=254; FIELD(unsigned,ally,0x1d08)=3;
  FIELD(Addr,p1_mod,MOD_TICK)=10000; FIELD(unsigned,p1_mod,MOD_GENERATION)=9;
  FIELD(Addr,task,8)=(Addr)human; FIELD(Addr,task,0x10)=(Addr)body;
  FIELD(unsigned,task,0x18)=3; FIELD(unsigned,task,0x1c)=5;
  FIELD(unsigned,task,0x20)=2; FIELD(Addr,task,0x30)=10000;
  FIELD(SpotVec,task,0xac)=position; FIELD(int,task,0xbc)=25;
  assert(crate_candidate(4,human,25,position) && crate_candidate(5,ally,18,position));
  supply_begin((Addr)task,4);
  assert(!crate_candidate(5,human,25,position) && crate_candidate(5,ally,18,position));
  FIELD(unsigned,task,0x20)=4; /* failed approach: a different provider can take over */
  assert(!crate_candidate(4,human,25,position) && crate_candidate(5,human,25,position));
  FIELD(unsigned,task,0x20)=2;
  STUB(p1_mod,0x11f240,frame_yes);
  FIELD(int,task,0xc0)=1; FIELD(int,task,0xc4)=1;
  crate_charge(task,4,3,1,1,&position);
  assert(!task[0xc8] && FIELD(unsigned,task,0x20)==2);
  crate_charge(task,4,3,2,0,&position); /* normal reload transfers one charge */
  assert(task[0xc8] && FIELD(unsigned,task,0x20)==2);
  crate_charge(task,4,3,1,-1,&position); /* transient unreadable reserve */
  assert(FIELD(unsigned,task,0x20)==2);
  crate_charge(task,4,3,1,0,&position);
  assert(task[0xc8] && FIELD(unsigned,task,0x20)==3 && !task[0xc9]);
  assert(!strcmp(FIELD(const char *,task,0x428),"crate_discharged"));
  STUB(p1_mod,0xa8dc0,drop_cleanup);
  reset_frame();
  frame_gpr[R12]=(Addr)inputs; frame_gpr[R14]=(Addr)task; frame_gpr[R15]=3;
  assert(run(0x11f5fa) && FIELD(unsigned,task,0x20)==4 && FIELD(Addr,task,0x80)==10360);
  assert(!crate_candidate(4,ally,18,position) && crate_candidate(4,ally,18,other_position));
  assert(!crate_candidate(5,human,25,position) && crate_candidate(5,human,25,other_position));
  assert(crate_candidate(6,human,25,position) && crate_candidate(7,human,25,position));
  FIELD(Addr,p1_mod,MOD_TICK)=10900;
  assert(!crate_candidate(5,human,25,position) && crate_candidate(5,human,19,position));
  FIELD(Addr,p1_mod,MOD_TICK)=13600;
  assert(crate_candidate(5,human,25,position)); /* missed/destroyed crate gets a bounded retry */
  FIELD(Addr,p1_mod,MOD_TICK)=10001; ++FIELD(unsigned,p1_mod,MOD_GENERATION);
  assert(crate_candidate(5,human,25,position));
  for (unsigned kind=1;kind<=6;kind++) {
    FIELD(unsigned,task,0x20)=2; task[0xc8]=0;
    crate_charge(task,6,kind,0,0,&position);
    assert(task[0xc8] && FIELD(unsigned,task,0x20)==2);
  }
  crate_charge(task,7,3,0,0,&position);
  assert(FIELD(unsigned,task,0x20)==2);
  supply_assignment[1]=0;
  puts("PASS crate demand, live assignments, single discharge, stock cleanup, other recipients and other gadgets");
}

static void test_movement(void) {
  STUB(p1_mod,0x413e0,read_ptr);
  STUB(p1_mod,0x40dd0,read_u32);
  STUB(p1_mod,0x40e50,read_float);
  STUB(p1_mod,0xf3220,location);
  STUB(p1_mod,0x11f471,frame_yes);
  STUB(p1_mod,0xa4ea0,path_probe);
  STUB(p1_mod,0xaabd0,active_gadget);
  STUB(p1_mod,0xa8dc0,equip_gadget);
  STUB(p1_mod,0xc57e0,ignore_log);
  STUB(p1_mod,0x11e736,frame_yes);
  STUB(p1_mod,0x120286,frame_yes);
  FIELD(Addr,human,0x1d18)=(Addr)body;
  FIELD(Addr,body,0x210)=(Addr)health;
  FIELD(Addr,health,0)=spot_game+0x2cc9230;
  FIELD(float,health,0x20)=42;
  FIELD(unsigned,human,0x1c34)=FIELD(unsigned,ally,0x1c34)=1;
  for (unsigned kind=2;kind<=3;kind++) {
    BYTE *task=tasks[kind-2];
    for (unsigned step=0;step<2;step++) {
      reset_frame();
      player_pos[2]=30-step*5;
      FIELD(Addr,bp,-0x38)=(Addr)ally;
      frame_xmm[11]=0;
      frame_gpr[DI]=1;
      frame_gpr[R14]=(Addr)task;
      assert(run(0x11f240) && (frame_gpr[DI]&255)==1);
      assert(FIELD(float,task,0xa8)==player_pos[2] && FIELD(float,task,0xb4)==player_pos[2]);
    }
    for (unsigned path=0;path<2;path++) {
      reset_frame();
      walkable=path;
      frame_gpr[R15]=kind;
      frame_gpr[R14]=(Addr)task;
      frame_gpr[R13]=(Addr)start_pos;
      frame_gpr[R12]=(Addr)inputs;
      frame_xmm[6]=frame_xmm[9]=frame_xmm[10]=0;
      frame_xmm[8]=1;
      frame_xmm[7]=frame_xmm[11]=25;
      frame_xmm[15]=2;
      assert(run(0x11f8d5));
      assert(FIELD(float,inputs,0)==(float)path && FIELD(float,inputs,4)==0);
      assert(task[0x400]==path);
    }
    /* Walk the near-range path each time, including slot selection, equipment,
       and the bot's final gadget input. No jump directly into the charge logic. */
    const unsigned ticks[]={99,100,129,130,131,160};
    FIELD(float,task,0xb4)=1;
    FIELD(unsigned,task,0x20)=0;
    equip_requests=0;
    for(unsigned s=0;s<sizeof(ticks)/sizeof(ticks[0]);s++) {
      reset_frame();
      FIELD(Addr,bp,-0x48)=0xbeef;
      FIELD(Addr,bp,-0x70)=0x1234;
      FIELD(Addr,bp,-0x68)=0xcafe;
      frame_gpr[R15]=kind;
      frame_gpr[R14]=(Addr)task;
      frame_gpr[R13]=(Addr)start_pos;
      frame_gpr[R12]=(Addr)inputs;
      frame_gpr[SI]=4;
      frame_xmm[9]=frame_xmm[10]=0;
      frame_xmm[11]=1;
      frame_xmm[15]=2;
      FIELD(Addr,p1_mod,MOD_TICK)=ticks[s];
      equipped=s ? 0x1234 : 0;
      ready=ticks[s]!=131;
      assert(run(0x11f8d5) && equip_requests==1);
      assert(FIELD(float,inputs,0)==0 && FIELD(float,inputs,4)==0);
      assert(inputs[0x10]==(ticks[s]==130));
      assert(FIELD(unsigned,task,0x20)==(s==0 ? 0u : ticks[s]<130 ? 1u : 2u));
    }
  }
  puts("PASS stock moving target coordinates, path/blocked movement, near-range and gadget input");
}

static bool gun(unsigned kind,BYTE airborne,BYTE request,unsigned bot,unsigned tick,BYTE merged) {
  reset_frame();
  FIELD(Addr,p1_mod,MOD_TICK)=tick;
  FIELD(unsigned,bp,-0x6c)=kind;
  FIELD(unsigned,bp,-0x68)=bot;
  FIELD(BYTE,bp,-0x7f)=airborne;
  FIELD(Addr,bp,0x170)=0xcafe;
  FIELD(unsigned,bp,0x180)=ACTION;
  FIELD(BYTE,bp,0xc60)=merged;
  frame_gpr[DI]=request;
  assert(run(0x84d47) && FIELD(unsigned,bp,-0x58)==1);
  assert(FIELD(unsigned,bp,0xaa0)==ACTION);
  BYTE recorded=FIELD(BYTE,bp,0xc60);
  frame_gpr[R12]=0;
  frame_gpr[CX]=1;
  frame_xmm[7]=0;
  frame_xmm[8]=1;
  key_presses=99;
  key_strength=-1;
  assert(run(0x84f7e) && key_presses==recorded && key_strength==(float)recorded);
  return recorded!=0;
}
static void test_aa(void) {
  BYTE saved[14];
  memcpy(saved,(void *)(p1_mod+0x84d4e),sizeof(saved));
  STUB(p1_mod,0x84d4e,frame_yes);
  reset_frame();
  frame_gpr[DI]=1;
  FIELD(unsigned,bp,-0x6c)=1;
  FIELD(BYTE,bp,-0x7f)=1;
  assert(run(0x84d47) && frame_gpr[AX]==spot_game && frame_gpr[CX]==0x11550000+CX);
  memcpy((void *)(p1_mod+0x84d4e),saved,sizeof(saved));
  assert(FlushInstructionCache(GetCurrentProcess(),(void *)(p1_mod+0x84d4e),sizeof(saved)));
  STUB(p1_mod,0x84dcf,frame_yes);
  STUB(p1_mod,0x85007,frame_yes);
  ready=1;
  for (unsigned bot=0;bot<3;bot++) {
    unsigned stopped=0;
    for (unsigned t=0;t<32;t++) {
      bool fire=gun(1,1,1,bot,t,0);
      assert(fire==(((t+bot*7)&31)>=6));
      stopped+=!fire;
      assert(gun(1,0,1,bot,t,0) && gun(2,1,1,bot,t,0) && gun(0,1,1,bot,t,0));
      assert(!gun(1,1,0,bot,t,0) && gun(1,1,1,bot,t,1));
    }
    assert(stopped==6);
  }
  ready=0;
  assert(!gun(1,1,1,0,16,0));
  ready=1;
  aa_pause_ticks=0;
  for(unsigned t=0;t<32;t++) assert(gun(1,1,1,0,t,0));
  puts("PASS fixed gun native merge and digital/analog output, 6/32, phases, ground, other kinds and disabled");
}

static Addr test_slots[4];
static unsigned detach_calls, remove_calls;
static bool retain_body, retain_slot;
static void unregister_input(Addr player) { assert(player==(Addr)ally); }
static void stop_bot(unsigned index) { assert(index==1); }
static void leave_squad(Addr service,Addr player,unsigned squad,unsigned flags) {
  assert(service==spot_game+0x3a09840 && player==(Addr)ally && !squad && !flags);
}
static BYTE read_byte(Addr at) { return *(BYTE *)at; }
static void detach_bot(Addr player) {
  assert(player==(Addr)ally);
  ++detach_calls;
  if (!retain_body) {
    FIELD(Addr,player,0x1d18)=FIELD(Addr,player,0x1d58)=0;
    FIELD(BYTE,player,0x1d60)=0;
  }
}
static void remove_bot(Addr manager,Addr player) {
  assert(manager==frame_manager && player==(Addr)ally);
  assert(FIELD(unsigned,player,0x1c34)==2 && !FIELD(Addr,player,0x1d18));
  ++remove_calls;
  if (!retain_slot) test_slots[3]=0;
}
static void native_shrink(unsigned tick) {
  reset_frame();
  frame_gpr[R8]=tick;
  frame_gpr[R10]=2;
  frame_gpr[R12]=1;
  frame_gpr[R13]=4;
  frame_gpr[R15]=0;
  run(0x149453);
}
static void test_native_shrink(void) {
  /* Enter the same stock roster-count gate used after the production limit.
     Native cleanup must observe detachment AND an empty engine slot before
     it clears the mod-owned tail, its team, and its per-index AI state. */
  STUB(p1_mod,0x7f0a0,unregister_input);
  STUB(p1_mod,0x1166f0,stop_bot);
  STUB(p1_mod,0x40c50,read_byte);
  STUB(p1_mod,0x40ed0,read_ptr);
  STUB(p1_mod,0x149cee,frame_yes);
  STUB(p1_mod,0x149c48,frame_no);
  const unsigned offsets[]={0x7a798c0,0x6357310,0x62f1b60};
  for(unsigned i=0;i<3;i++)
    assert(VirtualAlloc((void *)((spot_game+offsets[i])&~(Addr)4095),4096,MEM_COMMIT,PAGE_EXECUTE_READWRITE));
  STUB(spot_game,offsets[0],leave_squad);
  STUB(spot_game,offsets[1],detach_bot);
  STUB(spot_game,offsets[2],remove_bot);
  frame_roster=(Addr)test_slots;
  frame_manager=0xba55;
  test_slots[0]=(Addr)human;
  test_slots[3]=(Addr)ally;
  FIELD(unsigned,ally,0x1c34)=2;
  FIELD(unsigned,ally,0x1d08)=3;
  FIELD(Addr,ally,0x38)=UINT64_C(0x4246314400000002);
  FIELD(Addr,ally,0x1d18)=FIELD(Addr,ally,0x1d58)=(Addr)body;
  FIELD(BYTE,ally,0x1d60)=1;
  FIELD(unsigned,p1_mod,0xbadc18)=2;
  FIELD(Addr,p1_mod,0xbb1c08)=(Addr)ally;
  FIELD(unsigned,p1_mod,0xbb23f4)=2;
  FIELD(Addr,p1_mod,0xebd448)=0x1234;
  native_shrink(29);
  assert(!detach_calls && !remove_calls);
  retain_body=true;
  native_shrink(30);
  assert(detach_calls==1 && !remove_calls && FIELD(unsigned,p1_mod,0xbadc18)==2);
  retain_body=false; retain_slot=true;
  native_shrink(60);
  assert(detach_calls==2 && remove_calls==1 && FIELD(Addr,p1_mod,0xbb1c08)==(Addr)ally);
  assert(FIELD(unsigned,p1_mod,0xbb23f4)==2 && FIELD(Addr,p1_mod,0xebd448)==0x1234);
  retain_slot=false;
  native_shrink(90);
  assert(remove_calls==2 && !test_slots[3] && test_slots[0]==(Addr)human);
  assert(FIELD(unsigned,p1_mod,0xbadc18)==1 && !FIELD(Addr,p1_mod,0xbb1c08));
  assert(!FIELD(unsigned,p1_mod,0xbb23f4) && !FIELD(Addr,p1_mod,0xebd448));
  puts("PASS stock tail removal, detach and engine slot confirmation, AI roster/assignment cleanup");
}

static unsigned dispatched, fallback;
static void before_dispatch(Addr dispatcher,Addr message) {
  assert(dispatcher==0xbb && message==0xcc);
}
static void stock_dispatch(Addr dispatcher,Addr message) {
  assert(dispatcher==0xbb && message==0xcc);
  ++dispatched;
}
static void stock_fallback(void *request) { assert(request); ++fallback; }
static void test_team_dispatch(void) {
  assert(gameplay_install(p1_mod,P1_TEAM,player_hooks,P1_NHOOK,"frame-team"));
  FIELD(Addr,p1_mod,0xe6a1f8)=(Addr)stock_dispatch;
  STUB(p1_mod,0xea5f0,before_dispatch);
  STUB(p1_mod,0x111630,stock_fallback);
  STUB(p1_mod,0x8aa3d,frame_yes);
  for(unsigned disposition=0;disposition<3;disposition++) {
    reset_frame();
    frame_gpr[AX]=disposition;
    frame_gpr[R15]=0xbb;
    frame_gpr[R14]=0xcc;
    frame_gpr[SI]=0;
    dispatched=fallback=0;
    assert(run(0x8a991));
    assert(dispatched==(disposition!=2) && fallback==(disposition==1));
  }
  puts("PASS deferred team capture bypasses both native dispatch and fallback, other messages keep stock behavior");
}

/* The offline mod's reply builder backs the team selection dialog. Capture
   the payload at the game send boundary, including the actual team readback. */
static int reply_result;
static unsigned reply_team, replies, destroyed;

static void init_reply(Addr msg, unsigned realm, unsigned type, unsigned target) {
  assert(msg && realm==0x802ae469 && type==0xcad89984 && target==0xff);
}
static BYTE send_reply(Addr connection, Addr msg) {
  assert(connection==0x98760 && FIELD(Addr,msg,0)==spot_game+0x2cfae80);
  reply_result=FIELD(int,msg,0x4c);
  reply_team=FIELD(unsigned,msg,0x50);
  ++replies;
  return 1;
}
static void destroy_reply(Addr msg) {
  assert(FIELD(Addr,msg,0)==spot_game+0x2cfae80);
  ++destroyed;
}

static void test_team_response(void) {
  const unsigned offsets[]={0x66215c0,0x6411220,0x6622110};
  for(unsigned i=0;i<3;i++)
    assert(VirtualAlloc((void *)((spot_game+offsets[i])&~(Addr)4095),4096,MEM_COMMIT,PAGE_EXECUTE_READWRITE));
  STUB(spot_game,offsets[0],init_reply);
  STUB(spot_game,offsets[1],send_reply);
  STUB(spot_game,offsets[2],destroy_reply);
  void (*respond)(Addr,int,unsigned)=(void (*)(Addr,int,unsigned))(p1_mod+0x12b260);
  respond(0x98760,-1,2);
  assert(replies==1 && destroyed==1 && reply_result==-1 && reply_team==2);
  respond(0x98760,4,1);
  assert(replies==2 && destroyed==2 && reply_result==4 && reply_team==1);
  puts("PASS stock switch-team response serializer, result and actual team");
}

enum { MOTOR_BOT=7, MOTOR_SEATS=5 };
static BYTE motor_hull[0x300], motor_seats[MOTOR_SEATS][0xc0], motor_input[0x20];
static Addr motor_entries[MOTOR_SEATS];
static CrewSnapshot motor_snapshot;
static unsigned motor_enters, motor_exit_keys, motor_drive_calls, motor_clear_calls;
static unsigned motor_passenger_calls, motor_updates;
static int motor_result, motor_offered_seat;
static BYTE motor_driver_wants_exit;

static int motor_eligibility(Addr soldier,Addr entity) {
  assert(soldier==(Addr)body && entity==(Addr)motor_hull);
  return motor_offered_seat;
}
static unsigned motor_fixed_team(Addr entity,unsigned team,unsigned flag) {
  (void)team;
  assert(entity==(Addr)motor_hull && !flag);
  return 1;
}

static BYTE motor_enter(Addr player,Addr entity,unsigned seat) {
  assert(player==(Addr)ally && entity==(Addr)motor_hull && seat<MOTOR_SEATS);
  ++motor_enters;
  if (motor_result<0) return 0;
  if (!motor_result) return 1; /* engine accepted a request without confirming an occupant */
  unsigned old=FIELD(unsigned,player,0x1d30);
  if (old<MOTOR_SEATS && FIELD(Addr,motor_seats[old],0xa8)==player) FIELD(Addr,motor_seats[old],0xa8)=0;
  assert(!FIELD(Addr,motor_seats[seat],0xa8));
  FIELD(Addr,motor_seats[seat],0xa8)=player;
  FIELD(Addr,player,0x1d38)=FIELD(Addr,player,0x1d58)=entity;
  FIELD(unsigned,player,0x1d30)=seat;
  return 1;
}
static BYTE motor_info(Addr entity,CrewSnapshot *out) {
  assert(entity==(Addr)motor_hull);
  *out=motor_snapshot;
  return 1;
}
static unsigned motor_class(const char *model,const char *unused) {
  (void)unused;
  return !strcmp(model,motor_snapshot.model) ? 2 : 0;
}
static BYTE motor_other_class(const char *model) { (void)model; return 0; }
static void motor_clear(unsigned bot,BYTE enabled) {
  assert(bot==MOTOR_BOT && !enabled);
  ++motor_clear_calls;
}
static void motor_update(unsigned bot,const CrewSnapshot *v) {
  assert(bot==MOTOR_BOT && v->entity==(Addr)motor_hull);
  ++motor_updates;
}
static BYTE motor_drive(Addr player,unsigned bot,const CrewSnapshot *v,float dt) {
  assert(player==(Addr)ally && bot==MOTOR_BOT && v->entity==(Addr)motor_hull && dt>0);
  assert(FIELD(unsigned,ally,0x1d30)==0 && FIELD(Addr,motor_seats[0],0xa8)==player);
  ++motor_drive_calls;
  return motor_driver_wants_exit;
}
static void motor_weapon(Addr player,unsigned bot,const CrewSnapshot *v,unsigned seat,float dt) {
  assert(player==(Addr)ally && bot==MOTOR_BOT && v->entity==(Addr)motor_hull && dt>0);
  if (seat) ++motor_passenger_calls;
}
static unsigned motor_config(const char *section,const char *key,unsigned fallback,const void *unused) {
  (void)unused;
  assert(!strcmp(section,"Bots") && !strcmp(key,"VehicleDrive"));
  return fallback;
}
static void motor_key(Addr input,unsigned key,BYTE on) {
  assert(input==p1_mod+0xbb27f0+MOTOR_BOT*0x1000 && key==0x5bdca916 && on);
  ++motor_exit_keys;
}
static void motor_schedule(Addr player,Addr soldier) {
  assert(player==(Addr)ally && soldier==(Addr)body);
}

static BYTE *motor_ride(void) { return (BYTE *)(p1_mod+0x7f38a0+MOTOR_BOT*0x680); }

static bool board_from_foot(int seat,unsigned kind) {
  reset_frame();
  memcpy((void *)(bp-0x10),&motor_snapshot,sizeof(motor_snapshot));
  FIELD(Addr,bp,-0x70)=(Addr)ally;
  FIELD(Addr,bp,-0x40)=(Addr)body;
  motor_offered_seat=seat;
  frame_gpr[AX]=FIELD(Addr,p1_mod,MOD_TICK); frame_gpr[DI]=(Addr)motor_entries;
  frame_gpr[BX]=(Addr)motor_hull; frame_gpr[R12]=(Addr)motor_input;
  frame_gpr[R13]=(Addr)motor_ride(); frame_gpr[R14]=kind; frame_gpr[R15]=MOTOR_BOT;
  return run(0x6d0b9);
}

static void reset_motor(void) {
  memset(motor_seats,0,sizeof(motor_seats));
  memset(motor_ride(),0,0x680);
  memset(motor_input,0xcc,sizeof(motor_input));
  memset(seat_grace,0,sizeof(seat_grace));
  FIELD(Addr,ally,0x1d18)=FIELD(Addr,ally,0x1d58)=(Addr)body;
  FIELD(Addr,ally,0x1d38)=0;
  FIELD(unsigned,ally,0x1d30)=0xffff;
  FIELD(unsigned,ally,0x1c34)=1;
  FIELD(Addr,ally,0x38)=UINT64_C(0x4246314400000008);
  FIELD(Addr,motor_ride(),0)=(Addr)body;
  FIELD(Addr,motor_ride(),8)=(Addr)motor_hull;
  FIELD(unsigned,motor_ride(),0x18)=FIELD(unsigned,p1_mod,MOD_GENERATION);
  FIELD(unsigned,motor_ride(),0x1c)=2;
  FIELD(unsigned,motor_ride(),0x20)=FIELD(unsigned,p1_mod,0xebf410+4*MOTOR_BOT);
  FIELD(Addr,p1_mod,MOD_TICK)=1000;
  motor_enters=motor_exit_keys=motor_drive_calls=motor_clear_calls=motor_passenger_calls=motor_updates=0;
  motor_result=1;
  motor_driver_wants_exit=0;
}

static void test_motor_boarding(void) {
  repair_mod=vehicle_mod=p1_mod;
  seat_ready_cached=1;
  repair_delay_ms=1500;
  FIELD(Addr,p1_mod,0xbadbe8)=(Addr)body;
  FIELD(Addr,p1_mod,0xbb1c00+8*MOTOR_BOT)=(Addr)ally;
  FIELD(unsigned,p1_mod,0xbadc18)=MOTOR_BOT+1;
  for (unsigned i=0;i<MOTOR_SEATS;++i) motor_entries[i]=(Addr)motor_seats[i];
  motor_snapshot=(CrewSnapshot){.entity=(Addr)motor_hull,.seats=(Addr)motor_entries,
                               .count=MOTOR_SEATS,.team=1,.model="Gameplay/Vehicles/GBR_MarkV/GBR_MarkV"};
  assert(gameplay_install(p1_mod,1,repair_hooks,R2_NHOOK,"motor-frame"));
  STUB(p1_mod,0x6d248,frame_no);
  STUB(p1_mod,0x6d5a8,frame_yes);
  STUB(p1_mod,0x117f70,motor_clear);
  STUB(p1_mod,0x104060,motor_info);
  STUB(p1_mod,0xd22d0,motor_fixed_team);
  STUB(p1_mod,0x730c0,motor_other_class);
  STUB(p1_mod,0x7f4c0,motor_other_class);
  STUB(p1_mod,0x7d6a0,motor_class);
  STUB(p1_mod,0xeb1f0,motor_update);
  STUB(p1_mod,0x9e360,motor_config);
  STUB(p1_mod,0x922e0,motor_drive);
  STUB(p1_mod,0x98250,motor_weapon);
  STUB(p1_mod,0x139f40,motor_schedule);
  assert(VirtualAlloc((void *)((spot_game+0xd461d0)&~(Addr)4095),4096,MEM_COMMIT,PAGE_EXECUTE_READWRITE));
  assert(VirtualAlloc((void *)((spot_game+0x62f5a20)&~(Addr)4095),4096,MEM_COMMIT,PAGE_EXECUTE_READWRITE));
  STUB(spot_game,0xd461d0,motor_enter);
  STUB(spot_game,0x62f5a20,motor_eligibility);
  STUB(spot_game,0x61b74e0,motor_key);
  STUB(spot_game,0x61d3b70,motor_key);
  BYTE (*mounted)(Addr,unsigned,float)=(BYTE (*)(Addr,unsigned,float))(p1_mod+0x85050);

  reset_motor();
  assert(!board_from_foot(-1,2) && !board_from_foot(3,1) && !board_from_foot(MOTOR_SEATS,2));
  motor_snapshot.team=2;
  assert(!board_from_foot(3,2));
  motor_snapshot.team=1;
  FIELD(Addr,ally,0x1d58)=(Addr)motor_hull;
  assert(!board_from_foot(3,2));
  FIELD(Addr,ally,0x1d58)=(Addr)body;
  FIELD(Addr,p1_mod,0xbb1c00+8*MOTOR_BOT)=(Addr)human;
  assert(!board_from_foot(3,2));
  FIELD(Addr,p1_mod,0xbb1c00+8*MOTOR_BOT)=(Addr)ally;
  SeatGrace *grace=seat_state(&motor_snapshot,GetTickCount64());
  grace->human_at=GetTickCount64();
  assert(!board_from_foot(3,2));
  memset(seat_grace,0,sizeof(seat_grace));
  FIELD(Addr,motor_seats[0],0xa8)=(Addr)human;
  assert(!board_from_foot(3,2));
  FIELD(Addr,motor_seats[0],0xa8)=0;
  FIELD(Addr,motor_seats[3],0xa8)=(Addr)human;
  assert(!board_from_foot(3,2) && !motor_enters);
  FIELD(Addr,motor_seats[3],0xa8)=0;
  motor_result=-1;
  assert(!board_from_foot(3,2) && motor_enters==1);
  motor_result=0;
  assert(!board_from_foot(3,2) && motor_enters==2 && !motor_clear_calls && motor_input[0]==0xcc);
  reset_motor();
  assert(board_from_foot(0,2) && motor_enters==1 && FIELD(Addr,motor_seats[0],0xa8)==(Addr)ally);
  reset_motor();
  assert(board_from_foot(3,2) && motor_enters==1 && motor_clear_calls==1);
  assert(FIELD(Addr,motor_ride(),8)==0 && FIELD(Addr,motor_ride(),0x10)==(Addr)motor_hull);
  assert(FIELD(unsigned,motor_ride(),0x1c)==0 && FIELD(Addr,motor_ride(),0x48)==1000);
  for (unsigned i=0;i<0x14;++i) assert(!motor_input[i]);
  assert(motor_input[0x14]==0xcc && FIELD(Addr,motor_seats[3],0xa8)==(Addr)ally);

  /* Use the full stock mounted dispatch, including the native exit-input emission
     when a passenger has no driver and its normal exit timer has expired. */
  ++FIELD(Addr,p1_mod,MOD_TICK);
  assert(mounted((Addr)ally,MOTOR_BOT,1.0f/30));
  assert(motor_updates==1 && motor_passenger_calls==1 && motor_enters==1 && !motor_exit_keys);
  grace=seat_state(&motor_snapshot,GetTickCount64());
  grace->vacant_at=GetTickCount64()-repair_delay_ms-1;
  ++FIELD(Addr,p1_mod,MOD_TICK);
  assert(mounted((Addr)ally,MOTOR_BOT,1.0f/30));
  assert(motor_enters==2 && !FIELD(Addr,motor_seats[3],0xa8));
  assert(FIELD(Addr,motor_seats[0],0xa8)==(Addr)ally && !FIELD(unsigned,ally,0x1d30));
  ++FIELD(Addr,p1_mod,MOD_TICK);
  assert(mounted((Addr)ally,MOTOR_BOT,1.0f/30));
  assert(motor_drive_calls==1 && !motor_exit_keys);
  /* The real ground driver's nonzero return requests a dismount, e.g. at
     0x96745 after it has abandoned a route. The vacancy grace is over. */
  motor_driver_wants_exit=1;
  assert(mounted((Addr)ally,MOTOR_BOT,1.0f/30));
  assert(motor_drive_calls==2 && motor_exit_keys==2);
  /* A human may enter the driver seat after the bot boards. */
  reset_motor();
  FIELD(Addr,motor_ride(),0x50)=2000;
  assert(board_from_foot(3,2) && FIELD(Addr,motor_ride(),0x50)==2000);
  FIELD(Addr,motor_seats[0],0xa8)=(Addr)human;
  assert(mounted((Addr)ally,MOTOR_BOT,1.0f/30));
  assert(motor_enters==1 && motor_passenger_calls==1 && !motor_drive_calls && !motor_exit_keys);
  assert(FIELD(Addr,motor_seats[0],0xa8)==(Addr)human && FIELD(Addr,motor_seats[3],0xa8)==(Addr)ally);
  /* Already mounted with an expired dismount timer when the driver leaves.
     The passenger keeps using its weapon while the next driver is selected. */
  FIELD(Addr,motor_ride(),0x50)=0;
  FIELD(Addr,motor_seats[0],0xa8)=0;
  ++FIELD(Addr,p1_mod,MOD_TICK);
  assert(mounted((Addr)ally,MOTOR_BOT,1.0f/30));
  assert(motor_enters==1 && motor_passenger_calls==2 && !motor_exit_keys);
  motor_result=0; /* accepted by the service, no actual seat transfer */
  grace=seat_state(&motor_snapshot,GetTickCount64());
  grace->vacant_at=GetTickCount64()-repair_delay_ms-1;
  assert(mounted((Addr)ally,MOTOR_BOT,1.0f/30));
  assert(motor_enters==2 && !motor_exit_keys && motor_passenger_calls==3 && !motor_drive_calls);
  motor_result=-1; /* a sustained rejection permits the original dismount */
  grace->vacant_at=GetTickCount64()-repair_delay_ms-1401; /* seat 3's stagger */
  grace->retry_at=0;
  assert(mounted((Addr)ally,MOTOR_BOT,1.0f/30));
  assert(motor_enters==3 && motor_exit_keys==2 && !motor_drive_calls);
  /* Reclaim a particular gunner on a full hull. A lost roster-tick request
     is redelivered by the real mounted exit-input emitter to that bot only. */
  unsigned site=0;
  while (site<P1_NHOOK && player_hooks[site].rva!=0x85add) ++site;
  assert(site<P1_NHOOK && gameplay_install(p1_mod,P1_SEAT,&player_hooks[site],1,"mounted-yield"));
  reset_motor();
  assert(board_from_foot(3,2));
  FIELD(Addr,human,0)=spot_game+PLAYER_VT;
  FIELD(Addr,human,0x38)=FIELD(Addr,p1_mod,MOD_LOCAL_ID)=123;
  FIELD(unsigned,human,0x1c34)=1; FIELD(unsigned,human,0x1d30)=0;
  FIELD(Addr,human,0x1d38)=(Addr)motor_hull;
  FIELD(Addr,motor_hull,0x1c0)=(Addr)motor_entries;
  for (unsigned i=0;i<MOTOR_SEATS;++i) if (i!=3) FIELD(Addr,motor_seats[i],0xa8)=(Addr)motor_seats[i];
  FIELD(Addr,motor_seats[0],0xa8)=(Addr)human;
  FIELD(Addr,motor_ride(),0x50)=99999;
  player_seat((Addr)human,(Addr)motor_hull,1u<<3,GetTickCount64());
  assert(motor_exit_keys==2 && mounted_yield_bot==(Addr)ally);
  assert(mounted((Addr)ally,MOTOR_BOT,1.0f/30) && motor_exit_keys==2);
  mounted_yield.retry_at=0;
  assert(mounted((Addr)ally,MOTOR_BOT,1.0f/30) && motor_exit_keys==4);
  FIELD(Addr,human,0x1d38)=0;
  mounted_yield.retry_at=0;
  assert(mounted((Addr)ally,MOTOR_BOT,1.0f/30) && motor_exit_keys==4);
  clear_seat_request();
  puts("PASS native boarding, driver vacancy, gunner updates, full-hull yield and driver dispatch");
}

static int planned_class;
static unsigned test_plan(Addr player,unsigned index,Addr kits,unsigned preferred) {
  assert(player==(Addr)ally && index==4 && kits && preferred==2);
  return (unsigned)planned_class;
}

static void test_infantry_loadout(void) {
  BYTE kit_data[0x30]={0};
  Addr table[]={UINT64_C(4)<<32,0x111,0x222,0x333,0x444};
  FIELD(Addr,kit_data,0x28)=(Addr)(table+1);
  assert(gameplay_install(p1_mod,3,loadout_hooks,LOADOUT_NHOOK,"frame-loadout"));
  STUB(p1_mod,0x7c710,test_plan);
  STUB(p1_mod,0xf64dd,frame_yes); /* Native f64d9 stores the selected class. */
  banned_classes=5;
  for (planned_class=0;planned_class<=7;planned_class++) {
    reset_frame();
    frame_gpr[CX]=(Addr)ally; frame_gpr[DX]=4; frame_gpr[R8]=(Addr)kit_data; frame_gpr[R9]=2;
    assert(run(0xf64d4));
    unsigned expected=(planned_class==0 || planned_class==2) ? 3 : (unsigned)planned_class;
    assert((unsigned)frame_gpr[AX]==expected);
  }
  planned_class=2; table[4]=0; table[2]=0;
  assert(bot_infantry_class((Addr)ally,4,(Addr)kit_data,2)==UINT32_MAX);
  assert(!parse_id_list(L"valid,",banned_weapons,LOADOUT_MAX_WEAPONS,&weapon_count) && !weapon_count);
  assert(!parse_id_list(L"bad/path",banned_weapons,LOADOUT_MAX_WEAPONS,&weapon_count) && !weapon_count);
  assert(parse_id_list(L"RemingtonM10, U_M1911",banned_weapons,LOADOUT_MAX_WEAPONS,&weapon_count) && weapon_count==2);
  assert(weapon_is_banned("Gameplay/Weapons/SideArms/ColtM1911/U_M1911"));
  assert(!weapon_is_banned("Gameplay/Weapons/Shotguns/RemingtonM100/U_Other"));
  /* The published list is no longer capped at 16 entries; overflow still invalidates. */
  {
    static WCHAR many[LOADOUT_MAX_WEAPONS*8];
    many[0]=0;
    for (unsigned i=0;i<LOADOUT_MAX_WEAPONS;i++) {
      WCHAR item[24];
      if (i) wcscat(many,L",");
      swprintf(item,24,L"U_W%u",i);
      wcscat(many,item);
    }
    assert(parse_id_list(many,banned_weapons,LOADOUT_MAX_WEAPONS,&weapon_count) && weapon_count==LOADOUT_MAX_WEAPONS);
    assert(weapon_is_banned("Gameplay/Weapons/SMG/MP18/U_W255"));
    wcscat(many,L",U_Extra");
    assert(!parse_id_list(many,banned_weapons,LOADOUT_MAX_WEAPONS,&weapon_count) && !weapon_count);
    assert(parse_id_list(L"RemingtonM10, U_M1911",banned_weapons,LOADOUT_MAX_WEAPONS,&weapon_count) && weapon_count==2);
  }

  /* Enter the native candidate branch with its spawn-frame class slot set. */
  unsigned entry=0x206000;
  memcpy((void *)(p1_mod+entry),"\x44\x89\x54\x24\x7c",5); /* mov [rsp+7c],r10d */
  STUB(p1_mod,entry+5,p1_mod+0xf6ac8);
  STUB(p1_mod,0xf6d64,frame_no);
  STUB(p1_mod,0xf6b67,frame_yes);
  STUB(p1_mod,0xf6ad2,frame_yes);
  for (unsigned slot=0;slot<=5;slot++) for (unsigned kit=0;kit<=6;kit++) {
    reset_frame();
    strcpy((char *)(bp+0x540),"XPack/Weapons/Shotguns/RemingtonM10/U_RemingtonM10_Slug");
    frame_gpr[R12]=slot; frame_gpr[R10]=kit;
    assert(run(entry)==(slot>=2 || kit>=4));
  }
  /* The gadget list only vetoes the items it names, and only above slot 1. */
  assert(parse_id_list(L"FlareGun, Mortar",banned_gadgets,LOADOUT_MAX_GADGETS,&gadget_count) && gadget_count==2);
  plan_is_bot=true;
  for (unsigned slot=0;slot<=5;slot++) {
    reset_frame();
    strcpy((char *)(bp+0x540),"Gameplay/Weapons/SMG/MP18/U_MP18");
    frame_gpr[R12]=slot; frame_gpr[R10]=1;
    assert(run(entry)==1);   /* an unlisted path is never vetoed */
  }
  for (unsigned slot=0;slot<=5;slot++) {
    reset_frame();
    strcpy((char *)(bp+0x540),"Gameplay/Gadgets/Support/Mortar/U_Mortar_HE");
    frame_gpr[R12]=slot; frame_gpr[R10]=1;
    assert(run(entry)==(slot<2));   /* the listed gadget is only dropped past slot 1 */
  }
  plan_is_bot=false;
  reset_frame();
  strcpy((char *)(bp+0x540),"Gameplay/Gadgets/Support/Mortar/U_Mortar_HE");
  frame_gpr[R12]=2; frame_gpr[R10]=1;
  assert(run(entry)==1);     /* the local player always keeps a stock build */
  plan_is_bot=true;
  assert(!bot_weapon_blocked("Gameplay/Weapons/SMG/MP18/U_MP18",0,1));
  assert(!bot_weapon_blocked("Gameplay/Weapons/SMG/MP18/U_MP18",0,7));
  assert(bot_weapon_blocked("Gameplay/Gadgets/Support/Mortar/U_Mortar_HE",2,1));
  assert(bot_weapon_blocked("Xpack/Gameplay/Gadgets/Scout/FlareGun/U_FlareGun",5,1));
  assert(!bot_weapon_blocked("Gameplay/Gadgets/Support/Ammo/U_AmmoBag",2,1));
  assert(!bot_weapon_blocked("Gameplay/Gadgets/Support/Mortar/U_Mortar_HE",1,1));
  assert(gadget_is_banned("Gameplay/Gadgets/Support/Mortar/U_Mortar_HE"));
  assert(!weapon_is_banned("Gameplay/Gadgets/Support/Mortar/U_Mortar_HE"));
  /* A stock default may survive when both candidate passes find no weapon. */
  BYTE rows[2*0x60]={0}, primary[0x18]={0}, secondary[0x18]={0};
  FIELD(Addr,rows,8)=(Addr)primary;
  FIELD(Addr,rows,0x68)=(Addr)secondary;
  FIELD(Addr,primary,0x10)=(Addr)"Gameplay/Weapons/SMG/MP18/U_MP18";
  FIELD(Addr,secondary,0x10)=(Addr)"Gameplay/Weapons/SideArms/ColtM1911/U_M1911";
  table[2]=0x222; table[4]=0x444;
  banned_classes=5; planned_class=1;
  assert(bot_infantry_class((Addr)ally,4,(Addr)kit_data,2)==1);
  assert(!verify_infantry_weapons((Addr)rows,(Addr)(rows+sizeof(rows)),4,1));
  assert(bot_infantry_class((Addr)ally,4,(Addr)kit_data,2)==3);
  assert(!verify_infantry_weapons((Addr)rows,(Addr)(rows+sizeof(rows)),4,3));
  assert(bot_infantry_class((Addr)ally,4,(Addr)kit_data,2)==UINT32_MAX);
  FIELD(uint64_t,p1_mod,MOD_TICK)+=150;
  assert(bot_infantry_class((Addr)ally,4,(Addr)kit_data,2)==1);
  FIELD(Addr,secondary,0x10)=(Addr)"Gameplay/Weapons/SideArms/LugerP08/U_LugerP08";
  assert(verify_infantry_weapons((Addr)rows,(Addr)(rows+sizeof(rows)),4,1));
  weapon_count=gadget_count=0; banned_classes=0; weighted_classes=true;
  class_weights[0]=0; class_weights[1]=15; class_weights[2]=85; class_weights[3]=0;
  unsigned counts[4]={0};
  for (unsigned i=0;i<100;i++) ++counts[weighted_class((Addr)(table+1),4,0,i)];
  assert(counts[0]==0 && counts[1]==15 && counts[2]==85 && counts[3]==0);
  assert(weighted_class((Addr)(table+1),4,2,0)==2);
  assert(weighted_class((Addr)(table+1),4,6,0)==UINT32_MAX);
  faction_mode=2; team1_side=ENTENTE; smoke_chance=100; prefer_at=true;
  const char *mp="X/MP18/U_MP18_Trench", *colt="X/M1911/U_M1911", *shared="X/MauserC96/U_MauserC96";
  for (unsigned team=1;team<=2;team++) {
    FIELD(unsigned,ally,0x1c34)=team;
    assert(bot_infantry_class((Addr)ally,4,(Addr)kit_data,2)<4);
    assert(bot_weapon_blocked(mp,0,0)==(team==1) && bot_weapon_blocked(colt,1,0)==(team==2));
    assert(!bot_weapon_blocked(shared,1,0) && bot_weapon_blocked("X/Missing/U_Missing",0,0));
  }
  team1_side=CENTRAL;
  assert(bot_infantry_class((Addr)ally,4,(Addr)kit_data,2)<4 && plan_side==ENTENTE && plan_smoke);
  assert(!verify_infantry_weapons((Addr)rows,(Addr)(rows+sizeof(rows)),4,1));
  faction_mode=1; assert(!bot_weapon_blocked(mp,0,0) && !preferred_asset(mp,0,0));
  assert(preferred_asset(shared,1,0) && preferred_asset(colt,1,0));
  assert(gameplay_install(p1_mod,1,crate_hooks,CRATE_NHOOK,"test_loadout_preferences"));
  STUB(p1_mod,0xf6a3b,frame_yes); STUB(p1_mod,0xf6be0,frame_yes); STUB(p1_mod,0xf6d64,frame_no);
  STUB(p1_mod,entry+5,p1_mod+0xf6a33);
  reset_frame(); frame_gpr[R12]=2; frame_gpr[R10]=0;
  assert(run(entry) && (unsigned)frame_gpr[R14]==UINT32_MAX);
  frame_gpr[R10]=1; assert(run(entry) && frame_gpr[R14]==0);
  STUB(p1_mod,entry+5,p1_mod+0xf6bd3);
  frame_gpr[R14]=UINT32_MAX; frame_gpr[R10]=0;
  for (unsigned i=0;i<5;i++) {
    const char *id[]={"U_BreechGun","U_ATGrenade","U_Dynamite","U_ATMine","U_BreechGun_Flak"};
    snprintf((char *)(bp+0x540),128,"G/Tools/%s",id[i]);
    assert(run(entry)==(i!=4));
  }
  frame_gpr[R12]=6; strcpy((char *)(bp+0x540),"G/Smoke/U_SmokeGrenade");
  assert(run(entry) && prefer_slot(6,0));
  plan_smoke=false; assert(!prefer_slot(6,0));
  plan_is_bot=false; assert(!prefer_slot(2,0) && !bot_weapon_blocked(mp,0,0));
  puts("PASS weighted/native class, team remap, strict vs loose, AT/smoke extra pass and human exclusion");
  puts("PASS native infantry class planning and both weapon slots; vehicle kits and gadgets keep their stock selection");
}

int main(int argc,char **argv) {
  if (argc!=2) { fprintf(stderr,"Usage: %s unpacked-rva-image.bin\n",argv[0]); return 2; }
  p1_mod=(Addr)VirtualAlloc(NULL,0x7200000,MEM_RESERVE,PAGE_NOACCESS);
  spot_game=(Addr)VirtualAlloc(NULL,0x8c00000,MEM_RESERVE,PAGE_NOACCESS);
  assert(p1_mod && spot_game);
  assert(VirtualAlloc((void *)p1_mod,0xf00000,MEM_COMMIT,PAGE_EXECUTE_READWRITE));
  /* CPU feature dispatch used by the stock sin/cos functions, baseline SSE2. */
  assert(VirtualAlloc((void *)(p1_mod+0x71b1000),0x3000,MEM_COMMIT,PAGE_READWRITE));
  FILE *raw=fopen(argv[1],"rb");
  assert(raw && fread((void *)p1_mod,1,0x300000,raw)==0x300000);
  fclose(raw);
  wcscpy(g_patchpath,L"patches/bf1bot_patches.txt");
  assert(load_patches());
  for (int i=0;i<g_npatch;i++) assert(patch_preflight((HMODULE)p1_mod,0xf00000,&g_patches[i]));
  assert(patch_commit((HMODULE)p1_mod));
  assert(gameplay_install(p1_mod,1,supply_hooks,SUPPLY_NHOOK,"frame-supply"));
  aa_pause_ticks=6;
  assert(gameplay_install(p1_mod,1,&aa_pause_hook,1,"frame-AA"));
  const unsigned offsets[]={0x8beaac0,0x61b74e0,0x61d4080,0x61d3b70};
  for(unsigned i=0;i<4;i++)
    assert(VirtualAlloc((void *)((spot_game+offsets[i])&~(Addr)4095),4096,MEM_COMMIT,PAGE_EXECUTE_READWRITE));
  STUB(spot_game,offsets[0],can_fire);
  STUB(spot_game,offsets[1],enable_action);
  STUB(spot_game,offsets[2],analog_action);
  STUB(spot_game,offsets[3],digital_action);
  FIELD(Addr,p1_mod,0xeca360)=spot_game;
  FIELD(Addr,human,0)=FIELD(Addr,ally,0)=spot_game+PLAYER_VT;
  FIELD(Addr,p1_mod,MOD_LOCAL_ID)=FIELD(Addr,human,0x38)=123;
  FIELD(Addr,ally,0x38)=UINT64_C(0x4246314400000001);
  test_supply();
  test_movement();
  test_crate_delivery();
  test_aa();
  test_native_shrink();
  test_team_dispatch();
  test_team_response();
  test_motor_boarding();
  test_infantry_loadout();
  return 0;
}
