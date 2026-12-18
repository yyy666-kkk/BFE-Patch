#include <windows.h>
static ULONGLONG wall;
static ULONGLONG test_wall(void) { return wall; }
#define GetTickCount64 test_wall
#include "proxy.c"
#include <assert.h>

static unsigned discarded, reroute;
static Addr test_driver_slot, test_crew_slot;
static Addr test_vehicle;
static void absjmp(Addr at, Addr fn) {
  memcpy((void *)at,"\xff\x25\0\0\0\0",6);
  memcpy((void *)(at+6),&fn,8);
}
static BYTE not_boss(Addr p) { return ((const char*)p)[0]=='B'; }
static unsigned ground(const char *s,const char *unused) {(void)unused; return s[0]=='G'?2:1;}
static BYTE stub_enter(Addr p,Addr v,unsigned i) {
  assert(i==0 && test_vehicle==v && test_driver_slot==0 && test_crew_slot==p);
  *(unsigned *)(p+0x1d30)=0;
  test_driver_slot=p;
  test_crew_slot=0;
  return 1;
}
static BYTE refuse_driver(Addr player,Addr vehicle,unsigned seat) {
  assert(player && vehicle && !seat);
  return 0;
}
static void test_crew_stagger(void) {
  BYTE riders[2][0x1e00]={{0}};
  Addr crew[]={0,(Addr)riders[0],0,(Addr)riders[1]}, seats[4];
  for (unsigned i=0;i<4;++i) seats[i]=(Addr)(crew+i)-0xa8;
  CrewSnapshot v={.entity=0x45778,.seats=(Addr)seats,.count=4,.team=1,.model="Ground"};
  ULONGLONG start=50000, end=start+repair_delay_ms+1200;
  for (unsigned i=0;i<2;++i) {
    *(unsigned *)(riders[i]+0x1c34)=1;
    *(unsigned *)(riders[i]+0x1d30)=1+2*i;
    *(Addr *)(riders[i]+0x1d38)=v.entity;
    assert(promote_to_driver(&v,(Addr)riders[i],start,refuse_driver)==CREW_WAIT_DRIVER);
  }
  assert(promote_to_driver(&v,crew[1],end+1,refuse_driver)==CREW_NATIVE_EXIT);
  assert(promote_to_driver(&v,crew[3],end+1,refuse_driver)==CREW_WAIT_DRIVER);
  assert(promote_to_driver(&v,crew[3],end+201,refuse_driver)==CREW_NATIVE_EXIT);
}
static void discard(unsigned i) { assert(i==1); ++discarded; }
static void corridor(unsigned i,unsigned use) { assert(i==1); reroute=use; }

static void expect_pair(uint64_t raw, float throttle,float steer) {
  float p[2]; memcpy(p,&raw,8);
  assert(p[0]==throttle && p[1]==steer);
}

static void test_second_relay_page(Addr mod) {
  GameplayHook hooks[17]={0};
  GameplayHook *last=hooks+16;
  *last=repair_hooks[0];
  memcpy((void *)(mod+last->rva),last->expect,last->len);
  assert(gameplay_install(mod,last->feature,hooks,17,"test second relay page"));
  int32_t offset;
  memcpy(&offset,(void *)(mod+last->rva+1),sizeof(offset));
  Addr target=mod+last->rva+5+offset;
  MEMORY_BASIC_INFORMATION region;
  assert(VirtualQuery((void *)target,&region,sizeof(region)) && region.Protect==PAGE_EXECUTE_READ);
  assert(!memcmp((void *)target,last->code,(size_t)(last->slots-last->code)));
}

/* PID 45032, A7V driver 31: 0/0 route, then 22 points about 0.2 s after
   the search was queued, with last_advance still 17550. Use synthetic ticks
   beyond both native exit thresholds to exercise both decisions. */
static void test_queued_route(Addr mod) {
  BYTE *record=(BYTE *)(mod+0x522d10+31*0xf30);
  const uint64_t progress=17550, first=progress+1801;
  const LONG crew_before=repair_counts[R2_CREW_HOLD], driver_before=repair_counts[R2_DRIVER_HOLD];
  *(Addr *)record=0x174e2a6710ULL;
  *(int *)(record+0xc50)=14;
  assert(route_exit_stamp(record,progress,first,900)==progress);
  for (unsigned elapsed=0; elapsed<=250; ++elapsed) {
    uint64_t now=first+elapsed;
    if (elapsed<6) {
      repair_route_reply(record,31,now,-1);
    } else if (elapsed==6) {
      repair_route_reply(record,31,now,22);
      *(int *)(record+0xc54)=22;
    } else if (elapsed>=16) {
      /* Losing the route, changing goals and repeated queued/deferred replies
         leave the same physical-progress clock in force. */
      *(int *)(record+0xc50)=14+(elapsed/16)%2;
      *(int *)(record+0xc54)=0;
      repair_route_reply(record,31,now,(elapsed%2) ? -1 : -2);
    }
    assert(route_exit_stamp(record,progress,now,900)==(elapsed<240 ? now : progress));
    if (elapsed>=7)
      assert(route_exit_stamp(record,progress,now,1800)==(elapsed<247 ? now : progress));
  }
  assert(repair_counts[R2_CREW_HOLD]==crew_before+1 && repair_counts[R2_DRIVER_HOLD]==driver_before+1);
  assert(route_exit_stamp(record,progress+1,first+250,900)==first+250);
}

int main(void) {
  wall=10000;
  Addr mod=(Addr)VirtualAlloc(NULL,0xcc0000,MEM_RESERVE|MEM_COMMIT,PAGE_EXECUTE_READWRITE);
  assert(mod);
  *(Addr *)(mod+0xbadbe8)=0x400;
  *(uint64_t *)(mod+MOD_TICK)=1000;
  repair_delay_ms=2500;
  repair_mod=mod;
  test_second_relay_page(mod);
  absjmp(mod+0x730c0,(Addr)not_boss);
  absjmp(mod+0x7d6a0,(Addr)ground);
  absjmp(mod+0x110a80,(Addr)discard);
  absjmp(mod+0x110c20,(Addr)corridor);

  BYTE *driver=(BYTE *)(mod+0x522d10+7*0xf30);
  *(Addr *)driver=0x1234;
  *(int *)(driver+0xc54)=22;
  repair_route_reply(driver,7,2100,22);
  assert(route_exit_stamp(driver,1300,2100,900)==1300);
  assert(route_exit_stamp(driver,100,2101,900)==2101);
  assert(route_exit_stamp(driver,100,2101,1800)==2101);
  *(int *)(driver+0xc58)=22;
  assert(route_exit_stamp(driver,100,2102,900)==100);
  *(int *)(driver+0xc54)=0;
  repair_route_reply(driver,7,2140,0);
  assert(route_exit_stamp(driver,100,2335,900)==2335);
  assert(route_exit_stamp(driver,100,2336,900)==100);
  repair_route_reply(driver,7,2340,-2);
  assert(route_exit_stamp(driver,100,2340,900)==2340);
  assert(route_exit_stamp(driver,100,2341,900)==100);
  assert(route_exit_stamp(driver,100,2341,1800)==100);
  perf_drain();
  repair_route_reply(driver,7,2400,-1);
  assert(route_exit_stamp(driver,110,2400,900)==2400);
  assert(perf_drain().calls[PERF_REPAIR]==2);
  assert(route_exit_stamp(driver,110,2417,900)==110);
  *(int *)(driver+0xc54)=32;
  assert(route_exit_stamp(driver,110,2417,900)==110);
  repair_route_reply(driver,7,2417,-1);
  assert(route_exit_stamp(driver,110,2417,900)==110); /* a live waypoint supersedes an old wait */
  *(int *)(driver+0xc54)=0;
  repair_route_reply(driver,7,2418,-2);
  assert(route_exit_stamp(driver,110,2418,900)==2418);
  driver[0xc97]=1;
  assert(route_exit_stamp(driver,110,2419,900)==110);
  driver[0xc97]=0;
  ++driver[8];
  assert(route_exit_stamp(driver,110,2419,900)==110);
  assert(route_exit_stamp(driver+1,110,2419,900)==110);
  test_queued_route(mod);

  BYTE player[0x1e00]={0};
  Addr seats[]={ (Addr)&test_driver_slot-0xa8, (Addr)&test_crew_slot-0xa8 };
  test_vehicle=0x45678;
  CrewSnapshot v={.entity=test_vehicle,.seats=(Addr)seats,.count=2,.team=1,.model="Ground"};
  *(Addr *)(player+0x1d38)=test_vehicle;
  *(unsigned *)(player+0x1c34)=1;
  *(unsigned *)(player+0x1d30)=1;
  test_crew_slot=(Addr)player;
  test_driver_slot=0x1111;
  assert(promote_to_driver(&v,(Addr)player,wall,stub_enter)==CREW_NATIVE_EXIT);
  test_driver_slot=0;
  assert(promote_to_driver(&v,(Addr)player,wall+=500,stub_enter)==CREW_WAIT_DRIVER);
  assert(promote_to_driver(&v,(Addr)player,wall+=2400,stub_enter)==CREW_WAIT_DRIVER);
  assert(promote_to_driver(&v,(Addr)player,wall+=101,NULL)==CREW_NATIVE_EXIT);
  assert(promote_to_driver(&v,(Addr)player,wall,stub_enter)==CREW_PROMOTED && repair_counts[R2_PROMOTE]==1);
  test_crew_stagger();

  test_driver_slot=0; test_crew_slot=0;
  memset(seat_grace,0,sizeof(seat_grace));
  assert(!repair_wait_crew(&v,1)); // never occupied
  SeatGrace *state=seat_state(&v,wall);
  state->human_at=wall; state->vacant_at=0;
  /* Simultaneously observed vehicles can hash to the same entry. Neither
     driver's grace period may restart while the other hull is sampled. */
  CrewSnapshot other=v;
  other.entity^=0x400;
  assert(seat_state(&other,wall)!=state);
  assert(seat_state(&v,wall)==state && state->human_at==wall);
  assert(repair_wait_crew(&v,1));
  wall+=2501;
  assert(!repair_wait_crew(&v,1)); // stock search resumes after grace
  repair_takeover_count(1,2);
  assert(repair_counts[R2_TAKEOVER]==1);

  BYTE rec[0xf30]={0};
  *(Addr *)rec=test_vehicle;
  *(int *)(rec+0xc54)=10;

  /* (0) native combat / no route is never a stall, even at full throttle */
  rec[0xea2]=1;
  wall=10000;
  expect_pair(repair_drive(rec,1,1,.2f,&v),1,.2f);
  wall+=2001;
  expect_pair(repair_drive(rec,1,1,.2f,&v),1,.2f);
  rec[0xea2]=0;

  /* A constant waypoint with a moving hull must never look like a wall stall. */
  for (int i=0;i<12;++i) {
    wall+=260; v.pos.z+=1.6f;
    expect_pair(repair_drive(rec,0,1,.2f,&v),1,.2f);
  }
  assert(!repair_counts[R2_UNSTUCK]);
  v.pos.z=0;

  /* Neither stale coordinates at speed nor steering alone may trigger. */
  wall=20000;
  *(float *)(rec+0xc3c)=2.5f;
  for (int i=0;i<10;++i) { wall+=500; expect_pair(repair_drive(rec,1,1,.2f,&v),1,.2f); }
  *(float *)(rec+0xc3c)=0;
  for (int i=0;i<10;++i) { wall+=500; expect_pair(repair_drive(rec,1,.149f,.2f,&v),.149f,.2f); }
  assert(repair_counts[R2_UNSTUCK]==0);
  expect_pair(repair_drive(rec,1,1,.2f,&v),1,.2f);
  wall+=700; expect_pair(repair_drive(rec,1,1,.2f,&v),1,.2f);
  wall+=100; expect_pair(repair_drive(rec,1,0.02f,0,&v),0.02f,0);
  wall+=450; expect_pair(repair_drive(rec,1,1,.2f,&v),1,.2f);
  *(float *)(rec+0x30)=200;  /* route target moved; the vehicle stayed put */
  wall+=1200; expect_pair(repair_drive(rec,1,1,.2f,&v),-0.95f,-1.0f);
  assert(repair_counts[R2_UNSTUCK]==1);
  wall+=1000; expect_pair(repair_drive(rec,1,1,.2f,&v),-0.95f,-1.0f);   /* reverse, full lock */
  wall+=1801; expect_pair(repair_drive(rec,1,1,.2f,&v),0.55f,.2f);      /* follow route steering */
  *(uint64_t *)(rec+0xc68)=12345;
  rec[0xd88]=42;
  wall+=801;  expect_pair(repair_drive(rec,1,1,.2f,&v),1,.2f);
  assert(repair_counts[R2_SHORT]==1);
  assert(*(int *)(rec+0xc54)==10 && *(uint64_t *)(rec+0xc68)==12345 && rec[0xd88]==42 && !discarded);
  for (int i=0;i<16;++i) { wall+=499; expect_pair(repair_drive(rec,1,1,.2f,&v),1,.2f); }
  assert(repair_counts[R2_UNSTUCK]==1);

  /* (2) 0.7 m/s wall scrape with < 1.5 m net movement still triggers */
  memset(vehicle_recovery,0,sizeof(vehicle_recovery));
  *(int *)(rec+0xc54)=11;
  *(float *)(rec+0xc3c)=0.7f;
  wall=40000;
  expect_pair(repair_drive(rec,1,.15f,.2f,&v),.15f,.2f);
  wall+=1250; expect_pair(repair_drive(rec,1,.15f,.2f,&v),-0.95f,-1.0f);
  assert(repair_counts[R2_UNSTUCK]==2);
  v.pos.x=3;  /* same route target, real hull movement */
  *(uint64_t *)(mod+MOD_TICK)=1007;
  ++wall;  /* tick changed inside the topology/world cache interval */
  rec[0xea2]=1;
  expect_pair(repair_drive(rec,1,1,.2f,&v),1,.2f);
  assert(repair_counts[R2_UNSTUCK_OK]==1 && !repair_counts[R2_ABORT]);
  rec[0xea2]=0;
  *(float *)(rec+0xc3c)=0.0f;

  /* (4) repeated stalls flip the steering sign and stop at unstuck_max_attempts=4 */
  memset(vehicle_recovery,0,sizeof(vehicle_recovery));
  *(int *)(rec+0xc54)=12;
  wall=50000;
  const float turn[4]={-1.0f,1.0f,-1.0f,1.0f};
  for (int k=0;k<4;++k) {
    expect_pair(repair_drive(rec,1,1,.2f,&v),1,.2f);
    wall+=1250; expect_pair(repair_drive(rec,1,1,.2f,&v),-0.95f,turn[k]);
    wall+=2800; expect_pair(repair_drive(rec,1,1,.2f,&v),0.55f,.2f);
    wall+=800;  expect_pair(repair_drive(rec,1,1,.2f,&v),1,.2f);
    wall+=8000;
  }
  assert(repair_counts[R2_UNSTUCK]==6);
  /* 5th stall: the per-cycle cap is reached -> plain driving, no reverse */
  expect_pair(repair_drive(rec,1,1,.2f,&v),1,.2f);
  wall+=1250; expect_pair(repair_drive(rec,1,1,.2f,&v),1,.2f);
  assert(repair_counts[R2_UNSTUCK]==6);

  assert(sample_count==6 && repair_counts[R2_SHORT]==5);
  RecoverySample *sample=&recovery_samples[1];
  assert(!strcmp(sample->reason,"early_ok") && sample->dist2==9);
  assert(sample->bot==1 && sample->entity==test_vehicle && sample->p0.x==0 && sample->p1.x==3);
  assert(sample->start_tick==1000 && sample->end_tick==1007);
  assert(recovery_samples[0].p0.x==0 && recovery_samples[0].p1.x==0 && recovery_samples[0].dist2==0);
  vehicle_recovery[1].phase=1;
  *(Addr *)rec=0;
  expect_pair(repair_drive(rec,1,1,.2f,&v),1,.2f);
  assert(repair_counts[R2_ABORT]==1 && sample_count==6);
  /* A stale snapshot for another entity, a missing snapshot or a nonfinite position
     cannot trigger recovery or be counted as a successful endpoint. */
  *(Addr *)rec=test_vehicle;
  wall+=20000;
  expect_pair(repair_drive(rec,3,1,.2f,&v),1,.2f);
  wall+=1250; expect_pair(repair_drive(rec,3,1,.2f,&v),-.95f,-1);
  CrewSnapshot wrong=v;
  wrong.entity++; wrong.pos.x+=100;
  wall+=16; expect_pair(repair_drive(rec,3,1,.2f,&wrong),1,.2f);
  assert(repair_counts[R2_ABORT]==2 && repair_counts[R2_UNSTUCK_OK]==1);
  assert(vehicle_recovery[3].last_pos.x==v.pos.x);
  wall+=9000; expect_pair(repair_drive(rec,3,1,.2f,NULL),1,.2f);
  v.pos.x=NAN;
  wall+=1250; expect_pair(repair_drive(rec,3,1,.2f,&v),1,.2f);
  assert(vehicle_recovery[3].stall_ms==0 && sample_count==6);
  /* Neither replanning nor time alone replenishes a stationary hull's attempts. */
  v.pos.x=3;
  VehicleRecovery *stuck=&vehicle_recovery[4];
  expect_pair(repair_drive(rec,4,1,.2f,&v),1,.2f);
  stuck->attempt=unstuck_max_attempts;
  stuck->obstruction=v.pos;
  *(int *)(rec+0xc54)=0;
  wall+=30000; expect_pair(repair_drive(rec,4,1,.2f,&v),1,.2f);
  *(int *)(rec+0xc54)=4;
  expect_pair(repair_drive(rec,4,1,.2f,&v),1,.2f);
  wall+=1300; expect_pair(repair_drive(rec,4,1,.2f,&v),1,.2f);
  assert(stuck->attempt==unstuck_max_attempts);
  v.pos.x+=6;
  expect_pair(repair_drive(rec,4,1,.2f,&v),1,.2f);
  wall+=1300; expect_pair(repair_drive(rec,4,1,.2f,&v),-.95f,-1);
  assert(stuck->attempt==1);
  /* Three metres of actual backup immediately gives steering back to the route. */
  v.pos.z+=3; ++wall;
  expect_pair(repair_drive(rec,4,.3f,-.4f,&v),.3f,-.4f);
  assert(!stuck->phase && repair_counts[R2_UNSTUCK_OK]==2);
  /* Reverse, braking, or a native escape take priority over the patch. */
  ++*(unsigned *)(rec+8);
  for (int k=0;k<3;++k) { wall+=1300; expect_pair(repair_drive(rec,4,-.5f,.1f,&v),-.5f,.1f); }
  assert(!stuck->attempt);
  expect_pair(repair_drive(rec,4,1,.2f,&v),1,.2f);
  wall+=1300; expect_pair(repair_drive(rec,4,1,.2f,&v),-.95f,-1);
  *(uint64_t *)(rec+0xc80)=1100;
  ++wall; expect_pair(repair_drive(rec,4,.4f,.75f,&v),.4f,.75f);
  wall+=12000; expect_pair(repair_drive(rec,4,.4f,.75f,&v),.4f,.75f);
  assert(!stuck->phase && stuck->attempt==1);
  *(uint64_t *)(mod+MOD_TICK)=1100;
  expect_pair(repair_drive(rec,4,1,.2f,&v),1,.2f);
  wall+=1300; expect_pair(repair_drive(rec,4,1,.2f,&v),-.95f,1);
  wall+=2800; expect_pair(repair_drive(rec,4,.25f,-.65f,&v),.25f,-.65f);
  ++wall; expect_pair(repair_drive(rec,4,0,.25f,&v),0,.25f);
  assert(!stuck->phase);
  ++*(unsigned *)(rec+0xdc0);
  *(int *)(rec+0xc58)=4;
  for (int k=0;k<3;++k) { wall+=1300; expect_pair(repair_drive(rec,4,1,.2f,&v),1,.2f); }
  assert(!stuck->attempt && !stuck->stall_ms);
  OpsPoint p[]={
    {.team=1,.valid=1,.non_base=1,.front_distance=30},
    {.team=1,.valid=1,.non_base=1,.front_distance=15,.nearby=35},
    {.team=1,.valid=1,.non_base=0,.front_distance=1},
    {.team=2,.valid=1,.non_base=1,.front_distance=1},
  };
  Addr pts[]={100,101,102,103};
  assert(repair_spawn(p,pts,4,0)==0);
  *(unsigned *)(mod+0x7edff8)=2;
  assert(repair_spawn(p,pts,4,0)==1 && repair_counts[R2_SPAWN]==1);
  assert(repair_spawn(p,pts,0,-1)==-1);
  p[1].recent=1;
  assert(repair_spawn(p,pts,4,0)==0); // preserve native non-base priority cohort
  *(Addr *)(mod+0xbb1c00+8)=(Addr)player;
  *(Addr *)(player+0x1d18)=0x2222;
  SpotVec pos={1,2,3};
  repair_repush(1,1,&pos,2);
  assert(reroute==1);
  wall+=4000;
  repair_repush(1,1,&pos,2);
  assert(reroute==0 && repair_counts[R2_REPUSH]==1);
  wall+=4000;
  repair_repush(1,1,&pos,2);
  assert(reroute==1); // no repeated clears during cooldown
  puts("PASS: seat grace/confirmation, foot search, parked combat, high-speed and no-throttle gates, sustained low speed,");
  puts("      hull/target separation, same-entity endpoints, route preservation, 8s cooldown, retries, Ops spawn, corridor repush");
}
