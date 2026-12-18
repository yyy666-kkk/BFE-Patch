/* gcc -O2 -Iproxy proxy/tests/defender_relief_load.c proxy/repair.S -o relief_load.exe
   relief_load.exe [64|128] [1|4] [frames] [--lock-time]
   Exercise the normal goal hook with half the players defending. The same
   executable source can be built against the prior implementation. */
#include <windows.h>
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

static _Thread_local uint64_t shared_calls, exclusive_calls;
static _Thread_local LONGLONG locked_at,hold_ticks;
static bool time_locks;
static PSRWLOCK observed;
static void acquire_shared(PSRWLOCK lock) {
  AcquireSRWLockShared(lock);
  if (lock==observed) ++shared_calls;
}
static void acquire_exclusive(PSRWLOCK lock) {
  AcquireSRWLockExclusive(lock);
  if (lock==observed) {
    ++exclusive_calls;
    if (time_locks) { LARGE_INTEGER stamp; QueryPerformanceCounter(&stamp); locked_at=stamp.QuadPart; }
  }
}
static void release_exclusive(PSRWLOCK lock) {
  if (time_locks && lock==observed) {
    LARGE_INTEGER stamp; QueryPerformanceCounter(&stamp); hold_ticks+=stamp.QuadPart-locked_at;
  }
  ReleaseSRWLockExclusive(lock);
}
static ULONGLONG simulated_time;
static ULONGLONG test_clock(void) { return simulated_time; }
#define GetTickCount64 test_clock
#define AcquireSRWLockShared acquire_shared
#define AcquireSRWLockExclusive acquire_exclusive
#define ReleaseSRWLockExclusive release_exclusive
#include "proxy.c"

#define AT(T,p,o) (*(T *)((BYTE *)(p)+(o)))
enum { MAX_PLAYERS=128, THREADS=4, HOME_GOAL=7, EAST_GOAL=21 };
static BYTE players[MAX_PLAYERS][0x1d80], world[0x74], objective[2][0x300];
static unsigned player_count, workers, frames;
static SYNCHRONIZATION_BARRIER gate;
static struct { uint64_t shared, exclusive, selected, held; } stats[THREADS];
static HANDLE start_race;
static int stock_goal(Addr p) { (void)p; return HOME_GOAL; }

static void setup(void) {
  repair_mod=p1_mod=(Addr)VirtualAlloc(NULL,0xf00000,MEM_COMMIT|MEM_RESERVE,PAGE_EXECUTE_READWRITE);
  assert(repair_mod);
  BYTE *stock=(BYTE *)repair_mod+0x9b480;
  Addr fn=(Addr)stock_goal;
  memcpy(stock,"\xff\x25\0\0\0\0",6);
  memcpy(stock+6,&fn,sizeof(fn));
  AT(unsigned,repair_mod,0x7edff8)=2;
  AT(unsigned,repair_mod,MOD_GENERATION)=1;
  AT(Addr,repair_mod,0xbadbe8)=(Addr)world;
  AT(unsigned,repair_mod,MOD_SOLDIER_COUNT)=AT(unsigned,repair_mod,0xbadc18)=player_count;
  AT(unsigned,repair_mod,0x7f3898)=EAST_GOAL+1;
  AT(uint64_t,repair_mod,0x3153d8+16)=(UINT64_C(1)<<HOME_GOAL)|(UINT64_C(1)<<EAST_GOAL);
  unsigned goals[]={HOME_GOAL,EAST_GOAL};
  for (unsigned j=0;j<2;++j) {
    Addr row=repair_mod+0x3145a0+56*goals[j];
    AT(Addr,row,0)=(Addr)objective[j];
    AT(SpotVec,row,8)=(SpotVec){.x=350.0f*j};
    AT(BYTE,objective[j],0x2fc)=0x12;
    AT(unsigned,objective[j],0x180)=2;
  }
  AT(unsigned,repair_mod,0x8f0750+4*(3*EAST_GOAL+2))=24;
  for (unsigned bot=0;bot<player_count;++bot) {
    Addr p=(Addr)players[bot], row=repair_mod+MOD_SOLDIER_ROWS+64*((37*bot)%player_count);
    unsigned team=bot<player_count/2 ? 2 : 1;
    AT(Addr,p,0)=spot_game+PLAYER_VT;
    AT(Addr,p,0x38)=UINT64_C(0x4246314400000000)+bot+1;
    AT(Addr,row,0)=AT(Addr,repair_mod,0xbb1c00+8*bot)=p;
    AT(Addr,row,8)=AT(Addr,p,0x1d18)=repair_mod+0x600000+16*bot;
    AT(unsigned,row,0x1c)=AT(unsigned,p,0x1c34)=team;
    AT(BYTE,row,0x20)=1;
    AT(unsigned,repair_mod,0xebf410+4*bot)=1;
  }
  simulated_time=1000;
  assert(defender_relief_goal((Addr)players[0])==HOME_GOAL);
  simulated_time=2000;
  for (unsigned bot=0;bot<player_count/2;++bot)
    assert(defender_relief_goal((Addr)players[bot])==(bot<RELIEF_LIMIT ? EAST_GOAL : HOME_GOAL));
}

static DWORD WINAPI run(LPVOID arg) {
  unsigned worker=(unsigned)(uintptr_t)arg;
  for (unsigned frame=0;frame<frames;++frame) {
    EnterSynchronizationBarrier(&gate,0);
    for (unsigned bot=worker;bot<player_count/2;bot+=workers) {
      int chosen=defender_relief_goal((Addr)players[bot]);
      assert(chosen==(bot<RELIEF_LIMIT ? EAST_GOAL : HOME_GOAL));
      stats[worker].selected+=chosen==EAST_GOAL;
    }
    EnterSynchronizationBarrier(&gate,0);
  }
  stats[worker].exclusive=exclusive_calls;
  stats[worker].shared=shared_calls;
  stats[worker].held=hold_ticks;
  return 0;
}

static DWORD WINAPI simultaneous_lending(LPVOID arg) {
  unsigned worker=(unsigned)(uintptr_t)arg;
  assert(WaitForSingleObject(start_race,10000)==WAIT_OBJECT_0);
  for (unsigned bot=worker;bot<player_count/2;bot+=THREADS) {
    int chosen=defender_relief_goal((Addr)players[bot]);
    assert(chosen==HOME_GOAL || chosen==EAST_GOAL);
  }
  return 0;
}

static void check_four_writers(void) {
  ++AT(unsigned,repair_mod,MOD_GENERATION);
  simulated_time+=2000;
  assert(defender_relief_goal((Addr)players[0])==HOME_GOAL);
  simulated_time+=2000;
  start_race=CreateEvent(NULL,TRUE,FALSE,NULL);
  assert(start_race);
  HANDLE jobs[THREADS];
  for (unsigned i=0;i<THREADS;++i) {
    jobs[i]=CreateThread(NULL,0,simultaneous_lending,(void *)(uintptr_t)i,0,NULL);
    assert(jobs[i]);
  }
  SetEvent(start_race);
  assert(WaitForMultipleObjects(THREADS,jobs,TRUE,10000)==WAIT_OBJECT_0);
  for (unsigned i=0;i<THREADS;++i) CloseHandle(jobs[i]);
  CloseHandle(start_race);
  unsigned selected=0;
  for (unsigned bot=0;bot<player_count/2;++bot)
    selected+=defender_relief_goal((Addr)players[bot])==EAST_GOAL;
  assert(selected==RELIEF_LIMIT);
}

int main(int argc,char **argv) {
  player_count=argc>1 ? (unsigned)atoi(argv[1]) : 128;
  workers=argc>2 ? (unsigned)atoi(argv[2]) : THREADS;
  frames=argc>3 ? (unsigned)atoi(argv[3]) : 256;
  time_locks=argc>4 && !strcmp(argv[4],"--lock-time");
  assert((player_count==64 || player_count==128) && (workers==1 || workers==THREADS) && frames);
  DWORD_PTR available,system,chosen=0;
  assert(GetProcessAffinityMask(GetCurrentProcess(),&available,&system));
  unsigned cpus=0;
  while (available && cpus<4) {
    chosen|=available & -available;
    available&=available-1;
    ++cpus;
  }
  assert(SetProcessAffinityMask(GetCurrentProcess(),chosen));
  setup();
  observed=&relief_lock;
  assert(InitializeSynchronizationBarrier(&gate,workers+1,0));
  HANDLE handles[THREADS];
  for (unsigned i=0;i<workers;++i) {
    handles[i]=CreateThread(NULL,0,run,(void *)(uintptr_t)i,0,NULL);
    assert(handles[i]);
  }
  LARGE_INTEGER hz,begin,end;
  QueryPerformanceFrequency(&hz);
  QueryPerformanceCounter(&begin);
  for (unsigned frame=0;frame<frames;++frame) {
    simulated_time=2000+33ull*frame;
    EnterSynchronizationBarrier(&gate,0);
    EnterSynchronizationBarrier(&gate,0);
  }
  QueryPerformanceCounter(&end);
  assert(WaitForMultipleObjects(workers,handles,TRUE,10000)==WAIT_OBJECT_0);
  uint64_t shared=0,exclusive=0,selected=0,held=0;
  for (unsigned i=0;i<workers;++i) {
    CloseHandle(handles[i]);
    shared+=stats[i].shared; exclusive+=stats[i].exclusive; selected+=stats[i].selected; held+=stats[i].held;
  }
  DeleteSynchronizationBarrier(&gate);
  assert(selected==(uint64_t)RELIEF_LIMIT*frames);
  printf("players=%u workers=%u logical_cpus=%u frames=%u shared=%llu exclusive=%llu selected=%llu mean_frame_us=%.2f",
         player_count,workers,cpus,frames,(unsigned long long)shared,(unsigned long long)exclusive,
         (unsigned long long)selected,1e6*(end.QuadPart-begin.QuadPart)/hz.QuadPart/frames);
  if (time_locks) printf(" exclusive_us_per_frame=%.2f",1e6*held/hz.QuadPart/frames);
  putchar('\n');
  check_four_writers();
  return 0;
}
