/* BFE-Patch integration fixtures. No game or DLL is loaded. */
#include "proxy.c"
#include <assert.h>
#include <limits.h>

static void test_path_work(void) {
  BfePathWork w={0};
  for (unsigned n=0;n<12;n++) {
    BfePathSlice s=bfe_path_slice(&w,1000,2,980,384,0.8);
    assert(s.reduced==(n>=3));
    assert(s.nodes==(n>=7 ? 64 : 384));
    assert(s.ms>=0.25 && s.ms<=0.8);
    bfe_path_charge(&w,UINT_MAX);
  }
  assert(bfe_path_slice(&w,1001,2,1001,384,0.8).reduced);
  assert(!bfe_path_slice(&w,1001,2,851,384,0.8).reduced);
  assert(!bfe_path_slice(&w,1001,2,1002,384,0.8).reduced);
  assert(!bfe_path_slice(&w,1001,2,990,384,0.12).reduced);
  assert(bfe_path_slice(&w,1001,2,990,16,0.8).nodes==16);
  assert(!bfe_path_slice(&w,1001,3,1001,384,0.8).reduced);
  w.work_units=UINT_MAX-1;
  bfe_path_charge(&w,9);
  assert(w.work_units==UINT_MAX);
  assert(bfe_path_slice(&w,1001,3,1000,384,0.8).ms==0.25);
  assert(!bfe_path_slice(&w,1004,3,1000,384,0.8).reduced);
  bfe_path_charge(&w,0);
  assert(w.work_units==1);
  assert(!bfe_path_slice(&w,1,3,0,384,0.8).reduced && !w.work_units);
  puts("PASS path slices, fairness, expiry, tick resets and saturation");
}

static void test_supply(void) {
  int initial[]={1,1}, reload[]={2,0}, spent[]={1,0}, transient[]={1,-1};
  int single[]={2,-1}, large[]={INT_MAX,INT_MAX};
  assert(!bfe_crate_spent(initial,reload));
  assert(bfe_crate_spent(initial,spent));
  assert(!bfe_crate_spent(initial,transient));
  assert(bfe_crate_spent(single,transient));
  assert(bfe_crate_spent(large,spent));
  assert(!bfe_crate_spent(large,NULL));
  struct { uint64_t prefix; BfeSupplySnapshot snapshot; } task={0};
  task.snapshot=(BfeSupplySnapshot){.player=12,.body=24,.kind=3,.tick=100,.state=1};
  uint64_t start=100;
  assert(bfe_assigned((Addr)&task,12,24,3,580,&start));
  assert(!bfe_assigned((Addr)&task,12,24,3,581,&start));
  assert(!bfe_assigned((Addr)&task,12,24,3,99,&start));
  assert(!bfe_assigned((Addr)&task,12,25,3,101,&start));
  task.snapshot.tick=101;
  assert(!bfe_assigned((Addr)&task,12,24,3,102,&start));
  task.snapshot.state=3;
  assert(!bfe_assigned((Addr)&task,12,24,3,102,NULL));
  assert(!bfe_assigned(1,12,24,3,102,NULL));
  assert(!bfe_assigned(UINTPTR_MAX,12,24,3,102,NULL));
  void *retired=VirtualAlloc(NULL,4096,MEM_COMMIT|MEM_RESERVE,PAGE_NOACCESS);
  assert(retired && !bfe_assigned((Addr)retired,12,24,3,102,NULL));
  assert(VirtualFree(retired,0,MEM_RELEASE));
  puts("PASS ammo delivery, reload, invalid, expired, recycled and unreadable tasks");
}

static void soldier(BYTE row[64],Addr player,Addr body,unsigned team,float x) {
  SpotVec pos={x,0,0};
  memcpy(row,&player,sizeof(player));
  memcpy(row+8,&body,sizeof(body));
  memcpy(row+0x10,&pos,sizeof(pos));
  memcpy(row+0x1c,&team,sizeof(team));
  row[0x20]=1;
}

static void test_defenders(void) {
  BYTE rows[255][64]={{0}};
  memset(&relief,0,sizeof(relief));
  relief.count=7;
  soldier(rows[0],11,12,2,1);
  soldier(rows[1],11,12,2,2);
  soldier(rows[2],11,13,2,3);
  soldier(rows[3],14,15,1,4);
  soldier(rows[4],16,17,2,NAN);
  soldier(rows[5],18,0,2,6);
  soldier(rows[6],20,21,2,7);
  rows[6][0x20]=0;
  relief_index(rows,2);
  assert(relief.count==2 && relief_find(11,12)->pos.x==1 && relief_find(11,13)->pos.x==3);
  assert(relief_find(11,13)==relief.soldiers+2 && relief.active_rows[1]==2);
  assert(!relief_find(16,17) && !relief_find(14,15));
  memset(&relief,0,sizeof(relief));
  relief.count=255;
  for (unsigned i=0;i<255;i++) soldier(rows[i],i+1,i+2,2,0);
  relief_index(rows,2);
  assert(relief.count==255);
  for (unsigned i=0;i<255;i++) assert(relief_find(i+1,i+2));
  assert(!bfe_elapsed(500,501,1) && !bfe_elapsed(10000,0,1000));
  assert(bfe_elapsed(2000,1000,1000));
  assert(!bfe_lend_defender(0,4,0,4,true,true));
  assert(bfe_lend_defender(0,5,0,4,true,true));
  assert(!bfe_lend_defender(0,5,1,4,true,true));
  assert(!bfe_lend_defender(1,7,0,4,true,false));
  assert(bfe_lend_defender(1,7,0,4,false,false));
  assert(!bfe_lend_defender(2,100,0,4,false,true));
  puts("PASS defender filtering, duplicates, 255 rows, reserve and pressure windows");
}

static void test_profile(void) {
  IMAGE_NT_HEADERS64 header={0};
  header.FileHeader.TimeDateStamp=0x6b0c0733;
  header.OptionalHeader.SizeOfImage=0x08705000;
  header.OptionalHeader.CheckSum=0x72c566;
  assert(bfe_msk_profile(&header,7498780));
  assert(!bfe_msk_profile(&header,7498779));
  header.OptionalHeader.SizeOfImage++;
  assert(!bfe_msk_profile(&header,7498780));
  puts("PASS MSK profile guard");
}

/* Read an inert copy of the reference DLL as a data file. */
static void check_reference(void) {
  HANDLE f=CreateFileW(L"msk-reference.bin",GENERIC_READ,FILE_SHARE_READ,NULL,OPEN_EXISTING,0,NULL);
  assert(f!=INVALID_HANDLE_VALUE);
  bool compatible=false;
  assert(plausible_mod(f,&compatible) && compatible);
  CloseHandle(f);
  puts("PASS MSK reference file metadata (no loading)");
}

int main(int argc,char **argv) {
  if (argc==2 && !strcmp(argv[1],"--check-reference")) check_reference();
  test_path_work();
  test_supply();
  test_defenders();
  test_profile();
  return 0;
}
