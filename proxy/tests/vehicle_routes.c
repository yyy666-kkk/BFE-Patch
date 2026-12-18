/* gcc -O2 -Iproxy proxy/tests/vehicle_routes.c proxy/repair.S -o vehicle_routes.exe */
#include "proxy.c"
#include <assert.h>

/* Runtime 9104, driver 115. Seven empty A* replies for goals 10 and 11
   stranded the same hull near (36,-282). */
static const SpotVec start={36.523f,129.953f,-281.719f};
static const SpotVec front={-152.753f,113.955f,-193.423f};
static const unsigned driver=115;
static SpotVec probe;
static BYTE supported;
static unsigned calls;
static CrewSnapshot hull;
static const SpotVec *expected_from=&start;

static BYTE local_leg(unsigned bot,const CrewSnapshot *vehicle,const SpotVec *from,const SpotVec *goal) {
  assert(bot==driver && vehicle==&hull && from==expected_from);
  ++calls;
  probe=*goal;
  if (supported) {
    BYTE *record=(BYTE *)(repair_mod+0x522d10+bot*0xf30);
    float length=sqrtf(distance_xz2(*from,*goal)), f=fminf(1,22.0f/length);
    SpotVec end={from->x+(goal->x-from->x)*f,goal->y,from->z+(goal->z-from->z)*f};
    memcpy(record+0x3c,&end,sizeof(end));
    memcpy(record+0x30,&end,sizeof(end));
    record[0xd4f]=f<1.0f;
    *(int *)(record+0xc54)=1;
    *(int *)(record+0xc58)=0;
    *(uint64_t *)(record+0xdd0)=0;
  }
  return supported;
}

static void test_hook_toggle(Addr mod,unsigned rva) {
  GameplayHook *hook=NULL;
  for (size_t i=0;i<R2_NHOOK;i++) if (repair_hooks[i].rva==rva) hook=&repair_hooks[i];
  assert(hook && hook->feature==2);
  BYTE *call=(BYTE *)(mod+hook->rva);
  memcpy(call,hook->expect,hook->len);
  assert(gameplay_install(mod,1|4,hook,1,"test route off"));
  assert(!memcmp(call,hook->expect,hook->len));
  assert(gameplay_install(mod,2,hook,1,"test route on"));
  assert(call[0]==0xe9 && !memcmp(call,hook->applied,hook->len));
}

static void test_continued_legs(BYTE *record,uint64_t *now) {
  /* Runtime 9208, driver 24's actual rear spawn and goal-2 route request. */
  SpotVec position={-295.630f,65.825f,-92.301f};
  const SpotVec objective={-39.600f,63.952f,2.072f};
  expected_from=&position;
  *(int *)(record+0xc50)=2;
  *(int *)(record+0xc54)=0;
  *now=3000;
  *(uint64_t *)(record+0xdd0)=*now+180;
  repair_route_reply_calc(record,driver,*now,0);
  supported=1;
  float initial=sqrtf(distance_xz2(position,objective));
  for (unsigned i=0;i<4;i++) {
    assert(repair_local_route(driver,&hull,&position,&objective));
    assert(distance_xz2(probe,objective)>1 && route_reply[driver].short_leg);
    assert(*(int *)(record+0xc54)==1 && !*(uint64_t *)(record+0xdd0));
    /* Preserve the installed waypoint and the native completion tolerance. */
    SpotVec end;
    memcpy(&end,record+0x3c,sizeof(end));
    assert(fabsf(sqrtf(distance_xz2(position,end))-22.0f)<0.001f);
    *now+=90;
    *(uint64_t *)(record+0xc54)=0;
    *(uint64_t *)(record+0xc68)=*now;
    SpotVec scratch;
    assert(local_route_target(driver,&hull,&position,&objective,&scratch,NULL)==&objective);
    position=end;
    assert(local_route_target(driver,&hull,&position,&objective,&scratch,NULL)==&objective); /* discarded, not completed */
    record[0xd4f]=0;
    ++record[0xc50];
    assert(local_route_target(driver,&hull,&position,&objective,&scratch,NULL)==&objective);
    --record[0xc50];
  }
  assert(fabsf(initial-sqrtf(distance_xz2(position,objective))-88.0f)<0.004f);
  supported=0;
  assert(!repair_local_route(driver,&hull,&position,&objective));
  assert(distance_xz2(probe,objective)>1 && !*(uint64_t *)(record+0xc54));
  repair_route_reply_calc(record,driver,*now,-1); /* full planner now owns this request */
  assert(!repair_local_route(driver,&hull,&position,&objective) && probe.x==objective.x);
}

static bool straight_ok,turn_ok;
static unsigned turns;
static const SpotVec *corner;
static BYTE rejoin_clear(unsigned bot,const CrewSnapshot *vehicle,const SpotVec *from,const SpotVec *to) {
  assert(bot==36 && vehicle==&hull && from && to);
  return straight_ok;
}
static BYTE turn_clear(const SpotVec *point,float width,float length,float top,float incoming,float outgoing,Addr query) {
  assert(point==corner && fabsf(width-2.16f)<0.0001f && fabsf(length-4.27f)<0.0001f && top==2.5f);
  assert(fabsf(incoming+atan2f(7.914f,-1.659f))<0.001f && fabsf(outgoing)<0.001f && query==repair_mod+0xb61a0);
  ++turns;
  return turn_ok;
}
static void stub_jump(Addr address,Addr target) {
  memcpy((void *)address,"\xff\x25\0\0\0\0",6);
  memcpy((void *)(address+6),&target,sizeof(target));
  assert(FlushInstructionCache(GetCurrentProcess(),(void *)address,14));
}
static void test_spawn_rejoin(void) {
  /* PID 9208, 650578ms: the 78-point route was discarded at this corner
     immediately after a straight-line shortcut was accepted. The outgoing
     direction and sweep results are fixtures; the log records the failed turn. */
  BYTE *record=(BYTE *)(repair_mod+0x522d10+36*0xf30);
  SpotVec *points=(SpotVec *)(record+0x3c), from={-295.514f,65.881f,-92.269f};
  points[1]=(SpotVec){-287.600f,65.845f,-93.928f};
  points[2]=(SpotVec){points[1].x,points[1].y,points[1].z+8};
  corner=points+1;
  *(Addr *)record=hull.entity=0x16ad6ce390ULL;
  *(unsigned *)(record+8)=*(unsigned *)(repair_mod+MOD_GENERATION);
  *(int *)(record+0xc50)=1;
  *(int *)(record+0xc54)=78;
  SpotVec low={-2.01f,-1,-4.12f}, high={2.01f,2.5f,4.12f};
  memcpy((BYTE *)&hull+0x60,&low,sizeof(low));
  memcpy((BYTE *)&hull+0x70,&high,sizeof(high));
  stub_jump(repair_mod+0xd7330,(Addr)rejoin_clear);
  stub_jump(repair_mod+0x3de10,(Addr)turn_clear);
  assert(!repair_route_rejoin(36,&hull,&from,corner) && !turns);
  straight_ok=true;
  assert(!repair_route_rejoin(36,&hull,&from,corner) && turns==1);
  assert(*(int *)(record+0xc54)==78 && !*(int *)(record+0xc58) && !*(int *)(record+0xd3c));
  turn_ok=true;
  assert(repair_route_rejoin(36,&hull,&from,corner) && turns==2);
  turn_ok=false;
  record[0xea2]=1;
  assert(repair_route_rejoin(36,&hull,&from,corner) && turns==2);
  record[0xea2]=0;
  assert(repair_route_rejoin(36,&hull,&from,points+77) && turns==2); /* final waypoint */
  from.x-=20;
  assert(repair_route_rejoin(36,&hull,&from,corner) && turns==2); /* outside native sweep range */
  from.x+=20;
  points[2].x+=16;points[2].z=points[1].z;
  assert(repair_route_rejoin(36,&hull,&from,corner) && turns==2); /* straight-through */
  points[2].x=points[1].x;points[2].z=points[1].z+8;
  low.x=-1.5f; high.x=1.5f;
  memcpy((BYTE *)&hull+0x60,&low,sizeof(low));
  memcpy((BYTE *)&hull+0x70,&high,sizeof(high));
  assert(repair_route_rejoin(36,&hull,&from,corner) && turns==2);
}

static unsigned releases,detour_checks,detour_turns;
static bool pivot_clear,alternate_clear;
static SpotVec alternate;
static void discard_corner_route(unsigned bot) { assert(bot==52); ++releases; }
static BYTE pivot_test(const SpotVec *point,float width,float length,float top,float in,float out,Addr grid) {
  assert(isfinite(point->y) && width>2 && length>4 && top==2.5f && in==0 && isfinite(out) && grid==repair_mod+0xb61a0);
  ++detour_turns;return pivot_clear;
}
static BYTE detour_test(unsigned bot,const CrewSnapshot *h,const SpotVec *p,const SpotVec *q) {
  assert(bot==52 && h==&hull && p);
  ++detour_checks;
  if (!alternate_clear || q->x!=alternate.x || q->z!=alternate.z) return 0;
  BYTE *row=(BYTE *)(repair_mod+0x522d10+bot*0xf30);
  *(int *)(row+0xc54)=1;
  memcpy(row+0x3c,q,sizeof(*q));
  return 1;
}
static void test_rejected_neighbours(void) {
  /* PID 48392, driver 52, two new routes rejected on delivery at 560610
     and 562172 ms. Failed corner/hull are logged, successor points are fixtures. */
  const SpotVec pos={-6.160f,46.472f,290.931f}, strategic={19.693f,45.517f,312.847f};
  BYTE *r=(BYTE *)(repair_mod+0x522d10+52*0xf30);
  uint64_t *tick=(uint64_t *)(repair_mod+MOD_TICK);
  *(Addr *)r=hull.entity=0x16d4d9cbe0ULL;
  *(unsigned *)(r+8)=*(unsigned *)(repair_mod+MOD_GENERATION);
  *(int *)(r+0xc50)=14;
  SpotVec lo={-2.08f,-1,-4.12f},hi={2.08f,2.5f,4.12f},heading={0,0,1};
  memcpy((BYTE *)&hull+0x60,&lo,sizeof(lo));memcpy((BYTE *)&hull+0x70,&hi,sizeof(hi));
  memcpy((BYTE *)&hull+0x40,&heading,sizeof(heading));
  stub_jump(repair_mod+0x110a80,(Addr)discard_corner_route);
  stub_jump(repair_mod+0x3de10,(Addr)pivot_test);
  stub_jump(repair_mod+0x13e340,(Addr)detour_test);
  alternate=(SpotVec){pos.x+15,pos.y,pos.z+4};
  const SpotVec route[]={{-8.307f,45.906f,298.847f},{pos.x-10,pos.y,pos.z+11},{pos.x+15,pos.y,pos.z+4}};
  for(unsigned n=0;n<7;n++) {
    *tick=10000+n*100;
    *(uint64_t *)(r+0xc54)=13;
    memcpy(r+0x3c,route,sizeof(route));
    remember_rejected_corner(52);
    assert(releases==n+1 && corner_pending[52]);
    *(uint64_t *)(r+0xc54)=0;
    *(uint64_t *)(r+0xc68)=*tick+45;
    *tick+=16;
    pivot_clear=n!=1; alternate_clear=n!=0;
    if (n==2) ++r[0xc50];
    if (n==3) r[0xea2]=1;
    if (n==4) ++r[0xdc0];
    if (n==5) *tick+=30;
    unsigned rays=detour_turns,tests=detour_checks;
    BYTE ok=repair_local_route(52,&hull,&pos,&strategic);
    assert(ok==(n==6) && !corner_pending[52]);
    if (n==0) assert(detour_turns==rays+2 && detour_checks==tests+3);
    if (n==1) assert(detour_turns==rays+2 && detour_checks==tests+1);
    if (n>=2 && n<=5) assert(detour_turns==rays && detour_checks==tests+1);
    if (n==2) --r[0xc50];
    if (n==3) r[0xea2]=0;
    if (n==4) --r[0xdc0];
    if (ok) {
      assert(detour_checks==tests+2 && *(int *)(r+0xc54)==1 && r[0xd4f] && *(int *)(r+0xc50)==14);
      assert(!memcmp(r+0x3c,&alternate,sizeof(alternate)) && route_reply[52].short_leg);
      assert(repair_counts[R2_CORNER_LEG]==1 && repair_counts[R2_REJOIN_REJECT]==1);
    } else {
      assert(!*(uint64_t *)(r+0xc54));
      rays=detour_turns;
      assert(!repair_local_route(52,&hull,&pos,&strategic) && detour_turns==rays);
    }
  }
}

int main(void) {
  Addr mod=(Addr)VirtualAlloc(NULL,0xcd0000,MEM_RESERVE|MEM_COMMIT,PAGE_EXECUTE_READWRITE);
  assert(mod);
  repair_mod=mod;
  BYTE *entry=(BYTE *)(mod+0x13e340);
  Addr target=(Addr)local_leg;
  memcpy(entry,"\xff\x25\0\0\0\0",6);
  memcpy(entry+6,&target,sizeof(target));
  assert(FlushInstructionCache(GetCurrentProcess(),entry,14));
  BYTE *record=(BYTE *)(mod+0x522d10+driver*0xf30);
  uint64_t *now=(uint64_t *)(mod+MOD_TICK), *retry=(uint64_t *)(record+0xdd0);
  int *objective=(int *)(record+0xc50), *count=(int *)(record+0xc54);
  *(Addr *)record=hull.entity=0x17631ab9a0ULL;
  unsigned *generation=(unsigned *)(mod+MOD_GENERATION);
  *(unsigned *)(record+8)=*generation=7;
  *(unsigned *)(record+0xdc0)=4;
  *(float *)((BYTE *)&hull+0x64)=-1.0f;
  *objective=11; *now=1030; *retry=1180;

  repair_route_reply_calc(record,driver,1000,-1);
  assert(!repair_local_route(driver,&hull,&start,&front));
  assert(!memcmp(&probe,&front,sizeof(front)) && *retry==1180);
  repair_route_reply_calc(record,driver,1000,0);
  assert(!repair_local_route(driver,&hull,&start,&front)); /* terrain probe rejected the leg */
  assert(*count==0 && *objective==11 && *retry==1180);
  float length=sqrtf(distance_xz2(start,front)), scale=44.0f/length;
  assert(fabsf(sqrtf(distance_xz2(start,probe))-44.0f)<0.001f);
  assert(fabsf(probe.x-(start.x+scale*(front.x-start.x)))<0.001f);
  assert(fabsf(probe.z-(start.z+scale*(front.z-start.z)))<0.001f);
  assert(fabsf(probe.y-(start.y-1+scale*(front.y-start.y+1)))<0.001f);
  SpotVec nearby={start.x+120,start.y,start.z};
  assert(!repair_local_route(driver,&hull,&start,&nearby) && !memcmp(&probe,&nearby,sizeof(nearby)));
  assert(calls==3);

  /* A changed goal may retry the full route as soon as one stock poll has
     elapsed. Same-goal backoff and other players' or generations' timers stay intact. */
  *objective=10; *now=1029;
  assert(!repair_local_route(driver,&hull,&start,&front) && *retry==1180);
  *now=1030; hull.entity++;
  assert(!repair_local_route(driver,&hull,&start,&front) && *retry==1180 && probe.x==front.x);
  hull.entity--; ++record[8];
  assert(!repair_local_route(driver,&hull,&start,&front) && *retry==1180 && probe.x==front.x);
  --record[8]; *retry=1181;
  assert(!repair_local_route(driver,&hull,&start,&front) && *retry==1181 && probe.x==front.x);
  *retry=1180; *count=2;
  assert(!repair_local_route(driver,&hull,&start,&front) && *retry==1180 && probe.x==front.x);
  *count=0;
  const unsigned protected[]={0xc97,0xdc4,0xea2,0xf11};
  for (unsigned i=0;i<sizeof(protected)/sizeof(*protected);i++) {
    record[protected[i]]=1;
    assert(!repair_local_route(driver,&hull,&start,&front) && *retry==1180 && probe.x==front.x);
    record[protected[i]]=0;
  }
  *(uint64_t *)(record+0xc68)=1030;
  assert(!repair_local_route(driver,&hull,&start,&front) && *retry==0 && probe.x!=front.x);
  assert(*objective==10 && *count==0 && *(uint64_t *)(record+0xc68)==1030);
  assert(!repair_local_route(driver,&hull,&start,&front) && probe.x==front.x);
  *retry=2680; *now=2501; supported=1;
  repair_route_reply_calc(record,driver,2500,0);
  assert(repair_local_route(driver,&hull,&start,&front) && *count==1 && !*retry);
  assert(route_exit_stamp_calc(record,101,*now,900)==*now);
  assert(route_exit_stamp_calc(record,101,*now,1800)==*now);
  /* Wrong rows, pre-reset replies and out-of-order callbacks cannot replace
     this delivery or transfer its grace to a different slot occupant. */
  repair_route_reply_calc(record+1,driver,2502,0);
  repair_route_reply_calc(record,driver+1,2502,0);
  repair_route_reply_calc(record,driver,2499,0);
  assert(route_reply[driver].result==1 && route_reply[driver].reply_tick==2501);
  ++record[0xdc0];
  assert(route_exit_stamp_calc(record,101,*now,900)==101);
  *count=0; *retry=2680; supported=0;
  assert(!repair_local_route(driver,&hull,&start,&front) && probe.x==front.x && *retry==2680);
  --record[0xdc0]; ++*generation;
  repair_route_reply_calc(record,driver,2502,0);
  assert(route_reply[driver].result==1 && route_reply[driver].reply_tick==2501);
  assert(!repair_local_route(driver,&hull,&start,&front) && probe.x==front.x && *retry==2680);
  *count=1;
  assert(route_exit_stamp_calc(record,101,*now,900)==101);
  /* Identical entity addresses and reused slot keys across an Operations map
     change still start from the new map's fresh failure and clock. */
  *(unsigned *)(record+8)=*generation; *now=50; *retry=230; *count=0;
  assert(!repair_local_route(driver,&hull,&start,&front) && probe.x==front.x);
  repair_route_reply_calc(record,driver,50,0);
  *now=80; ++*objective;
  SpotVec invalid=front;
  invalid.y=NAN;
  assert(!repair_local_route(driver,&hull,&start,&invalid) && isnan(probe.y) && *retry==230);
  assert(!repair_local_route(driver,&hull,&start,&front) && probe.x!=front.x && !*retry);
  *retry=230; --*objective;
  *now=49;
  assert(!repair_local_route(driver,&hull,&start,&front) && probe.x==front.x && *retry==230);
  *now=230;
  assert(!repair_local_route(driver,&hull,&start,&front) && probe.x==front.x && *retry==230);
  test_continued_legs(record,now);
  test_spawn_rejoin();
  test_rejected_neighbours();
  test_hook_toggle(mod,0x933cb);
  test_hook_toggle(mod,0x93a5f);
  test_hook_toggle(mod,0x94284);
  puts("PASS: route failures, four successive partial legs, heavy-hull shortcut checks and bounded corner detours");
}
