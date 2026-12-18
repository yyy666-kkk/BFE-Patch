/* Build with gcc -O2 -Iproxy proxy/tests/player_priority.c proxy/repair.S. */
#include <windows.h>
static ULONGLONG wall;
static ULONGLONG test_clock(void) { return wall; }
#define GetTickCount64 test_clock
#include "proxy.c"
#include <assert.h>

static BYTE human_data[0x1e40], bot_data[0x1e00], guest_data[0x1e00];
static Addr human=(Addr)human_data, bot=(Addr)bot_data, guest=(Addr)guest_data;
static BYTE soldier_data[0x220], health_data[0x30];
static Addr seat_slots[8], seat_objects[8], vehicle=0x777700;
static unsigned nseats, exits, entries, team_calls, team_capacity=1;
static bool deny_team, deny_seat;
static bool deny_assignment, deny_squad_leave, require_no_squad;
static unsigned refuse_assign_left;   /* reject the next transfers to refuse_assign_bot */
static Addr refuse_assign_bot;
static unsigned assignment_calls,squad_changes;
static Addr server_slots[255];
static bool simulate_teams, reenter_engine;
static unsigned nested_setters, nested_replies;
static void nested_roster(void);

static void stub(Addr at,Addr target) {
  assert(VirtualAlloc((void *)(at&~(Addr)4095),4096,MEM_COMMIT,PAGE_EXECUTE_READWRITE));
  memcpy((void *)at,"\xff\x25\0\0\0\0",6);
  memcpy((void *)(at+6),&target,8);
  FlushInstructionCache(GetCurrentProcess(),(void *)at,14);
}
static void seat(Addr p,unsigned i) {
  *(unsigned *)(p+0x1d30)=i;
  *(Addr *)(p+0x1d38)=vehicle;
  seat_slots[i]=p;
}
static BYTE snapshot(Addr v,void *out) {
  assert(v==vehicle);
  *(CrewSnapshot *)out=(CrewSnapshot){.entity=v,.seats=(Addr)seat_objects,.count=nseats,.team=1};
  return 1;
}
static BYTE enter(Addr p,Addr v,unsigned i) {
  assert(v==vehicle && i<nseats && !seat_slots[i]);
  ++entries;
  if (p==human && deny_seat) return 0;
  seat_slots[spot_int(p+0x1d30)]=0;
  seat(p,i);
  return 1;
}
static void issue_exit(unsigned i,unsigned action) {
  assert(i==0 && action==0x5bdca916);
  ++exits;
}
static BYTE enabled_byte(Addr a) { return *(BYTE *)a; }
static void assign(Addr p,unsigned team) {
  if (refuse_assign_left && (!refuse_assign_bot || p==refuse_assign_bot)) { --refuse_assign_left; return; }
  *(unsigned *)(p+0x1c34)=team;
}
static void reconcile_assignment(Addr p,unsigned team) {
  if (p==human) {
    ++assignment_calls;
    assert(player_squad(p)==0);
    if (deny_assignment) return;
  }
  assign(p,team);
}
static BYTE change_squad(Addr service,Addr p,unsigned squad,unsigned flags) {
  assert(service==spot_game+0x3a09840 && p==human && flags==0 && squad<=32);
  ++squad_changes;
  if (!squad && deny_squad_leave) return 0;
  *(unsigned *)(p+0x1de0+0x34)=squad;
  return 1;
}
static BYTE change(Addr service,Addr p,unsigned to,BYTE flag,BYTE notify) {
  assert(service==spot_game+0x3a09840 && p==human && flag==1 && notify==1);
  ++team_calls;
  unsigned members=0;
  unsigned slots=simulate_teams ? 255 : spot_int(p1_mod+0xbadc18);
  for (unsigned i=0;i<slots;++i) {
    Addr member=simulate_teams ? server_slots[i] : spot_ptr(p1_mod+0xbb1c00+i*sizeof(Addr));
    if (member && member!=p && spot_int(member+0x1c34)==to) ++members;
  }
  if (deny_team || members>=team_capacity || (require_no_squad && player_squad(p))) return 0;
  assign(p,to);
  if (reenter_engine) { ++nested_setters; nested_roster(); }
  return 1;
}
static void button(const BYTE *r) {
  if (!simulate_teams) return;
  unsigned before=*(const unsigned *)(r+0x24), to=*(const unsigned *)(r+0x20);
  if (!to) to=3-before;
  if (playing_team(to) && before!=to && before==spot_int(human+0x1c34))
    player_change_team(spot_game+0x3a09840,human,to,1,1);
}
static void no_log(const char *format,...) { (void)format; }

static void test_seats(void) {
  nseats=3;
  for (unsigned i=0;i<3;++i) seat_objects[i]=(Addr)&seat_slots[i]-0xa8;
  seat(human,1); seat(guest,0);
  player_seat(human,vehicle,1,wall);
  assert(!exits && !entries);                         /* A human owns F1. */
  seat(bot,0); assign(bot,2);
  player_seat(human,vehicle,1,wall);
  assert(!exits && !entries);                         /* Enemy bot. */
  assign(bot,1);
  player_seat(human,vehicle,3,wall);
  assert(seat_slots[0]==human && seat_slots[2]==bot && !exits && entries==2);
  nseats=2; seat(bot,0); seat(human,1);
  player_seat(human,vehicle,1,wall);
  player_seat(human,vehicle,0,++wall);
  assert(exits==1 && entries==2 && seat_slots[1]==human);
  seat(guest,0); player_seat(human,vehicle,0,++wall);
  assert(!seat_request.vehicle && seat_slots[0]==guest);
  seat(bot,0); player_seat(human,vehicle,1,++wall);
  seat_slots[0]=0; deny_seat=true;
  player_seat(human,vehicle,0,++wall);
  assert(seat_request.vehicle && entries==3);
  player_seat(human,vehicle,0,++wall);
  assert(entries==3);
  deny_seat=false; player_seat(human,vehicle,0,wall+=150);
  assert(seat_slots[0]==human && entries==4 && !seat_request.vehicle);
  seat(human,1); seat(bot,0); player_seat(human,vehicle,1,++wall);
  seat_slots[0]=0; player_seat(human,vehicle,0,wall+=1200);
  assert(seat_slots[1]==human && !seat_request.vehicle);
  /* A full vehicle, including a second human. Every mapped destination can
     be reclaimed without disturbing any of the other occupants. */
  nseats=8;
  for (unsigned dest=0;dest<nseats;++dest) {
    unsigned from=(dest+1)%nseats,other=(dest+2)%nseats;
    Addr before[8];
    for (unsigned i=0;i<nseats;++i) {
      seat_objects[i]=(Addr)&seat_slots[i]-0xa8;
      seat_slots[i]=(Addr)seat_objects+i+1;
    }
    seat(guest,other); seat(human,from); seat(bot,dest);
    memcpy(before,seat_slots,sizeof(before));
    unsigned old=exits;
    player_seat(human,vehicle,1u<<dest,++wall);
    assert(exits==old+1 && seat_slots[dest]==bot && seat_slots[other]==guest);
    seat_slots[dest]=0;
    player_seat(human,vehicle,0,++wall);
    assert(!seat_request.vehicle && seat_slots[dest]==human && !seat_slots[from]);
    for (unsigned i=0;i<nseats;++i) if (i!=from && i!=dest) assert(seat_slots[i]==before[i]);
  }
}

static BYTE reserved(Addr point,Addr p) { (void)point; return p==bot; }
static void test_deployment(void) {
  BYTE point1[0x340]={0}, point2[0x340]={0};
  Addr p=(Addr)point1, q=(Addr)point2, row=p1_mod+DEPLOY_ROWS, second=row+DEPLOY_STRIDE;
  deploy_grace_ms=5000; wall=10000;
  *(unsigned *)(p1_mod+MOD_GENERATION)=*(unsigned *)(p1_mod+0xa0cb70)=5;
  *(unsigned *)(p1_mod+DEPLOY_COUNT)=2; *(unsigned *)(p1_mod+0x7edff8)=2;
  *(Addr *)row=p; *(Addr *)second=q;
  *(unsigned *)(row+8)=1; *(unsigned *)(second+8)=2;
  point1[0x2bc]=point2[0x2bc]=1;
  observe_deploy(99,5,1,wall);
  assert(!player_deploy_enabled(p+0x2bc,row) && player_deploy_enabled(q+0x2bc,second));
  wall+=4999;
  assert(!player_deploy_enabled(p+0x2bc,row));
  ++wall;
  assert(player_deploy_enabled(p+0x2bc,row));
  /* Same points, different census order. */
  *(Addr *)second=p; *(unsigned *)(second+8)=1;
  *(Addr *)row=q; *(unsigned *)(row+8)=2;
  observe_deploy(99,5,1,wall);
  assert(player_deploy_enabled(p+0x2bc,second));
  assert(player_reserved(p,bot,reserved,"heavytank"));
  assert(!player_reserved(p,bot,reserved,"heavytank"));  /* stale plan during a new window */
  assert(!player_deploy_enabled(p+0x2bc,second));
  wall+=5000;
  assert(player_deploy_enabled(p+0x2bc,second));
  Addr reservation=human; *(Addr *)(point1+0x328)=(Addr)&reservation;
  observe_deploy(99,5,1,wall);
  reservation=0; assert(!player_deploy_enabled(p+0x2bc,second));
  *(unsigned *)(p1_mod+0x7edff8)=1;
  assert(player_deploy_enabled(p+0x2bc,second));
  *(unsigned *)(p1_mod+0x7edff8)=2;
  *(unsigned *)(p1_mod+MOD_GENERATION)=*(unsigned *)(p1_mod+0xa0cb70)=6;
  observe_deploy(100,6,1,wall+=6000);
  assert(!player_deploy_enabled(p+0x2bc,second));
}

/* Reproduce the native 149453 shrink and 1499db smaller-team allocation
   decisions until the real hook accepts the retained roster. */
static void settle_bots(unsigned wanted,unsigned humans1,unsigned humans2,unsigned expected,unsigned per_team) {
  unsigned *owned=(unsigned *)(p1_mod+0xbadc18), *assigned=(unsigned *)(p1_mod+0xbb23f0);
  for (unsigned step=0;step<520;++step) {
    unsigned teams[]={0,humans1,humans2};
    for (unsigned i=0;i<*owned;++i) ++teams[assigned[i]];
    unsigned target=player_bot_limit(wanted,255-humans1-humans2,255,teams);
    if (*owned==target) {
      assert(target==expected && teams[1]<=per_team && teams[2]<=per_team);
      return;
    }
    if (*owned>target) assigned[--*owned]=0;
    else assigned[(*owned)++]=teams[1]>teams[2] ? 2 : 1;
  }
  assert(!"roster did not settle");
}

static void test_team_limits(void) {
  unsigned *owned=(unsigned *)(p1_mod+0xbadc18), *assigned=(unsigned *)(p1_mod+0xbb23f0);
  unsigned teams[]={0,1,0};
  *owned=0;
  assert(player_bot_limit(20,254,255,teams)==20 && player_bot_limit(0,254,255,teams)==0);
  assert(player_bot_limit(63,254,255,teams)==63 && player_bot_limit(127,254,255,teams)==127);
  settle_bots(63,1,0,63,32);                         /* 32 vs 32 */
  settle_bots(127,1,0,127,64);                       /* SetBot increase */
  settle_bots(63,1,0,63,32);                         /* SetBot decrease */
  *owned=0;
  team_match_limit=64;
  assert(player_bot_limit(127,254,255,teams)==63);
  assert(player_bot_limit(63,61,64,teams)==61);        /* actual server slots already in use */
  team_match_limit=24;
  settle_bots(63,1,1,22,12);                         /* nonstandard lobby and two humans */
  team_match_limit=128;
  assert(player_bot_limit(127,254,255,teams)==127 && player_bot_limit(127,1,64,teams)<=1);
  assert(player_bot_limit(127,65,64,teams)==0);
  *owned=1; assigned[0]=2;
  team_match_limit=0;
}

static void test_teams(void) {
  test_team_limits();
  Addr soldier=(Addr)soldier_data, health=(Addr)health_data;
  *(Addr *)soldier=spot_game+SOLDIER_VT; *(Addr *)(soldier+0x210)=health;
  *(Addr *)health=spot_game+SOLDIER_HP_VT; *(float *)(health+0x20)=100;
  *(Addr *)(human+0x1d38)=*(Addr *)(bot+0x1d38)=0;
  assign(human,2); assign(bot,1); *(unsigned *)(p1_mod+0xbb23f0)=1;
  assert(VirtualAlloc((void *)((spot_game+SERVER_WORLD)&~(Addr)4095),4096,MEM_COMMIT,PAGE_READWRITE));
  *(Addr *)(spot_game+SERVER_WORLD)=90;
  BYTE r[0x30]={0};
  *(Addr *)(r+0x10)=human; *(unsigned *)(r+0x1c)=0x94f923a5;
  *(unsigned *)(r+0x24)=1;  /* button requested 0 = toggle */
  player_team_button(r);
  assert(choice.team==2 && choice.identity==spot_ptr(human+0x38));
  unsigned gen=choice.generation;
  assign(human,1); memset(human_data+0x1dc0,1,3);
  restore_team(human,choice.world,gen,2,wall);
  restore_team(human,100,gen+1,1,wall);
  assert(spot_int(human+0x1c34)==1);
  assign(human,2); restore_team(human,100,gen+1,2,wall);
  assert(choice.world==90 && choice.generation==gen);  /* initial team matches before native assignment */
  assign(human,1); restore_team(human,100,gen+1,2,wall);
  assert(spot_int(human+0x1c34)==2 && choice.world==90);
  assign(human,1); restore_team(human,100,gen+1,2,wall+=1000);
  assert(spot_int(human+0x1c34)==2);                 /* a second opening reassignment */
  *(Addr *)(human+0x1d18)=soldier;
  restore_team(human,100,gen+1,2,wall);
  assert(choice.world==100 && choice.generation==gen+1);
  *(Addr *)(spot_game+SERVER_WORLD)=101;
  *(unsigned *)(p1_mod+MOD_GENERATION)=gen+2;
  assign(human,1); restore_team(human,101,gen+2,2,wall+=1000);
  assert(spot_int(human+0x1c34)==1 && choice.world==100); /* no forced switch during a life */
  *(Addr *)(human+0x1d18)=0;
  *(unsigned *)(r+0x24)=2; player_team_button(r);     /* select team 1 while old restore is pending */
  restore_team(human,101,gen+2,2,wall);
  assert(choice.team==1 && choice.world==101 && spot_int(human+0x1c34)==1);
  player_leave("frontend");
  assert(!choice.team);
  *(unsigned *)(r+0x24)=1; assign(human,2);
  player_team_button(r); assert(choice.team==2);
  assign(human,1); player_team_button(r);             /* unsuccessful toggle */
  assert(choice.team==2);
}

/* The engine's player slots and the mod's bot-only table are independent.
   Reusing a bot index after removal gives it a new player object. */
static BYTE members[2][64][0x1e00], manager_data[0x300], context_data[0x80];
static BYTE connection_owner[0x20];
static bool incarnation[64];
static unsigned native_removals, native_spawns, last_removed_team, last_spawn_team;
static unsigned accepted_replies, failed_replies;
static bool hold_removal;
static unsigned removal_attempts, disabled_ticks;
static unsigned wanted_count=63;
static Addr game_world;
static unsigned game_generation;
#define BOT_COUNT (*(unsigned *)(p1_mod+0xbadc18))
#define BOT_TABLE ((Addr *)(p1_mod+0xbb1c00))
#define BOT_TEAMS ((unsigned *)(p1_mod+0xbb23f0))

static void add_member(unsigned team) {
  unsigned i=BOT_COUNT, slot=i+2;
  assert(i<64 && !server_slots[slot] && !BOT_TABLE[i]);
  incarnation[i]=!incarnation[i];
  Addr player=(Addr)members[incarnation[i]][i];
  memset((void *)player,0,0x1e00);
  *(Addr *)player=spot_game+PLAYER_VT;
  *(Addr *)(player+0x38)=UINT64_C(0x4246314400000001)+i;
  *(unsigned *)(player+0x1d08)=slot;
  memset((void *)(player+0x1dc0),1,3);
  server_slots[slot]=BOT_TABLE[i]=player;
  BOT_TEAMS[i]=team; assign(player,team);
  ++BOT_COUNT;
}

static void assert_roster(unsigned teams[3]) {
  memset(teams,0,3*sizeof(*teams));
  unsigned total=0;
  for (unsigned i=0;i<255;i++) if (server_slots[i]) {
    Addr player=server_slots[i];
    unsigned team=*(unsigned *)(player+0x1c34);
    assert(team<=2 && *(unsigned *)(player+0x1d08)==i);
    ++teams[team]; ++total;
    if (player!=human) {
      unsigned index=(unsigned)(*(Addr *)(player+0x38)&255)-1;
      assert(index<BOT_COUNT && BOT_TABLE[index]==player && BOT_TEAMS[index]==team);
    }
  }
  assert(server_slots[0]==human && total==BOT_COUNT+1);
  for (unsigned i=0;i<BOT_COUNT;i++) assert(BOT_TABLE[i] && playing_team(BOT_TEAMS[i]));
  for (unsigned i=BOT_COUNT;i<64;i++) assert(!BOT_TABLE[i] && !BOT_TEAMS[i]);
}

static void native_roster_scan(Addr manager,Addr slots,unsigned capacity) {
  assert(manager==(Addr)manager_data && slots==(Addr)server_slots && capacity==255);
}
static void disabled_roster_scan(Addr context,Addr manager) {
  assert(context==(Addr)context_data && manager==(Addr)manager_data);
  ++disabled_ticks;
}
static void nested_roster(void) {
  reenter_engine=false;
  player_roster_tick((Addr)manager_data,(Addr)server_slots,255);
  reenter_engine=true;
}
static BYTE raw_capture(Addr dispatcher,Addr raw,BYTE *out) {
  unsigned before=spot_int(human+0x1c34);
  TeamButton button={
    .dispatch=dispatcher,.connection=spot_ptr(raw+0x30),.player=human,
    .category=spot_int(raw+8),.type=spot_int(raw+12),.wanted=spot_int(raw+0x48),.before=before
  };
  memcpy(out,&button,sizeof(button));
  return playing_team(before);
}
static BYTE endpoints(TeamEndpoints *out) {
  *out=(TeamEndpoints){.server=(Addr)context_data,.server_owner=(Addr)connection_owner,
                       .world=game_world,.generation=game_generation};
  return 1;
}
static Addr lookup_local(Addr connection,unsigned index) {
  assert(connection==(Addr)(connection_owner+0x10) && index==0);
  return human;
}
static void reply(Addr connection,int result,unsigned team) {
  assert(connection==(Addr)(connection_owner+0x10) && team==spot_int(human+0x1c34));
  if (result==-1) ++accepted_replies;
  else { assert(result==4); ++failed_replies; }
  if (reenter_engine) { ++nested_replies; nested_roster(); }
}
static void team_frame(void) {
  unsigned teams[3];
  wall+=17;
  uint64_t tick=++*(uint64_t *)(p1_mod+MOD_TICK);
  if (*(BYTE *)(p1_mod+0x7ee01e)) {
    if (tick%30==0) team_disabled_tick((Addr)context_data,(Addr)manager_data);
    return;
  }
  player_roster_tick((Addr)manager_data,(Addr)server_slots,255);
  /* The stock bot scheduler at 1490da skips reconciliation when its only
     human has any of these three loading flags clear. */
  if (!human_data[0x1dc0] || !human_data[0x1dc1] || !human_data[0x1dc2]) return;
  assert_roster(teams);
  unsigned limit=player_bot_limit(wanted_count,254,255,teams);
  if (BOT_COUNT>limit && tick%30==0) {
    /* The machine-code removal, including refusal to clear a live/mismatched
       slot, is separately exercised by gameplay_frames.c. */
    unsigned i=BOT_COUNT-1;
    Addr p=BOT_TABLE[i];
    unsigned slot=*(unsigned *)(p+0x1d08);
    assert(server_slots[slot]==p && owned_bot(p,BOT_TEAMS[i])==(int)i);
    ++removal_attempts;
    if (hold_removal) { *(BYTE *)(p1_mod+0x7ee01e)=1; return; }
    last_removed_team=BOT_TEAMS[i];
    server_slots[slot]=0; BOT_TABLE[i]=0; BOT_TEAMS[i]=0;
    --BOT_COUNT; ++native_removals;
  } else if (BOT_COUNT<limit && tick%6==0) {
    last_spawn_team=teams[1]>teams[2] ? 2 : 1;
    add_member(last_spawn_team);
    ++native_spawns;
  }
}
static void frames(unsigned n) { while(n--) team_frame(); }

static void setup_lobby(unsigned player_team,bool tail_on_target) {
  player_leave("frontend");
  ++game_world; ++game_generation;
  *(Addr *)(spot_game+SERVER_WORLD)=*(Addr *)(p1_mod+0xcb0900)=game_world;
  *(unsigned *)(p1_mod+MOD_GENERATION)=game_generation;
  *(uint64_t *)(p1_mod+MOD_TICK)=0;
  *(BYTE *)(p1_mod+0x7ee01e)=0;
  *(unsigned *)(p1_mod+0xbb27e8)=wanted_count;
  *(unsigned *)(p1_mod+0x7edff8)=2;
  memset(server_slots,0,sizeof(server_slots));
  memset(BOT_TABLE,0,64*sizeof(*BOT_TABLE)); memset(BOT_TEAMS,0,64*sizeof(*BOT_TEAMS));
  BOT_COUNT=0;
  server_slots[0]=human; *(unsigned *)(human+0x1d08)=0;
  *(Addr *)(human+0x1d18)=*(Addr *)(human+0x1d38)=*(Addr *)(human+0x1d58)=0;
  memset((void *)(human+0x1dc0),1,3);
  assign(human,player_team);
  for (unsigned i=0;i<63;i++) add_member(i%2 ? 1 : 2);
  if (!tail_on_target) {
    assign(BOT_TABLE[1],2); BOT_TEAMS[1]=2;
    assign(BOT_TABLE[62],1); BOT_TEAMS[62]=1;
  }
  native_removals=native_spawns=last_removed_team=last_spawn_team=0;
  hold_removal=false; removal_attempts=disabled_ticks=0;
  deny_assignment=deny_squad_leave=require_no_squad=false;
  assignment_calls=squad_changes=0;
  *(unsigned *)(human+0x1de0+0x34)=0;
  accepted_replies=failed_replies=0;
  deny_team=false; team_capacity=32;
  frames(1); /* publish the actual native per-team census */
}
static unsigned select_team(unsigned to) {
  BYTE raw[0x50]={0}, out[sizeof(TeamButton)]={0};
  *(Addr *)raw=spot_game+0x2b44948;
  *(unsigned *)(raw+8)=TEAM_CATEGORY;
  *(unsigned *)(raw+12)=TEAM_REQUEST_TYPE;
  *(Addr *)(raw+0x30)=(Addr)(connection_owner+0x10);
  *(unsigned *)(raw+0x48)=to;
  unsigned disposition=player_team_capture(*(Addr *)(context_data+0x10),(Addr)raw,out);
  if (disposition==1) player_team_button(out);
  return disposition;
}
static void ui_activation(const char *map,bool spectator) {
  char message[256];
  snprintf(message,sizeof(message),"event [\"sparta.activated\",{\"isMultiplayer\":true,"
      "\"levelName\":\"Levels/MP/%s/%s\",\"isSpectator\":%s}]",map,map,spectator?"true":"false");
  team_ui_event("js %.*s",8000,message);
}
static void test_first_admission(void) {
  unsigned census[3];
  strcpy((char *)(p1_mod+0xbadc20),"MP_Scar");
  for (unsigned request=0;request<=1;request++) {
    setup_lobby(0,true);
    assert(select_team(request)==2); /* team 0 can choose the vacant side or request auto */
    frames(120);
    assert_roster(census);
    assert(spot_int(human+0x1c34)==1 && census[1]==32 && census[2]==32);
    assert(!native_removals && !native_spawns && accepted_replies==1 && !failed_replies);
    assert(choice.team==1 && choice.world==game_world && choice.generation==game_generation);
  }
  setup_lobby(0,true); frames(120);
  assert(spot_int(human+0x1c34)==0 && !native_removals);
  ui_activation("MP_Scar",true); frames(120);
  assert(spot_int(human+0x1c34)==0 && !native_removals);
  ui_activation("MP_Amiens",false); frames(120);
  assert(spot_int(human+0x1c34)==0 && !native_removals);
  setup_lobby(0,true); ui_activation("MP_Scar",false);
  human_data[0x1dc1]=0; frames(120);
  assert(spot_int(human+0x1c34)==0 && !native_removals);
  human_data[0x1dc1]=1; frames(60);
  assert(spot_int(human+0x1c34)==0);
  frames(50); assert_roster(census);
  assert(spot_int(human+0x1c34)==1 && census[1]==32 && census[2]==32);
  assert(!native_removals && !native_spawns && !accepted_replies && !failed_replies);
  assign(human,0); frames(140); /* voluntary spectator after already playing */
  assert(spot_int(human+0x1c34)==0 && !native_removals);

  setup_lobby(0,true); ui_activation("MP_Scar",false);
  deny_team=true;
  unsigned baseline_calls=team_calls;
  frames(110);
  assert(team_calls>baseline_calls && spot_int(human+0x1c34)==0);
  deny_team=false;
  frames(40);
  assert(spot_int(human+0x1c34)==1 && !native_removals && !native_spawns);
  assert(!accepted_replies && !failed_replies);

  /* Cold full server with 64 bots and a participant still on team 0. */
  wanted_count=64;
  setup_lobby(0,true); add_member(1); ui_activation("MP_Scar",false);
  frames(160); assert_roster(census);
  assert(spot_int(human+0x1c34)==1 && census[1]==32 && census[2]==32);
  assert(native_removals==1 && last_removed_team==1 && !native_spawns && !accepted_replies);
  wanted_count=63;
}
static void test_rejected_team_button(void) {
  for (unsigned mode=0;mode<=6;mode++) {
    setup_lobby(1,false);
    *(unsigned *)(p1_mod+0x7edff8)=mode;
    remember_team((TeamChoice){spot_ptr(human+0x38),game_world,game_generation,1});
    *(unsigned *)(human+0x1de0+0x34)=5;
    deny_team=true;
    assert(select_team(0)==2 && select_team(2)==2);
    frames(120);
    assert(spot_int(human+0x1c34)==2 && player_squad(human)==0);
    assert(native_removals==1 && native_spawns==1 && assignment_calls==1 && squad_changes==1);
    assert(accepted_replies==1 && !failed_replies && choice.team==(mode==2 ? 2u : 0u));
  }

  /* The room hint can exceed the actual map capacity. A successful ordinary
     switch on its first try costs no bot, a persistent rejection makes room
     once even though the hint says 32/64. */
  team_match_limit=128;
  setup_lobby(1,true); team_capacity=64;
  human_data[0x1dc1]=0;
  assert(select_team(2)==2); frames(120);
  assert(spot_int(human+0x1c34)==2 && accepted_replies==1 && !native_removals && !assignment_calls);
  setup_lobby(1,true); team_capacity=64; deny_team=true;
  assert(select_team(2)==2); frames(2); deny_team=false; frames(90);
  assert(spot_int(human+0x1c34)==2 && accepted_replies==1 && !native_removals && !assignment_calls);
  setup_lobby(1,true); deny_team=true;
  assert(select_team(2)==2); frames(120);
  assert(spot_int(human+0x1c34)==2 && accepted_replies==1 && native_removals==1 && assignment_calls==1);
  team_match_limit=0;

  setup_lobby(1,true); deny_team=deny_squad_leave=true;
  *(unsigned *)(human+0x1de0+0x34)=5;
  assert(select_team(2)==2); frames(360);
  assert(!assignment_calls && squad_changes==1 && player_squad(human)==5);
  assert(spot_int(human+0x1c34)==1 && !accepted_replies && failed_replies==1);

  setup_lobby(1,true); require_no_squad=true;
  *(unsigned *)(human+0x1de0+0x34)=5;
  assert(select_team(2)==2); frames(120);
  assert(spot_int(human+0x1c34)==2 && accepted_replies==1 && !assignment_calls && squad_changes==1);

  setup_lobby(1,true); deny_team=true;
  assert(select_team(2)==2); frames(30);
  assert(native_removals==1);
  assign(BOT_TABLE[1],2); BOT_TEAMS[1]=2; /* a server-side transfer takes the opened seat */
  frames(360);
  assert(spot_int(human+0x1c34)==1 && !assignment_calls && failed_replies==1);

  setup_lobby(1,true); deny_team=true;
  *(unsigned *)(human+0x1de0+0x34)=5;
  assert(select_team(2)==2);
  for (unsigned i=0;i<120 && !assignment_calls;i++) team_frame();
  assert(assignment_calls==1 && !accepted_replies && spot_int(human+0x1c34)==2);
  assign(human,1); /* engine changed it back before the next authoritative scan */
  frames(360);
  assert(!accepted_replies && failed_replies==1 && player_squad(human)==5);

  setup_lobby(1,true); deny_team=true;
  *(Addr *)(human+0x1d18)=(Addr)soldier_data;
  assert(select_team(2)==1 && !team_pending.player);
  *(Addr *)(human+0x1d18)=0; *(Addr *)(human+0x1d38)=vehicle;
  assert(select_team(2)==1 && !team_pending.player);
  frames(60);
  assert(!native_removals && !assignment_calls && !accepted_replies);

  setup_lobby(1,true); deny_team=true;
  *(Addr *)(human+0x1d18)=*(Addr *)(human+0x1d58)=(Addr)soldier_data;
  *(float *)(health_data+0x20)=0;
  assert(select_team(2)==2); frames(120); /* the dead body still exists on the deploy screen */
  assert(spot_int(human+0x1c34)==2 && accepted_replies==1 && assignment_calls==1);
  *(float *)(health_data+0x20)=100;

  setup_lobby(1,true); deny_team=true;
  *(BYTE *)(p1_mod+0x7ee01e)=1;
  assert(select_team(2)==1 && !team_pending.player);
  frames(60); assert(!native_removals && !assignment_calls);
  setup_lobby(0,true); *(BYTE *)(p1_mod+0x7f1078)=1;
  assert(select_team(2)==0 && !team_pending.player);
  *(BYTE *)(p1_mod+0x7f1078)=0;
}
static void test_full_teams(void) {
  simulate_teams=true; p1_features=P1_TEAM;
  *(Addr *)(spot_game+GAME_CONTEXT)=(Addr)context_data;
  *(Addr *)(context_data+0x68)=(Addr)manager_data;
  *(Addr *)(context_data+0x10)=0x5252;
  *(Addr *)(manager_data+0x2c0)=(Addr)server_slots;
  *(unsigned *)(manager_data+0x10)=255;
  *(Addr *)(p1_mod+0xeca360)=spot_game;
  stub(p1_mod+0x12e5f0,(Addr)native_roster_scan);
  stub(p1_mod+0x14db10,(Addr)disabled_roster_scan);
  stub(p1_mod+0x784a0,(Addr)raw_capture);
  stub(p1_mod+0x9f8f0,(Addr)endpoints);
  stub(p1_mod+0x12b260,(Addr)reply);
  stub(spot_game+0x640cb80,(Addr)lookup_local);
  setup_lobby(1,true);
  /* Other validated controls retain their stock capture disposition. A
     neutral player's unrelated, uncaptured packet may not enqueue a switch. */
  BYTE other[0x50]={0}, output[sizeof(TeamButton)];
  *(unsigned *)(other+8)=0x802ae469;
  *(unsigned *)(other+12)=0x4c032b92;
  assert(player_team_capture(*(Addr *)(context_data+0x10),(Addr)other,output)==1);
  assign(human,0);
  assert(player_team_capture(*(Addr *)(context_data+0x10),(Addr)other,output)==0 && !team_pending.player);
  unsigned census[3];
  for (unsigned wrong_tail=0;wrong_tail<=1;wrong_tail++) {
    setup_lobby(1,!wrong_tail);
    reenter_engine=wrong_tail!=0;
    nested_setters=nested_replies=0;
    frames(35);
    assert_roster(census);
    assert(!native_removals && !native_spawns && census[1]==32 && census[2]==32);
    assert(select_team(2)==2 && select_team(2)==2);
    assert(!accepted_replies && !failed_replies);
    frames(180);
    assert_roster(census);
    assert(spot_int(human+0x1c34)==2 && census[1]==32 && census[2]==32);
    assert(native_removals==1 && last_removed_team==2 && native_spawns==1 && last_spawn_team==1);
    assert(accepted_replies==1 && failed_replies==0);
    select_team(2); frames(60);
    assert(native_removals==1 && native_spawns==1);
    select_team(1); frames(180); /* reverse direction */
    assert_roster(census);
    assert(spot_int(human+0x1c34)==1 && census[1]==32 && census[2]==32);
    assert(native_removals==2 && last_removed_team==1 && native_spawns==2 && last_spawn_team==2);
    assert(nested_setters==2*wrong_tail && nested_replies==2*wrong_tail);
    reenter_engine=false;
  }
  setup_lobby(0,true); assert(select_team(2)==2); frames(180);
  assert_roster(census);
  assert(spot_int(human+0x1c34)==2 && census[1]==32 && census[2]==32);
  assert(native_removals==1 && last_removed_team==2 && native_spawns==1 && last_spawn_team==1);
  assert(accepted_replies==1 && !failed_replies);

  setup_lobby(1,true); deny_team=deny_assignment=true;
  *(unsigned *)(human+0x1de0+0x34)=3;
  select_team(2); select_team(2); frames(750);
  assert_roster(census);
  assert(spot_int(human+0x1c34)==1 && native_removals==1 && native_spawns==1);
  assert(!accepted_replies && failed_replies==1);
  assert(assignment_calls==1 && squad_changes==2 && player_squad(human)==3);
  assert(census[1]==32 && census[2]==32);

  setup_lobby(1,false); hold_removal=true;
  assert(select_team(2)==2);
  frames(380);
  assert_roster(census);
  assert(removal_attempts==1 && disabled_ticks>0 && !native_removals && !native_spawns);
  assert(census[1]==32 && census[2]==32 && spot_int(human+0x1c34)==1);
  assert(BOT_TEAMS[62]==1 && !accepted_replies && failed_replies==1);
  assert(player_bot_limit(wanted_count,254,255,census)==63);

  /* A restore the setter refuses must be retried instead of being dropped with
     the request: the tail returns to its own team and the per-bot index with it. */
  setup_lobby(1,false); hold_removal=true;
  Addr stalled=BOT_TABLE[62];
  assert(select_team(2)==2);
  for (unsigned i=0;i<400 && !team_pending.shrinking;i++) team_frame();
  assert(team_pending.shrinking && spot_int(stalled+0x1c34)==2 && BOT_TEAMS[62]==2);
  refuse_assign_bot=stalled; refuse_assign_left=1;
  for (unsigned i=0;i<400 && team_pending.player;i++) team_frame();
  refuse_assign_bot=0;
  assert(!team_pending.player && failed_replies==1);
  frames(90);
  assert(!team_unwind.active && spot_int(stalled+0x1c34)==1 && BOT_TEAMS[62]==1);
  assert_roster(census);
  assert(census[1]==32 && census[2]==32 && spot_int(human+0x1c34)==1);
  assert(player_bot_limit(wanted_count,254,255,census)==63);

  /* A setter that keeps refusing lets the record expire, but the per-bot index
     is synchronised with the team the bot is actually on. */
  setup_lobby(1,false); hold_removal=true;
  stalled=BOT_TABLE[62];
  assert(select_team(2)==2);
  for (unsigned i=0;i<400 && !team_pending.shrinking;i++) team_frame();
  assert(team_pending.shrinking && spot_int(stalled+0x1c34)==2);
  BOT_TEAMS[62]=1;                          /* stale bookkeeping, as a lost restore leaves it */
  refuse_assign_bot=stalled; refuse_assign_left=1000;
  for (unsigned i=0;i<400 && team_pending.player;i++) team_frame();
  for (unsigned i=0;i<1500 && team_unwind.active;i++) team_frame();
  refuse_assign_bot=0; refuse_assign_left=0;
  assert(!team_unwind.active && spot_int(stalled+0x1c34)==2 && BOT_TEAMS[62]==2);
  hold_removal=false;

  setup_lobby(1,false);
  assert(select_team(2)==2 && select_team(1)==1);
  frames(120);
  assert(!native_removals && !native_spawns && !accepted_replies && !failed_replies);
  setup_lobby(1,false);
  assert(select_team(2)==2);
  while (!native_removals && *(uint64_t *)(p1_mod+MOD_TICK)<=31) team_frame();
  assert(native_removals==1 && !native_spawns && spot_int(human+0x1c34)==1);
  assert(select_team(1)==1); /* Cancel after physical removal, before the player switches. */
  frames(120);
  assert_roster(census);
  assert(native_removals==1 && native_spawns==1 && census[1]==32 && census[2]==32);
  assert(spot_int(human+0x1c34)==1 && !accepted_replies && !failed_replies);

  setup_lobby(1,true); select_team(2);
  *(Addr *)(spot_game+SERVER_WORLD)=*(Addr *)(p1_mod+0xcb0900)=++game_world;
  *(unsigned *)(p1_mod+MOD_GENERATION)=++game_generation;
  frames(150);
  assert(spot_int(human+0x1c34)==1 && !native_removals && !native_spawns);
  assert(!accepted_replies && !failed_replies); /* old connection's response never crosses maps */

  setup_lobby(1,true);
  assert(select_team(2)==2);
  frames(150);
  TeamChoice saved=choice;
  assert(saved.team==2);
  setup_lobby(0,false);
  remember_team(saved); /* the normal map transition retains the player's Operations choice */
  frames(180);
  assert_roster(census);
  assert(spot_int(human+0x1c34)==2 && census[1]==32 && census[2]==32);
  assert(native_removals==1 && last_removed_team==2 && !accepted_replies);
  test_rejected_team_button();
  test_first_admission();
  player_leave("frontend"); simulate_teams=false;
}

static void test_supply(void) {
  BYTE record[0x478]={0};
  Addr task=(Addr)record, soldier=0x1122;
  *(Addr *)(task+8)=human;
  *(Addr *)(task+0x10)=soldier;
  *(unsigned *)(task+0x18)=2;
  *(uint64_t *)(p1_mod+MOD_TICK)=*(uint64_t *)(task+0x30)=100;
  assert(supply_candidate(human,2,soldier)==1 && supply_candidate(human,3,soldier)==1);
  assert(!supply_candidate(bot,2,soldier) && !supply_candidate(guest,3,soldier));
  assert(!supply_candidate(human,1,soldier));
  supply_begin(task,4);
  assert(supply_candidate(human,2,soldier)==-1 && supply_candidate(human,3,soldier)==1);
  assert(supply_candidate(human,2,soldier+1)==1); /* respawn */
  *(unsigned *)(task+0x20)=3;
  assert(supply_candidate(human,2,soldier)==1);
  *(unsigned *)(task+0x20)=0;
  *(unsigned *)(task+0x18)=3;
  supply_begin(task,4);
  assert(supply_candidate(human,2,soldier)==1 && supply_candidate(human,3,soldier)==-1);
  *(uint64_t *)(p1_mod+MOD_TICK)=581;
  assert(supply_candidate(human,3,soldier)==1);
  *(uint64_t *)(p1_mod+MOD_TICK)=1; /* new round */
  assert(supply_candidate(human,3,soldier)==1);
}

int main(void) {
  p1_mod=repair_mod=(Addr)VirtualAlloc(NULL,0xf00000,MEM_RESERVE|MEM_COMMIT,PAGE_EXECUTE_READWRITE);
  spot_game=(Addr)VirtualAlloc(NULL,0x8000000,MEM_RESERVE,PAGE_NOACCESS);
  assert(p1_mod && spot_game);
  stub(p1_mod+0x413e0,(Addr)spot_ptr); stub(p1_mod+0x40dd0,(Addr)spot_int);
  stub(p1_mod+MOD_VEHICLE,(Addr)snapshot); stub(p1_mod+0xa5820,(Addr)issue_exit);
  stub(p1_mod+0x40c50,(Addr)enabled_byte); stub(p1_mod+0x111630,(Addr)button);
  stub(p1_mod+0xc57e0,(Addr)no_log);
  stub(spot_game+0xd461d0,(Addr)enter); stub(spot_game+0x7a79df0,(Addr)change);
  stub(spot_game+0x6365390,(Addr)reconcile_assignment);
  stub(spot_game+0x7a798c0,(Addr)change_squad);
  assert(VirtualAlloc((void *)((spot_game+0x3482988)&~(Addr)4095),4096,MEM_COMMIT,PAGE_READWRITE));
  *(unsigned *)(spot_game+0x3482988)=0x1de0;
  seat_ready_cached=1;
  *(Addr *)human=*(Addr *)bot=*(Addr *)guest=spot_game+PLAYER_VT;
  *(Addr *)(human+0x38)=*(Addr *)(p1_mod+MOD_LOCAL_ID)=12345;
  *(Addr *)(bot+0x38)=UINT64_C(0x4246314400000001);
  *(Addr *)(guest+0x38)=98765;
  *(Addr *)(p1_mod+0xbb1c00)=bot; *(unsigned *)(p1_mod+0xbadc18)=1;
  assign(human,1); assign(guest,1);
  test_supply(); test_seats(); test_deployment(); test_teams(); test_full_teams();
  puts("PASS player seat reclaim, deployment refresh windows and Operations side restore");
  puts("PASS full teams, admission from team 0, physical roster removal/refill, cancellation and retry");
  puts("PASS mode IDs 0..6, server refusal after removal, squad cleanup/rollback and authoritative team readback");
}
