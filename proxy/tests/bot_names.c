/* From the project root, build and run with the unpacked mod RVA image:
   gcc -O2 -Iproxy proxy/tests/bot_names.c proxy/tests/gameplay_frame.S proxy/repair.S -o bot_names.exe
   bot_names.exe unpacked-rva-image.bin

   The creator, offline nickname filter, identity readback and comparison are
   native mod code. Only the game registration and identity setters are simulated. */
#include "proxy.c"
#include <assert.h>

#define AT(type,base,offset) (*(type *)((BYTE *)(base)+(offset)))
enum { SI=7, BP=9, R14=12, BOT_SLOTS=254 };
enum { GAME_REGISTER=0x62ee180, GAME_SET_ID=0x6364ad0, NICKNAME_FILTER=0x1105b0 };
enum IdentityChange { KEEP_IDENTITY, CHANGE_NAME, CHANGE_ID };
static enum IdentityChange change;
static BYTE bots[BOT_SLOTS][0x60], human[0x60], locals[0x400];
static char registered_name[24];

Addr frame_gpr[15],frame_entry,frame_roster,frame_manager;
float frame_xmm[16];
BYTE frame_branch;
extern void run_game_frame(void),frame_yes(void),frame_no(void);

static void redirect(Addr at,Addr target) {
  BYTE *site=(BYTE *)at;
  memcpy(site,"\xff\x25\0\0\0\0",6);
  memcpy(site+6,&target,sizeof(target));
  assert(FlushInstructionCache(GetCurrentProcess(),site,14));
}

static void register_player(Addr manager,Addr player,const char *name) {
  assert(manager==frame_manager && player && name && strlen(name)<sizeof(registered_name));
  strcpy(registered_name,name);
}

static void set_identity(Addr player,const BotIdentity *identity) {
  assert(!strcmp(identity->name,registered_name));
  BotIdentity *stored=(BotIdentity *)(player+0x38);
  *stored=*identity;
  if (change==CHANGE_NAME) stored->name[0]^=1;
  if (change==CHANGE_ID) stored->id=0;
}

static void game_service(unsigned rva,Addr target) {
  Addr page=(spot_game+rva)&~(Addr)4095;
  assert(VirtualAlloc((void *)page,4096,MEM_COMMIT,PAGE_EXECUTE_READWRITE));
  redirect(spot_game+rva,target);
}

static Addr prepare_image(const char *path) {
  /* Most globals live below 15 MB. The native formatter also reads its CRT
     options from a separate page near the far end of the mod image. */
  Addr mod=(Addr)VirtualAlloc(NULL,0x7200000,MEM_RESERVE,PAGE_NOACCESS);
  assert(mod && VirtualAlloc((void *)mod,0xf00000,MEM_COMMIT,PAGE_EXECUTE_READWRITE));
  assert(VirtualAlloc((void *)(mod+0x71b3000),4096,MEM_COMMIT,PAGE_READWRITE));
  FILE *f=fopen(path,"rb");
  assert(f && fread((void *)mod,1,0x305000,f)==0x305000);
  fclose(f);
  return mod;
}

static void bind_game(Addr mod) {
  spot_game=(Addr)VirtualAlloc(NULL,0x6500000,MEM_RESERVE,PAGE_NOACCESS);
  assert(spot_game);
  frame_manager=(Addr)human;
  AT(Addr,mod,0xeca360)=spot_game;
  game_service(GAME_REGISTER,mod+NICKNAME_FILTER);
  game_service(GAME_SET_ID,(Addr)set_identity);
  AT(Addr,mod,0xcb1900)=(Addr)register_player;
  AT(BYTE,mod,0x7edad8)=AT(BYTE,mod,0x77b2d0)=1;
  strcpy((char *)(mod+0x77b280),"LocalHuman");
  AT(size_t,mod,0x77b298)=15;

  /* Keep 0x1b3f0 and its actual format arguments. Use the host CRT backend
     in place of the copied image's uninitialized CRT runtime. */
  HMODULE crt=GetModuleHandleW(L"ucrtbase.dll");
  FARPROC format=crt ? GetProcAddress(crt,"__stdio_common_vsprintf") : NULL;
  assert(format);
  redirect(mod+0x1d081c,(Addr)format);
  AT(BYTE,mod,0xc57e0)=0xc3; /* mod logger */
  redirect(mod+0x149acb,(Addr)frame_yes);
  redirect(mod+0x149c2d,(Addr)frame_no);
}

static void assert_file_bytes(const WCHAR *path,const char *expected,size_t length) {
  char actual[512];
  FILE *file=_wfopen(path,L"rb");
  assert(file && length<=sizeof(actual));
  assert(fread(actual,1,length,file)==length && !memcmp(actual,expected,length));
  assert(fgetc(file)==EOF && !ferror(file));
  fclose(file);
}

static void configure(Addr mod,unsigned enabled) {
  static const char settings[]=
      "\xef\xbb\xbf[rules]\r\nrandom_bot_names=%u\r\n"
      "; UTF-8 comment: \xe7\x8e\xa9\xe5\xae\xb6\r\n"
      "[performance]\r\nprefer_vcache_or_pcores=off\r\ndisable_power_throttling=0\r\n";
  WCHAR dir[MAX_PATH],source[MAX_PATH],snapshot[MAX_PATH];
  assert(GetTempPathW(MAX_PATH,dir) && GetTempFileNameW(dir,L"b1n",0,source));
  char bytes[512];
  int length=snprintf(bytes,sizeof(bytes),settings,enabled);
  assert(length>3 && (size_t)length<sizeof(bytes));
  FILE *file=_wfopen(source,L"wb");
  assert(file && fwrite(bytes,1,(size_t)length,file)==(size_t)length);
  assert(!fclose(file));
  WIN32_FILE_ATTRIBUTE_DATA before,after;
  assert(GetFileAttributesExW(source,GetFileExInfoStandard,&before));

  /* The distinct fallback exposes a missing first section for both 0 and 1. */
  assert(GetPrivateProfileIntW(L"rules",L"random_bot_names",7,source)==7);
  assert(utf8_profile_copy(source,snapshot) && _wcsicmp(source,snapshot));
  assert_file_bytes(snapshot,bytes+3,(size_t)length-3);
  assert(GetPrivateProfileIntW(L"rules",L"random_bot_names",7,snapshot)==enabled);
  assert(DeleteFileW(snapshot));

  wcscpy(g_tweakpath,source);
  wcscpy(g_patchpath,L"patches/bf1bot_patches.txt");
  assert(apply_patches_and_spot((HMODULE)mod,0xf00000));
  assert(names_active==(enabled!=0) && !wcscmp(g_tweakpath,source));
  for (unsigned i=0;i<sizeof(name_hooks)/sizeof(*name_hooks);++i) {
    const GameplayHook *hook=name_hooks+i;
    const void *expected=enabled ? (const void *)hook->applied : (const void *)hook->expect;
    assert(!memcmp((void *)(mod+hook->rva),expected,hook->len));
  }
  assert_file_bytes(source,bytes,(size_t)length);
  assert(GetFileAttributesExW(source,GetFileExInfoStandard,&after));
  assert(!CompareFileTime(&before.ftLastWriteTime,&after.ftLastWriteTime));
  assert(DeleteFileW(source));
}

static bool create_bot(Addr mod,unsigned slot) {
  memset(frame_gpr,0,sizeof(frame_gpr));
  frame_gpr[BP]=(Addr)locals+0x180;
  frame_gpr[SI]=(Addr)bots[slot];
  frame_gpr[R14]=slot;
  frame_entry=mod+0x14999d;
  frame_branch=2;
  run_game_frame();
  assert(frame_branch<2);
  return frame_branch!=0;
}

static void check_roster(Addr mod,bool enabled) {
  char previous[BOT_SLOTS][24];
  for (unsigned i=0;i<BOT_SLOTS;++i) {
    assert(create_bot(mod,i));
    const BotIdentity *identity=(const BotIdentity *)(bots[i]+0x38);
    assert(identity->id==UINT64_C(0x4246314400000001)+i);
    assert(!strcmp(identity->name,registered_name));
    char expected[24];
    if (enabled) {
      bot_display_name(expected,sizeof(expected),"BF1Bot_%02u",i+1);
      assert(registered_name[0] && strncmp(registered_name,"BF1Bot_",7));
    } else snprintf(expected,sizeof(expected),"BF1Bot_%02u",i+1);
    assert(!strcmp(expected,registered_name));
    for (unsigned j=0;j<i;++j) assert(strcmp(previous[j],registered_name));
    strcpy(previous[i],registered_name);
    assert(name_matches==(enabled ? (LONG)(i+1) : 0) && !name_misses);
  }
  typedef void (*Register)(Addr,Addr,const char *);
  ((Register)(mod+NICKNAME_FILTER))(frame_manager,(Addr)human,"DefaultHuman");
  assert(!strcmp(registered_name,"LocalHuman"));
  assert(name_matches==(enabled ? BOT_SLOTS : 0) && !name_misses);
  if (!enabled) return;

  AT(unsigned,mod,0xbadc18)=0;
  assert(create_bot(mod,0) && !strcmp(registered_name,previous[0]));
  assert(name_matches==BOT_SLOTS+1 && !name_misses);
  change=CHANGE_NAME;
  assert(!create_bot(mod,1) && name_matches==BOT_SLOTS+1 && name_misses==1);
  change=CHANGE_ID;
  assert(!create_bot(mod,2) && name_matches==BOT_SLOTS+1 && name_misses==1);
}

int main(int argc,char **argv) {
  assert(argc==2);
  WCHAR dir[MAX_PATH];
  assert(GetTempPathW(MAX_PATH,dir) && GetTempFileNameW(dir,L"bnp",0,g_namespath));
  FILE *pool=_wfopen(g_namespath,L"wb");
  assert(pool);
  fputs("\xef\xbb\xbfNorthRelay\r\nnorthrelay\nSlateFinch\n\n"
        "\xe6\x98\x9f\xe5\x87\xa1\n012345678901234567890123\n",pool);
  fclose(pool);
  for (unsigned enabled=0;enabled<=1;++enabled) {
    Addr mod=prepare_image(argv[1]);
    configure(mod,enabled);
    bind_game(mod);
    check_roster(mod,enabled!=0);
    if (enabled) {
      assert(name_count==3);
      char first[24],next[24];
      bot_display_name(first,sizeof first,"BF1Bot_%02u",1);
      assert(!strcmp(first,"NorthRelay") || !strcmp(first,"SlateFinch") || !strcmp(first,"\xe6\x98\x9f\xe5\x87\xa1"));
      ++AT(unsigned,mod,MOD_GENERATION);
      bot_display_name(next,sizeof next,"BF1Bot_%02u",1);
      assert(strcmp(first,next));
      assert(DeleteFileW(g_namespath)); load_bot_names(g_namespath);
      assert(!name_count && bot_names[254][0]);
    }
    assert(VirtualFree((void *)spot_game,0,MEM_RELEASE));
    assert(VirtualFree((void *)mod,0,MEM_RELEASE));
  }
  puts("PASS UTF-8 BOM first section, both startup settings, original bytes and write time");
  puts("PASS 254 native registrations per mode, names, human nickname, readback counts and failure branches");
  return 0;
}
