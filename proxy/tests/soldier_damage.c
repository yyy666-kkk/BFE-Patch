/* gcc -O2 -Iproxy proxy/tests/soldier_damage.c proxy/repair.S -o soldier_damage.exe
   soldier_damage.exe path/to/unpacked-rva-image.bin
   Run the stock 0x6a6a0 wrapper from entry through return. Capture the single
   engine call, leaving type checks, ownership scan, hit copy and HP reads live. */
#include "proxy.c"
#include <assert.h>
#include <float.h>

#define FIELD(type,base,off) (*(type *)((BYTE *)(base)+(off)))
enum { HIT_SIZE=0xc6, AMOUNT=0x88, FLAGS=0xa4, SOURCE=0xb0, CREDIT=0xb8 };
typedef Addr (*ApplyHit)(BYTE *,Addr,const BYTE *);
static Addr image,game,body_slot;
static BYTE giver[0x1e00], victim[0x1e00], giver_body[16], victim_body[16], vital[48], source[64];
static BYTE *incoming,expected[HIT_SIZE],original[HIT_SIZE];
static int bot_giver,bot_victim;
static bool adjust_credit,reenter,protected_hit,half_defense,private_record;
static unsigned calls,logs;
static float expected_health_before,expected_health_after;

static void redirect(Addr at,void (*fn)(void)) {
  memcpy((void *)at,"\xff\x25\0\0\0\0",6);
  memcpy((void *)(at+6),&fn,sizeof(fn));
  assert(FlushInstructionCache(GetCurrentProcess(),(void *)at,14));
}
#define STUB(at,fn) redirect((at),(void (*)(void))(fn))

static Addr source_player(Addr handle) { assert(handle==(Addr)source); return (Addr)giver; }
static int giver_index(Addr who) { assert(who==(Addr)giver); return bot_giver; }
static Addr credit_override(int index,Addr who,Addr handle,const BYTE *hit) {
  assert(index==bot_giver && who==(Addr)giver && handle==(Addr)source && hit==incoming);
  return adjust_credit ? (Addr)source+32 : 0;
}
static void observe_credit(int index,Addr handle,Addr credit) {
  assert(adjust_credit && index==bot_giver && handle==(Addr)source && credit==(Addr)source+32);
}
static void observe_result(int index,Addr who,Addr body,const BYTE *hit,float before,float after,BYTE flags) {
  assert(index==bot_giver && who==(Addr)giver && body==(Addr)victim_body && hit==incoming);
  assert(before>after && !flags);
}
static void capture_log(const char *fmt,...) {
  if (strncmp(fmt,"native_damage ",14)) return;
  va_list ap;
  va_start(ap,fmt);
  int attacker_index=va_arg(ap,int),recipient_index=va_arg(ap,int);
  double raw=va_arg(ap,double), before=va_arg(ap,double), after=va_arg(ap,double);
  va_end(ap);
  assert(attacker_index==bot_giver && recipient_index==bot_victim);
  float amount=FIELD(float,original,AMOUNT);
  assert((isnan(raw) && isnan(amount)) || raw==amount);
  assert(before==expected_health_before && after==expected_health_after);
  ++logs;
}
static Addr engine_apply(BYTE *health,Addr context,const BYTE *hit) {
  assert(health==vital && context==0x4a8711 && !memcmp(hit,expected,HIT_SIZE));
  assert((hit!=incoming)==private_record);
  if (private_record) assert(!((Addr)hit&15));
  ++calls;
  if (reenter) {
    reenter=false;
    Addr result=((ApplyHit)(image+0x6a6a0))(health,context,incoming);
    assert(result==0x9ba423 && !memcmp(hit,expected,HIT_SIZE));
  }
  float amt=FIELD(float,hit,AMOUNT);
  if (!protected_hit && isfinite(amt) && amt>0) FIELD(float,health,0x20)-=amt*(half_defense ? 0.5f : 1.0f);
  return 0x9ba423;
}
static void check_config(void) {
  WCHAR dir[MAX_PATH], ini[MAX_PATH];
  assert(GetTempPathW(MAX_PATH,dir) && GetTempFileNameW(dir,L"bdr",0,ini));
  assert(soldier_damage_percent(ini)==100);
  const WCHAR *values[]={L"50",L"125",L"200",L"49",L"201",L"150.5",L"150abc",L"125 ; comment"};
  const unsigned expected_values[]={50,125,200,100,100,100,100,125};
  for (unsigned i=0;i<sizeof(values)/sizeof(*values);++i) {
    assert(WritePrivateProfileStringW(L"rules",L"soldier_damage_percent",values[i],ini));
    assert(soldier_damage_percent(ini)==expected_values[i]);
  }
  assert(DeleteFileW(ini));
}
static void check(float amount,float effective,BYTE flags,bool soldier_health,bool soldier_body,
                  bool giver_owned,bool victim_owned,bool nested) {
  unsigned owned=0;
  bot_giver=bot_victim=-1;
  if (giver_owned) { bot_giver=(int)owned; FIELD(Addr,image,0xbb1c00+8*owned++)=(Addr)giver; }
  if (victim_owned) { bot_victim=(int)owned; FIELD(Addr,image,0xbb1c00+8*owned++)=(Addr)victim; }
  FIELD(unsigned,image,0xbadc18)=owned;
  FIELD(Addr,vital,0)=game+(soldier_health ? 0x2cc9230 : 0x2000);
  FIELD(Addr,victim_body,0)=game+(soldier_body ? 0x2c6f538 : 0x3000);
  FIELD(float,vital,0x20)=100;
  for (unsigned i=0;i<HIT_SIZE;++i) original[i]=(BYTE)(3*i+7);
  FIELD(float,original,AMOUNT)=amount;
  FIELD(Addr,original,SOURCE)=(Addr)source;
  FIELD(Addr,original,CREDIT)=(Addr)source+16;
  original[FLAGS]=flags;
  DWORD old;
  assert(VirtualProtect(incoming,HIT_SIZE,PAGE_READWRITE,&old));
  memcpy(incoming,original,HIT_SIZE);
  assert(VirtualProtect(incoming,HIT_SIZE,PAGE_READONLY,&old));
  memcpy(expected,original,HIT_SIZE);
  bool soldier=soldier_health && soldier_body;
  bool clear_flag=soldier && giver_owned && flags==0x10;
  if (clear_flag) expected[FLAGS]&=0xef;
  if (soldier && adjust_credit) FIELD(Addr,expected,CREDIT)=(Addr)source+32;
  FIELD(float,expected,AMOUNT)=effective;
  private_record=clear_flag || (soldier && adjust_credit) || memcmp(original+AMOUNT,expected+AMOUNT,4)!=0;
  reenter=nested; calls=logs=0;
  bool applies=!protected_hit && isfinite(effective) && effective>0;
  float end=applies ? 100-effective*(half_defense ? .5f : 1.0f) : 100;
  expected_health_before=soldier ? 100 : -1;
  expected_health_after=soldier ? end : -1;
  Addr result=((ApplyHit)(image+0x6a6a0))(vital,0x4a8711,incoming);
  assert(result==0x9ba423 && calls==(nested ? 2u : 1u));
  assert(!memcmp(incoming,original,HIT_SIZE) && FIELD(float,vital,0x20)==end);
  assert(logs==((giver_owned || victim_owned) ? calls : 0));
}
int main(int argc,char **argv) {
  if (argc!=2) { fprintf(stderr,"Usage: %s unpacked-rva-image.bin\n",argv[0]); return 2; }
  check_config();
  image=(Addr)VirtualAlloc(NULL,0xf00000,MEM_RESERVE|MEM_COMMIT,PAGE_EXECUTE_READWRITE);
  game=(Addr)VirtualAlloc(NULL,0x6400000,MEM_RESERVE,PAGE_NOACCESS);
  incoming=VirtualAlloc(NULL,4096,MEM_RESERVE|MEM_COMMIT,PAGE_READWRITE);
  assert(image && game && incoming);
  FILE *f=fopen(argv[1],"rb");
  assert(f && fread((void *)image,1,0x300000,f)==0x300000);
  fclose(f);
  Addr engine_source=game+0x62d04a0;
  assert(VirtualAlloc((void *)(engine_source&~(Addr)4095),4096,MEM_COMMIT,PAGE_EXECUTE_READWRITE));
  STUB(engine_source,source_player);
  STUB(image+0xed7f0,giver_index);
  STUB(image+0xc66c0,credit_override);
  STUB(image+0x13c3b0,observe_credit);
  STUB(image+0x13c240,observe_result);
  STUB(image+0xc57e0,capture_log);
  STUB(image+0x21ec00,memset);
  FIELD(Addr,image,0xeca360)=game;
  FIELD(Addr,image,0x8a0680)=(Addr)engine_apply;
  FIELD(Addr,giver,0x1d18)=(Addr)giver_body;
  FIELD(Addr,victim,0x1d18)=body_slot=(Addr)victim_body;
  FIELD(Addr,vital,8)=(Addr)&body_slot;
  check(21,21,0x10,true,true,true,true,false); /* 100%, stock bytes */
  assert(gameplay_install(image,1,&soldier_damage_hook,1,"soldier_damage_test"));
  soldier_damage_scale=2;
  check(21,42,0x10,true,true,true,false,false);
  check(21,42,8,true,true,false,true,false);
  check(21,42,8,true,true,false,false,false);
  adjust_credit=true; half_defense=true;
  check(21,42,0x10,true,true,true,true,false);
  adjust_credit=false; half_defense=false; protected_hit=true;
  check(21,42,0x10,true,true,true,true,true);
  check(21,21,0x10,false,true,true,true,false);
  check(21,21,0x10,true,false,true,true,false);
  protected_hit=false;
  check(-.2f,-.2f,8,true,true,false,true,false);
  check(0,0,8,true,true,false,true,false);
  check(NAN,NAN,8,true,true,false,true,false);
  check(INFINITY,INFINITY,8,true,true,false,true,false);
  protected_hit=true;
  check(FLT_MAX,FLT_MAX,8,true,true,false,true,false);
  protected_hit=false;
  soldier_damage_scale=.5f;
  check(21,10.5f,8,true,true,true,true,false);
  soldier_damage_scale=1.25f;
  check(20,25,8,true,true,true,true,false);
  p1_mod=image; spot_game=game;
  static BYTE context[0x70],manager[0x2c8];
  Addr roster[]={0,(Addr)victim};
  assert(VirtualAlloc((void *)((game+GAME_CONTEXT)&~(Addr)4095),4096,MEM_COMMIT,PAGE_READWRITE));
  FIELD(Addr,game,GAME_CONTEXT)=(Addr)context;
  FIELD(Addr,context,0x68)=(Addr)manager;
  FIELD(unsigned,manager,0x10)=2;
  FIELD(Addr,manager,0x2c0)=(Addr)roster;
  FIELD(Addr,giver,0)=FIELD(Addr,victim,0)=game+PLAYER_VT;
  FIELD(Addr,giver,0x38)=42; FIELD(Addr,victim,0x38)=43;
  damage_dealt=2; damage_taken=.5f; damage_bots=.25f;
  FIELD(Addr,image,MOD_LOCAL_ID)=42;
  check(16,40,8,true,true,false,true,false);
  check(16,5,8,true,true,true,true,false);
  FIELD(Addr,image,MOD_LOCAL_ID)=43;
  check(16,10,8,true,true,true,false,false);
  check(16,10,8,true,true,false,false,false); /* another non-bot is not the local attacker */
  FIELD(Addr,image,MOD_LOCAL_ID)=44;
  check(16,20,8,true,true,false,false,false);
  puts("PASS native local dealt/taken, bot vs bot, unknown identities and legacy multiplication");
  puts("PASS native soldier damage wrapper: 50/100/125/200%, ownership, type, protection, attribution, one call per hit");
  return 0;
}
