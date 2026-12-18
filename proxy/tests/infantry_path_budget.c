/* gcc -O2 -Iproxy proxy/tests/infantry_path_budget.c proxy/repair.S -o path_test.exe
   path_test.exe unpacked-rva-image.bin
   Exercise the original navigation call site, A*, heap and parent chain on a
   synthetic walkable corridor. A scripted clock makes slicing reproducible. */
#include "proxy.c"
#include <assert.h>

enum { CELLS=1024, LAYERS=6, NODES=CELLS*LAYERS, BOTS=12 };
#define AT(t,p,n) (*(t *)((BYTE *)(p)+(n)))
static BYTE graph[0x90], floor_flags[NODES], links[NODES], extra_links[NODES];
static float heights[NODES];
typedef struct {
  BYTE route[0x1580], query[0x9b0];
  float cost[NODES];
  int parent[NODES], mark[NODES];
  uint64_t heap[NODES];
} Search;
static Search jobs[BOTS];
static int (*poll_route)(void *);
static LONGLONG microseconds;

static BOOL WINAPI counter(LARGE_INTEGER *value) {
  value->QuadPart=(microseconds+=100);
  return TRUE;
}
static BOOL WINAPI frequency(LARGE_INTEGER *value) {
  value->QuadPart=1000000;
  return TRUE;
}

static void setup(const char *image) {
  repair_mod=(Addr)VirtualAlloc(NULL,0xe00000,MEM_COMMIT|MEM_RESERVE,PAGE_EXECUTE_READWRITE);
  FILE *f=fopen(image,"rb");
  assert(repair_mod && f && fread((void *)repair_mod,1,0x305000,f)==0x305000);
  fclose(f);
  AT(Addr,repair_mod,0x228070)=(Addr)GetCurrentThreadId;
  AT(Addr,repair_mod,0x2280d8)=(Addr)counter;
  AT(Addr,repair_mod,0x2280e0)=(Addr)frequency;
  BYTE *formatter=(BYTE *)repair_mod+0x1b3f0; /* game's CRT formatting import */
  memcpy(formatter,"\xff\x25\0\0\0\0",6);
  AT(Addr,formatter,6)=(Addr)snprintf;

  BYTE *entry=(BYTE *)repair_mod+0xe6dff;
  const BYTE prologue[]={0x57,0x48,0x83,0xec,0x20,0x48,0x89,0xcf};
  memcpy(entry-sizeof(prologue),prologue,sizeof(prologue));
  memcpy((void *)(repair_mod+0xe6e14),"\x48\x83\xc4\x20\x5f\xc3",6);
  poll_route=(int (*)(void *))(entry-sizeof(prologue));
  assert(AT(double,repair_mod,0x273480)==0.8);
  for (int x=0;x<CELLS;++x) {
    floor_flags[LAYERS*x]=1;
    links[LAYERS*x]=x+1<CELLS; /* direction zero is the next cell east */
  }
  AT(float,graph,0x28)=1;
  AT(int,graph,0x2c)=CELLS;
  AT(int,graph,0x30)=1;
  AT(Addr,graph,0x38)=(Addr)heights;
  AT(Addr,graph,0x40)=(Addr)floor_flags;
  AT(Addr,graph,0x48)=(Addr)links;
  AT(Addr,graph,0x50)=(Addr)extra_links;
  AT(unsigned,graph,0x70)=7;
}

static void new_search(Search *s,int end,uint64_t tick) {
  memset(s,0,sizeof(*s));
  AT(Addr,s->route,0)=(Addr)s->query;
  AT(uint64_t,s->route,0x1570)=tick;
  AT(Addr,s->query,0)=(Addr)graph;
  AT(unsigned,s->query,8)=7;
  AT(DWORD,s->query,0xc)=GetCurrentThreadId();
  AT(int,s->query,0x10)=1; /* open stamp */
  AT(int,s->query,0x18)=NODES;
  AT(int,s->query,0x1c)=1; /* the start is already in the heap */
  AT(int,s->query,0x24)=LAYERS*end;
  AT(int,s->query,0x28)=end;
  AT(int,s->query,0x34)=NODES;
  AT(float,s->query,0x44)=1;
  AT(Addr,s->query,0x48)=(Addr)s->cost;
  AT(Addr,s->query,0x50)=(Addr)s->parent;
  AT(Addr,s->query,0x58)=(Addr)s->mark;
  AT(Addr,s->query,0x60)=(Addr)s->heap;
  s->mark[0]=1;
}

static int run_batch(void) {
  const uint64_t start=100;
  for (unsigned i=0;i<BOTS;++i) new_search(&jobs[i],CELLS-1,start);
  int peak=0;
  for (unsigned tick=0;tick<100;++tick) {
    int advanced=0,finished=0;
    AT(uint64_t,repair_mod,MOD_TICK)=start+tick;
    for (unsigned i=0;i<BOTS;++i) {
      Search *s=&jobs[i];
      int before=AT(int,s->query,0x38);
      int state=poll_route(s->route);
      assert(state==0 || state==1);
      advanced+=AT(int,s->query,0x38)-before;
      finished+=state;
    }
    if (advanced>peak) peak=advanced;
    if (finished==BOTS) {
      for (unsigned i=0;i<BOTS;++i) {
        Search *s=&jobs[i];
        assert(AT(int,s->query,0x38)==CELLS-1);
        for (int x=1;x<CELLS;++x) assert(s->parent[x*LAYERS]==(x-1)*LAYERS);
      }
      return peak;
    }
  }
  assert(0 && "a pending path did not finish");
  return 0;
}

static int mixed_route_ticks(int short_routes, int short_end) {
  const uint64_t start=800;
  Search *long_route=&jobs[0], *short_route=&jobs[1];
  ++AT(unsigned,repair_mod,MOD_GENERATION);
  new_search(long_route,CELLS-1,start);
  for (int elapsed=0;elapsed<100;++elapsed) {
    uint64_t now=start+elapsed;
    AT(uint64_t,repair_mod,MOD_TICK)=now;
    for (int i=0;i<short_routes;++i) {
      new_search(short_route,short_end,now);
      assert(poll_route(short_route->route)==1);
      assert(AT(int,short_route->query,0x38)==short_end);
    }
    int state=poll_route(long_route->route);
    if (state==1) {
      for (int x=1;x<CELLS;++x)
        assert(long_route->parent[x*LAYERS]==(x-1)*LAYERS);
      return elapsed+1;
    }
    assert(state==0);
  }
  assert(0 && "the mixed batch did not finish the long route");
  return 0;
}

int main(int argc,char **argv) {
  assert(argc==2);
  setup(argv[1]);
  int stock_peak=run_batch();
  assert(gameplay_install(repair_mod,1,&path_step_hook,1,"path-test"));
  int spread_peak=run_batch();
  assert(path_reduced_steps && spread_peak<stock_peak);
  assert(perf_drain().calls[PERF_PATH]>0);
  AT(uint64_t,repair_mod,MOD_TICK)=400;
  ++AT(unsigned,repair_mod,MOD_GENERATION);
  for (unsigned i=0;i<BOTS;i++) {
    new_search(&jobs[i],CELLS-1,400);
    assert(poll_route(jobs[i].route)==0);
    int expanded=AT(int,jobs[i].query,0x38);
    if (i>=7) assert(expanded>0 && expanded<=2*PATH_CLOCK_NODES);
  }

  int isolated=mixed_route_ticks(0,0);
  int mixed=mixed_route_ticks(12,1);
  int busy=mixed_route_ticks(96,1);
  printf("Long route, simulated ticks: isolated=%d, after 12 adjacent routes=%d, after 96=%d\n",
         isolated,mixed,busy);
  fflush(stdout);
  assert(mixed==isolated && busy>isolated);

  Search *s=&jobs[0];
  /* A newly loaded generation, an idle tick gap, and an older pending route
     each receive the full native slice, even after a contended batch. */
  for (int cause=0;cause<3;++cause) {
    uint64_t now=500+10*cause;
    AT(uint64_t,repair_mod,MOD_TICK)=now;
    for (int i=0;i<6;++i) {
      new_search(s,CELLS-1,now);
      assert(poll_route(s->route)==0);
    }
    if (cause==0) ++AT(unsigned,repair_mod,MOD_GENERATION);
    if (cause==1) now+=3;
    AT(uint64_t,repair_mod,MOD_TICK)=now;
    new_search(s,CELLS-1,cause==2 ? now-150 : now);
    LONG full=path_full_steps;
    assert(poll_route(s->route)==0 && path_full_steps==full+1);
  }
  /* Removing a real edge exhausts the search. A graph invalidation or a
     different owner thread returns the native error code as well. */
  links[LAYERS*8]=0;
  new_search(s,20,AT(uint64_t,repair_mod,MOD_TICK));
  assert(poll_route(s->route)==-1 && AT(int,s->query,0x38)==9);
  new_search(s,2,0);
  ++AT(unsigned,s->query,8);
  assert(poll_route(s->route)==-1);
  new_search(s,2,0);
  ++AT(DWORD,s->query,0xc);
  assert(poll_route(s->route)==-1);
  printf("PASS %d concurrent native paths of %d cells; peak expansions per simulated tick %d -> %d\n",
         BOTS,CELLS,stock_peak,spread_peak);
  return 0;
}
