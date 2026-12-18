/*
   Native aim and grenade observation adapted from battlefield-director v0.1.0 (MIT).
   https://github.com/siilm/battlefield-director/tree/v0.1.0
*/
enum { SIGHT_REACTION=1, SIGHT_SMOKE=2 };
static unsigned sight_reaction_ms;
static bool sight_smoke;

typedef struct { float yaw, pitch; BYTE ready; } SightAim;
typedef struct { SpotVec pos; ULONGLONG from, until; } SightCloud;
typedef BYTE (*SightPosition)(Addr, float *);
typedef SightAim *(*SightNativeAim)(SightAim *, Addr, uint64_t, Addr, Addr, BYTE, float, float, BYTE, BYTE, float, BYTE);
typedef BYTE (*SightNativeGrenade)(Addr, unsigned, const float *, float, BYTE, const float *, void *, BYTE);

static SRWLOCK sight_lock=SRWLOCK_INIT;
static SightCloud sight_clouds[32];
static unsigned sight_next, sight_generation;
static ULONGLONG sight_live_until, sight_poll_at;
static Addr sight_player_soldier, sight_player_firing;
static uint64_t sight_player_ammo;

static bool sight_asset_contains(Addr asset, const char *part) {
  Addr name=spot_ptr(asset+0x10);
  char buf[192];
  for (size_t off=0; name && off<sizeof(buf);) {
    size_t n=4096-((name+off)&4095);
    if (n>sizeof(buf)-off) n=sizeof(buf)-off;
    if (!spot_read(name+off,buf+off,n)) return false;
    if (memchr(buf+off,0,n)) {
      for (const char *p=buf; *p; ++p) if (!_strnicmp(p,part,strlen(part))) return true;
      return false;
    }
    off+=n;
  }
  return false;
}

static bool sight_holds_shotgun(Addr soldier, unsigned bot) {
  Addr asset=spot_ptr(p1_mod+0xeb5540+0x80*bot);
  if (!sight_asset_contains(asset,"/Shotguns/")) return false;
  Addr primary=elite_live_weapon(soldier);
  return primary && ((Addr (*)(Addr))(p1_mod+0xaabd0))(soldier)==primary;
}

static void sight_add_cloud(SpotVec pos, ULONGLONG now) {
  AcquireSRWLockExclusive(&sight_lock);
  for (unsigned i=0;i<32;i++) {
    if (sight_clouds[i].until>now) continue;
    sight_next=i;
    break;
  }
  sight_clouds[sight_next]=(SightCloud){pos,now+1200,now+18000};
  sight_next=(sight_next+1)%32;
  __atomic_store_n(&sight_live_until,now+18000,__ATOMIC_RELAXED);
  ReleaseSRWLockExclusive(&sight_lock);
}

/* Clip to the cloud's height before testing the closest horizontal point. */
static bool sight_crosses(SpotVec a, SpotVec b, SpotVec center) {
  float dy=b.y-a.y, lo=0, hi=1, y=a.y-center.y;
  if (dy==0) {
    if (fabsf(y)>3.5f) return false;
  } else {
    float t0=(-3.5f-y)/dy, t1=(3.5f-y)/dy;
    lo=fmaxf(lo,fminf(t0,t1));
    hi=fminf(hi,fmaxf(t0,t1));
    if (hi<lo) return false;
  }
  float x=a.x-center.x, z=a.z-center.z, dx=b.x-a.x, dz=b.z-a.z;
  float d2=dx*dx+dz*dz;
  float t=d2>0 ? fminf(hi,fmaxf(lo,-(x*dx+z*dz)/d2)) : lo;
  x+=t*dx;
  z+=t*dz;
  return x*x+z*z<=9.5f*9.5f;
}

static bool sight_obscured(SpotVec a, SpotVec b, ULONGLONG now) {
  bool hit=false;
  AcquireSRWLockShared(&sight_lock);
  for (unsigned i=0;i<32;i++) {
    const SightCloud *c=sight_clouds+i;
    if (now>=c->from && now<c->until && sight_crosses(a,b,c->pos)) { hit=true; break; }
  }
  ReleaseSRWLockShared(&sight_lock);
  return hit;
}

static void sight_blind_fire(SightAim *aim, float dist, unsigned bot, ULONGLONG now) {
  unsigned window=(unsigned)(now/300)+bot;
  if (dist>6.0f || window%3==0) aim->ready=0;
  else aim->yaw+=(window&1 ? 1 : -1)*atan2f(1.0f,fmaxf(dist,0.5f));
}

static SightAim *sight_aim(SightAim *out, Addr state, uint64_t seed, Addr target, Addr target_soldier,
                           BYTE visible, float dist, float dt, BYTE nav, BYTE covered, float scale, BYTE reset) {
  SightAim *aim=((SightNativeAim)(p1_mod+0x13b0e0))(out,state,seed,target,target_soldier,
                                                  visible,dist,dt,nav,covered,scale,reset);
  if (!aim->ready || !visible || !target_soldier) return aim;
  bool reaction=sight_reaction_ms && dist<=8.0f &&
    *(const float *)(state+0x14)<sight_reaction_ms*0.001f && local_identity(target);
  ULONGLONG now=sight_smoke ? GetTickCount64() : 0;
  bool smoke=sight_smoke && now<__atomic_load_n(&sight_live_until,__ATOMIC_RELAXED);
  if (!reaction && !smoke) return aim;

  Addr off=state-(p1_mod+MOD_COMBAT+0xa0);
  unsigned bot=(unsigned)(off/0x1f8);
  if (off>=256*0x1f8 || off%0x1f8) return aim;
  Addr player=spot_ptr(p1_mod+0xbb1c00+8*bot);
  Addr soldier=spot_ptr(player+0x1d18);
  if (!soldier || spot_ptr(player+0x1d58)!=soldier) return aim;
  if (reaction && sight_holds_shotgun(soldier,bot)) aim->ready=0;
  else if (smoke) {
    SightPosition position=(SightPosition)(p1_mod+0xf3220);
    float a[3],b[3];
    if (position(soldier,a) && position(target_soldier,b) &&
        sight_obscured((SpotVec){a[0],a[1]+1,a[2]},(SpotVec){b[0],b[1]+1,b[2]},now))
      sight_blind_fire(aim,dist,bot,now);
  }
  return aim;
}

static BYTE sight_grenade(Addr player, unsigned bot, const float *pos, float dt,
                          BYTE has_target, const float *target, void *cmd, BYTE armor) {
  const BYTE *row=(const BYTE *)(p1_mod+0x684710+0x48*bot);
  BYTE before=row[0x38];
  BYTE result=((SightNativeGrenade)(p1_mod+0x11cb90))(player,bot,pos,dt,has_target,target,cmd,armor);
  if (!before && row[0x38]) {
    Addr soldier=spot_ptr(player+0x1d18);
    uint64_t info[6];
    if (soldier && ((BYTE (*)(Addr,uint64_t,void *))(p1_mod+0xa4010))(soldier,bot,info) &&
        (unsigned)info[5]==5) {
      SpotVec land;
      memcpy(&land,row+0x3c,sizeof(land));
      sight_add_cloud(land,GetTickCount64());
    }
  }
  return result;
}

static void sight_poll_player(ULONGLONG now) {
  Addr ctx=spot_ptr(spot_game+GAME_CONTEXT), manager=spot_ptr(ctx+0x68), identity=0;
  Addr player=roster_local(spot_ptr(manager+0x2c0),spot_int(manager+0x10),now,&identity);
  Addr soldier=spot_ptr(player+0x1d18);
  if (!soldier || spot_ptr(player+0x1d58)!=soldier) {
    sight_player_soldier=0;
    return;
  }
  Addr component=spot_ptr(soldier+0x8e0), begin=spot_ptr(component+0x7c0), end=spot_ptr(component+0x7c8);
  if (spot_ptr(component)!=spot_game+0x2c6c788 || !begin || end<begin+0x38 || end-begin>0x200) return;
  Addr weapon=spot_ptr(begin+0x30), holder=spot_ptr(weapon+0x288), firing=spot_ptr(holder+0x2f0);
  if (spot_ptr(weapon)!=spot_game+0x2c715e0 || spot_ptr(firing)!=spot_game+0x2dfe890) return;
  int ammo[2];
  if (!spot_read(firing+0x220,ammo,sizeof(ammo))) return;
  uint64_t total=(uint64_t)(ammo[0]>0 ? ammo[0] : 0)+(ammo[1]>0 ? ammo[1] : 0);
  bool threw=sight_player_soldier==soldier && sight_player_firing==firing && total<sight_player_ammo;
  sight_player_ammo=total;
  sight_player_soldier=soldier;
  sight_player_firing=firing;
  if (!threw) return;

  Addr data=spot_ptr(spot_ptr(firing+0x130)+0x10);
  if (!sight_asset_contains(spot_ptr(data+0xe0),"smoke") && !sight_asset_contains(data,"smoke")) return;

  /* shortcut: hand grenades use an estimated landing point until projectile positions are exposed. */
  Addr transform=spot_ptr(soldier+0x38);
  float m[16];
  if (transform && ((BYTE (*)(Addr,unsigned,float *))(p1_mod+0x762c0))(transform,0xff,m)) {
    float len=hypotf(m[8],m[10]);
    float range=m[9]<-0.25f ? 2.0f : m[9]<0.05f ? 6.5f : m[9]<0.25f ? 9.0f : 14.0f;
    float k=len>0.05f ? range/len : 0;
    sight_add_cloud((SpotVec){m[12]+m[8]*k,m[13],m[14]+m[10]*k},now);
  } else {
    float pos[3];
    if (((SightPosition)(p1_mod+0xf3220))(soldier,pos))
      sight_add_cloud((SpotVec){pos[0],pos[1],pos[2]},now);
  }
}

static void sight_frame(Addr frame) {
  ((void (*)(Addr))(p1_mod+0xf3d10))(frame);
  unsigned generation=__atomic_load_n((unsigned *)(p1_mod+MOD_GENERATION),__ATOMIC_RELAXED);
  if (generation!=sight_generation) {
    AcquireSRWLockExclusive(&sight_lock);
    memset(sight_clouds,0,sizeof(sight_clouds));
    __atomic_store_n(&sight_live_until,0,__ATOMIC_RELAXED);
    ReleaseSRWLockExclusive(&sight_lock);
    sight_generation=generation;
    sight_player_soldier=0;
    sight_poll_at=0;
  }
  ULONGLONG now=GetTickCount64();
  if (now<sight_poll_at) return;
  sight_poll_at=now+100;
  if (spot_ptr(spot_game+SERVER_WORLD)) sight_poll_player(now);
  else sight_player_soldier=0;
}
