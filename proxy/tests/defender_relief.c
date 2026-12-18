/* gcc -O2 -Iproxy proxy/tests/defender_relief.c proxy/repair.S -o relief.exe
   relief.exe [--synthetic | unpacked-rva-image.bin] */
#include "proxy.c"
#include <assert.h>

#define AT(T,p,o) (*(T *)((BYTE *)(p)+(o)))
enum { HOME=10, EAST, WEST, DISTANT, SOLDIERS=32 };
static BYTE world[0x74], objectives[4][0x300], players[SOLDIERS][0x1d20];

static void position(unsigned bot, float x) {
  AT(SpotVec,repair_mod+MOD_SOLDIER_ROWS+64*bot,0x10)=(SpotVec){.x=x};
}

static void snapshot(unsigned friends, unsigned home, unsigned east, unsigned west, unsigned distant, ULONGLONG now) {
  AT(unsigned,repair_mod,MOD_SOLDIER_COUNT)=friends;
  const unsigned enemies[]={home,east,west,distant};
  for (unsigned i=0;i<4;++i) AT(unsigned,repair_mod,0x8f0750+4*(3*(HOME+i)+2))=enemies[i];
  relief_sample((Addr)world,2,now);
}

static int choose(unsigned bot, int home, ULONGLONG now) {
  return relief_choose(home,bot,AT(unsigned,repair_mod,0xebf410+4*bot),
                       AT(Addr,players[bot],0x1d18),&relief.soldiers[bot].pos,now,true);
}

static unsigned loans(void) {
  unsigned count=0;
  for (unsigned i=0;i<RELIEF_LIMIT;++i) count+=relief.orders[i].body!=0;
  return count;
}

static void field(void) {
  ++AT(unsigned,repair_mod,MOD_GENERATION);
  AT(unsigned,repair_mod,0x7f3898)=DISTANT+1;
  AT(uint64_t,repair_mod,0x3153d8+2*8)=UINT64_C(15)<<HOME;
  const float x[]={0,350,-350,550};
  for (unsigned i=0;i<4;++i) {
    Addr row=repair_mod+0x3145a0+56*(HOME+i);
    AT(Addr,row,0)=(Addr)objectives[i];
    AT(SpotVec,row,8)=(SpotVec){.x=x[i]};
    AT(BYTE,objectives[i],0x2fc)=0x12;
    AT(unsigned,objectives[i],0x180)=2;
  }
  for (unsigned i=0;i<SOLDIERS;++i) {
    Addr row=repair_mod+MOD_SOLDIER_ROWS+64*i;
    AT(Addr,row,0)=AT(Addr,repair_mod,0xbb1c00+8*i)=(Addr)players[i];
    AT(Addr,row,8)=AT(Addr,players[i],0x1d18)=i+1;
    AT(unsigned,row,0x1c)=AT(unsigned,players[i],0x1c34)=2;
    AT(BYTE,row,0x20)=1;
    AT(unsigned,repair_mod,0xebf410+4*i)=1;
    position(i,0);
  }
}

static void scaled_lending(void) {
  field();
  snapshot(12,0,20,0,0,1000);
  snapshot(12,0,20,0,0,1500);
  assert(choose(0,HOME,1999)==HOME);
  snapshot(12,0,20,0,0,2000);
  for (unsigned bot=0;bot<5;++bot) {
    assert(choose(bot,HOME,2000)==EAST);
    position(bot,175);
  }
  snapshot(12,0,20,0,0,2500);
  assert(relief.goals[HOME].nearby==7);
  for (unsigned bot=5;bot<12-RELIEF_RESERVE;++bot) assert(choose(bot,HOME,2500)==EAST);
  assert(choose(8,HOME,2500)==HOME && loans()==12-RELIEF_RESERVE);

  field();
  snapshot(SOLDIERS,0,25,0,0,1000);
  snapshot(SOLDIERS,0,25,0,0,2000);
  for (unsigned bot=0;bot<16;++bot) assert(choose(bot,HOME,2000)==EAST);
  assert(choose(16,HOME,2000)==HOME && loans()==16);
}

static void pressure_reversal(void) {
  field();
  snapshot(9,0,10,0,0,1000);
  snapshot(9,0,10,0,0,2000);
  assert(choose(0,HOME,2000)==EAST);
  position(0,350);
  position(8,170);
  snapshot(9,1,10,0,0,2500);
  assert(relief.goals[HOME].nearby==7);
  assert(choose(1,HOME,2500)==HOME);
  assert(choose(8,HOME,2500)==EAST); /* One enemy, seven stay, roaming bot is available. */
  snapshot(9,1,10,0,0,4500);
  assert(choose(0,HOME,4500)==EAST && choose(8,HOME,4500)==EAST);
  position(8,0);
  snapshot(9,2,10,0,0,5000);
  assert(choose(0,HOME,6999)==EAST);
  snapshot(9,2,10,0,0,7000);
  assert(choose(0,HOME,7000)==HOME && choose(8,HOME,7000)==HOME && !loans());

  field();
  snapshot(9,1,10,0,0,1000);
  snapshot(9,1,10,0,0,2000);
  assert(choose(0,HOME,2000)==EAST && choose(1,HOME,2000)==EAST);
  assert(choose(2,HOME,2000)==HOME);
  snapshot(9,1,0,0,0,2500);
  snapshot(9,1,0,0,0,7000);
  assert(choose(0,HOME,7499)==EAST);
  snapshot(9,1,0,0,0,7500);
  assert(choose(0,HOME,7500)==HOME && choose(1,HOME,7500)==HOME && !loans());
}

static void split_and_roam(void) {
  field();
  position(0,170);
  position(1,175);
  position(2,350);
  position(30,350);
  position(31,350);
  snapshot(SOLDIERS,0,8,6,30,1000);
  snapshot(SOLDIERS,0,8,6,30,2000);
  assert(choose(0,-1,2000)==DISTANT); /* No home and no nearby pressured point. */
  assert(choose(1,HOME,2000)==WEST); /* 350m from home, outside its 85m radius; West has the greater deficit. */
  assert(choose(2,-1,2000)==EAST);
  assert(choose(30,HOME,2000)==EAST);
  assert(relief.goals[EAST].nearby==3 && !relief.orders[2].incoming && !relief.orders[3].incoming);
  unsigned east=0, west=1;
  for (unsigned bot=3;bot<17;++bot) {
    int target=choose(bot,HOME,2000);
    assert(target==HOME || target==EAST || target==WEST);
    east+=target==EAST;
    west+=target==WEST;
  }
  assert(east==5 && west==6 && loans()==14);
  snapshot(SOLDIERS,0,2,6,30,2500);
  assert(choose(31,HOME,2500)==EAST); /* Stay even when already counted defenders cover the gap. */
}

static void invalidation(void) {
  field();
  snapshot(12,0,8,0,0,1000);
  snapshot(12,0,8,0,0,2000);
  for (unsigned bot=0;bot<4;++bot) assert(choose(bot,HOME,2000)==EAST);
  ++AT(unsigned,repair_mod,0xebf410);
  ++AT(Addr,players[1],0x1d18);
  snapshot(12,0,8,0,0,2500);
  assert(!relief.orders[0].body && !relief.orders[1].body && loans()==2);
  AT(unsigned,world,0x70)=AT(unsigned,repair_mod,0x8f58dc)=1;
  snapshot(12,0,8,0,0,3000);
  assert(!loans() && choose(2,HOME,3000)==HOME);
  snapshot(12,0,8,0,0,4000);
  assert(choose(2,HOME,4000)==EAST);
  AT(unsigned,objectives[1],0x180)=1;
  snapshot(12,0,8,0,0,4500);
  assert(!loans() && !relief.goals[EAST].valid && choose(2,HOME,4500)==HOME);
  AT(unsigned,objectives[1],0x180)=2;
  snapshot(12,0,8,0,0,5000);
  snapshot(12,0,8,0,0,6000);
  assert(choose(3,HOME,6000)==EAST && choose(4,-1,6000)==EAST);
  AT(unsigned,objectives[0],0x180)=1;
  snapshot(12,0,8,0,0,6500);
  assert(loans()==1 && !relief.orders[0].body && relief.orders[1].home==-1);
  ++AT(unsigned,repair_mod,MOD_GENERATION);
  snapshot(12,0,8,0,0,7000);
  assert(!loans() && choose(4,-1,7000)==-1);
  AT(unsigned,objectives[0],0x180)=2;
  AT(BYTE,objectives[1],0x2fc)=0x10;
  AT(uint64_t,repair_mod,0x3153d8+2*8)&=~(UINT64_C(1)<<WEST);
  snapshot(12,0,8,8,0,8000);
  assert(!relief.goals[EAST].valid && !relief.goals[WEST].valid && choose(3,HOME,8000)==HOME);
}

static void snapshot_identity(void) {
  field();
  Addr player=(Addr)players[4], body=AT(Addr,players[4],0x1d18);
  BYTE *rows=(BYTE *)repair_mod+MOD_SOLDIER_ROWS;
  memcpy(rows,rows+4*64,64);
  position(0,42);
  snapshot(12,0,0,0,0,1000);
  assert(relief_find(player,body)==relief.soldiers && relief_find(player,body)->pos.x==42);
  rows[0x20]=0;
  snapshot(12,0,0,0,0,1500);
  assert(relief_find(player,body)==relief.soldiers+4);
  AT(Addr,rows,8)=77;
  rows[0x20]=1;
  snapshot(12,0,0,0,0,2000);
  assert(relief_find(player,77)==relief.soldiers && relief_find(player,body)==relief.soldiers+4);
  snapshot(0,0,0,0,0,2500);
  assert(!relief_find(player,77) && !relief_find(player,body));
}

static void wrapped_pressure_tie(unsigned bot,int expected) {
  field();
  const unsigned indices[]={0,63};
  AT(unsigned,repair_mod,0x7f3898)=64;
  AT(uint64_t,repair_mod,0x3153d8+2*8)=(UINT64_C(1)<<63)|1;
  for (unsigned i=0;i<2;++i) {
    Addr row=repair_mod+0x3145a0+56*indices[i];
    AT(Addr,row,0)=(Addr)objectives[i];
    AT(SpotVec,row,8)=(SpotVec){.x=i ? 350.0f : -350.0f};
    AT(unsigned,repair_mod,0x8f0750+4*(3*indices[i]+2))=4;
  }
  snapshot(SOLDIERS,0,0,0,0,1000);
  snapshot(SOLDIERS,0,0,0,0,2000);
  assert(choose(bot,-1,2000)==expected);
}

int main(int argc,char **argv) {
  assert(argc<=2);
  repair_mod=(Addr)VirtualAlloc(NULL,0xf00000,MEM_COMMIT|MEM_RESERVE,PAGE_EXECUTE_READWRITE);
  assert(repair_mod);
  if (argc==1 || !strcmp(argv[1],"--synthetic")) {
    memcpy((void *)(repair_mod+0xd0e49),"\xe8\x32\xa6\xfc\xff",5);
  } else {
    FILE *f=fopen(argv[1],"rb");
    assert(f && fread((void *)repair_mod,1,0x305000,f)==0x305000);
    fclose(f);
  }
  assert(gameplay_install(repair_mod,1,&defender_relief_hook,1,"defender_relief_test"));
  scaled_lending();
  pressure_reversal();
  split_and_roam();
  invalidation();
  snapshot_identity();
  wrapped_pressure_tie(0,0);
  wrapped_pressure_tie(19,63); /* (37*19) % 64 is 63. */
  puts("PASS defender relief: 16 loans, garrison, pressure windows, 350m, roaming, priority and invalidation");
}
