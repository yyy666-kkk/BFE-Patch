/* gcc -O2 -Iproxy proxy/tests/motion_log_sampling.c proxy/repair.S -o motion_log_sampling.exe
   Run with the RVA-mapped mod-analysis.bin used by gameplay_frames. */
#include "proxy.c"
#include <assert.h>

enum { GATE = 0x1347c9, SAMPLE = 0x1347fa, SKIP = 0x13490c, IMAGE_SIZE = SKIP + 16 };
typedef int (*SampleGate)(uint64_t tick, unsigned bot);

static void read_at(FILE *f, long offset, void *out, size_t size) {
  assert(fseek(f, offset, SEEK_SET) == 0 && fread(out, 1, size, f) == size);
}

static void check_phases(SampleGate gate, unsigned period) {
  const uint64_t starts[] = {0, 0xffffffffULL - 12, UINT64_MAX - 240};
  for (size_t k = 0; k < sizeof(starts) / sizeof(*starts); ++k) {
    for (unsigned bot = 0; bot < 256; ++bot) {
      for (unsigned phase = 0; phase < period; ++phase) {
        unsigned seen = 0;
        for (unsigned offset = 0; offset < period; ++offset) {
          uint64_t tick = starts[k] + phase + offset;
          unsigned sample = gate(tick, bot);
          assert(sample == (tick % period == bot % period));
          seen += sample;
        }
        assert(seen == 1);
      }
    }
  }
}

/* Time UCRT formatting with the real two format strings. The native producer
   also reads positions, formats a timestamp and enqueues each line. */
static double bench(SampleGate gate, const char *motion, const char *weapon, unsigned *lines) {
  char row[512];
  unsigned count = 0;
  LARGE_INTEGER begin, end, hz;
  QueryPerformanceFrequency(&hz);
  QueryPerformanceCounter(&begin);
  for (uint64_t tick = 0; tick < 3600; ++tick) {
    for (unsigned bot = 0; bot < 128; ++bot) {
      if (!gate(tick, bot)) continue;
      int n = snprintf(row, sizeof(row), motion, bot, (void *)(uintptr_t)(0x10000u + bot),
                       1u, 88.5, 1.0 / 30, 0.5, 2.0, 1u, 81.25, 12.5, -23.75);
      assert(n > 0 && (size_t)n < sizeof(row));
      n = snprintf(row, sizeof(row), weapon, bot, 30, 120, 0u, 0u, 0u, 0.25, 0.5, -0.75);
      assert(n > 0 && (size_t)n < sizeof(row));
      count += 2;
    }
  }
  QueryPerformanceCounter(&end);
  *lines = count;
  return (end.QuadPart - begin.QuadPart) * 1000.0 / hz.QuadPart;
}

int main(int argc, char **argv) {
  assert(argc == 2);
  FILE *f = fopen(argv[1], "rb");
  assert(f);
  BYTE *mod = VirtualAlloc(NULL, IMAGE_SIZE, MEM_RESERVE | MEM_COMMIT, PAGE_EXECUTE_READWRITE);
  assert(mod);
  BYTE original[SAMPLE - GATE];
  read_at(f, GATE, original, sizeof(original));
  char motion[192], weapon[192];
  read_at(f, 0x26f610, motion, sizeof(motion));
  read_at(f, 0x26f690, weapon, sizeof(weapon));
  assert(memchr(motion, 0, sizeof(motion)) && !strncmp(motion, "bots_motion ", 12));
  assert(memchr(weapon, 0, sizeof(weapon)) && !strncmp(weapon, "bots_weapon ", 12));
  fclose(f);

  memcpy(mod + GATE - 6, "\x56\x89\xd6\x41\x89\xd0", 6); /* save RSI, ESI = R8D = bot */
  memcpy(mod + GATE, original, sizeof(original));
  memcpy(mod + SAMPLE, "\xb8\x01\0\0\0\x5e\xc3", 7);
  memcpy(mod + SKIP, "\x31\xc0\x5e\xc3", 4);
  assert(FlushInstructionCache(GetCurrentProcess(), mod, IMAGE_SIZE));
  SampleGate gate = (SampleGate)(mod + GATE - 6);

  WCHAR tmp[MAX_PATH];
  assert(GetTempPathW(MAX_PATH, tmp) && GetTempFileNameW(tmp, L"bms", 0, g_tweakpath));
  assert(WritePrivateProfileStringW(L"performance", L"sample_bot_motion_logs", L"0", g_tweakpath));
  configure_motion_log_sampling((HMODULE)mod, IMAGE_SIZE);
  assert(!memcmp(mod + GATE, original, sizeof(original)));
  check_phases(gate, 30);
  unsigned before, after;
  double base_ms = bench(gate, motion, weapon, &before);
  assert(WritePrivateProfileStringW(L"performance", L"sample_bot_motion_logs", NULL, g_tweakpath));
  mod[SAMPLE - 1] ^= 1; /* unexpected branch target must leave every byte alone */
  configure_motion_log_sampling((HMODULE)mod, IMAGE_SIZE);
  assert(!memcmp(mod + GATE, original, sizeof(original) - 1));
  assert(mod[SAMPLE - 1] == (original[sizeof(original) - 1] ^ 1));
  mod[SAMPLE - 1] ^= 1;
  configure_motion_log_sampling((HMODULE)mod, IMAGE_SIZE);
  check_phases(gate, 120);
  double sample_ms = bench(gate, motion, weapon, &after);
  assert(before == 30720 && after == 7680);
  printf("128 bots, 3600 ticks, UCRT formatting: %u lines %.2f ms -> %u lines %.2f ms\n",
         before, base_ms, after, sample_ms);
  assert(DeleteFileW(g_tweakpath));
  assert(VirtualFree(mod, 0, MEM_RELEASE));
  puts("PASS default, opt-out, EXPECT guard and every active slot at every window phase");
  return 0;
}
