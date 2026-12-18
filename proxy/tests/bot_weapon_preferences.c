/* Build with proxy/tests/gameplay_frame.S and proxy/repair.S.
   Pass the supported upstream module's RVA image as the only argument. */
#include "proxy.c"
#include <assert.h>

Addr frame_gpr[15],frame_entry,frame_roster,frame_manager;
float frame_xmm[16];
BYTE frame_branch;
extern void run_game_frame(void),frame_yes(void),frame_no(void),weapon_frame(void);
Addr weapon_entry;
unsigned weapon_bot;
__asm__(".intel_syntax noprefix\n.global weapon_frame\nweapon_frame:\n"
        "mov r9d,[rip+weapon_bot]\nmov [rsp+0x74],r9d\njmp [rip+weapon_entry]\n.att_syntax prefix");

static BYTE locals[0x300], mortar[0x100];
static void redirect(unsigned at,Addr destination) {
  BYTE *site=(BYTE *)(repair_mod+at);
  memcpy(site,"\xff\x25\0\0\0\0",6);
  memcpy(site+6,&destination,8);
}
static void run_at(unsigned at) {
  weapon_entry=repair_mod+at;
  frame_entry=(Addr)weapon_frame;
  frame_gpr[9]=(Addr)(locals+0x100);
  frame_gpr[11]=weapon_bot;
  frame_gpr[14]=(Addr)mortar;
  run_game_frame();
}
static bool candidate(unsigned kind,unsigned total,unsigned aa,unsigned other) {
  memcpy(locals+0x84,&total,4);
  memcpy(locals+0x88,&aa,4);
  memcpy(locals+0x8c,&other,4);
  frame_gpr[0]=kind;
  run_at(0x6cc1a);
  return frame_branch!=0;
}
static SpotVec aim(unsigned accuracy,unsigned rounds) {
  const SpotVec original={30,12,-50};
  memcpy(mortar+0x28,&original,sizeof original);
  memcpy(mortar+0x64,&rounds,4);
  mortar_accuracy=accuracy;
  run_at(0x8e7bc);
  SpotVec result;
  memcpy(&result,locals+0x90,8);
  result.z=frame_xmm[11];
  assert(frame_branch && result.y==original.y && !memcmp(mortar+0x28,&original,sizeof original));
  return result;
}
int main(int argc,char **argv) {
  assert(argc==2);
  repair_mod=(Addr)VirtualAlloc(NULL,0x1000000,MEM_RESERVE|MEM_COMMIT,PAGE_EXECUTE_READWRITE);
  FILE *fp=fopen(argv[1],"rb");
  assert(repair_mod && fp && fread((void *)repair_mod,1,0x300000,fp)==0x300000);
  fclose(fp);
  redirect(0x6cd40,(Addr)frame_yes); redirect(0x6cc5b,(Addr)frame_no);
  redirect(0x6ca9a,(Addr)frame_yes); redirect(0x8e7d9,(Addr)frame_yes);
  weapon_bot=17;
  assert(candidate(2,0,0,0) && !candidate(2,2,0,0) && !candidate(1,1,1,0));
  SpotVec stock=aim(100,0);
  assert(stock.x==30 && stock.z==-50);
  assert(gameplay_install(repair_mod,1,&mortar_scatter_hook,1,"test_mortar_spread"));
  assert(gameplay_install(repair_mod,1,fixed_interest_hooks,2,"test_fixed_frequency"));
  SpotVec unchanged=aim(100,0), normal=aim(65,0), wide=aim(0,0), repeat=aim(65,0);
  assert(!memcmp(&stock,&unchanged,sizeof stock) && !memcmp(&normal,&repeat,sizeof normal));
  assert(distance_xz2(stock,normal)>0 && distance_xz2(stock,normal)<distance_xz2(stock,wide));
  bool changed=false;
  for (unsigned i=1;i<50;++i) {
    SpotVec next=aim(0,i);
    assert(distance_xz2(stock,next)<=24.01f*24.01f);
    if (distance_xz2(next,wide)>1) changed=true;
  }
  assert(changed);
  fixed_frequency=0; assert(!candidate(2,0,0,0));
  fixed_frequency=100; assert(candidate(2,1,1,0) && !candidate(2,2,0,0));
  fixed_frequency=150; assert(candidate(2,2,0,1) && !candidate(2,3,0,0));
  assert(!candidate(1,1,1,0));
  fixed_frequency=200; assert(candidate(1,3,1,2) && !candidate(1,4,0,0));
  for (unsigned f=25;f<=200;f+=25) {
    fixed_score_weight=150.0f/f;
    run_at(0x6ca91);
    assert(frame_xmm[11]==fixed_score_weight);
  }
  fixed_frequency=25;
  unsigned accepted=0;
  for (unsigned i=0;i<500;++i) {
    *(uint64_t *)(repair_mod+MOD_TICK)=i*120;
    bool allowed=candidate(3,0,0,0);
    assert(allowed==candidate(3,0,0,0));
    accepted+=allowed;
  }
  assert(accepted>90 && accepted<160);
  puts("PASS native mortar target copy, stable per-shot spread, original aim, fixed selection weight and limits");
  return 0;
}
