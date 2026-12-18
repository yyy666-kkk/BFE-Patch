/* BFE-Patch: deterministic gameplay policy. No loader or engine memory access.
   MSK 3779779 v0.3: A* checks the clock every 32 pops, expires at 300 ticks. */
#ifndef BFE_AI_POLICY_H
#define BFE_AI_POLICY_H
#include <limits.h>
#include <stdbool.h>
#include <stdint.h>
#include <math.h>

enum { PATH_CLOCK_NODES=32, BFE_URGENT_AGE=150, BFE_TASK_LIFETIME=480 };
typedef struct {
  uint64_t tick;
  unsigned generation, work_units, previous_units;
} BfePathWork;
typedef struct { int nodes; double ms; bool reduced; } BfePathSlice;

static inline unsigned bfe_add_units(unsigned units,unsigned extra) {
  return units>UINT_MAX-extra ? UINT_MAX : units+extra;
}

static inline BfePathSlice bfe_path_slice(BfePathWork *w,uint64_t tick,unsigned generation,
                                         uint64_t started,int nodes,double ms) {
  if (tick!=w->tick || generation!=w->generation) {
    const bool adjacent=generation==w->generation && tick>w->tick && tick-w->tick==1;
    *w=(BfePathWork){tick,generation,0,adjacent ? w->work_units : 0};
  }
  BfePathSlice out={nodes,ms,false};
  if (nodes<=0 || !(ms>0) || !isfinite(ms) || started>tick || tick-started>=BFE_URGENT_AGE)
    return out;
  unsigned demand=bfe_add_units(w->work_units,PATH_CLOCK_NODES);
  if (w->previous_units>demand) demand=w->previous_units;
  if (demand<=3*PATH_CLOCK_NODES) return out;
  double share=2.4*PATH_CLOCK_NODES/demand;
  if (share<0.25) share=0.25;
  if (share>=ms) return out;
  out.ms=share;
  out.reduced=true;
  if (demand>=8*PATH_CLOCK_NODES && nodes>2*PATH_CLOCK_NODES) out.nodes=2*PATH_CLOCK_NODES;
  return out;
}

static inline void bfe_path_charge(BfePathWork *w,unsigned expanded) {
  unsigned units=expanded<PATH_CLOCK_NODES ? expanded+1 : PATH_CLOCK_NODES;
  w->work_units=bfe_add_units(w->work_units,units);
}

/* Reloading can transfer a charge between slots without delivering anything.
   -1 is accepted only when the slot is unavailable in both snapshots. */
static inline bool bfe_crate_spent(const int initial[2],const int current[2]) {
  if (!initial || !current) return false;
  for (unsigned i=0;i<2;i++) {
    if (initial[i]>=0 && current[i]>=0) continue;
    if (initial[i]!=-1 || current[i]!=-1) return false;
  }
  return (int64_t)current[0]+current[1] < (int64_t)initial[0]+initial[1];
}

static inline bool bfe_task_live(uint64_t now,uint64_t start,unsigned state) {
  return state<3 && start<=now && now-start<=BFE_TASK_LIFETIME;
}

static inline bool bfe_elapsed(uint64_t now,uint64_t since,uint64_t period) {
  return since!=0 && now>=since && now-since>=period;
}

static inline bool bfe_lend_defender(unsigned enemies,unsigned nearby,unsigned leaving,
                                     unsigned reserve,bool at_home,bool quiet) {
  if (enemies>1 || (!enemies && !quiet)) return false;
  unsigned minimum=reserve+3*enemies+leaving;
  if (at_home) return nearby>minimum;
  return !enemies || nearby>=minimum;
}
#endif
