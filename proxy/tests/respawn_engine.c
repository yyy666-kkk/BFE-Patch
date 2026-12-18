/* gcc -O2 -Wall -Wextra proxy/tests/respawn_engine.c -o respawn_engine.exe
   respawn_engine.exe path/to/BF1OFFLINE-runtime.pe (decrypted research image) */
#include <windows.h>
#include <assert.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>

typedef struct { void **player_ref; float remaining; } Timer;
typedef struct {
    BYTE pad0[8];
    Timer *first, *first_end;
    BYTE pad1[16];
    Timer *second, *second_end;
    BYTE pad2[0xc0-0x38];
    BYTE blocked;
    BYTE pad3[7];
    void **policies, **policies_end;
} Controller;
_Static_assert(sizeof(Timer)==16 && offsetof(Controller,policies)==0xc8, "Win64 layout");

static BYTE deny(void *policy, void *player) { (void)policy; (void)player; return 0; }

static void man_down(BYTE *game) {
    struct { BYTE prefix[0x24]; float scale; } settings={.scale=1};
    struct { BYTE prefix[0x18]; float seconds; } server_data={.seconds=29},client_data={.seconds=18};
    struct { BYTE prefix[0x7cc0]; void *data; } server={.data=&server_data};
    struct { BYTE prefix[0x5e0]; void *data; } client={.data=&client_data};
    float (*server_time)(void *)=(void *)(game+0x7a72fe0);
    float (*client_time)(void *)=(void *)(game+0x80d0ca0);
    assert(!memcmp(game+0x7a7300e,"\x48\x8b\x8b\xc0\x7c\0\0\xf3\x0f\x10\x41\x18\xf3\x0f\x59\x40\x24",17));
    assert(!memcmp(game+0x80d0cce,"\x48\x8b\x8b\xe0\x05\0\0\xf3\x0f\x10\x41\x18\xf3\x0f\x59\x40\x24",17));
    /* Supply the already-resolved settings in this private view only. */
    DWORD old;
    void **cache=(void **)(game+0x37a8e60);
    assert(VirtualProtect(cache,sizeof(*cache),PAGE_WRITECOPY,&old));
    *cache=&settings;
    assert(server_time(&server)==29 && client_time(&client)==18);
    settings.scale=0.5f;
    assert(server_time(&server)==14.5f && client_time(&client)==9);
    settings.scale=0;
    assert(server_time(&server)==0 && client_time(&client)==0);
    *cache=NULL;
}

int main(int argc, char **argv) {
    assert(argc==2);
    HANDLE file=CreateFileA(argv[1],GENERIC_READ,FILE_SHARE_READ,NULL,OPEN_EXISTING,0,NULL);
    assert(file!=INVALID_HANDLE_VALUE);
    HANDLE mapping=CreateFileMappingW(file,NULL,PAGE_READONLY|SEC_IMAGE,0,0,NULL);
    assert(mapping);
    BYTE *game=MapViewOfFile(mapping,FILE_MAP_READ,0,0,0);
    assert(game);
    /* Map, don't start the executable. The disk image has different bytes here. */
    assert(!memcmp(game+0x63d8500,"\x48\x89\x6c\x24\x18\x56\x48\x83\xec\x20",10));
    assert(!memcmp(game+0xd88cd5,"\x0f\x28\xc6\xe8\x53\x48\xc0\xff\x0f\x28\xf0",11));
    assert(!memcmp(game+0x98d530,"\xe9\x0b\x1f\x03\x05",5));
    BYTE (*permission)(Controller *,void *)=(void *)(game+0x63d8500);
    float (*death_round)(float)=(void *)(game+0x98d530);
    assert(death_round(0)==0 && death_round(0.125f)==1 && death_round(2.5f)==3);
    assert(death_round(15)==15 && death_round(30.5f)==31 && death_round(86400)==86400);

    BYTE player[16],other[16];
    void *weak=player+8, *other_weak=other+8;
    Timer first[]={{&weak,0},{&other_weak,15}},second[]={{&weak,0}};
    Controller c={.first=first,.first_end=first+2,.second=second,.second_end=second+1};
    assert(permission(&c,player) && !permission(&c,other));
    first[0].remaining=2.5f;
    assert(!permission(&c,player));
    first[0].remaining=0;
    second[0].remaining=8;
    assert(!permission(&c,player));
    second[0].remaining=0;
    c.blocked=1;
    assert(!permission(&c,player));
    c.blocked=0;
    void *vtable[]={(void *)deny}, *policy=vtable, *policies[]={&policy};
    c.policies=policies; c.policies_end=policies+1;
    assert(!permission(&c,player));
    c.policies_end=policies;
    assert(permission(&c,player));
    man_down(game);
    UnmapViewOfFile(game);
    CloseHandle(mapping);
    CloseHandle(file);
    puts("PASS native death rounding, permission timer lists and vetoes, server/client ManDown readers");
    return 0;
}
