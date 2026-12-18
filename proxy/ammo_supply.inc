/* BF1BOT classifies AmmoCrate, AmmoBag and AmmoPouch as kind 3. Its stock
   classifier reads the chosen bot/slot asset from this same table at a8f90. */
enum { CRATE_BOTS=254, CRATE_PLAYERS=255, CRATE_TASK_TICKS=BFE_TASK_LIFETIME,
       CRATE_NEARBY_TICKS=900, CRATE_RETRY_TICKS=3600 };
typedef struct { Addr asset; unsigned generation; bool crate; } SupplyGadget;
typedef struct {
  Addr player, body, task;
  unsigned generation, supplier;
  uint64_t tick;
  SpotVec position;
  int reserve;
  bool delivered;
} CrateRecipient;
typedef struct {
  SpotVec position;
  uint64_t tick;
  unsigned generation;
  bool valid;
} CrateDrop;

static SupplyGadget supply_gadgets[CRATE_BOTS][2];
static CrateRecipient crate_recipients[CRATE_PLAYERS];
static CrateDrop crate_drops[CRATE_BOTS];
static SRWLOCK crate_supply_lock=SRWLOCK_INIT;

static bool supply_crate_equipped(unsigned bot,unsigned slot,unsigned generation) {
  if (bot>=CRATE_BOTS || (slot!=2 && slot!=5)) return false;
  Addr asset=__atomic_load_n((Addr *)(p1_mod+0xeb5540+8*(16*bot+slot)),__ATOMIC_RELAXED);
  if (!asset) return false;
  SupplyGadget *entry=&supply_gadgets[bot][slot==5];
  AcquireSRWLockShared(&crate_supply_lock);
  SupplyGadget cached=*entry;
  ReleaseSRWLockShared(&crate_supply_lock);
  if (cached.asset==asset && cached.generation==generation) return cached.crate;
  char path[192];
  if (!elite_read_name(asset,path,sizeof(path))) return false;
  bool crate=is_ammo_crate(path);
  AcquireSRWLockExclusive(&crate_supply_lock);
  *entry=(SupplyGadget){asset,generation,crate};
  ReleaseSRWLockExclusive(&crate_supply_lock);
  return crate;
}

/* A cached task is owned by MSK. It can be recycled or retired between ticks.
   Read a bounded snapshot instead of dereferencing the retained pointer. */
typedef struct {
  Addr player,body;
  unsigned kind,slot,state;
  BYTE unused[12];
  uint64_t tick;
} BfeSupplySnapshot;
_Static_assert(offsetof(BfeSupplySnapshot,state)==0x18 && offsetof(BfeSupplySnapshot,tick)==0x28 &&
               sizeof(BfeSupplySnapshot)==0x30,"MSK v0.3 supply snapshot layout");

static bool bfe_assigned(Addr task,Addr player,Addr body,unsigned kind,uint64_t now,
                         const uint64_t *expected_tick) {
  BfeSupplySnapshot sample;
  if (!task || !player || !body || task>UINTPTR_MAX-0x38 ||
      !spot_read(task+8,&sample,sizeof(sample))) return false;
  return sample.player==player && sample.body==body && sample.kind==kind &&
         (!expected_tick || sample.tick==*expected_tick) &&
         bfe_task_live(now,sample.tick,sample.state);
}

static bool near_supply_crate(SpotVec a,SpotVec b) {
  float dx=a.x-b.x,dy=a.y-b.y,dz=a.z-b.z;
  return dx*dx+dy*dy+dz*dz<=16.0f;
}

/* Called with the supply lock held. A delivery is local to this position.
   A new life, changed reserve or a teammate elsewhere can create fresh demand.
   The upper retry limit also covers boxes that were destroyed or missed. */
static bool crate_already_served(unsigned bot,unsigned slot,Addr player,Addr body,int reserve,
                                 SpotVec position,uint64_t now,unsigned generation) {
  if (bot>=CRATE_BOTS) return false;
  const CrateDrop *drop=&crate_drops[bot];
  if (drop->valid && drop->generation==generation && now>=drop->tick &&
      now-drop->tick<CRATE_NEARBY_TICKS && near_supply_crate(drop->position,position)) return true;
  if (slot>=CRATE_PLAYERS) return false;
  const CrateRecipient *r=&crate_recipients[slot];
  if (r->player!=player || r->body!=body || r->generation!=generation || now<r->tick) return false;
  uint64_t elapsed=now-r->tick;
  if (r->delivered)
    return near_supply_crate(r->position,position) &&
           (elapsed<CRATE_NEARBY_TICKS || (elapsed<CRATE_RETRY_TICKS && reserve>=r->reserve));
  if (elapsed<=CRATE_TASK_TICKS && bfe_assigned(r->task,player,body,3,now,&r->tick)) return true;
  /* A failed approach gives this supplier time to choose a different ally.
     Another soldier carrying a crate can still take over immediately. */
  return bot==r->supplier && elapsed<CRATE_NEARBY_TICKS &&
         reserve>=r->reserve && near_supply_crate(r->position,position);
}

static bool reserve_supply_crate(Addr task,unsigned bot) {
  unsigned generation=__atomic_load_n((unsigned *)(p1_mod+MOD_GENERATION),__ATOMIC_RELAXED);
  if (!supply_crate_equipped(bot,spot_int(task+0x1c),generation)) return true;
  Addr player=spot_ptr(task+8),body=spot_ptr(task+0x10);
  if (!player || !body) return true;
  unsigned slot=spot_int(player+0x1d08);
  if (slot>=CRATE_PLAYERS) return true;
  uint64_t tick=*(const uint64_t *)(task+0x30);
  int reserve=*(const int *)(task+0xbc);
  SpotVec position;
  memcpy(&position,(const void *)(task+0xac),sizeof(position));
  AcquireSRWLockExclusive(&crate_supply_lock);
  bool available=!crate_already_served(bot,slot,player,body,reserve,position,tick,generation);
  if (available)
    crate_recipients[slot]=(CrateRecipient){.player=player,.body=body,.task=task,.generation=generation,
        .supplier=bot,.tick=tick,.reserve=reserve,.position=position};
  ReleaseSRWLockExclusive(&crate_supply_lock);
  if (!available) {
    *(const char **)(task+0x428)="crate_already_assigned";
    *(unsigned *)(task+0x20)=3; /* normal task cleanup, before equip/fire */
  }
  return available;
}

/* The native discharge flag also fires when a charge moves from reserve to
   the loaded slot. Only a net loss can release the crate task. An unchanged
   -1 sentinel cancels from the comparison; transitions to unreadable do not. */
static void supply_crate_discharged(Addr task,unsigned bot,const SpotVec *from,const int *charges) {
  if (!task || bot>=CRATE_BOTS || !bfe_crate_spent((const int *)(task+0xc0),charges)) return;
  unsigned generation=__atomic_load_n((unsigned *)(p1_mod+MOD_GENERATION),__ATOMIC_RELAXED);
  if (!supply_crate_equipped(bot,spot_int(task+0x1c),generation)) return;
  Addr player=spot_ptr(task+8),body=spot_ptr(task+0x10);
  unsigned slot=player ? spot_int(player+0x1d08) : CRATE_PLAYERS;
  uint64_t now=__atomic_load_n((uint64_t *)(p1_mod+MOD_TICK),__ATOMIC_RELAXED);
  if (from && isfinite(from->x) && isfinite(from->y) && isfinite(from->z)) {
    AcquireSRWLockExclusive(&crate_supply_lock);
    crate_drops[bot]=(CrateDrop){*from,now,generation,true};
    if (player && body && slot<CRATE_PLAYERS)
      crate_recipients[slot]=(CrateRecipient){.player=player,.body=body,.generation=generation,.tick=now,
          .position=*from,.reserve=*(const int *)(task+0xbc),.delivered=true};
    ReleaseSRWLockExclusive(&crate_supply_lock);
  }
  if (!*(const char **)(task+0x428)) *(const char **)(task+0x428)="crate_discharged";
  *(unsigned *)(task+0x20)=3;
}
