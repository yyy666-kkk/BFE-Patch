/* gcc -O2 -Iproxy proxy/tests/combat_sight.c proxy/repair.S -o sight.exe
   sight.exe unpacked-rva-image.bin */
#include "proxy.c"
#include <assert.h>
#define AT(T,p,o) (*(T *)((BYTE *)(p)+(o)))

static BYTE bot_player[0x1d68], human[0x1d68], soldier[0x950], target_body[0x950];
static BYTE component[0x800], primary[0x20], pistol[0x20], asset[0x20];
static BYTE grenade[0x300], holder[0x300], firing[0x300], data[0x100], wrap[0x20];
static BYTE context[0x70], manager[0x2c8];
static Addr slots[7], active, roster[1];
static char shotgun_name[192]="Gameplay/Weapons/Shotguns/RemingtonM10/U_RemingtonM10_Wep_Slug";
static char smoke_name[192]="Gameplay/Weapons/Grenades/SmokeGrenade";
static BYTE native_ready=1;

static void stub(unsigned rva, Addr fn) {
  BYTE jump[]={0x48,0xb8,0,0,0,0,0,0,0,0,0xff,0xe0};
  memcpy(jump+2,&fn,sizeof(fn));
  memcpy((void *)(p1_mod+rva),jump,sizeof(jump));
  FlushInstructionCache(GetCurrentProcess(),(void *)(p1_mod+rva),sizeof(jump));
}

static Addr read_pointer(Addr address) { return spot_ptr(address); }
static Addr get_active(Addr body) { assert(body==(Addr)soldier); return active; }
static BYTE get_position(Addr body,float *pos) {
  pos[0]=body==(Addr)soldier ? -6 : 6;
  pos[1]=pos[2]=0;
  return 1;
}

static SightAim *native_aim(SightAim *out, Addr state,uint64_t seed,Addr player,Addr target,
                            BYTE visible,float dist,float dt,BYTE nav,BYTE covered,float scale,BYTE reset) {
  assert(state && seed==580 && player==(Addr)human && target==(Addr)target_body);
  assert(dist>0 && dt==0.03f && nav==1 && covered==0 && scale==0.5f && reset==1);
  *out=(SightAim){0.01f,0.02f,native_ready && visible};
  return out;
}

static SightAim aim(Addr state,float dist,BYTE visible) {
  SightAim out;
  sight_aim(&out,state,580,(Addr)human,(Addr)target_body,visible,dist,0.03f,1,0,0.5f,1);
  return out;
}

static BYTE native_grenade(Addr player,unsigned bot,const float *pos,float dt,BYTE has_target,
                           const float *target,void *cmd,BYTE armor) {
  assert(player==(Addr)bot_player && bot==8 && pos && dt==0.03f && has_target && target && cmd && !armor);
  AT(BYTE,p1_mod,0x684710+0x48*bot+0x38)=1;
  return 7;
}

static BYTE classify(Addr body,uint64_t bot,uint64_t *info) {
  assert(body==(Addr)soldier && bot==8);
  info[5]=5;
  return 1;
}

int main(int argc,char **argv) {
  assert(argc==2);
  p1_mod=(Addr)VirtualAlloc(NULL,0xf00000,MEM_COMMIT|MEM_RESERVE,PAGE_EXECUTE_READWRITE);
  FILE *f=fopen(argv[1],"rb");
  assert(p1_mod && f && fread((void *)p1_mod,1,0x305000,f)==0x305000);
  fclose(f);
  assert(gameplay_install(p1_mod,SIGHT_REACTION,sight_hooks,SIGHT_NHOOK,"sight_reaction_test"));
  assert(spot_bytes(p1_mod+0x120ef6,sight_hooks[1].expect,5));
  memcpy((void *)(p1_mod+sight_hooks[0].rva),sight_hooks[0].expect,5);
  assert(gameplay_install(p1_mod,SIGHT_REACTION|SIGHT_SMOKE,sight_hooks,SIGHT_NHOOK,"sight_all_test"));

  stub(0x413e0,(Addr)read_pointer);
  stub(0x13b0e0,(Addr)native_aim);
  stub(0xaabd0,(Addr)get_active);
  stub(0xf3220,(Addr)get_position);
  stub(0x11cb90,(Addr)native_grenade);
  stub(0xa4010,(Addr)classify);
  Addr state=p1_mod+MOD_COMBAT+0x1f8*8+0xa0;
  AT(Addr,p1_mod,0xbb1c00+8*8)=(Addr)bot_player;
  AT(Addr,p1_mod,MOD_LOCAL_ID)=99;
  AT(Addr,p1_mod,0xeb5540+0x80*8)=(Addr)asset;
  spot_game=(Addr)VirtualAlloc(NULL,0x3a00000,MEM_RESERVE,PAGE_NOACCESS);
  assert(spot_game && VirtualAlloc((void *)((spot_game+GAME_CONTEXT)&~(Addr)4095),4096,MEM_COMMIT,PAGE_READWRITE));
  AT(Addr,human,0)=spot_game+PLAYER_VT;
  AT(Addr,human,0x38)=99;
  AT(Addr,bot_player,0x1d18)=AT(Addr,bot_player,0x1d58)=(Addr)soldier;
  AT(Addr,soldier,0x8e0)=(Addr)component;
  AT(Addr,component,0)=spot_game+0x2c6c788;
  AT(Addr,component,0x7c0)=(Addr)slots;
  AT(Addr,component,0x7c8)=(Addr)(slots+7);
  active=slots[0]=(Addr)primary;
  AT(Addr,primary,0)=spot_game+0x2c715e0;
  AT(Addr,asset,0x10)=(Addr)shotgun_name;

  sight_reaction_ms=400;
  AT(float,state,0x14)=0.25f;
  assert(!aim(state,8,1).ready && aim(state,8.1f,1).ready);
  active=(Addr)pistol;
  assert(aim(state,8,1).ready);
  active=(Addr)primary;
  AT(Addr,human,0x38)=98;
  assert(aim(state,8,1).ready);
  AT(Addr,human,0x38)=99;
  AT(float,state,0x14)=0.401f;
  assert(aim(state,8,1).ready && !aim(state,8,0).ready);
  native_ready=0;
  assert(!aim(state,8,1).ready);
  native_ready=1;

  assert(sight_crosses((SpotVec){-12,1,0},(SpotVec){12,1,0},(SpotVec){0}));
  assert(!sight_crosses((SpotVec){-12,5,0},(SpotVec){12,5,0},(SpotVec){0}));
  assert(!sight_crosses((SpotVec){-12,1,10},(SpotVec){12,1,10},(SpotVec){0}));
  assert(sight_crosses((SpotVec){0,-8,0},(SpotVec){0,8,0},(SpotVec){0}));
  ULONGLONG now=GetTickCount64();
  ULONGLONG armed=now+1200;
  sight_add_cloud((SpotVec){0},now);
  SpotVec from={-6,1,0},to={6,1,0};
  assert(!sight_obscured(from,to,armed-1) && sight_obscured(from,to,armed));
  assert(!sight_obscured(from,to,now+18000));
  sight_smoke=true;
  sight_clouds[0].from=now;
  assert(!aim(state,12,1).ready);
  SightAim blind={.ready=1};
  sight_blind_fire(&blind,6,8,600);
  assert(blind.ready && fabsf(blind.yaw)>0.15f);
  sight_blind_fire(&blind,6,8,300);
  assert(!blind.ready);

  float origin[3]={0};
  unsigned next=sight_next;
  assert(sight_grenade((Addr)bot_player,8,origin,0.03f,1,origin,&next,0)==7 && sight_next!=next);
  next=sight_next;
  sight_grenade((Addr)bot_player,8,origin,0.03f,1,origin,&next,0);
  assert(sight_next==next);

  AT(Addr,spot_game,GAME_CONTEXT)=(Addr)context;
  AT(Addr,context,0x68)=(Addr)manager;
  AT(unsigned,manager,0x10)=1;
  AT(Addr,manager,0x2c0)=(Addr)roster;
  roster[0]=(Addr)human;
  AT(Addr,human,0x1d18)=AT(Addr,human,0x1d58)=(Addr)target_body;
  AT(Addr,target_body,0x8e0)=(Addr)component;
  slots[6]=(Addr)grenade;
  AT(Addr,grenade,0)=spot_game+0x2c715e0;
  AT(Addr,grenade,0x288)=(Addr)holder;
  AT(Addr,holder,0x2f0)=(Addr)firing;
  AT(Addr,firing,0)=spot_game+0x2dfe890;
  AT(Addr,firing,0x130)=(Addr)wrap;
  AT(Addr,wrap,0x10)=(Addr)data;
  AT(Addr,data,0x10)=(Addr)smoke_name;
  AT(unsigned,firing,0x220)=1;
  AT(unsigned,firing,0x224)=2;
  sight_poll_player(now);
  assert(sight_next==next);
  AT(unsigned,firing,0x220)=0;
  sight_poll_player(now+100);
  assert(sight_next!=next);
  next=sight_next;
  strcpy(smoke_name,"Gameplay/Weapons/Grenades/FragGrenade");
  AT(unsigned,firing,0x224)=1;
  sight_poll_player(now+200);
  assert(sight_next==next);
  puts("PASS stock hook EXPECTs, shotgun first-shot scope, smoke line/arming/expiry and bot/player throws");
}
