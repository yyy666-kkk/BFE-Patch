/* gcc -O2 -Iproxy proxy/tests/vehicle_escape.c proxy/repair.S -o vehicle_escape.exe
   vehicle_escape.exe unpacked-rva-image.bin */
#include "proxy.c"
#include <assert.h>

enum { ESCAPE=0xd6c40, GROUND_CALL=0x95691, OTHER_CALL=0x942f8, ANGLE_SITE=0xd6da5 };
enum { REJECT_ALL, ACCEPT_FIRST, REJECT_STAGES, ACCEPT_SHORT, FORWARD_ONLY, SHORT_REVERSE_ONLY,
       SHORT_FORWARD_ONLY, BLOCK_REVERSE_PATH, BLOCK_REVERSE_TURN, SAME_OR_OPPOSITE, SAME_ONLY };
typedef BYTE (*EscapeFn)(const CrewSnapshot *, float, float, BYTE, BYTE *, BYTE);
typedef struct { float range,angle; unsigned reverse; } Candidate;
typedef struct {
  Candidate candidates[16];
  unsigned count, paths, turns, short_paths;
  BYTE success,reverse;
  float heading;
  uint64_t expires;
} Trial;

static CrewSnapshot hull;
static BYTE *record;
static unsigned policy;
static Candidate last_choice;
static Trial trial;
static const unsigned bot=7;
static const float heading=0.25f;
static const uint64_t tick=1000;

static void redirect(unsigned rva,Addr function) {
  BYTE *entry=(BYTE *)(repair_mod+rva);
  memcpy(entry,"\xff\x25\0\0\0\0",6);
  memcpy(entry+6,&function,sizeof(function));
  assert(FlushInstructionCache(GetCurrentProcess(),entry,14));
}

/* The actual two stock CALL instructions stay in the image. The copied
   prologue supplies Win64 shadow space and forwards stack arguments 5 and 6,
   so the escape function sees each caller's real return address. */
static EscapeFn stock_call(unsigned rva) {
  static const BYTE prologue[]={
    0x48,0x8b,0x44,0x24,0x28,       /* mov rax,[rsp+28h] */
    0x44,0x8b,0x54,0x24,0x30,       /* mov r10d,[rsp+30h] */
    0x48,0x83,0xec,0x38,            /* sub rsp,38h */
    0x48,0x89,0x44,0x24,0x20,       /* mov [rsp+20h],rax */
    0x44,0x89,0x54,0x24,0x28        /* mov [rsp+28h],r10d */
  };
  static const BYTE epilogue[]={0x48,0x83,0xc4,0x38,0xc3};
  BYTE *call=(BYTE *)(repair_mod+rva), *entry=call-sizeof(prologue);
  int32_t displacement;
  memcpy(&displacement,call+1,sizeof(displacement));
  assert(call[0]==0xe8 && call+5+displacement==(BYTE *)(repair_mod+ESCAPE));
  memcpy(entry,prologue,sizeof(prologue));
  memcpy(call+5,epilogue,sizeof(epilogue));
  assert(FlushInstructionCache(GetCurrentProcess(),entry,sizeof(prologue)+5+sizeof(epilogue)));
  return (EscapeFn)entry;
}

/* Run the actual consumer at 9576b..957a2. It tests the escape expiry,
   destination, front traffic veto and the producer's chosen direction. */
typedef BYTE (*DriverGate)(BYTE *);
static DriverGate stock_driver_gate(void) {
  static const BYTE enter[]={0x56,0x41,0x54,0x41,0x57,0x48,0x89,0xce}; /* save RSI/R12/R15, RSI=record */
  static const BYTE leave[]={0x41,0x0f,0xb6,0xc4,0x41,0x5f,0x41,0x5c,0x5e,0xc3}; /* return R12B */
  BYTE *entry=(BYTE *)repair_mod+0x9576b-sizeof(enter), *end=(BYTE *)repair_mod+0x957a2;
  memcpy(entry,enter,sizeof(enter));
  memcpy(end,leave,sizeof(leave));
  assert(FlushInstructionCache(GetCurrentProcess(),entry,end+sizeof(leave)-entry));
  return (DriverGate)entry;
}

/* The four stock probe sites are the environment boundary. The original
   candidate loops, failure branches, success writes and return all execute. */
static BYTE traffic(unsigned index,const CrewSnapshot *vehicle,float range,BYTE reverse,float angle) {
  assert(index==bot && vehicle==&hull && reverse<=1 && trial.count<16);
  assert(range==(reverse ? 3.0f : 2.0f) || (range==2.2f && angle==0.0f));
  trial.candidates[trial.count++]=(Candidate){range,angle,reverse};
  if (policy==SAME_ONLY || policy==SAME_OR_OPPOSITE)
    return reverse==last_choice.reverse ? angle==last_choice.angle : policy==SAME_OR_OPPOSITE;
  if (policy==REJECT_ALL) return 0;
  if (policy==FORWARD_ONLY) return !reverse;
  if (policy==ACCEPT_SHORT || policy==SHORT_REVERSE_ONLY || policy==SHORT_FORWARD_ONLY) return range==2.2f;
  return policy!=REJECT_STAGES || trial.count!=1;
}

static BYTE path(const CrewSnapshot *vehicle,float range,BYTE reverse,float angle,Addr extra) {
  const Candidate *c=&trial.candidates[trial.count-1];
  assert(vehicle==&hull && !extra && c->range==range && c->reverse==reverse && c->angle==angle);
  ++trial.paths;
  if (policy==BLOCK_REVERSE_PATH || (policy==BLOCK_REVERSE_TURN && !angle)) return !reverse;
  return policy!=REJECT_STAGES || trial.count!=2;
}

static BYTE turn(const CrewSnapshot *vehicle,float angle) {
  const Candidate *c=&trial.candidates[trial.count-1];
  assert(vehicle==&hull && c->angle!=0.0f && angle==(c->reverse ? -c->angle : c->angle));
  ++trial.turns;
  if (policy==BLOCK_REVERSE_TURN) return !c->reverse;
  return policy!=REJECT_STAGES || trial.count!=3;
}

static BYTE short_path(const CrewSnapshot *vehicle,BYTE reverse) {
  const Candidate *c=&trial.candidates[trial.count-1];
  assert(vehicle==&hull && c->range==2.2f && !c->angle && c->reverse==reverse);
  ++trial.short_paths;
  if (policy==SHORT_REVERSE_ONLY) return reverse;
  if (policy==SHORT_FORWARD_ONLY) return !reverse;
  if (policy==BLOCK_REVERSE_PATH || policy==BLOCK_REVERSE_TURN) return !reverse;
  return trial.short_paths==2;
}

static Trial run_traffic(EscapeFn fn,unsigned attempt,BYTE special,unsigned probe_policy,unsigned traffic_flags) {
  memset(record,0,0xf30);
  *(Addr *)record=hull.entity;
  record[0xd4d]=(traffic_flags&1)!=0;
  record[0xd4e]=(traffic_flags&2)!=0;
  *(unsigned *)(record+0xd64)=attempt-1;
  *(uint64_t *)(record+0xc80)=13;
  *(float *)(record+0xc90)=-4.0f;
  record[0xc96]=9;
  policy=probe_policy;
  trial=(Trial){0};
  trial.success=fn(&hull,1.0f,heading,0,record,special);
  trial.expires=*(uint64_t *)(record+0xc80);
  trial.heading=*(float *)(record+0xc90);
  trial.reverse=record[0xc96];
  assert(*(unsigned *)(record+0xd64)==attempt);
  assert(!memcmp(record+0xd50,(const BYTE *)&hull+0x50,3*sizeof(float)));
  if (!trial.success)
    assert(trial.expires==13 && trial.heading==-4.0f && trial.reverse==9);
  return trial;
}
static Trial run(EscapeFn fn,unsigned attempt,BYTE special,unsigned policy) {
  return run_traffic(fn,attempt,special,policy,0);
}

static void install_escape_hook(unsigned rva) {
  for (unsigned i=0;i<R2_NHOOK;i++) if (repair_hooks[i].rva==rva) {
    assert(gameplay_install(repair_mod,repair_hooks[i].feature,repair_hooks+i,1,"escape-test"));
    return;
  }
  assert(!"escape hook missing");
}

/* Exercise the existing driver's observation point on consecutive native
   ticks rather than seeding a list of synthetic failed directions. */
static void drive_attempt(Trial chosen,float yaw,float distance,float turn_angle,unsigned command_ticks) {
  assert(chosen.success);
  uint64_t *clock=(uint64_t *)(repair_mod+MOD_TICK), start=*clock;
  float x=hull.pos.x;
  for (;*clock<=chosen.expires; ++*clock) {
    float step=(float)(*clock-start)/(float)(chosen.expires-start);
    float facing=yaw+step*turn_angle;
    SpotVec forward={-sinf(facing),0,cosf(facing)};
    memcpy((BYTE *)&hull+0x40,&forward,sizeof(forward));
    hull.pos.x=x+step*distance;
    float throttle=(*clock-start<command_ticks) ? (chosen.reverse ? -1.0f : 1.0f) : 0.0f;
    repair_drive_calc(record,bot,throttle,0,&hull);
  }
}

static void test_motion_feedback(EscapeFn ground,EscapeFn other) {
  *(Addr *)(repair_mod+0xbadbe8)=0x7722;
  hull.entity=0x3192;
  for (unsigned n=1;n<=3;n+=2) {
    for (unsigned scenario=0;scenario<8;scenario++) {
      vehicle_recovery[bot]=(VehicleRecovery){0};
      hull.entity=0x3192; hull.pos=(SpotVec){3,4,5};
      Trial first=run(ground,n,0,ACCEPT_FIRST);
      assert(first.reverse==(n==1));
      last_choice=first.candidates[0];
      LONG before=repair_counts[R2_ESCAPE_NO_PROGRESS];
      /* Start sufficiently misaligned to measure whether the hull is turning
         toward the selected heading even when its centre has not moved. */
      drive_attempt(first,first.heading-0.55f,scenario==1 ? 1.0f : 0.02f,
                    scenario==2 ? 0.4f : 0.01f,scenario==3 ? 6 : 100);
      LONG counted=repair_counts[R2_ESCAPE_NO_PROGRESS];
      assert(counted==before+(scenario!=1 && scenario!=2 && scenario!=3));
      if (scenario==4) *(uint64_t *)(repair_mod+MOD_TICK)+=901;
      if (scenario==5) hull.entity++;
      if (scenario==6) hull.pos.x+=3;
      if (scenario==7) {
        *(unsigned *)(record+0xc50)=77;
        repair_drive_calc(record,bot,0,0,&hull);
      }
      if (!scenario) {
        Trial unrelated=run(other,n,0,ACCEPT_FIRST);
        assert(unrelated.success && unrelated.reverse==first.reverse);
        Trial opposite=run(ground,n,0,SAME_OR_OPPOSITE);
        assert(opposite.success && opposite.reverse!=first.reverse);
        Trial neither=run(ground,n,0,SAME_ONLY);
        assert(!neither.success);
        assert(repair_counts[R2_ESCAPE_NO_PROGRESS]==counted); /* a new probe is not an attempt */
      }
      Trial next=run(ground,n,0,ACCEPT_FIRST);
      assert(next.success);
      bool different=next.reverse!=first.reverse || fabsf(next.heading-first.heading)>0.22f;
      assert(different==(scenario==0));
    }
  }
}

static BYTE fallback_turn_ok;
static unsigned fallback_turn_calls;
static BYTE fallback_turn(const CrewSnapshot *h,float angle) {
  assert(h==&hull && angle==0.5f); ++fallback_turn_calls;
  return fallback_turn_ok;
}

static void test_blind_fallback(void) {
  /* Isolate the stock 956f9 call and its original conditional branches.
     Landing on 95707 is what writes the unverified forward escape timer. */
  static const BYTE enter[]={0x56,0x41,0x56,0x48,0x83,0xec,0x28,0x48,0x89,0xce,
    0x48,0x89,0xd1,0x0f,0x28,0xca,0x45,0x31,0xf6};
  static const BYTE leave[]={0x48,0x83,0xc4,0x28,0x41,0x5e,0x5e,0xc3};
  BYTE *site=(BYTE *)repair_mod+0x956f9;
  memcpy(site-sizeof(enter),enter,sizeof(enter));
  for (unsigned result=0;result<2;result++) {
    BYTE *out=(BYTE *)repair_mod+(result ? 0x95707 : 0x9576b);
    out[0]=0xb0; out[1]=result; memcpy(out+2,leave,sizeof(leave));
  }
  assert(FlushInstructionCache(GetCurrentProcess(),site-sizeof(enter),160));
  BYTE (*fallback)(BYTE *,CrewSnapshot *,float)=(void *)(site-sizeof(enter));
  redirect(0xd9200,(Addr)fallback_turn);
  memset(record,0,0xf30); *(unsigned *)(record+0xdf8)=1; fallback_turn_ok=1;
  assert(fallback(record,&hull,0.5f) && fallback_turn_calls==1);
  install_escape_hook(0x956f9);
  assert(!fallback(record,&hull,0.5f) && fallback_turn_calls==1);
  record[0xc95]=1;
  assert(fallback(record,&hull,0.5f) && fallback_turn_calls==2);
  fallback_turn_ok=0; assert(!fallback(record,&hull,0.5f) && fallback_turn_calls==3);
}

static bool same_probe(Candidate a,Candidate b) {
  return a.reverse==b.reverse && a.angle==b.angle && a.range==b.range;
}

static void compare_probes(const Trial *a,const Trial *b,bool ordered) {
  assert(a->count==b->count && !a->success && !b->success);
  bool used[16]={false};
  for (unsigned i=0;i<a->count;++i) {
    unsigned j=ordered ? i : 0;
    while (j<b->count && (used[j] || !same_probe(a->candidates[i],b->candidates[j]))) ++j;
    assert(j<b->count && (!ordered || i==j));
    used[j]=true;
  }
}

int main(int argc,char **argv) {
  if (argc!=2) { fprintf(stderr,"Usage: %s unpacked-rva-image.bin\n",argv[0]); return 2; }
  repair_mod=(Addr)VirtualAlloc(NULL,0xf00000,MEM_RESERVE|MEM_COMMIT,PAGE_EXECUTE_READWRITE);
  assert(repair_mod);
  FILE *image=fopen(argv[1],"rb");
  assert(image && fread((void *)repair_mod,1,0x300000,image)==0x300000);
  fclose(image);
  EscapeFn callers[]={stock_call(GROUND_CALL),stock_call(OTHER_CALL),
                      (EscapeFn)(repair_mod+ESCAPE)};
  DriverGate gate=stock_driver_gate();
  record=(BYTE *)(repair_mod+0x522d10+bot*0xf30);
  *(uint64_t *)(repair_mod+MOD_TICK)=tick;
  float position[]={3.0f,4.0f,5.0f};
  memcpy((BYTE *)&hull+0x50,position,sizeof(position));
  redirect(0xd8d50,(Addr)traffic); redirect(0xd5bb0,(Addr)path);
  redirect(0xd9200,(Addr)turn);    redirect(0xd7cf0,(Addr)short_path);

  Trial old=run_traffic(callers[0],3,0,ACCEPT_FIRST,3);
  assert(old.success && !old.reverse && !gate(record)); /* approved, but the driver cannot use it */
  old=run_traffic(callers[0],3,0,SHORT_FORWARD_ONLY,3);
  assert(old.success && !old.reverse && !gate(record));

  Trial original[3][2][6],original_clear[3][2][6];
  for (unsigned c=0;c<3;++c) for (BYTE mode=0;mode<2;++mode)
    for (unsigned n=1;n<=6;++n) {
      original[c][mode][n-1]=run(callers[c],n,mode,REJECT_ALL);
      original_clear[c][mode][n-1]=run(callers[c],n,mode,ACCEPT_FIRST);
    }

  install_escape_hook(ANGLE_SITE);
  install_escape_hook(0xd6e3e);
  install_escape_hook(0xd6f72);
  for (unsigned c=0;c<3;++c) for (BYTE mode=0;mode<2;++mode) {
    float previous=0;
    for (unsigned n=1;n<=6;++n) {
      const Trial *stock=&original[c][mode][n-1];
      Trial blocked=run(callers[c],n,mode,REJECT_ALL);
      assert(blocked.count==11 && !blocked.paths && !blocked.turns && !blocked.short_paths);
      bool changed=c==0 && !mode && n>=3;
      compare_probes(stock,&blocked,!changed);
      Trial clear=run(callers[c],n,mode,ACCEPT_FIRST);
      assert(clear.success && clear.count==1);
      if (!changed) {
        const Trial *old=&original_clear[c][mode][n-1];
        assert(old->success && old->count==1 && old->reverse==clear.reverse &&
               old->heading==clear.heading && old->expires==clear.expires);
        continue;
      }
      unsigned first_turn=stock->candidates[0].angle==0.0f ? 1 : 0;
      assert(blocked.candidates[0].reverse==stock->candidates[0].reverse &&
             blocked.candidates[0].angle*stock->candidates[first_turn].angle>0.0f);
      /* Both directions still run the original pair of signed angles;
         the zero-angle and short-distance fallback keep their native filters. */
      float preferred=n<=4 ? 0.55f : 1.0f;
      float other=n<=4 ? 1.0f : 0.55f;
      unsigned i=0;
      for (unsigned direction=0;direction<2;++direction) {
        const Candidate *first=&blocked.candidates[i];
        assert(fabsf(first->angle)==preferred && blocked.candidates[i+1].angle==-first->angle);
        assert(fabsf(blocked.candidates[i+2].angle)==other &&
               blocked.candidates[i+3].angle==-blocked.candidates[i+2].angle);
        assert(first->reverse==(direction ? !blocked.candidates[0].reverse : blocked.candidates[0].reverse));
        i+=4;
        if (first->reverse) assert(!blocked.candidates[i++].angle);
      }
      assert(i==9 && same_probe(stock->candidates[i],blocked.candidates[i]) &&
             same_probe(stock->candidates[i+1],blocked.candidates[i+1]));
      assert(clear.paths==1 && clear.turns==1 &&
             clear.heading==heading+clear.candidates[0].angle && clear.reverse==clear.candidates[0].reverse &&
             clear.expires==tick+(clear.reverse ? 87 : 65));
      if (n==4 || n==6) assert(previous==-clear.candidates[0].angle);
      previous=clear.candidates[0].angle;
      Trial fourth=run(callers[c],n,mode,REJECT_STAGES);
      assert(fourth.success && fourth.count==4 && fourth.paths==3 && fourth.turns==2 &&
             fourth.heading==heading+fourth.candidates[3].angle);
      Trial fallback=run(callers[c],n,mode,ACCEPT_SHORT);
      assert(fallback.success && fallback.count==11 && fallback.short_paths==2 &&
             fallback.reverse==fallback.candidates[10].reverse &&
             fallback.heading==heading && fallback.expires==tick+45);
    }
  }
  puts("PASS native escape candidate order, both callers and modes, vetoes, final fallback and failure");
  for (unsigned attempt=1;attempt<=6;attempt++) {
    Trial blocked=run_traffic(callers[0],attempt,0,FORWARD_ONLY,3);
    assert(!blocked.success && !gate(record) && blocked.count==6);
    for (unsigned i=0;i<blocked.count;i++) assert(blocked.candidates[i].reverse);
    Trial open=run_traffic(callers[0],attempt,0,ACCEPT_FIRST,3);
    assert(open.success && open.reverse && open.paths==1 && gate(record));
    Trial short_rev=run_traffic(callers[0],attempt,0,SHORT_REVERSE_ONLY,3);
    assert(short_rev.success && short_rev.reverse && short_rev.expires==tick+45 && gate(record));
    assert(short_rev.count==6 && short_rev.short_paths==1 && !short_rev.paths);
    Trial short_fwd=run_traffic(callers[0],attempt,0,SHORT_FORWARD_ONLY,3);
    assert(!short_fwd.success && !gate(record) && short_fwd.count==6 && short_fwd.short_paths==1);
    for (unsigned p=BLOCK_REVERSE_PATH;p<=BLOCK_REVERSE_TURN;p++) {
      Trial geometry=run_traffic(callers[0],attempt,0,p,3);
      assert(!geometry.success && !gate(record) && geometry.paths==5 && geometry.short_paths==1);
      assert(geometry.turns==(p==BLOCK_REVERSE_TURN ? 4u : 0u));
    }
    Trial advisory=run_traffic(callers[0],attempt,0,REJECT_ALL,1);
    Trial clear=run(callers[0],attempt,0,REJECT_ALL);
    compare_probes(&advisory,&clear,true);
    for (unsigned c=0;c<3;c++) for (BYTE mode=0;mode<2;mode++) if (c || mode) {
      Trial other=run_traffic(callers[c],attempt,mode,REJECT_ALL,3);
      compare_probes(&other,&original[c][mode][attempt-1],true);
    }
  }
  puts("PASS blocked forward escape, full and short reverse probes, and stock driver traffic gate");
  test_motion_feedback(callers[0],callers[1]);
  test_blind_fallback();
  puts("PASS failed front/reverse motion, turning progress, new goal/vehicle, expiry and solid-wall fallback");
}
