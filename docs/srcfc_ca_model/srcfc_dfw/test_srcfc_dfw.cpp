// test_srcfc_dfw.cpp  —  build: c++ -std=c++17 -O2 -Wall -Wextra -Werror -I <dir> test_srcfc_dfw.cpp
#include <cstdio>
#include <random>
#include <vector>
#include "srcfc_dfw.h"
using namespace srcfc_dfw;

static int g_checks = 0, g_fails = 0;
#define CHECK(c) do { ++g_checks; if (!(c)) { ++g_fails; std::fprintf(stderr, "FAIL %s:%d %s\n", __FILE__, __LINE__, #c); } } while (0)

static Params defaults() { Params p; p.enabled = true; return p; }
static const uint32_t kDio = 0;  // CBusy source of a DAT that came through the 3DIO (anything but kSrcCocL15)

static void test_level_of() {
    Params p;  // 40/64/128, unit 8
    CHECK(level_of(p, 319) == 0); CHECK(level_of(p, 320) == 1); CHECK(level_of(p, 511) == 1);
    CHECK(level_of(p, 512) == 2); CHECK(level_of(p, 1023) == 2); CHECK(level_of(p, 1024) == 3);
    for (uint32_t c = 0; c <= 4095; ++c) {  // same as (cnt >> 3) vs t1/t2/t3
        const uint32_t t = c >> 3;
        CHECK(level_of(p, c) == (t >= 128 ? 3u : t >= 64 ? 2u : t >= 40 ? 1u : 0u));
    }
}

static void test_dio() {
    Params p; DioMonitor d;
    d.on_read_dat(); CHECK(d.owed_beats() == 0);
    d.on_read_req(p, 1); d.on_read_req(p, 8); CHECK(d.owed_beats() == 9);   // 64 B and 512 B reads
    for (int i = 0; i < 9; ++i) d.on_read_dat();
    CHECK(d.owed_beats() == 0);
    d.on_read_req(p, 4000); d.on_read_req(p, 200); CHECK(d.owed_beats() == 4095); CHECK(d.level(p) == 3);
}

static void test_read_beats_512() {
    DfwCore<8> c; c.reset(defaults());
    CHECK(c.read_kind(0) == Kind::DioRead);                       // marks reset to "3DIO"
    for (int i = 0; i < 3; ++i) { CHECK(c.can_issue_read(0, 8)); c.on_issue_read(0, 8); }
    CHECK(c.rd_inflight(0) == 24); CHECK(c.rd_pool_used() == 0);  // P = 24 beats = 3 x 512 B
    CHECK(c.can_issue_read(0, 8)); c.on_issue_read(0, 8); CHECK(c.rd_pool_used() == 8);
    for (int i = 0; i < 23; ++i) { CHECK(c.can_issue_read(0, 8)); c.on_issue_read(0, 8); }
    CHECK(c.rd_pool_used() == 192); CHECK(!c.can_issue_read(0, 8)); CHECK(!c.can_issue_read(0, 1));
    for (int i = 0; i < 3; ++i) c.on_issue_read(1, 8);            // other link: private still OK
    CHECK(c.can_issue_read(1, 1) == false);                       // 25th beat would borrow; pool is full
    c.on_read_done(0, Kind::DioRead, 8); CHECK(c.rd_pool_used() == 184);
    CHECK(c.invariant_ok());
}

static void test_read_beats_64_and_straddle() {
    DfwCore<8> c; c.reset(defaults());
    for (int i = 0; i < 24; ++i) { CHECK(c.can_issue_read(2, 1)); c.on_issue_read(2, 1); }
    CHECK(c.rd_pool_used() == 0);                                 // 24 x 64 B fit in P
    c.reset(defaults());
    c.on_issue_read(3, 8); c.on_issue_read(3, 8); c.on_issue_read(3, 1);   // 17 beats
    CHECK(c.can_issue_read(3, 8));                                // 17 + 8 = 25 > P: takes 1 beat from the pool
    c.on_issue_read(3, 8); CHECK(c.rd_pool_used() == 1); CHECK(c.invariant_ok());
    c.on_read_done(3, Kind::DioRead, 8); CHECK(c.rd_pool_used() == 0); CHECK(c.rd_inflight(3) == 17);
}

static void test_hold_gate() {
    DfwCore<8> c; c.reset(defaults());
    for (int i = 0; i < 3; ++i) c.on_issue_read(0, 8);
    c.on_read_beat(0, 1, kDio);
    CHECK(c.can_issue_read(0, 8));                                // not visible before end_cycle
    Latch l = c.end_cycle(); CHECK(l.busy); CHECK(l.loads == 1); CHECK(c.hold(0) == 4);
    CHECK(!c.can_issue_read(0, 8));                               // borrow blocked
    c.on_read_done(0, Kind::DioRead, 8); CHECK(c.can_issue_read(0, 8));  // private room is never gated
    int open_at = -1;
    for (int i = 0; i < 400 && open_at < 0; ++i) { c.begin_cycle(); if (c.gate_open(0)) open_at = i; }
    CHECK(open_at == 191);                                        // 4 strobes x 48 cycles
}

static void test_coc_beats_do_not_gate() {
    DfwCore<8> c; c.reset(defaults());
    c.on_read_beat(0, 3, kSrcCocL15); c.end_cycle();
    CHECK(c.hold(0) == 0); CHECK(c.mark(0));                      // marks the group, never loads hold
}

static void test_mark_classes() {
    DfwCore<8> c; c.reset(defaults());
    CHECK(c.on_read_beat(4, 0, kSrcCocL15)); CHECK(!c.on_read_beat(4, 0, kSrcCocL15));  // flip once
    CHECK(c.read_kind(4) == Kind::L15Read); CHECK(c.read_kind(5) == Kind::DioRead);
    CHECK(c.on_read_beat(4, 0, kDio)); CHECK(c.read_kind(4) == Kind::DioRead);         // back to 3DIO
    Params r = defaults(); r.mark_reset_l15 = true; c.reset(r);
    CHECK(c.read_kind(0) == Kind::L15Read);
    Params off = defaults(); off.lwin = 0; c.reset(off);
    c.on_read_beat(4, 0, kSrcCocL15); CHECK(c.read_kind(4) == Kind::DioRead);           // no L1.5 class
}

static void test_l15_window_and_pool() {
    DfwCore<8> c; c.reset(defaults());
    c.on_read_beat(0, 0, kSrcCocL15); c.on_read_beat(1, 0, kSrcCocL15);
    CHECK(c.weight(Kind::L15Read, 1) == 3); CHECK(c.weight(Kind::L15Read, 8) == 8);
    for (int i = 0; i < 11; ++i) { CHECK(c.can_issue_read(0, 1)); CHECK(c.on_issue_read(0, 1) == Kind::L15Read); }
    CHECK(c.l15_inflight(0) == 33); CHECK(c.l15_pool_used() == 1); // 11th read: 30 < 32 admits, overshoots by 1
    for (int i = 0; i < 11; ++i) { CHECK(c.can_issue_read(0, 1)); c.on_issue_read(0, 1); }
    CHECK(c.l15_pool_used() == 34); CHECK(!c.can_issue_read(0, 1)); // 34 + 3 > 36
    CHECK(c.l15_inflight(0) == 66);                                // > 63: the group counter needs 7 bits
    CHECK(c.can_issue_read(1, 1));                                 // group 1 below lwin
    CHECK(c.rd_inflight(0) == 0);                                  // L1.5 reads never touch the 3DIO window
    for (int i = 0; i < 4; ++i) { CHECK(c.can_issue_read(1, 8)); c.on_issue_read(1, 8); }
    CHECK(c.l15_inflight(1) == 32); CHECK(!c.can_issue_read(1, 8)); // pool 34 + 8 > 36
    CHECK(c.invariant_ok());
    Params np = defaults(); np.lpool = 0; c.reset(np); c.on_read_beat(0, 0, kSrcCocL15);
    for (int i = 0; i < 4; ++i) c.on_issue_read(0, 8);
    CHECK(!c.can_issue_read(0, 1));                                // lpool 0: no borrow
}

static void test_release_uses_issue_class() {
    DfwCore<8> c; c.reset(defaults());
    const Kind k1 = c.on_issue_read(0, 8);                         // issued as 3DIO
    c.on_read_beat(0, 0, kSrcCocL15);                              // its DAT says L1.5 hit: mark flips
    const Kind k2 = c.on_issue_read(0, 8);                         // next read: L1.5
    CHECK(k1 == Kind::DioRead); CHECK(k2 == Kind::L15Read);
    c.on_read_done(0, k1, 8); CHECK(c.rd_inflight(0) == 0); CHECK(c.l15_inflight(0) == 8);
    c.on_read_done(0, k2, 8); CHECK(c.l15_inflight(0) == 0); CHECK(c.invariant_ok());
}

static void test_write_window_and_borrow() {
    DfwCore<8> c; c.reset(defaults());
    for (int i = 0; i < 4; ++i) { CHECK(c.can_issue_write(0, 8)); c.on_issue_write(0, 8); }
    CHECK(c.wr_inflight(0) == 32); CHECK(c.wr_unsent() == 32);
    CHECK(c.can_issue_write(0, 8));                                // wq 32 <= 64 and total 40 <= 384
    for (int i = 0; i < 4; ++i) c.on_issue_write(0, 8);
    CHECK(c.wr_unsent() == 64); CHECK(c.can_issue_write(0, 8));    // wq == wbusy still borrows
    c.on_issue_write(0, 8); CHECK(c.wr_unsent() == 72);
    CHECK(!c.can_issue_write(0, 8));                               // wq 72 > 64
    CHECK(c.can_issue_write(1, 8));                                // private room on another link
    for (int i = 0; i < 8; ++i) c.on_write_beat_sent();
    CHECK(c.can_issue_write(0, 8));
    c.reset(defaults());
    for (uint32_t l = 0; l < 8; ++l) for (int i = 0; i < 6; ++i) c.on_issue_write(l, 8);  // 384 beats
    for (int i = 0; i < 400; ++i) c.on_write_beat_sent();
    CHECK(c.wr_total() == 384); CHECK(!c.can_issue_write(0, 1));   // total cap
    c.on_write_done(3, 8); CHECK(c.wr_total() == 376); CHECK(c.can_issue_write(0, 8));
    CHECK(c.invariant_ok());
    Params nb = defaults(); nb.wtot = 0; c.reset(nb);
    for (int i = 0; i < 4; ++i) c.on_issue_write(0, 8);
    CHECK(!c.can_issue_write(0, 1));                               // wtot 0: no borrow at all
    Params db = defaults(); db.wq_at_dbid = true; c.reset(db);
    for (int i = 0; i < 9; ++i) c.on_issue_write(0, 8);
    CHECK(c.wr_unsent() == 0); CHECK(c.can_issue_write(0, 8));     // waiting for DBID is not "unsent"
    for (int i = 0; i < 9; ++i) c.on_write_dbid(8);
    CHECK(c.wr_unsent() == 72); CHECK(!c.can_issue_write(0, 8));
    c.reset(defaults()); c.on_write_dbid(8); CHECK(c.wr_unsent() == 0);  // ignored unless wq_at_dbid
}

static void test_txn_table() {
    TxnTable t;
    t.add(7, 5, Kind::L15Read, 8); t.add(9, 2, Kind::Write, 8);
    for (int i = 0; i < 7; ++i) { auto b = t.on_read_beat(7); CHECK(b.tracked); CHECK(!b.last); CHECK(b.e.link == 5); }
    auto b = t.on_read_beat(7); CHECK(b.last); CHECK(b.e.kind == Kind::L15Read); CHECK(b.e.beats == 8);
    CHECK(!t.on_read_beat(9).tracked);                             // a write's id is not a read
    TxnTable::Entry e; CHECK(t.on_write_comp(9, e)); CHECK(e.link == 2); CHECK(!t.on_write_comp(9, e));
    CHECK(t.size() == 0);
}

static void test_random_invariant() {
    Params p = defaults(); p.hold_div = 1;
    DfwCore<8> c; c.reset(p);
    std::mt19937 rng(0x5EED1234u);
    struct Out { uint32_t link; Kind kind; uint32_t beats; };
    std::vector<Out> rd, wr;
    uint64_t borrows = 0, l15 = 0;
    for (int step = 0; step < 20000; ++step) {
        c.begin_cycle();
        for (int k = 0; k < 3; ++k) {
            const uint32_t L = rng() % 8, beats = (rng() % 3 == 0) ? 1 : 8;
            if (rng() % 2) {
                if (c.can_issue_read(L, beats)) {
                    if (c.read_kind(L) == Kind::DioRead && c.rd_inflight(L) + beats > p.priv) ++borrows;
                    const Kind kd = c.on_issue_read(L, beats);
                    if (kd == Kind::L15Read) ++l15;
                    rd.push_back({L, kd, beats});
                }
            } else if (c.can_issue_write(L, beats)) {
                c.on_issue_write(L, beats); wr.push_back({L, Kind::Write, beats});
            }
        }
        for (int k = 0; k < 3; ++k) {
            const uint32_t L = rng() % 8;
            c.on_read_beat(L, rng() % 4, rng() % 3 == 0 ? kSrcCocL15 : kDio);
            c.on_write_beat_sent();
            if (!rd.empty() && rng() % 2) {
                const size_t i = rng() % rd.size();
                c.on_read_done(rd[i].link, rd[i].kind, rd[i].beats); rd.erase(rd.begin() + long(i));
            }
            if (!wr.empty() && rng() % 2) {
                const size_t i = rng() % wr.size();
                c.on_write_done(wr[i].link, wr[i].beats); wr.erase(wr.begin() + long(i));
            }
        }
        c.end_cycle();
        CHECK(c.invariant_ok());
    }
    for (auto& o : rd) c.on_read_done(o.link, o.kind, o.beats);
    for (auto& o : wr) c.on_write_done(o.link, o.beats);
    CHECK(c.invariant_ok()); CHECK(c.rd_pool_used() == 0); CHECK(c.l15_pool_used() == 0); CHECK(c.wr_total() == 0);
    for (uint32_t L = 0; L < 8; ++L) CHECK(c.rd_inflight(L) == 0 && c.l15_inflight(L) == 0 && c.wr_inflight(L) == 0);
    CHECK(borrows > 0); CHECK(l15 > 0);
}

int main() {
    test_level_of(); test_dio(); test_read_beats_512(); test_read_beats_64_and_straddle(); test_hold_gate();
    test_coc_beats_do_not_gate(); test_mark_classes(); test_l15_window_and_pool(); test_release_uses_issue_class();
    test_write_window_and_borrow(); test_txn_table(); test_random_invariant();
    if (g_fails) { std::fprintf(stderr, "%d of %d check(s) failed\n", g_fails, g_checks); return 1; }
    std::printf("ok (%d checks)\n", g_checks);
    return 0;
}
