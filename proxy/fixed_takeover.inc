/* On foot, BF1 binds entering a vehicle to ConceptChangeVehicle. The game's
   own digital action is EIAChangeVehicle (0x5bdca916) on both pad and PC. */
#include <xinput.h>
typedef UINT (WINAPI *KeyMapFn)(UINT,UINT);
typedef DWORD (WINAPI *PadStateFn)(DWORD,XINPUT_STATE *);
typedef BOOL (WINAPI *CursorInfoFn)(PCURSORINFO);
static KeyMapFn fixed_key_map;
static PadStateFn fixed_pad_state;
static CursorInfoFn fixed_cursor_info;
typedef struct { unsigned button,type; } FixedBinding;
enum { FIXED_BINDS=8 };
static FixedBinding fixed_bindings[FIXED_BINDS];
static WCHAR fixed_profile[MAX_PATH];
static FILETIME fixed_profile_time;
static ULONGLONG fixed_profile_check;

static void default_fixed_bindings(void) {
  memset(fixed_bindings,0xff,sizeof(fixed_bindings));
  fixed_bindings[0]=(FixedBinding){0x12,0}; /* IDK_E */
  fixed_bindings[1]=(FixedBinding){6,2};    /* IDB_Rleft / X */
}
static void load_fixed_bindings(FILE *profile) {
  char line[256],field[12]; unsigned slot,value;
  FixedBinding bindings[FIXED_BINDS];
  bool found=false;
  memset(bindings,0xff,sizeof(bindings));
  while (fgets(line,sizeof(line),profile))
    if (sscanf(line,"GstKeyBinding.infantry.ConceptChangeVehicle.%u.%11s %u",&slot,field,&value)==3 &&
        slot<FIXED_BINDS) {
      if (!strcmp(field,"button")) { bindings[slot].button=value; found=true; }
      if (!strcmp(field,"type")) { bindings[slot].type=value; found=true; }
    }
  if (found) memcpy(fixed_bindings,bindings,sizeof(bindings));
  else default_fixed_bindings();
}
static void fixed_input_config(ULONGLONG now) {
  if (now<fixed_profile_check) return;
  if (!fixed_profile_check) {
    default_fixed_bindings();
    HMODULE ui=GetModuleHandleW(L"user32.dll");
    fixed_key_map=(KeyMapFn)GetProcAddress(ui,"MapVirtualKeyW");
    fixed_cursor_info=(CursorInfoFn)GetProcAddress(ui,"GetCursorInfo");
    HMODULE pad=LoadLibraryExW(L"xinput1_4.dll",NULL,LOAD_LIBRARY_SEARCH_SYSTEM32);
    if (!pad) pad=LoadLibraryExW(L"xinput9_1_0.dll",NULL,LOAD_LIBRARY_SEARCH_SYSTEM32);
    if (pad) fixed_pad_state=(PadStateFn)GetProcAddress(pad,"XInputGetState");
    HMODULE shell=LoadLibraryExW(L"shell32.dll",NULL,LOAD_LIBRARY_SEARCH_SYSTEM32);
    if (shell) {
      typedef HRESULT (WINAPI *DocumentsFn)(HWND,int,HANDLE,DWORD,LPWSTR);
      DocumentsFn folder=(DocumentsFn)GetProcAddress(shell,"SHGetFolderPathW");
      WCHAR documents[MAX_PATH];
      if (folder && SUCCEEDED(folder(NULL,5,NULL,0,documents))) {
        if (swprintf(fixed_profile,MAX_PATH,L"%ls\\Battlefield 1\\settings\\PROFSAVE_profile_synced",documents)<0)
          fixed_profile[0]=0;
      }
      FreeLibrary(shell);
    }
  }
  fixed_profile_check=now+30000;
  WIN32_FILE_ATTRIBUTE_DATA info;
  if (!fixed_profile[0] || !GetFileAttributesExW(fixed_profile,GetFileExInfoStandard,&info)) return;
  if (!CompareFileTime(&fixed_profile_time,&info.ftLastWriteTime)) return;
  FILE *f=_wfopen(fixed_profile,L"r");
  if (f) {
    load_fixed_bindings(f);
    fclose(f);
    fixed_profile_time=info.ftLastWriteTime;
  }
}

static bool fixed_action_down(ULONGLONG now) {
  static const int mouse[]={VK_LBUTTON,VK_RBUTTON,VK_MBUTTON,VK_XBUTTON1,VK_XBUTTON2};
  static const WORD pad[]={XINPUT_GAMEPAD_DPAD_UP,XINPUT_GAMEPAD_DPAD_DOWN,XINPUT_GAMEPAD_DPAD_LEFT,
    XINPUT_GAMEPAD_DPAD_RIGHT,XINPUT_GAMEPAD_Y,XINPUT_GAMEPAD_A,XINPUT_GAMEPAD_X,XINPUT_GAMEPAD_B,
    XINPUT_GAMEPAD_LEFT_SHOULDER,XINPUT_GAMEPAD_RIGHT_SHOULDER,XINPUT_GAMEPAD_LEFT_THUMB,
    XINPUT_GAMEPAD_RIGHT_THUMB,XINPUT_GAMEPAD_START,XINPUT_GAMEPAD_BACK};
  static ULONGLONG next_pad;
  static XINPUT_STATE state;
  for (unsigned i=0;i<FIXED_BINDS;++i) {
    unsigned b=fixed_bindings[i].button,t=fixed_bindings[i].type;
    if (t==0 && b && b<255 && fixed_key_map) {
      UINT scan=(b&0x80) ? (b&0x7f)|0xe000 : b;
      UINT vk=fixed_key_map(scan,MAPVK_VSC_TO_VK_EX);
      if (vk && (key_state((int)vk)&0x8000)) return true;
    } else if (t==1 && b<sizeof(mouse)/sizeof(*mouse) && (key_state(mouse[b])&0x8000)) return true;
    else if (t==2 && fixed_pad_state && b<16) {
      if (now>=next_pad) {
        bool connected=fixed_pad_state(0,&state)==ERROR_SUCCESS;
        if (!connected) memset(&state,0,sizeof(state));
        next_pad=now+(connected ? 16 : 2000);
      }
      if (b<sizeof(pad)/sizeof(*pad) ? (state.Gamepad.wButtons&pad[b])!=0 :
          (b==14 ? state.Gamepad.bLeftTrigger : state.Gamepad.bRightTrigger)>XINPUT_GAMEPAD_TRIGGER_THRESHOLD)
        return true;
    }
  }
  return false;
}

static bool is_bl9(const char *model);
typedef struct { Addr entity,seats,occupant; unsigned team; bool fixed; } GunCandidate;
typedef bool (*SeatSight)(const SpotVec *,const SpotVec *,Addr,Addr,float);
static bool nearby_gun(Addr body,const SpotVec *foot,GunCandidate *out) {
  /* Use the same 512-row, 0x140-byte world census as the foot planner. Its
     cached position is only a prefilter. The live entity and seats authorize
     a transfer. A second visible vehicle makes the intended target ambiguous. */
  unsigned count=p1_read_u32(p1_mod+0xb80498);
  if (count>512) return false;
  SpotVec eye=*foot;
  eye.y+=1.2f;
  for (unsigned i=0;i<count;++i) {
    const CrewSnapshot *row=(const CrewSnapshot *)(p1_mod+0xb85060+i*0x140);
    if (!(distance_xz2(*foot,row->pos)<36 && fabsf(foot->y-row->pos.y)<4)) continue;
    union { CrewSnapshot crew; BYTE native[0x160]; } live={0};
    CrewSnapshot *v=&live.crew;
    if (!row->entity || !((BYTE (*)(Addr,void *))(p1_mod+MOD_VEHICLE))(row->entity,&live) ||
        v->entity!=row->entity || !v->seats || !v->count || v->count>64 ||
        p1_read_ptr(v->entity+0x1c0)!=v->seats || !(p1_read_u32(v->entity+0x18)&0x800000) ||
        !(distance_xz2(*foot,v->pos)<25 && fabsf(foot->y-v->pos.y)<3)) continue;
    SpotVec aim=v->pos;
    aim.y+=1.0f;
    bool visible=((SeatSight)(p1_mod+MOD_RAY))(&eye,&aim,body,v->entity,0.0f);
    if (*(volatile BYTE *)(p1_mod+MOD_SIGHT_DEFERRED)) return false;
    if (!visible) continue;
    if (out->entity && out->entity!=v->entity) return false;
    unsigned kind=((unsigned (*)(const char *))(p1_mod+MOD_FIXED_KIND))(v->model);
    bool fixed=(kind>=1 && kind<=3 && ((CrewClass)(p1_mod+0x7d6a0))(v->model,NULL)==1) || is_bl9(v->model);
    *out=(GunCandidate){v->entity,v->seats,seat_occupant(v,0),v->team,fixed};
  }
  return out->entity && out->fixed;
}

typedef struct {
  Addr player,body,world,entity,seats,bot;
  unsigned generation,team;
  ULONGLONG since,next_probe,expires,next_exit;
  bool held,issued,finished;
} FixedRequest;
static FixedRequest fixed_request;
static void fixed_takeover(Addr player,Addr body,Addr world,unsigned generation,ULONGLONG now,bool down) {
  FixedRequest *r=&fixed_request;
  if (!player || !body || !world || r->player!=player || r->body!=body ||
      r->world!=world || r->generation!=generation || !down) {
    *r=(FixedRequest){.player=player,.body=body,.world=world,.generation=generation,.finished=down};
    return;
  }
  if (!r->held) { r->held=true; r->since=now; }
  if (r->finished || now-r->since<150 || now<r->next_probe) return;
  r->next_probe=now+100;
  if (r->issued && now>=r->expires) { r->finished=true; return; }
  unsigned team=p1_read_u32(player+0x1c34);
  Addr attached=p1_read_ptr(player+0x1d38);
  if (!playing_team(team) || (attached && attached!=body) || p1_read_ptr(player+0x1d58)!=body ||
      p1_read_ptr(player+0x1d18)!=body || !spot_soldier_alive(body) || !seat_engine_ready()) return;
  SpotVec foot;
  GunCandidate target={0};
  if (!((BYTE (*)(Addr,SpotVec *))(p1_mod+0xf3220))(body,&foot) || !nearby_gun(body,&foot,&target) ||
      (target.team && target.team!=team) || p1_read_ptr(spot_game+SERVER_WORLD)!=world) return;
  if (r->issued && r->team!=team) { r->finished=true; return; }
  if (r->issued && (r->entity!=target.entity || r->seats!=target.seats)) { r->finished=true; return; }
  Addr seat=p1_read_ptr(target.seats);
  if (!seat || p1_read_ptr(seat+0xa8)!=target.occupant) return;
  typedef int (*OfferSeat)(Addr,Addr);
  int offer=((OfferSeat)(spot_game+0x62f5a20))(body,target.entity);
  if (!r->issued) {
    int bot=owned_bot(target.occupant,team);
    if (bot<0 || !spot_soldier_alive(p1_read_ptr(target.occupant+0x1d18)) ||
        p1_read_ptr(target.occupant+0x1d38)!=target.entity ||
        p1_read_u32(target.occupant+0x1d30)!=0 || offer>0) return;
    r->issued=true; r->entity=target.entity; r->seats=target.seats;
    r->bot=target.occupant; r->team=team; r->expires=now+1200; r->next_exit=now+350;
    ((void (*)(unsigned,unsigned))(p1_mod+0xa5820))((unsigned)bot,0x5bdca916);
    return;
  }
  if (target.occupant) {
    int bot=owned_bot(target.occupant,team);
    if (target.occupant!=r->bot || bot<0 || p1_read_ptr(r->bot+0x1d38)!=r->entity ||
        p1_read_u32(r->bot+0x1d30)!=0) r->finished=true;
    else if (now>=r->next_exit && offer<=0) {
      r->next_exit=now+350;
      ((void (*)(unsigned,unsigned))(p1_mod+0xa5820))((unsigned)bot,0x5bdca916);
    }
    return;
  }
  if (offer!=0) return;
  ((NativeSeatEnter)(spot_game+0xd461d0))(player,target.entity,0);
  if (p1_read_ptr(seat+0xa8)==player && p1_read_ptr(player+0x1d38)==target.entity &&
      p1_read_u32(player+0x1d30)==0) {
    r->finished=true;
    plog("p1_fixed_seat confirmed=1");
  }
}
/* The game thread publishes whether on-foot controls are relevant. All file,
   XInput and cursor queries run on the existing watchdog. Expired samples
   cannot authorize a transfer if a redirected profile read stalls the worker. */
enum { GUN_UNFOCUSED, GUN_RELEASED, GUN_PRESSED };
static unsigned fixed_input_needed;
static uint64_t fixed_input_sample;
static void fixed_input_wait(DWORD delay) {
  if (!(p1_features&P1_SEAT)) { Sleep(delay); return; }
  ULONGLONG end=GetTickCount64()+delay;
  for (;;) {
    ULONGLONG now=GetTickCount64();
    if (now>=end) return;
    bool active=__atomic_load_n(&fixed_input_needed,__ATOMIC_ACQUIRE)!=0;
    unsigned state=GUN_UNFOCUSED;
    if (active) {
      fixed_input_config(now);
      CURSORINFO cursor={.cbSize=sizeof(cursor)};
      if (seat_input_focused() && fixed_cursor_info && fixed_cursor_info(&cursor) && !(cursor.flags&CURSOR_SHOWING))
        state=fixed_action_down(now) ? GUN_PRESSED : GUN_RELEASED;
    }
    __atomic_store_n(&fixed_input_sample,(now<<2)|state,__ATOMIC_RELEASE);
    DWORD interval=active ? 32 : 250;
    Sleep(end-now<interval ? (DWORD)(end-now) : interval);
  }
}
static void fixed_takeover_input(Addr player,Addr body,Addr vehicle,Addr world,unsigned generation,ULONGLONG now) {
  bool active=player && body && !vehicle && world;
  __atomic_store_n(&fixed_input_needed,(unsigned)active,__ATOMIC_RELEASE);
  uint64_t sample=__atomic_load_n(&fixed_input_sample,__ATOMIC_ACQUIRE);
  if (!active || now-(sample>>2)>150 || (sample&3)==GUN_UNFOCUSED) {
    fixed_request=(FixedRequest){0};
    return;
  }
  fixed_takeover(player,body,world,generation,now,(sample&3)==GUN_PRESSED);
}
