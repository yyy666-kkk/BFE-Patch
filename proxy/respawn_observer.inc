/* Optional, read-only observations emitted by BF1BOT's existing runtime logger.
   No account ID or raw pointer is written. The timestamp on each row measures
   receipt of that event; the server's eligibility deadline is not exposed. */
enum ObserverEvent {
  OBS_SPAWN, OBS_KILL_MESSAGE, OBS_REVIVE_MESSAGE, OBS_REVIVED_MESSAGE,
  OBS_HP_ZERO, OBS_BOT_REVIVE, OBS_SYRINGE_RECOVERY, OBS_PERMISSION_DENIED, OBS_PERMISSION_ALLOWED, OBS_EVENT_COUNT
};
enum ObserverRole { OBS_UNKNOWN, OBS_LOCAL, OBS_BOT };
typedef struct { Addr player,identity,world; unsigned generation,subject; } ObserverSubject;
static ObserverSubject observer_subjects[255];
static unsigned observer_counts[3][OBS_EVENT_COUNT],observer_next_subject;
static SRWLOCK observer_lock=SRWLOCK_INIT;

static Addr observer_manager(void) {
  return spot_ptr(spot_ptr(spot_game+GAME_CONTEXT)+0x68);
}

static Addr observer_damage_player(int victim,Addr body) {
  Addr player=0;
  if (!body || spot_ptr(body)!=spot_game+SOLDIER_VT) return 0;
  if ((unsigned)victim<RESPAWN_BOT_LIMIT) {
    player=spot_ptr(p1_mod+0xbb1c00+8*(unsigned)victim);
    if (owned_bot(player,spot_int(player+0x1c34))!=victim) return 0;
  } else if (victim==-1) {
    static _Thread_local unsigned last_slot;
    Addr local=spot_ptr(p1_mod+MOD_LOCAL_ID),manager=observer_manager(),roster[255];
    unsigned count=spot_int(manager+0x10);
    Addr slots=spot_ptr(manager+0x2c0);
    if (!local || !count || count>255) return 0;
    Addr cached=last_slot<count ? spot_ptr(slots+last_slot*sizeof(Addr)) : 0;
    if (cached && spot_ptr(cached+0x38)==local)
      return spot_ptr(cached+0x1d18)==body ? cached : 0;
    if (!spot_read(slots,roster,count*sizeof(Addr))) return 0;
    for (unsigned i=0;i<count;i++) {
      if (roster[i] && spot_ptr(roster[i]+0x38)==local && spot_ptr(roster[i]+0x1d18)==body) {
        last_slot=i; player=roster[i]; break;
      }
    }
  }
  return player && spot_ptr(player+0x1d18)==body ? player : 0;
}

static unsigned observer_caller_rva(Addr caller) {
  IMAGE_NT_HEADERS64 nt;
  if (caller<=spot_game || spot_game!=(Addr)GetModuleHandleW(NULL) ||
      !mapped_pe((HMODULE)spot_game,&nt) || caller-spot_game>=nt.OptionalHeader.SizeOfImage ||
      !spot_executable(caller)) return 0;
  return (unsigned)(caller-spot_game);
}

static void observer_event(enum ObserverEvent event,Addr player,Addr caller) {
  static const char *const names[OBS_EVENT_COUNT]={"ServerPlayerRespawnMessage","ServerPlayerKilledMessage",
      "ServerPlayerReviveAcceptedMessage","ServerPlayerManDownRevivedMessage","native_hp_crossed_zero",
      "native_bot_revive_transition","native_syringe_hp_restored","native_spawn_permission_denied",
      "native_spawn_permission_allowed"};
  static const char *const roles[]={"unknown","local","bot"};
  static const unsigned quotas[]={2,24,12};
  enum ObserverRole role=OBS_UNKNOWN;
  unsigned slot=UINT_MAX,subject=0;
  int bot=-1;
  Addr id=0,world=spot_ptr(spot_game+SERVER_WORLD);
  unsigned generation=__atomic_load_n((unsigned *)(p1_mod+MOD_GENERATION),__ATOMIC_RELAXED);
  if (player && world && spot_ptr(player)==spot_game+PLAYER_VT) {
    unsigned candidate=spot_int(player+0x1d08),team=spot_int(player+0x1c34);
    Addr manager=observer_manager();
    unsigned count=spot_int(manager+0x10);
    if (count<=255 && candidate<count && playing_team(team) &&
        spot_ptr(spot_ptr(manager+0x2c0)+8*candidate)==player) {
      id=spot_ptr(player+0x38);
      if (id && (id>>8)!=(UINT64_C(0x4246314400000000)>>8) && id==spot_ptr(p1_mod+MOD_LOCAL_ID))
        role=OBS_LOCAL;
      else if ((bot=owned_bot(player,team))>=0) role=OBS_BOT;
      if (role!=OBS_UNKNOWN) slot=candidate;
    }
  }
  /* Keep independent capacity for the local player. Two owned bots are
     sufficient as references when comparing timings in a populated match. */
  if (role==OBS_BOT && bot>1) return;
  AcquireSRWLockExclusive(&observer_lock);
  unsigned *count=&observer_counts[role][event];
  if (*count>=quotas[role]) { ReleaseSRWLockExclusive(&observer_lock); return; }
  bool first=++*count==1;
  if (slot<255) {
    ObserverSubject *s=&observer_subjects[slot];
    if (s->player!=player || s->identity!=id || s->world!=world || s->generation!=generation)
      *s=(ObserverSubject){player,id,world,generation,++observer_next_subject};
    subject=s->subject;
  }
  ReleaseSRWLockExclusive(&observer_lock);
  const char *body_state="unverified";
  if (role!=OBS_UNKNOWN) {
    Addr body;
    if (spot_read(player+0x1d18,&body,sizeof(body))) {
      if (!body) body_state="none";
      else if (spot_ptr(body)==spot_game+SOLDIER_VT) {
        Addr health=spot_ptr(body+0x210);
        float hp;
        if (spot_ptr(health)==spot_game+SOLDIER_HP_VT && spot_read(health+0x20,&hp,sizeof(hp)) && isfinite(hp))
          body_state=hp>0 ? "positive_hp" : "nonpositive_hp";
      }
    }
  }
  ((RespawnLog)(p1_mod+0xc57e0))(
    "respawn_observation pid=%lu event=%s role=%s subject=%u slot=%d bot=%d generation=%u sim_tick=%llu body_state=%s caller_game_rva=%x timing=event_only",
    (unsigned long)GetCurrentProcessId(),names[event],roles[role],subject,slot<255 ? (int)slot : -1,bot,generation,
    (unsigned long long)__atomic_load_n((uint64_t *)(p1_mod+MOD_TICK),__ATOMIC_RELAXED),body_state,
    first ? observer_caller_rva(caller) : 0);
}

/* 136870 handles messages for the original statistics receiver. It checks
   message+0xc against the Frostbite hash of ServerPlayerRespawnMessage and
   passes the ServerPlayer at +0x30 to the stock statistics path. Other named
   messages have no verified actor layout here. Preserve the original read. */
static unsigned observer_dispatch(Addr field,Addr message,Addr caller) {
  unsigned hash=((unsigned (*)(Addr))(p1_mod+0x40dd0))(field);
  switch (hash) {
    case 0xc935a574: observer_event(OBS_SPAWN,spot_ptr(message+0x30),caller); break;
    case 0xc7abb9db: observer_event(OBS_KILL_MESSAGE,0,caller); break;
    case 0x942685a2: observer_event(OBS_REVIVE_MESSAGE,0,caller); break;
    case 0x69596737: observer_event(OBS_REVIVED_MESSAGE,0,caller); break;
  }
  return hash;
}

static bool observer_dispatch_supported(Addr mod) {
  return spot_bytes(mod+0x13687f,"\x41\x56\x48\x83\xec\x20\x48\x8b\xfa\x4c\x8b\xf1",12) &&
         spot_bytes(mod+0x1368af,"\x48\x8d\x4a\x0c\xe8\x18\xa5\xf0\xff\x3d\x74\xa5\x35\xc9\x75\x0c"
                                  "\x48\x8d\x4f\x30\xe8\x18\xab\xf0\xff\x48\x89\x03",28) &&
         spot_bytes(mod+0xa6408,"\x0f\x2f\xfe\x72\x16\x44\x0f\x2f\xcf\x76\x10",11);
}

/* a621d..a626e verifies the recipient body and its owner before the native
   syringe call. a6408..a6413 only succeeds for HP <= 0 before, > 0 after. */
static void observer_syringe(Addr player,Addr body) {
  bool current=body && spot_ptr(body)==spot_game+SOLDIER_VT && spot_ptr(player+0x1d18)==body;
  observer_event(OBS_SYRINGE_RECOVERY,current ? player : 0,0);
}

/* Record just the first result and transitions for two known bot indices.
   The native predicate includes deployment conditions in addition to time. */
static BYTE observer_permission(Addr controller,Addr player,BotSpawnPermission permission,unsigned bot) {
  BYTE allowed=permission(controller,player);
  if (player && bot<2) {
    typedef struct { Addr player; unsigned generation,life; bool allowed; } SeenPermission;
    static SeenPermission seen[2];
    unsigned generation=__atomic_load_n((unsigned *)(p1_mod+MOD_GENERATION),__ATOMIC_RELAXED);
    unsigned life=__atomic_load_n((unsigned *)(p1_mod+0xebf410+4*bot),__ATOMIC_RELAXED);
    AcquireSRWLockExclusive(&observer_lock);
    bool changed=seen[bot].player!=player || seen[bot].generation!=generation ||
                 seen[bot].life!=life || seen[bot].allowed!=(allowed!=0);
    if (changed) seen[bot]=(SeenPermission){player,generation,life,allowed!=0};
    ReleaseSRWLockExclusive(&observer_lock);
    if (changed && owned_bot(player,spot_int(player+0x1c34))==(int)bot)
      observer_event(allowed ? OBS_PERMISSION_ALLOWED : OBS_PERMISSION_DENIED,player,0);
  }
  return bot_extra_ms ? respawn_apply_delay(allowed,player,bot) : allowed;
}
static void observer_kill(const char *fmt,int shooter,int victim,Addr body) {
  observer_event(OBS_HP_ZERO,observer_damage_player(victim,body),0);
  if (bot_extra_ms) respawn_kill(fmt,shooter,victim,body);
  else ((RespawnLog)(p1_mod+0xc57e0))(fmt,shooter,victim,(void *)body);
}
static void observer_revive(const char *fmt,unsigned bot,unsigned life,Addr body,unsigned single,
                            unsigned transitioned,Addr state_rva,double hp) {
  if (life && transitioned && isfinite(hp) && hp>0 && bot<RESPAWN_BOT_LIMIT &&
      spot_int(p1_mod+0xebf410+4*bot)==life)
    observer_event(OBS_BOT_REVIVE,observer_damage_player((int)bot,body),0);
  if (bot_extra_ms) respawn_revive(fmt,bot,life,body,single,transitioned,state_rva,hp);
  else ((RespawnLog)(p1_mod+0xc57e0))(fmt,bot,life,(void *)body,single,transitioned,(unsigned long long)state_rva,hp);
}
