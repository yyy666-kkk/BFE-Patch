/* gcc -O2 -Iproxy proxy/tests/mortar_impacts.c proxy/repair.S -o mortar_impacts.exe
   mortar_impacts.exe unpacked-rva-image.bin (run from the repository root).
   Exercise the original mortar ammo comparison and logging against simulated
   weapon and EBX records. The engine's projectile and renderer are external. */
#include "proxy.c"
#include <assert.h>

#define AT(type,base,offset) (*(type *)((BYTE *)(base)+(offset)))
static BYTE frame[0x450], mortar[0xd0], weapon[0x228], firing_data[0x60], primary[0x2c0];
static BYTE blueprint[0x50], projectile[0x190], normal[0xe0], dud[0xe0], fx[0x50], dud_fx[0x50];
static unsigned shots, samples;
static char last[192];
static BYTE target_player[0x1e00], target_body[32];
static const char *expected_role="unknown";
static const char he[]="Gameplay/Gadgets/Support/Mortar/Mortar_Deployed_HE";
static const char frag[]="Gameplay/Gadgets/Support/Mortar/Mortar_Projectile_Frag";

void exercise_ammo(Addr code,BYTE *snapshot,BYTE *state,unsigned bot);
void end_ammo(void);
__asm__(
    ".intel_syntax noprefix\n"
    ".globl exercise_ammo\n"
    "exercise_ammo:\n"
    "push rbp\n push rbx\n push rsi\n push rdi\n push r13\n sub rsp,0x40\n"
    "mov rbp,rdx\n mov rbx,r8\n mov r13d,r9d\n xor edi,edi\n mov esi,100\n jmp rcx\n"
    ".globl end_ammo\n"
    "end_ammo:\n"
    "add rsp,0x40\n pop r13\n pop rdi\n pop rsi\n pop rbx\n pop rbp\n ret\n"
    ".att_syntax prefix\n"
);

static void redirect(Addr at,Addr fn) {
  memcpy((void *)at,"\xff\x25\0\0\0\0",6);
  memcpy((void *)(at+6),&fn,sizeof fn);
  assert(FlushInstructionCache(GetCurrentProcess(),(void *)at,14));
}

static void log_event(const char *fmt,...) {
  if (!strncmp(fmt,"mortar_native_shot ",18)) {
    ++shots;
  } else if (!strncmp(fmt,"mortar_impact_assets ",21)) {
    va_list ap;
    va_start(ap,fmt);
    assert(va_arg(ap,unsigned)==7);
    assert(va_arg(ap,void *)==mortar);
    assert(va_arg(ap,unsigned)==1);
    assert(va_arg(ap,void *)==target_body);
    assert(!strcmp(va_arg(ap,const char *),expected_role));
    const char *shell=va_arg(ap,const char *);
    const char *impact=va_arg(ap,const char *);
    const char *dud_status=va_arg(ap,const char *);
    snprintf(last,sizeof last,"%s %s %s",shell,impact,dud_status);
    va_end(ap);
    ++samples;
  } else {
    assert(!"unexpected mortar log");
  }
}

static void run(unsigned before,unsigned after,const char *binding) {
  AT(unsigned,mortar,0x64)=0;
  AT(unsigned,mortar,0x68)=before;
  AT(unsigned,frame,0x24)=after;
  AT(unsigned,weapon,0x220)=after;
  shots=samples=0;
  last[0]=0;
  exercise_ammo(repair_mod+0x8e6cd,frame,mortar,7);
  assert(shots==(before>after) && AT(unsigned,mortar,0x64)==before-after);
  assert(AT(unsigned,mortar,0x68)==after && AT(unsigned,weapon,0x220)==after);
  assert(samples==(binding!=NULL));
  if (binding) assert(!strcmp(last,binding));
}

int main(int argc,char **argv) {
  assert(argc==2);
  repair_mod=(Addr)VirtualAlloc(NULL,0xf00000,MEM_RESERVE|MEM_COMMIT,PAGE_EXECUTE_READWRITE);
  assert(repair_mod);
  FILE *image=fopen(argv[1],"rb");
  assert(image && fread((void *)repair_mod,1,0x300000,image)==0x300000);
  fclose(image);
  wcscpy(g_patchpath,L"patches/bf1bot_patches.txt");
  assert(load_patches());
  for (int i=0;i<g_npatch;i++) assert(patch_preflight((HMODULE)repair_mod,0x300000,g_patches+i));
  assert(patch_commit((HMODULE)repair_mod));
  redirect(repair_mod+0xc57e0,(Addr)log_event);
  redirect(repair_mod+0x8e779,(Addr)end_ammo);
  AT(Addr,mortar,8)=(Addr)mortar;
  AT(Addr,mortar,0x18)=(Addr)target_player;
  AT(Addr,mortar,0x20)=(Addr)target_body;
  const Addr game=0x140000000, identity=4123697;
  AT(Addr,repair_mod,0xeca360)=game;
  AT(Addr,target_player,0)=game+PLAYER_VT;
  AT(Addr,target_player,0x38)=identity;
  AT(Addr,target_player,0x1d18)=(Addr)target_body;
  AT(Addr,target_body,0)=game+SOLDIER_VT;
  AT(Addr,mortar,0x10)=AT(Addr,frame,0x10)=(Addr)weapon;
  AT(Addr,frame,0x18)=(Addr)projectile;
  strcpy((char *)frame+0x340,he);
  AT(Addr,weapon,0x130)=(Addr)firing_data;
  AT(Addr,firing_data,0x10)=(Addr)primary;
  AT(Addr,primary,0xf0)=(Addr)blueprint;
  AT(const char *,blueprint,0x10)=frag;
  AT(Addr,blueprint,0x40)=(Addr)projectile;
  AT(Addr,projectile,0xb8)=(Addr)normal;
  AT(Addr,projectile,0x138)=(Addr)dud;
  normal[0xcf]=dud[0xcf]=1;
  AT(Addr,normal,0x60)=(Addr)fx;
  AT(Addr,dud,0x60)=(Addr)dud_fx;
  AT(const char *,fx,0x10)="FX/Weapons/Grenades/FX_Grenade_AT";
  AT(const char *,dud_fx,0x10)="FX/Weapons/Grenades/FX_Grenade_Frag_01";
  run(5,4,NULL);
  assert(gameplay_install(repair_mod,1,&mortar_assets_hook,1,"mortar_test"));
  run(4,4,NULL);
  run(5,4,"stock stock stock");
  AT(Addr,repair_mod,MOD_LOCAL_ID)=identity;
  expected_role="local_soldier";
  run(5,4,"stock stock stock");
  AT(Addr,target_player,0x1d18)=0;
  expected_role="unknown";
  run(5,4,"stock stock stock");
  AT(Addr,target_player,0x1d18)=(Addr)target_body;
  AT(Addr,target_player,0x38)=identity+1;
  expected_role="other_soldier";
  run(5,4,"stock stock stock");
  AT(unsigned,mortar,0x3c)=1;
  expected_role="vehicle";
  run(5,4,"stock stock stock");
  AT(unsigned,mortar,0x3c)=0;
  expected_role="other_soldier";
  run(1,0,"stock stock stock");
  assert(mortar[0xb9]==1);  /* shipped empty-magazine dismount */
  AT(Addr,primary,0xf0)=0;
  run(5,4,"no_blueprint unchecked unchecked");
  AT(Addr,primary,0xf0)=1;
  run(5,4,"unreadable unchecked unchecked");
  AT(Addr,primary,0xf0)=(Addr)blueprint;
  AT(Addr,blueprint,0x40)=(Addr)weapon;
  run(5,4,"data_mismatch unchecked unchecked");
  AT(Addr,blueprint,0x40)=(Addr)projectile;
  AT(Addr,dud,0x60)=0;
  AT(Addr,normal,0x60)=1;
  run(5,4,"stock unreadable no_effect");
  AT(Addr,projectile,0x138)=0;
  normal[0xcf]=0;
  run(5,4,"stock disabled no_explosion");
  normal[0xcf]=1;
  AT(Addr,normal,0x60)=(Addr)dud_fx;
  run(5,4,"stock other_effect no_explosion");
  AT(const char *,blueprint,0x10)="Gameplay/Gadgets/Support/Mortar/Mortar_Projectile_Airburst";
  run(5,4,"other_shell unchecked unchecked");
  strcpy((char *)frame+0x340,"Gameplay/Gadgets/Support/Mortar/Mortar_Deployed");
  run(5,4,NULL);
  puts("PASS native mortar ammo block, HE projectile bindings, alternate and unreadable assets");
  return 0;
}
