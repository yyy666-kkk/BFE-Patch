/* From the repository root:
   gcc -O2 -Iproxy proxy/tests/operations_spawn.c proxy/tests/gameplay_frame.S proxy/repair.S -o operations_spawn.exe
   operations_spawn.exe unpacked-rva-image.bin
   Executes the stock candidate loop and foot-landing recorder in an isolated image. */
#include "proxy.c"
#include <assert.h>

typedef struct {
  Addr entity;
  SpotVec center,landing;
  BYTE base,observed;
  BYTE padding[6];
} SpawnArea;
_Static_assert(sizeof(SpawnArea)==0x28 && offsetof(SpawnArea,landing)==0x14,"native area layout");
typedef Addr (*Rank)(Addr,unsigned,const SpotVec *,float *);
enum { BOT=20, SCORE=0x1292ee };
#define AT(t,p,off) (*(t *)((BYTE *)(p)+(off)))
static SpawnArea *areas;
static BYTE entities[3][0x300],player[0x2000],soldier;
static const Addr game_base=0x140000000ULL;
static SpotVec front,actual,closed;
static bool close_area;
static Rank rank;

enum { AX,CX,DX,R8,R9,R10,R11,SI,DI,BP,R12,R13,R14,R15,BX };
Addr frame_gpr[15],frame_entry,frame_roster,frame_manager;
float frame_xmm[16];
BYTE frame_branch;
extern void run_game_frame(void),frame_yes(void);

static void bind_world(unsigned rva,Addr fn) {
  BYTE *at=(BYTE *)repair_mod+rva;
  memcpy(at,"\xff\x25\0\0\0\0",6);
  memcpy(at+6,&fn,sizeof(fn));
}
static BYTE inside(const SpotVec *pos) {
  return !(close_area && !memcmp(pos,&closed,sizeof(*pos)));
}
static BYTE foot_position(Addr body,SpotVec *out) {
  assert(body==(Addr)&soldier);
  *out=actual;
  return 1;
}
static void setup(const char *image) {
  repair_mod=(Addr)VirtualAlloc(NULL,0x1000000,MEM_COMMIT|MEM_RESERVE,PAGE_EXECUTE_READWRITE);
  FILE *f=fopen(image,"rb");
  assert(repair_mod && f && fread((void *)repair_mod,1,0x305000,f)==0x305000);
  fclose(f);
  const unsigned callers[]={0x12892e,0x13cf03,0x7c6a2};
  for (unsigned i=0;i<sizeof(callers)/sizeof(*callers);++i) {
    BYTE *call=(BYTE *)repair_mod+callers[i];
    int rel; memcpy(&rel,call+1,4);
    assert(call[0]==0xe8 && callers[i]+5+rel==0x128e10);
  }
  rank=(Rank)(repair_mod+0x128e10);
  areas=(SpawnArea *)(repair_mod+0x85c2f0);
  memcpy((void *)(repair_mod+0x413e0),"\x48\x8b\x01\xc3",4);
  memcpy((void *)(repair_mod+0x40dd0),"\x8b\x01\xc3",3);
  memcpy((void *)(repair_mod+0x40c50),"\x0f\xb6\x01\xc3",4);
  memcpy((void *)(repair_mod+0xd0be0),"\xb0\x01\xc3",3); /* other-mode defender */
  bind_world(0x1d10a0,(Addr)hypotf);
  bind_world(0xa0770,(Addr)inside);
  bind_world(0xf3220,(Addr)foot_position);
  bind_world(0x135ec0,(Addr)frame_yes);
  AT(Addr,repair_mod,0xeca360)=game_base;
  assert(FlushInstructionCache(GetCurrentProcess(),(void *)repair_mod,0x305000));
}

static void reset(void) {
  AT(unsigned,repair_mod,0x7edff8)=2;
  AT(unsigned,repair_mod,0x85bde0)=2;
  AT(unsigned,repair_mod,0xb7f8a8)=0;
  AT(unsigned,repair_mod,0xbadc18)=0;
  memset(areas,0,3*sizeof(*areas));
  memset(entities,0,sizeof(entities));
  for (unsigned i=0;i<3;++i) {
    areas[i].entity=(Addr)entities[i];
    AT(Addr,entities[i],0)=game_base+0x2b56578;
    AT(unsigned,entities[i],0x188)=2;
    AT(BYTE,entities[i],0x2bc)=1;
  }
  front=(SpotVec){0,0,0};
  close_area=false;
}
static void land(Addr source,SpotVec pos) {
  actual=pos;
  AT(Addr,repair_mod,0xebfc10+BOT*8)=source;
  memset(frame_gpr,0,sizeof(frame_gpr));
  frame_gpr[R15]=repair_mod;
  frame_gpr[DI]=BOT;
  frame_gpr[BX]=(Addr)&soldier;
  frame_entry=repair_mod+0x135d8a;
  frame_branch=0;
  run_game_frame();
  assert(frame_branch==1);
}
static void expect(int index,float meters) {
  float dist=-1;
  Addr selected=rank((Addr)player,BOT,&front,&dist);
  assert(selected==(index<0 ? 0 : areas[index].entity));
  assert(index<0 ? isinf(dist) : fabsf(dist-meters)<0.01f);
}
static void apply_crowding_table(void) {
  wcscpy(g_patchpath,L"patches/bf1bot_patches.txt");
  assert(load_patches());
  const unsigned sites[]={0x2279bf,0x2279df,0x227a02,0x128f06,0x1292e2};
  for (unsigned j=0;j<sizeof(sites)/sizeof(*sites);++j) {
    int i=0;
    while (i<g_npatch && g_patches[i].rva!=sites[j]) ++i;
    assert(i<g_npatch && patch_preflight((HMODULE)repair_mod,0x305000,&g_patches[i]));
    assert(patch_commit_rows((HMODULE)repair_mod,&g_patches[i],1));
  }
}
static void install(void) {
  unsigned i=0;
  while (i<R2_NHOOK && repair_hooks[i].rva!=SCORE) ++i;
  assert(i<R2_NHOOK && gameplay_install(repair_mod,4,&repair_hooks[i],1,"defender-spawn"));
}
static void cemetery(void) {
  /* PID 48392, defender 20 at 131203 ms. Both centers and the first real
     landing are from that round. The second landing exercises a nearer
     legal alternative; this particular landing is fixture geometry. */
  reset();
  front=(SpotVec){191.880f,41.697f,339.539f};
  areas[0].center=(SpotVec){192.693f,30.980f,339.641f};
  areas[1].center=(SpotVec){51.966f,45.934f,282.657f};
  land(areas[0].entity,(SpotVec){124.273f,39.820f,285.578f});
  land(areas[1].entity,(SpotVec){160.880f,41.697f,339.539f});
  assert(areas[0].observed && areas[1].observed);
  land((Addr)player,(SpotVec){700,40,800}); /* successful squad target, no matching area */
  assert(areas[0].landing.x==124.273f && areas[1].landing.x==160.880f);
}
static void eligibility(void) {
  reset();
  areas[0].center.x=4;
  areas[1].center.x=7;
  expect(0,4); /* no source-specific history */
  land(areas[0].entity,(SpotVec){3,36,0});
  expect(0,4);
  land(areas[0].entity,(SpotVec){INFINITY,0,0});
  expect(0,4);
  land(areas[0].entity,(SpotVec){3,NAN,0});
  expect(0,4);
  land(areas[0].entity,(SpotVec){162,0,0});
  expect(0,4);
  closed=(SpotVec){1,0,0}; close_area=true;
  land(areas[0].entity,closed);
  expect(0,4);
  land(areas[0].entity,(SpotVec){1.5f,0,0});
  expect(0,1.5f);
  closed=areas[0].center;
  expect(1,7); /* an observed landing cannot rescue a rejected center */
  close_area=false;
  AT(unsigned,entities[0],0x188)=1;
  expect(1,7);
  AT(unsigned,entities[0],0x188)=2;
  AT(BYTE,entities[0],0x2bc)=0;
  expect(1,7);
  AT(BYTE,entities[0],0x2bc)=1;
  areas[0].center.x=170;
  expect(1,7);
  areas[0].center=(SpotVec){4,40,0};
  expect(1,7);
  AT(Addr,entities[1],0)=0;
  expect(-1,0); /* native caller can use its ordinary fallback */
  AT(unsigned,repair_mod,0x85bde0)=0;
  expect(-1,0);
}
static void dispersion(void) {
  reset();
  areas[1].center.x=80;
  land(areas[0].entity,(SpotVec){0,0,0});
  land(areas[1].entity,(SpotVec){30,0,0});
  expect(0,0);
  AT(unsigned,repair_mod,0xb7f8a8)=25;
  for (unsigned i=0;i<25;++i) {
    AT(unsigned,repair_mod,0xb80cbc+i*0x40)=2;
    AT(BYTE,repair_mod,0xb80cc0+i*0x40)=1;
  }
  expect(1,30); /* 25 live allies: v3.5 weight 2.0, capped at 40 */
  land(areas[1].entity,(SpotVec){41,0,0});
  expect(0,0); /* exercises that cap */
  AT(unsigned,repair_mod,0xb7f8a8)=0;
  land(areas[1].entity,(SpotVec){8,0,0});
  for (unsigned i=0;i<3;++i) {
    AT(Addr,repair_mod,0xebfc10+i*8)=areas[0].entity;
    AT(unsigned,repair_mod,0xbb23f0+i*4)=2;
    AT(Addr,repair_mod,0xbb1c00+i*8)=(Addr)player;
  }
  AT(unsigned,repair_mod,0xbadc18)=2;
  expect(0,0);
  AT(unsigned,repair_mod,0xbadc18)=3;
  expect(1,8); /* original pending requests add three each */
  AT(unsigned,repair_mod,0xbadc18)=0;
  land(areas[1].entity,(SpotVec){0,0,0});
  expect(0,0); /* stock tie order */
}
int main(int argc,char **argv) {
  assert(argc==2);
  setup(argv[1]);
  apply_crowding_table();
  cemetery();
  float former=hypotf(front.x-areas[0].landing.x,front.z-areas[0].landing.z);
  assert(former>86 && former<87);
  expect(0,former); /* upstream ranks the center but publishes the landing */
  install();
  expect(1,31);
  AT(unsigned,repair_mod,0x7edff8)=3;
  expect(0,former); /* other native defensive modes keep their own rules */
  eligibility();
  dispersion();
  puts("Operations defender: real foot-landing source, rank, eligibility, queue and v3.5 crowding passed");
  return 0;
}
