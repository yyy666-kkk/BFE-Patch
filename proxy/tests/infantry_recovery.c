/* gcc -O2 -Iproxy proxy/tests/infantry_recovery.c proxy/repair.S -o infantry_recovery.exe
   infantry_recovery.exe unpacked-rva-image.bin
   Run the stock local-recovery and boundary-goal functions with controlled
   collision replies. Coordinates come from the Verdun and Scar match logs. */
#include "proxy.c"
#include <assert.h>

#define AT(type,base,offset) (*(type *)((BYTE *)(base)+(offset)))
enum { BOT=3, STRIDE=0x15a8 };
static const SpotVec bunker={-205.190f,80.260f,-227.946f};
static const SpotVec scar={74.996f,125.583f,-330.161f};
static const SpotVec old_return={34.418f,126.727f,-291.245f};
static BYTE players[2][0x1d80], boundary[2][256];
static unsigned probes, rejected, area_checks, probe_budget, checked_team;
static bool allow_local_route, reject_first, block_team_area, return_valid;
static SpotVec accepted;

static void stub(unsigned rva, Addr fn) {
  BYTE *at=(BYTE *)repair_mod+rva;
  memcpy(at,"\xff\x25\0\0\0\0",6);
  memcpy(at+6,&fn,sizeof(fn));
}
static void quiet(const char *format, ...) { (void)format; }
static int read_team(const unsigned *team) { return *team; }
static BYTE ground(const SpotVec *start,const SpotVec *goal) {
  assert(start->y==bunker.y && goal->y==start->y);
  assert(distance_xz2(*start,*goal)<=3.5f*3.5f);
  ++probes;
  if (!allow_local_route || (reject_first && probes==1)) { ++rejected; return 0; }
  accepted=*goal;
  return 1;
}
static BYTE inside(const SpotVec *point,unsigned team) {
  assert(team==1 && point->y==bunker.y);
  ++area_checks;
  return !block_team_area || distance_xz2(*point,bunker)<0.01f;
}
static BYTE legal_origin(void *context,const SpotVec *point) { (void)context; return distance_xz2(*point,bunker)<0.01f; }
static BYTE no_override(unsigned bot,const SpotVec *point) { (void)point; assert(bot==BOT); return 0; }
static int no_ground_connection(void) { return 0; }
static BYTE *boundary_record(unsigned bot) {
  assert(bot==BOT || bot==BOT+1);
  return boundary[bot-BOT];
}
static BYTE validate_return(unsigned team,const SpotVec *goal,float margin) {
  assert(team==1 || team==2);
  assert(distance_xz2(*goal,old_return)==0 && margin>0);
  checked_team=team;
  return return_valid;
}
static int no_provider(Addr world) { assert(world); ++probe_budget; return -1; }
static BYTE no_companion(void) { return 0; }

static void setup(const char *image) {
  repair_mod=(Addr)VirtualAlloc(NULL,0x1400000,MEM_RESERVE|MEM_COMMIT,PAGE_EXECUTE_READWRITE);
  FILE *f=fopen(image,"rb");
  assert(repair_mod && f && fread((void *)repair_mod,1,0x305000,f)==0x305000);
  fclose(f);
  stub(0xc57e0,(Addr)quiet);
  stub(0x40dd0,(Addr)read_team);
  stub(0xa4ea0,(Addr)ground);
  stub(0xcc40,(Addr)no_ground_connection);
  stub(0xcf280,(Addr)inside);
  stub(0x57e90,(Addr)legal_origin);
  stub(0xd4af0,(Addr)no_override);
  stub(0xd29a0,(Addr)boundary_record);
  stub(0xe2720,(Addr)validate_return);
  stub(0x6bb0,(Addr)no_provider);
  stub(0xd3300,(Addr)no_companion);
  stub(0x1d10a0,(Addr)hypotf);
  stub(0x1eb560,(Addr)sinf);
  stub(0x1ea990,(Addr)cosf);
  AT(unsigned,repair_mod,0xbadc18)=BOT+2;
  AT(uint64_t,repair_mod,MOD_TICK)=1000;
  AT(Addr,repair_mod,0xbadbe8)=repair_mod+0x305000;
  AT(Addr,repair_mod,0xbadc00)=repair_mod+0x305020;
  for (unsigned i=0;i<2;++i) {
    AT(Addr,repair_mod,0xbb1c00+(BOT+i)*8)=(Addr)players[i];
    AT(unsigned,players[i],0x1c34)=i+1;
  }
}

static void local_probe(unsigned attempts,bool terrain,unsigned failures,
                        bool allow,bool reject_one,float expected_range) {
  BYTE *record=(BYTE *)repair_mod+0x330000+STRIDE*BOT;
  memset(record,0,STRIDE);
  AT(unsigned,record,0x1098)=failures;
  AT(unsigned,record,0x1238)=attempts;
  AT(SpotVec,record,0x1478)=bunker;
  record[0x14d8]=1;
  AT(unsigned,repair_mod,0x8b9bbc)=600;
  allow_local_route=allow; reject_first=reject_one; probes=rejected=area_checks=0;
  typedef BYTE (*FindLocal)(unsigned,const SpotVec *,float,BYTE);
  BYTE found=((FindLocal)(repair_mod+0x13dbf0))(BOT,&bunker,0,terrain);
  if (expected_range==0) {
    assert(!found);
    if (failures<2) assert(probes==0);
    else if (block_team_area) assert(area_checks>0 && probes>0);
    else assert(rejected==probes && probes>0);
    return;
  }
  assert(found && probes==1u+(unsigned)reject_one && rejected==(unsigned)reject_one);
  assert(area_checks>=2);
  assert(fabsf(sqrtf(distance_xz2(bunker,accepted))-expected_range)<0.002f);
  assert(distance_xz2(AT(SpotVec,record,0x146c),accepted)<0.00001f);
  assert(fabsf(AT(float,record,0x14e4)-expected_range/1.5f)<0.001f);
  assert(AT(uint64_t,record,0x14f0)==1120);
}

/* A short section of wall at the recorded physical hit. Both sidesteps are
   legal. The near ring rejoins across the wall, the far ring can pass its end. */
static bool rejoin_clears_wall(SpotVec from) {
  SpotVec next={bunker.x+6.0f,bunker.y,bunker.z};
  float fraction=(-204.891f-from.x)/(next.x-from.x);
  float crossing_z=from.z+fraction*(next.z-from.z);
  return fabsf(crossing_z-bunker.z)>1.25f;
}

static void cached_return(unsigned slot,bool valid,unsigned budget,bool patched) {
  BYTE *state=boundary[slot];
  memset(state,0,sizeof(boundary[0]));
  state[0xba]=1;
  AT(SpotVec,state,0x44)=old_return;
  AT(uint64_t,state,0xb0)=1150;
  AT(unsigned,repair_mod,0x8a1278)=budget;
  AT(unsigned,repair_mod,0x330f48+STRIDE*(BOT+slot))=0;
  checked_team=probe_budget=0;
  return_valid=valid;
  SpotVec output={0}; int key=0;
  typedef BYTE (*FindReturn)(unsigned,const SpotVec *,SpotVec *,int *);
  BYTE found=((FindReturn)(repair_mod+0xd4bc0))(BOT+slot,&scar,&output,&key);
  assert(checked_team==slot+1 && found==(BYTE)valid);
  if (valid) {
    assert(distance_xz2(output,old_return)==0 && (key&0x40000000));
    assert(state[0xba] && probe_budget==0 && AT(uint64_t,state,0xb0)==1150);
  } else {
    assert(!state[0xba] && AT(uint64_t,state,0x90)==1300);
    assert(distance_xz2(AT(SpotVec,state,0x50),old_return)==0);
    assert(probe_budget==(unsigned)(patched && budget>0));
    assert(AT(unsigned,repair_mod,0x8a1278)==budget-probe_budget);
  }
}

int main(int argc,char **argv) {
  assert(argc==2);
  setup(argv[1]);
  /* The stock solver repeats the same 1.8 m ring after eight directions. */
  local_probe(0,true,2,true,false,1.8f);
  local_probe(8,true,6,true,false,1.8f);
  assert(!rejoin_clears_wall(accepted));
  cached_return(0,false,1,false);
  assert(gameplay_install(repair_mod,1,foot_recovery_hooks,FOOT_RECOVERY_NHOOK,"infantry_recovery"));
  local_probe(0,true,2,true,false,1.8f);
  local_probe(8,true,6,true,false,3.0f);
  assert(rejoin_clears_wall(accepted));
  local_probe(8,true,6,true,true,3.0f);
  local_probe(16,true,6,true,false,1.8f);
  local_probe(8,false,6,true,false,1.8f);
  local_probe(8,true,1,true,false,0);
  local_probe(8,true,6,false,false,0);
  block_team_area=true;
  local_probe(8,true,6,true,false,0);
  cached_return(0,true,1,true);
  cached_return(0,false,1,true);
  cached_return(1,false,AT(unsigned,repair_mod,0x8a1278),true);
  AT(uint64_t,repair_mod,MOD_TICK)=1001;
  AT(unsigned,repair_mod,0x8a1278)=1;
  SpotVec output={0}; int key=0;
  typedef BYTE (*FindReturn)(unsigned,const SpotVec *,SpotVec *,int *);
  assert(!((FindReturn)(repair_mod+0xd4bc0))(BOT+1,&scar,&output,&key));
  assert(probe_budget==1 && AT(unsigned,repair_mod,0x8a1278)==0);
  puts("PASS: native per-bot recovery rings, blocked segments, return-goal invalidation and shared search budget");
  return 0;
}
