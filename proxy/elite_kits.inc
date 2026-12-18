/* A real ordinary selection goes through f63c0. Only a registered bot may then
   select the companion's SoldierBlueprint. Its OnPlayerSet field-kit grant is
   observed on a newly spawned server soldier. */
static const char *const elite_names[] = {"Sentry", "Flamethrower", "AntiTank", "Raider", "Runner"};
static const char *const elite_primary_paths[] = {
  "Gameplay/Weapons/FieldKits/ArmoredLMG/U_MaximMG0815",
  "Gameplay/Weapons/FieldKits/FlameThrower/U_FlameThrower",
  "Gameplay/Weapons/FieldKits/TankGewehr/U_TankGewehr",
  "Xpack1/Gameplay/Weapons/Gadgets/Melee/SteelClub/U_RoyalClub",
  "Xpack3/Gameplay/Weapons/MartiniGrenadeLauncher/U_MartiniGrenadeLauncher"
};
static const unsigned elite_fields[] = { /* BF1BotEliteSpawn + class, Frostbite string hash */
  0x19a45024, 0x9b760fc1, 0x9f95e0c1, 0x174eed0a, 0x1672d733
};
static unsigned elite_mask, elite_limit;
static ULONGLONG elite_cooldown;
static SRWLOCK elite_lock = SRWLOCK_INIT;

struct EliteSeat {
  Addr player;
  unsigned bot;
  ULONGLONG after;
};
static struct EliteSeat elite_seats[2][256];
static unsigned elite_cursor[2], elite_generation;
static Addr elite_world;
static ULONGLONG elite_refused[2][5];

typedef struct {
  Addr blueprint, body_data, weapon_asset, weapon_blueprint, weapon_data;
} EliteResource;
typedef struct {
  unsigned carrier_match, ports, linked, blueprints, primaries, rule_blocked, available;
} EliteResourceStatus;
typedef struct {
  Addr base;
  ULONGLONG refresh;
  bool checked;
  EliteResourceStatus status;
  EliteResource types[5];
} EliteResources;
static EliteResources elite_resources[2];

typedef struct {
  Addr player, world, base, ordinary, kit, body;
  unsigned bot, team, kind, generation, life, failed, ordinary_index;
  struct EliteSeat *seat;
  EliteResource resource;
  ULONGLONG deadline;
  bool check_ordinary, verified, expired;
} EliteAttempt;
static _Thread_local EliteAttempt *elite_attempt;
static EliteAttempt elite_pending[256];
static struct EliteRetry {
  Addr player, world;
  unsigned team, generation, failed;
} elite_retry[256];
static volatile LONG elite_building[256], elite_watching[256];
static bool weapon_is_banned(const char *path);

static bool elite_switch_enabled(const WCHAR *key) {
  return GetPrivateProfileIntW(L"elite_kits", key, 0, g_tweakpath) == 1;
}

/* Recognize a Windows command-line argument, including quoted switches and
   values. A path or an argument containing the switch text is not the switch. */
static bool elite_data_path_arg(const WCHAR *line) {
  const WCHAR option[] = L"-dataPath";
  bool executable = true;
  while (*line) {
    while (*line == L' ' || *line == L'\t') ++line;
    size_t matched = 0;
    unsigned backslashes = 0;
    bool quoted = false, matches = !executable;
    while (*line && (quoted || (*line != L' ' && *line != L'\t'))) {
      WCHAR c = *line++;
      if (c == L'"' && !(backslashes & 1u)) {
        if (quoted && *line == L'"') { ++line; matches = false; }
        else quoted = !quoted;
      } else if (matches) {
        if (option[matched] && !_wcsnicmp(&c, option + matched, 1)) ++matched;
        else matches = false;
      }
      backslashes = c == L'\\' ? backslashes + 1 : 0;
    }
    if (matches && matched == sizeof option / sizeof *option - 1) return true;
    executable = false;
  }
  return false;
}

static unsigned elite_config(bool enabled) {
  WCHAR list[160];
  elite_mask = 0;
  if (!enabled) return 0;
  elite_limit = GetPrivateProfileIntW(L"elite_kits", L"max_per_team", 1, g_tweakpath);
  if (!elite_limit || elite_limit > 256)
    return 0;
  elite_cooldown =
      1000ULL * GetPrivateProfileIntW(L"elite_kits", L"respawn_cooldown_s", 120, g_tweakpath);
  DWORD len = GetPrivateProfileStringW(L"elite_kits", L"classes", L"Sentry,Flamethrower", list, 160,
                                       g_tweakpath);
  WCHAR *comment = wcspbrk(list, L";#");
  if (len >= 159 && !comment)
    return 0;
  if (comment)
    *comment = 0;
  WCHAR *ctx = NULL;
  for (WCHAR *tok = wcstok_s(list, L",", &ctx); tok; tok = wcstok_s(NULL, L",", &ctx)) {
    while (*tok == L' ' || *tok == L'\t')
      ++tok;
    size_t n = wcslen(tok);
    while (n && (tok[n - 1] == L' ' || tok[n - 1] == L'\t'))
      tok[--n] = 0;
    const WCHAR *const names[] = {L"Sentry", L"Flamethrower", L"AntiTank", L"Raider", L"Runner"};
    for (unsigned i = 0; i < 5; i++)
      if (!_wcsicmp(names[i], tok))
        elite_mask |= 1u << i;
  }
  return elite_mask ? 4u : 0u;
}

static bool elite_read_name(Addr asset, char *path, size_t capacity) {
  return read_game_string(spot_ptr(asset + 0x10), path, capacity);
}

static unsigned elite_type(Addr kit) {
  static const char *const teams[] = {"AHU", "UK",  "GER", "USA", "OTM", "ITA",
                                      "FRA", "RUS", "BOL", "UKG", "OTT", "UKM"};
  char path[48];
  if (!elite_read_name(kit, path, sizeof path) || _strnicmp(path, "Gameplay/Kits/", 14))
    return 5;
  const char *leaf = path + 14;
  for (unsigned f = 0; f < sizeof(teams) / sizeof(*teams); f++) {
    size_t n = strlen(teams[f]);
    if (_strnicmp(leaf, teams[f], n))
      continue;
    for (unsigned i = 0; i < 5; i++)
      if (!_stricmp(leaf + n, elite_names[i]))
        return i;
  }
  return 5;
}

static Addr elite_choices(Addr kit, unsigned field) {
  Addr group = spot_ptr(kit + field), rows = group ? spot_ptr(group + 0x10) : 0;
  if (!rows || spot_int(rows - 4) - 1u >= 16)
    return 0;
  Addr first = spot_ptr(rows);
  return first ? spot_ptr(first + 0x20) : 0;
}

static bool elite_contains(Addr choices, Addr item) {
  unsigned n = choices ? spot_int(choices - 4) : 0;
  if (!item || !n || n > 256)
    return false;
  for (unsigned i = 0; i < n; i++)
    if (spot_ptr(choices + 8 * i) == item)
      return true;
  return false;
}

static bool elite_asset_name(Addr asset, const char *expected) {
  char value[80];
  size_t n = strlen(expected) + 1;
  return n <= sizeof value && spot_read(spot_ptr(asset + 0x10), value, n) && !memcmp(value, expected, n);
}

/* SoldierBlueprint::Interface -> InterfaceDescriptorData::Fields. A duplicate
   id invalidates the contract even if it points back to the same object. */
static Addr elite_reference(Addr blueprint, unsigned id, bool *declared) {
  Addr descriptor = spot_ptr(blueprint + 0x28);
  Addr fields = descriptor ? spot_ptr(descriptor + 0x10) : 0, value = 0;
  unsigned count = fields ? spot_int(fields - 4) : 0;
  bool found = false;
  for (unsigned i = 0; i < count && count <= 256; i++) {
    Addr field = fields + i * 0x18;
    if (spot_int(field + 0x10) != id) continue;
    if (declared) *declared = true;
    if (found || spot_int(field + 0x14) != 0) return 0; /* FieldAccessType_Source */
    found = true;
    value = spot_ptr(field + 8);
  }
  return value;
}

static bool elite_primary_asset(Addr asset, unsigned kind) {
  char path[160];
  return elite_read_name(asset, path, sizeof path) && !_stricmp(path, elite_primary_paths[kind]);
}

static EliteResource elite_resource(Addr base, unsigned kind, EliteResourceStatus *status) {
  EliteResource r = {0};
  unsigned bit = 1u << kind;
  bool declared = false;
  Addr clone = elite_reference(base, elite_fields[kind], &declared);
  if (declared) status->ports |= bit;
  if (!clone) return r;
  status->linked |= bit;
  char name[64];
  snprintf(name, sizeof name, "BF1Bot/EliteDeploy/%s", elite_names[kind]);
  if (clone == base || !spot_ptr(base) || spot_ptr(clone) != spot_ptr(base) ||
      !elite_asset_name(clone, name)) return r;
  Addr body = spot_ptr(clone + 0x40);
  if (!body || body == spot_ptr(base + 0x40)) return r;
  status->blueprints |= bit;
  Addr primary = elite_reference(clone, 0x12c41e34, NULL); /* BF1BotElitePrimary */
  if (!primary || !elite_primary_asset(primary, kind)) return r;
  status->primaries |= bit;
  if (weapon_is_banned(elite_primary_paths[kind])) {
    status->rule_blocked |= bit;
    return r;
  }
  Addr weapon_bp = spot_ptr(primary + 0xc8); /* SoldierWeaponUnlockAsset.NonStreamedBlueprint */
  Addr data = weapon_bp ? spot_ptr(weapon_bp + 0x40) : 0; /* ObjectBlueprint.Object */
  if (data) {
    r = (EliteResource){.blueprint=clone, .body_data=body, .weapon_asset=primary,
                        .weapon_blueprint=weapon_bp, .weapon_data=data};
    status->available |= bit;
  }
  return r;
}

/* Each faction can provide its own soldier blueprint. Recheck incomplete
   references as assets stream in; report the observed stages when they change. */
static void elite_resolve(EliteResources *resources, unsigned team, Addr base, ULONGLONG now) {
  if (base != resources->base) *resources = (EliteResources){.base=base};
  if (now < resources->refresh || resources->status.available == elite_mask) return;
  resources->refresh = now + 30000;
  EliteResourceStatus status = {0};
  char name[64];
  status.carrier_match = elite_read_name(base, name, sizeof name) &&
                         !_stricmp(name, "Gameplay/Characters/Soldiers/MpSoldier");
  if (status.carrier_match) {
    for (unsigned k = 0; k < 5; k++) {
      if (!(elite_mask & (1u << k))) continue;
      resources->types[k] = elite_resource(base, k, &status);
    }
  }
  if (!resources->checked || memcmp(&status, &resources->status, sizeof status)) {
    unsigned missing = elite_mask & ~status.available;
    if (missing)
      plog("elite_deployment companion_missing_mask=%u ordinary_deployment=1 team=%u carrier_match=%u "
           "port_mask=%u linked_mask=%u blueprint_mask=%u primary_mask=%u rule_blocked_mask=%u ready_mask=%u",
           missing, team, status.carrier_match, status.ports, status.linked, status.blueprints,
           status.primaries, status.rule_blocked, status.available);
    else plog("elite_deployment companion_ready_mask=%u team=%u", status.available, team);
    resources->status = status;
    resources->checked = true;
  }
}

static bool elite_identity(Addr p, unsigned bot, unsigned team) {
  return bot < 256 && playing_team(team) && spot_ptr(repair_mod + 0xbb1c00 + 8 * bot) == p &&
         spot_ptr(p) == spot_game + PLAYER_VT && spot_int(p + 0x1c34) == team &&
         spot_ptr(p + 0x38) == UINT64_C(0x4246314400000000) + bot + 1;
}

/* The optional player package appends these five unlocks to the existing
   support primary menu. The stock bot picker uses the length as its modulus.
   Both hooks observe the same read-only menu and only affect registered bots. */
static bool player_menu_tail(Addr player, unsigned bot, Addr kit, unsigned expected_count, Addr selected) {
  if (!kit || !spot_bytes(spot_ptr(kit + 0x60), "support", sizeof "support")) return false;
  Addr choices = elite_choices(kit, 0x50);
  unsigned count = choices ? spot_int(choices - 4) : 0;
  Addr tail[5];
  if (count < 5 || count > 256 + 5 || (expected_count && count != expected_count) ||
      !spot_read(choices + (count - 5) * sizeof(Addr), tail, sizeof tail)) return false;
  if (selected && selected != tail[0] && selected != tail[1] && selected != tail[2] &&
      selected != tail[3] && selected != tail[4]) return false;
  /* Most maps without the player package fail after reading only the last name. */
  for (unsigned i = 5; i; --i)
    if (!elite_primary_asset(tail[i - 1], i - 1)) return false;
  if (!elite_identity(player, bot, spot_int(player + 0x1c34))) return false;
  /* A pre-existing choice from another support customization is still valid,
     including when it refers to the very same object as an appended item. */
  if (selected)
    for (unsigned i = 0; i < count - 5; i++)
      if (spot_ptr(choices + i * sizeof(Addr)) == selected) return false;
  return true;
}

static unsigned player_menu_count(Addr player, unsigned bot, Addr kit, unsigned count) {
  return count >= 5 && player_menu_tail(player, bot, kit, count, 0) ? count - 5 : count;
}

static bool player_menu_equipped(Addr player, unsigned bot, Addr kit, Addr weapon) {
  return !player_menu_tail(player, bot, kit, 0, weapon);
}

static bool elite_current(const EliteAttempt *a) {
  return a->world == spot_ptr(repair_mod + 0xbadbe8) &&
         a->generation == spot_int(repair_mod + MOD_GENERATION) &&
         elite_identity(a->player, a->bot, a->team);
}

static unsigned elite_choose(Addr p, unsigned bot, Addr kits, unsigned ordinary, unsigned skip) {
  EliteAttempt *a = elite_attempt;
  if (!a || a->player != p || a->bot != bot || a->seat || ordinary >= 4) return ordinary;
  unsigned team = spot_int(p + 0x1c34);
  Addr world = spot_ptr(repair_mod + 0xbadbe8);
  if (!world || !elite_identity(p, bot, team)) return ordinary;
  unsigned generation = spot_int(repair_mod + MOD_GENERATION);
  Addr base = spot_ptr(kits + 0x18), rows = spot_ptr(kits + 0x28);
  unsigned count = rows ? spot_int(rows - 4) : 0;
  if (!base || count <= ordinary || count > 32) return ordinary;
  a->base = base;
  a->team = team;
  a->world = world;
  a->generation = generation;
  if (a->failed) {
    unsigned first = ordinary;
    for (unsigned i = 0; i < 4; i++) {
      unsigned cls = (first + i) & 3;
      if (cls < count && !((skip | a->failed) & (1u << cls)) && spot_ptr(rows + 8 * cls)) {
        ordinary = cls;
        break;
      }
      if (i == 3) return UINT32_MAX;
    }
  }
  a->ordinary_index = ordinary;
  a->ordinary = spot_ptr(rows + 8 * ordinary);
  AcquireSRWLockExclusive(&elite_lock);
  if (world != elite_world || generation != elite_generation) {
    memset(elite_seats, 0, sizeof elite_seats);
    memset(elite_cursor, 0, sizeof elite_cursor);
    memset(elite_refused, 0, sizeof elite_refused);
    memset(elite_resources, 0, sizeof elite_resources);
    elite_world = world;
    elite_generation = generation;
  }
  ULONGLONG now = GetTickCount64();
  EliteResources *resources = &elite_resources[team - 1];
  elite_resolve(resources, team, base, now);
  struct EliteSeat *open = NULL;
  for (unsigned t = 0; resources->status.available && t < 2; t++) {
    for (unsigned j = 0; j < elite_limit; j++) {
      struct EliteSeat *s = &elite_seats[t][j];
      if (s->player && !elite_identity(s->player, s->bot, t + 1))
        *s = (struct EliteSeat){.after = now + elite_cooldown};
      if (t + 1 == team && !open && !s->player && now >= s->after) open = s;
    }
  }
  if (open) {
    Addr kits_by_kind[5] = {0};
    for (unsigned i = 4; i < count; i++) {
      Addr kit = spot_ptr(rows + 8 * i);
      unsigned k = kit ? elite_type(kit) : 5;
      if (k < 5) kits_by_kind[k] = kit;
    }
    for (unsigned j = 0; j < 5; j++) {
      unsigned k = (elite_cursor[team - 1] + j) % 5;
      if (!kits_by_kind[k] || !(resources->status.available & (1u << k)) || now < elite_refused[team-1][k]) continue;
      elite_cursor[team - 1] = (k + 1) % 5;
      a->kit = kits_by_kind[k];
      a->kind = k;
      a->seat = open;
      a->resource = resources->types[k];
      *open = (struct EliteSeat){.player=p, .bot=bot};
      break;
    }
  }
  ReleaseSRWLockExclusive(&elite_lock);
  return ordinary;
}

static void elite_release(const EliteAttempt *a, bool cooldown, bool refused) {
  AcquireSRWLockExclusive(&elite_lock);
  if (a->world == elite_world && a->generation == elite_generation && a->seat->player == a->player &&
      a->seat->bot == a->bot) {
    ULONGLONG now = GetTickCount64();
    *a->seat = (struct EliteSeat){.after = cooldown ? now + elite_cooldown : 0};
    if (refused) elite_refused[a->team - 1][a->kind] = now + 30000;
  }
  ReleaseSRWLockExclusive(&elite_lock);
}

static Addr elite_visual(Addr player) {
  unsigned offset = spot_int(spot_game + 0x3497f10);
  if (offset < 0x1de0 || offset > 0x4000) return 0;
  Addr rows = spot_ptr(player + offset + 8), end = spot_ptr(player + offset + 0x10);
  return rows && end > rows && end - rows <= 128 * 8 ? spot_ptr(rows) : 0;
}

enum EliteOrdinary { ELITE_ORDINARY_INVALID, ELITE_ORDINARY_RETAINED, ELITE_ORDINARY_READY };

static enum EliteOrdinary elite_ordinary_result(const EliteAttempt *a) {
  unsigned offset = spot_int(spot_game + 0x34a7998);
  if (!a->ordinary || offset < 0x1de0 || offset > 0x4000 || spot_ptr(a->player + 0x1db0) != a->base)
    return ELITE_ORDINARY_INVALID;
  Addr rows = spot_ptr(a->player + offset + 0x740), end = spot_ptr(a->player + offset + 0x748);
  if (!rows || end < rows || end - rows < 0x60) return ELITE_ORDINARY_INVALID;
  Addr actual = spot_ptr(rows + 8), submitted = spot_ptr(repair_mod + 0xeb5540 + 128 * a->bot);
  if (!elite_contains(elite_choices(a->ordinary, 0x50), actual) ||
      elite_asset_name(actual, "Gameplay/Weapons/Common/NoPrimaryWeapon") ||
      !elite_contains(elite_choices(a->ordinary, 0x30), elite_visual(a->player)))
    return ELITE_ORDINARY_INVALID;
  /* An accepted, existing weapon from this ordinary kit can remain on the
     server after a different candidate was submitted. Preserve that spawn. */
  return submitted && submitted != actual ? ELITE_ORDINARY_RETAINED : ELITE_ORDINARY_READY;
}

static bool elite_set_blueprint(Addr player, Addr blueprint) {
  typedef void (*SetSpawnBlueprint)(Addr, Addr);
  ((SetSpawnBlueprint)(spot_game + 0x6364cf0))(player, blueprint);
  return spot_ptr(player + 0x1db0) == blueprint;
}

static void elite_unwatch(EliteAttempt *a, bool cooldown, bool refused) {
  elite_release(a, cooldown, refused);
  InterlockedExchange(&elite_watching[a->bot], 0);
  *a = (EliteAttempt){0};
}

static BYTE elite_build(Addr player, unsigned bot, Addr context) {
  typedef BYTE (*Build)(Addr, unsigned, Addr);
  Build native = (Build)(repair_mod + 0xf63c0);
  if (bot >= 256 || !elite_mask) return native(player, bot, context);
  if (InterlockedCompareExchange(elite_building + bot, 1, 0)) return 0;
  EliteAttempt *prior = elite_pending + bot;
  if (prior->seat) elite_unwatch(prior, prior->verified || prior->body, false);
  EliteAttempt a = {.player=player, .bot=bot}, *outer = elite_attempt;
  struct EliteRetry *retry = elite_retry + bot;
  if (retry->player == player && retry->world == spot_ptr(repair_mod + 0xbadbe8) &&
      retry->generation == spot_int(repair_mod + MOD_GENERATION) &&
      retry->team == spot_int(player + 0x1c34)) {
    a.check_ordinary = true;
    a.failed = retry->failed;
  }
  *retry = (struct EliteRetry){0};
  elite_attempt = &a;
  BYTE result = native(player, bot, context);
  elite_attempt = outer;
  enum EliteOrdinary ordinary = ELITE_ORDINARY_INVALID;
  if ((a.seat || a.check_ordinary) && a.base && elite_current(&a)) {
    ordinary = elite_ordinary_result(&a);
    if (ordinary == ELITE_ORDINARY_INVALID) {
      *retry = (struct EliteRetry){.player=player, .world=a.world, .generation=a.generation,
                                   .team=a.team, .failed=a.ordinary ? a.failed | (1u << a.ordinary_index) : 0};
      result = 0;
    }
  }
  if (a.seat) {
    if (result && ordinary == ELITE_ORDINARY_READY && elite_current(&a)) {
      a.life = spot_int(repair_mod + 0xebf410 + 4 * bot);
      bool selected = elite_set_blueprint(player, a.resource.blueprint);
      if (!elite_current(&a)) {
        elite_release(&a, false, false);
      } else if (selected) {
        a.deadline = GetTickCount64() + 30000;
        *prior = a;
        /* The next infantry life must read back its own ordinary gun even if
           this seat is cooling down or a companion resource became unavailable. */
        *retry = (struct EliteRetry){.player=player, .world=a.world, .generation=a.generation, .team=a.team};
        InterlockedExchange(elite_watching + bot, 1);
        plog("elite_deployment team=%u bot=%u kit=%s stage=blueprint_selected", a.team, bot, elite_names[a.kind]);
      } else {
        if (spot_ptr(player + 0x1db0) != a.base && !elite_set_blueprint(player, a.base)) {
          result = 0;
          *retry = (struct EliteRetry){.player=player, .world=a.world, .generation=a.generation, .team=a.team};
        }
        elite_release(&a, false, true);
        plog("elite_deployment team=%u bot=%u kit=%s stage=blueprint_rejected ordinary_ready=%u",
             a.team, bot, elite_names[a.kind], !!result);
      }
    } else {
      elite_release(&a, false, false);
    }
  }
  InterlockedExchange(elite_building + bot, 0);
  return result;
}

/* These are the BF1OFFLINE reflected instance sizes of ServerSoldierEntity and
   ServerSoldierWeapon. Object ownership is established separately by the native
   life counter and slot vector. Accept only an exact pointer to the authored
   EBX object, blueprint or unlock, never a name in player/menu state. */
static unsigned elite_bound_reference(Addr instance, size_t size, Addr a, Addr b, Addr c) {
  Addr fields[0x950 / sizeof(Addr)];
  if (!instance || size > sizeof fields || !spot_read(instance, fields, size)) return 0;
  for (size_t i = 1; i < size / sizeof(Addr); i++) {
    Addr value = fields[i];
    if (value && (value == a || value == b || value == c)) return (unsigned)(i * sizeof(Addr));
  }
  return 0;
}

static Addr elite_live_weapon(Addr soldier) {
  Addr component = spot_ptr(soldier + 0x8e0);
  if (spot_ptr(component) != spot_game + 0x2c6c788) return 0;
  Addr begin = spot_ptr(component + 0x7c0), end = spot_ptr(component + 0x7c8);
  if (!begin || end <= begin || (end - begin) % 8 || end - begin > 0x200) return 0;
  Addr weapon = spot_ptr(begin);
  return spot_ptr(weapon) == spot_game + 0x2c715e0 ? weapon : 0;
}

/* Called after the original per-bot life tracker. Its counter advances even
   if the allocator reuses a soldier address. Only current owners can finish
   the request. The pending spawn and a confirmed grant are distinct events. */
static void elite_observe(Addr player, unsigned bot) {
  EliteAttempt *a = elite_pending + bot;
  if (a->player != player || !elite_current(a)) {
    elite_unwatch(a, false, false);
    return;
  }
  Addr body = spot_ptr(player + 0x1d18);
  unsigned life = spot_int(repair_mod + 0xebf410 + 4 * bot);
  bool new_life = life == a->life + 1;
  if (a->body && (body != a->body || !new_life)) {
    elite_unwatch(a, true, false);
    return;
  }
  if (a->verified || a->expired) return;
  if (!a->body && new_life && body) {
    a->body = body;
    a->deadline = GetTickCount64() + 5000;
  }
  bool alive = a->body && spot_soldier_alive(body);
  unsigned body_ref = alive ? elite_bound_reference(body, 0x950, a->resource.body_data, a->resource.blueprint, 0) : 0;
  Addr weapon = alive ? elite_live_weapon(body) : 0;
  unsigned weapon_ref = elite_bound_reference(weapon, 0x2b0, a->resource.weapon_data,
                                              a->resource.weapon_blueprint, a->resource.weapon_asset);
  bool visual = alive && elite_contains(elite_choices(a->kit, 0x30), elite_visual(player));
  if (body_ref && weapon_ref) {
    a->verified = true;
    plog("elite_deployment team=%u bot=%u kit=%s stage=spawned life=%u body=%p primary_verified=1 "
         "body_ref_offset=%u weapon_ref_offset=%u selected_kit_matches=%u selected_visual_matches=%u",
         a->team, bot, elite_names[a->kind], life, (void *)body, body_ref, weapon_ref,
         spot_ptr(player + 0x11a8) == a->kit, visual);
  } else if (GetTickCount64() >= a->deadline || (!new_life && life != a->life)) {
    /* Revert only our own pending blueprint. A later stock selection owns any other value. */
    bool restored = true;
    if (spot_ptr(player + 0x1db0) == a->resource.blueprint)
      restored = elite_set_blueprint(player, a->base);
    if (!restored) *(volatile BYTE *)(repair_mod + 0xeb5340 + bot) = 0;
    plog("elite_deployment team=%u bot=%u kit=%s stage=unconfirmed life=%u body=%p body_ref_offset=%u "
         "primary_entity=%p primary_verified=%u selected_visual_matches=%u ordinary_blueprint_restored=%u",
         a->team, bot, elite_names[a->kind], life, (void *)body, body_ref, (void *)weapon,
         !!weapon_ref, visual, restored);
    /* A partly applied grant can still occupy the live soldier. Keep its seat
       until this life ends, including when the client-visible result is unknown. */
    if (a->body) a->expired = true;
    else elite_unwatch(a, false, true);
  }
}

static void elite_spawn_tick(Addr player, unsigned bot, Addr context) {
  typedef void (*Tick)(Addr, unsigned, Addr);
  ((Tick)(repair_mod + 0x135ca0))(player, bot, context);
  if (bot >= 256 || !__atomic_load_n(elite_watching + bot, __ATOMIC_ACQUIRE) ||
      InterlockedCompareExchange(elite_building + bot, 1, 0)) return;
  if (elite_pending[bot].seat) elite_observe(player, bot);
  InterlockedExchange(elite_building + bot, 0);
}
