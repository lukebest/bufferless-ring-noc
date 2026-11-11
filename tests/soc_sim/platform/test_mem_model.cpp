// clang++ -std=c++17 -O2 -Wall -Wextra -Werror -I tests/soc_sim/platform \
//     tests/soc_sim/platform/test_mem_model.cpp -o /tmp/test_mem && /tmp/test_mem
#include "MemModel.h"
#include <cmath>
#include <cstdio>

namespace {

int g_fails = 0;

#define CHECK(cond) \
    do { \
        if (!(cond)) { \
            std::fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); \
            ++g_fails; \
        } \
    } while (0)

bool near(double a, double b) { return std::fabs(a - b) < 1e-9; }

using soc_sim::HbmServer;
using soc_sim::MemParams;
using soc_sim::mem_read_ready;
using soc_sim::mem_write_gate;
using soc_sim::sector_round;

MemParams params(uint32_t mode) {
    MemParams p;
    p.l2_mode = mode;
    p.l2_hit_ns = 20;
    p.hbm_lat_ns = 100;
    p.hbm_bw = 128;  // 512 B = 4 ns, 128 B = 1 ns
    p.sector_bytes = 128;
    return p;
}

void test_sector_round() {
    const MemParams p = params(2);
    CHECK(sector_round(p, 64) == 128);
    CHECK(sector_round(p, 128) == 128);
    CHECK(sector_round(p, 129) == 256);
    CHECK(sector_round(p, 512) == 512);
}

void test_hit() {
    const MemParams p = params(1);
    HbmServer h;
    CHECK(near(mem_read_ready(p, h, 512, 10), 30));
    CHECK(near(mem_write_gate(p, h, 64, 10), 0));  // hits never touch HBM
    CHECK(h.rd_bytes == 0 && h.wr_bytes == 0);
}

void test_miss_read_fifo() {
    const MemParams p = params(2);
    HbmServer h;
    // Slot starts after the lookup: 30 + 4 = 34, data 100 ns later.
    CHECK(near(mem_read_ready(p, h, 512, 10), 134));
    // Same arrival: queued behind the first slot.
    CHECK(near(mem_read_ready(p, h, 512, 10), 138));
    // A 64 B read fills one whole sector (1 ns).
    CHECK(near(mem_read_ready(p, h, 64, 10), 139));
    CHECK(h.rd_bytes == 512 + 512 + 128);
    CHECK(h.wr_bytes == 0);
    // Server idle again later: no queueing.
    CHECK(near(mem_read_ready(p, h, 512, 1000), 1124));
    CHECK(near(h.busy_ns, 4 + 4 + 1 + 4));
}

void test_miss_clean_write() {
    MemParams p = params(2);
    HbmServer h;
    CHECK(near(mem_write_gate(p, h, 512, 0), 0));  // full sectors: no fill, clean victim
    CHECK(near(mem_write_gate(p, h, 128, 0), 0));
    CHECK(near(mem_write_gate(p, h, 64, 0), 20 + 1 + 100));  // partial: fill read of one sector
    CHECK(h.rd_bytes == 128 && h.wr_bytes == 0);
    p.partial_fill = false;
    HbmServer h2;
    CHECK(near(mem_write_gate(p, h2, 64, 0), 0));
    CHECK(h2.rd_bytes == 0);
}

void test_miss_dirty() {
    const MemParams p = params(3);
    HbmServer h;
    // Victim write-back of the same size frees the line when its slot ends.
    CHECK(near(mem_write_gate(p, h, 512, 0), 24));
    CHECK(near(mem_write_gate(p, h, 512, 0), 28));
    CHECK(h.wr_bytes == 1024 && h.rd_bytes == 0);
    // A dirty read miss: fill read then victim write; data waits only for the read.
    HbmServer r;
    CHECK(near(mem_read_ready(p, r, 512, 0), 124));
    CHECK(r.rd_bytes == 512 && r.wr_bytes == 512);
    CHECK(near(r.free_ns, 28));
    // Partial dirty write: fill and victim both gate the Comp.
    HbmServer w;
    CHECK(near(mem_write_gate(p, w, 64, 0), 121));
    CHECK(w.rd_bytes == 128 && w.wr_bytes == 64);
}

void test_off() {
    const MemParams p = params(0);
    HbmServer h;
    CHECK(near(mem_write_gate(p, h, 64, 5), 0));
    CHECK(h.rd_bytes == 0);
}

}  // namespace

int main() {
    test_sector_round();
    test_hit();
    test_miss_read_fifo();
    test_miss_clean_write();
    test_miss_dirty();
    test_off();
    if (g_fails) {
        std::fprintf(stderr, "%d failure(s)\n", g_fails);
        return 1;
    }
    std::printf("ok\n");
    return 0;
}
