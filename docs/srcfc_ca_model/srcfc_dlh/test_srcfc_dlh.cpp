#include "srcfc_dlh.h"

#include <array>
#include <cassert>
#include <cstdint>
#include <iostream>

using namespace srcfc_dlh;

static Params make_test_params() {
    Params p;
    p.enabled = true;
    p.sanitize();
    return p;
}

// T1: enabled=false must be a complete no-op / unconditional pass.
static void test_t1_disabled_bypass() {
    Params p;
    p.enabled = false;
    p.sanitize();

    DioBridgeCtrl dio;
    dio.reset(p);
    dio.on_read_req_down(64, 1);
    dio.tick_bridge(100, 100, 100, 100);
    assert(dio.sb_rd() == 0);
    assert(dio.sb_wr() == 0);
    assert(dio.fuse_read_dat_cbusy(0x2u, 100, 100) == 0x2u);
    assert(dio.fuse_write_rsp_cbusy(0x5u, 100, 100) == 0x5u);

    uint64_t out_id = 0;
    assert(dio.enqueue_dbid_rsp(0, 1, 1, 777));
    assert(dio.try_pop_dbid_grant(100, out_id) && out_id == 777);

    RnHybridCtrl<8> rn;
    rn.reset(p);
    for (int i = 0; i < 1000; ++i) {
        const Domain d = rn.classify(false, 0, true);
        assert(rn.can_issue(false, 0, d, 8, true));
        rn.on_issue(static_cast<uint32_t>(i), false, 0, d, 8, true);
    }
    assert(rn.active_txn_count() == 0);
    assert(rn.check_invariants() == 0);

    HirdRingGuard<64> hird;
    hird.reset(p);
    for (int i = 0; i < 200; ++i) {
        hird.on_inject_cycle(0, 0, true, false, false);
    }
    assert(!hird.should_throttle(1, 0));

    TransferSlotReservation xfer;
    xfer.reset(p);
    xfer.on_eject_fail(99, 100);
    assert(!xfer.is_reserved());
    assert(xfer.can_accept_eject(100, 1));
}

// T2: Feedforward Read-DAT EWMA triggers early warning even when RX DAT FIFO is empty,
// and sideband delay line preserves exact cycle latency.
static void test_t2_feedforward_ewma_and_sideband_delay() {
    Params p = make_test_params();
    p.ewma_shift = 4;                  // 16-cycle EWMA
    p.link_bw_beats_per_cyc_q8 = 512;  // 2.0 beats/cycle
    p.ff_healthy_pct = 50;
    p.ff_warn_pct = 95;
    p.ff_crit_pct = 110;
    p.sideband_delay_cycles = 4;
    p.sanitize();

    DioBridgeCtrl dio;
    dio.reset(p);

    // Inject 4 beats/cycle (200% of link BW) with rx_dat_occ == 0 throughout.
    int first_warn_tick = -1;
    for (int t = 0; t < 40; ++t) {
        dio.on_read_req_down(4, 0);
        dio.tick_bridge(0, 24, 0, 24);
        if (dio.sb_rd() >= 2 && first_warn_tick < 0) {
            first_warn_tick = t;
        }
    }
    assert(first_warn_tick >= 4);
    assert(dio.sb_rd() == 3);

    // Verify exact 4-cycle delay line on step transition.
    dio.reset(p);
    p.ewma_shift = 1;  // fast EWMA (2 cycles)
    p.sideband_delay_cycles = 4;
    p.sanitize();
    dio.reset(p);
    // Cycle 0: inject huge burst so sb_rd_raw becomes 3 immediately on cycle 0.
    dio.on_read_req_down(16, 0);
    dio.tick_bridge(0, 24, 0, 24);
    assert(dio.sb_rd() == 0);  // delay 0
    for (int c = 1; c <= 3; ++c) {
        dio.tick_bridge(0, 24, 0, 24);
        assert(dio.sb_rd() == 0);  // cycles 1,2,3 still 0
    }
    dio.tick_bridge(0, 24, 0, 24);
    assert(dio.sb_rd() == 3);  // cycle 4 observes cycle 0's level
}

// T3: Token bucket AIMD shift math, floor/max clamp, and bucket_cap >= max_req_beats sanitization.
static void test_t3_token_bucket_aimd_and_sanitize() {
    Params p = make_test_params();
    p.max_req_beats = 8;
    p.bucket_cap_beats = 2;  // deliberately smaller than max_req_beats
    p.rate_init_q8 = 512;
    p.rate_max_q8 = 512;
    p.rate_min_q8 = 32;
    p.aimd_interval = 4;
    p.mul_hard_shift = 2;  // x3/4
    p.add_fast_q8 = 32;
    p.sanitize();
    assert(p.bucket_cap_beats >= 8);

    RnHybridCtrl<8> rn;
    rn.reset(p);

    std::array<uint8_t, 8> sb_rd{};
    std::array<uint8_t, 8> sb_wr{};
    sb_rd[0] = 3;  // hard cut

    for (int i = 0; i < 4; ++i) rn.tick_rn(sb_rd, sb_wr);
    assert(rn.rd_rate_q8(0) == 384);  // 512 - 512/4 = 384
    assert(rn.wr_rate_q8(0) == 512);  // WR bucket untouched

    // Hammer with sb_rd[0] = 3 until hitting floor rate_min_q8
    for (int i = 0; i < 200; ++i) rn.tick_rn(sb_rd, sb_wr);
    assert(rn.rd_rate_q8(0) == p.rate_min_q8);

    // Recover with sb_rd[0] = 0
    sb_rd[0] = 0;
    for (int i = 0; i < 4; ++i) rn.tick_rn(sb_rd, sb_wr);
    assert(rn.rd_rate_q8(0) == p.rate_min_q8 + p.add_fast_q8);
}

// T4: CBusy[2:0] packing, 3DIO fusion, and Ring CBusy[2] bit preservation.
static void test_t4_cbusy_pack_fuse_and_ring_merge() {
    const uint8_t mem_cb = cbusy_pack(1, true);  // 0b101 = 5
    assert(cbusy_level(mem_cb) == 1);
    assert(cbusy_multi(mem_cb) == true);

    // 3DIO has level 2, multi false -> fused must be level 2, multi true (0b110 = 6)
    const uint32_t fused = cbusy_fuse(mem_cb, 2, false);
    assert(cbusy_level(fused) == 2);
    assert(cbusy_multi(fused) == true);

    // Ring eject CBusy = 1 (lower than fused level 2) -> stays 2 and keeps multi bit!
    const uint32_t ring_merged_lo = cbusy_ring_merge(fused, 1);
    assert(cbusy_level(ring_merged_lo) == 2);
    assert(cbusy_multi(ring_merged_lo) == true);

    // Ring eject CBusy = 3 (higher than fused level 2) -> rises to 3 and MUST STILL KEEP multi bit!
    const uint32_t ring_merged_hi = cbusy_ring_merge(fused, 3);
    assert(cbusy_level(ring_merged_hi) == 3);
    assert(cbusy_multi(ring_merged_hi) == true);
}

// T5: 4-domain outer window isolation, multi-RN gating on shrink, hold at lv2, linear grow at lv0/1.
static void test_t5_outer_window_domain_isolation() {
    Params p = make_test_params();
    p.inner_loop_en = false;
    p.cbusy_sample_window = 8;
    p.win_init = {32, 64, 32, 64};
    p.win_min = {16, 16, 16, 16};
    p.win_max = {64, 192, 64, 192};
    p.win_shrink_shift = 2;  // -25%
    p.win_step_up = 4;
    p.sanitize();

    RnHybridCtrl<8> rn;
    rn.reset(p);

    // Case A: HBM_RD sees lv3 WITHOUT multi_rn -> must NOT shrink (single-RN protection).
    uint32_t txn = 1;
    for (int i = 0; i < 8; ++i) {
        const Domain d = rn.classify(false, 0, true);
        assert(d == Domain::HBM_RD);
        rn.on_issue(txn, false, 0, d, 4, true);
        for (int b = 0; b < 4; ++b) rn.on_read_dat_beat(txn, cbusy_pack(3, false));
        ++txn;
    }
    assert(rn.win_limit(Domain::HBM_RD) == 64);
    assert(rn.win_shrink_cnt(Domain::HBM_RD) == 0);

    // Case B: HBM_RD sees lv3 WITH multi_rn -> shrinks 64 -> 48, while L2_RD stays 32!
    for (int i = 0; i < 8; ++i) {
        rn.on_issue(txn, false, 0, Domain::HBM_RD, 4, true);
        for (int b = 0; b < 4; ++b) rn.on_read_dat_beat(txn, cbusy_pack(3, true));
        ++txn;
    }
    assert(rn.win_limit(Domain::HBM_RD) == 48);
    assert(rn.win_shrink_cnt(Domain::HBM_RD) == 1);
    assert(rn.win_limit(Domain::L2_RD) == 32);

    // Case C: L2_RD sees lv2 -> holds at 32.
    for (int i = 0; i < 8; ++i) {
        rn.on_issue(txn, false, 0, Domain::L2_RD, 4, true);
        for (int b = 0; b < 4; ++b) rn.on_read_dat_beat(txn, cbusy_pack(2, true));
        ++txn;
    }
    assert(rn.win_limit(Domain::L2_RD) == 32);

    // Case D: HBM_RD sees lv0/1 -> grows linearly 48 -> 52.
    for (int i = 0; i < 8; ++i) {
        rn.on_issue(txn, false, 0, Domain::HBM_RD, 4, true);
        for (int b = 0; b < 4; ++b) rn.on_read_dat_beat(txn, cbusy_pack(1, true));
        ++txn;
    }
    assert(rn.win_limit(Domain::HBM_RD) == 52);
    assert(rn.check_invariants() == 0);
}

// T6: Multi-beat read tracks worst CBusy across beats and releases only on final beat.
static void test_t6_multi_beat_read_worst_cbusy() {
    Params p = make_test_params();
    p.inner_loop_en = false;
    p.cbusy_sample_window = 1;
    p.win_init[1] = 64;
    p.sanitize();

    RnHybridCtrl<8> rn;
    rn.reset(p);

    rn.on_issue(10, false, 2, Domain::HBM_RD, 4, true);
    assert(rn.inflight_beats(Domain::HBM_RD) == 4);

    // Beat 1: lv0, Beat 2: lv3+multi, Beat 3: lv0 -> still inflight
    rn.on_read_dat_beat(10, cbusy_pack(0, false));
    rn.on_read_dat_beat(10, cbusy_pack(3, true));
    rn.on_read_dat_beat(10, cbusy_pack(0, false));
    assert(rn.inflight_beats(Domain::HBM_RD) == 4);
    assert(rn.active_txn_count() == 1);

    // Beat 4: lv0 -> completes with worst_cbusy = lv3+multi -> shrinks window 64 -> 48
    rn.on_read_dat_beat(10, cbusy_pack(0, false));
    assert(rn.inflight_beats(Domain::HBM_RD) == 0);
    assert(rn.active_txn_count() == 0);
    assert(rn.win_limit(Domain::HBM_RD) == 48);
    assert(rn.check_invariants() == 0);
}

// T7: Write lifecycle for separate DBIDResp+Comp AND combined CompDBIDResp.
static void test_t7_write_lifecycle_separate_and_combined() {
    Params p = make_test_params();
    p.inner_loop_en = false;
    p.sanitize();

    RnHybridCtrl<8> rn;
    rn.reset(p);

    // Subcase A: Separate DBIDResp -> 4 beats NCBWrData -> Comp
    rn.on_issue(101, true, 0, Domain::L2_WR, 4, true);
    assert(rn.inflight_beats(Domain::L2_WR) == 4);
    rn.on_write_rsp(101, /*is_comp=*/false, /*is_dbid=*/true, cbusy_pack(1, false));
    assert(rn.inflight_beats(Domain::L2_WR) == 4);
    for (int b = 0; b < 4; ++b) rn.on_write_dat_beat_sent(101);
    assert(rn.inflight_beats(Domain::L2_WR) == 4);  // waiting for Comp
    rn.on_write_rsp(101, /*is_comp=*/true, /*is_dbid=*/false, cbusy_pack(1, false));
    assert(rn.inflight_beats(Domain::L2_WR) == 0);

    // Subcase B: Combined CompDBIDResp BEFORE NCBWrData beats finish!
    rn.on_issue(102, true, 0, Domain::HBM_WR, 4, true);
    assert(rn.inflight_beats(Domain::HBM_WR) == 4);
    rn.on_write_rsp(102, /*is_comp=*/true, /*is_dbid=*/true, cbusy_pack(2, true));
    // Must NOT release yet because 4 write data beats have not been sent!
    assert(rn.inflight_beats(Domain::HBM_WR) == 4);
    assert(rn.active_txn_count() == 1);
    for (int b = 0; b < 3; ++b) {
        rn.on_write_dat_beat_sent(102);
        assert(rn.inflight_beats(Domain::HBM_WR) == 4);
    }
    rn.on_write_dat_beat_sent(102);  // 4th beat completes transaction
    assert(rn.inflight_beats(Domain::HBM_WR) == 0);
    assert(rn.active_txn_count() == 0);
    assert(rn.check_invariants() == 0);
}

// T8: FeedbackPredict mode mid-flight predictor flip keeps window accounting invariant.
static void test_t8_feedback_predict_midflight_flip() {
    Params p = make_test_params();
    p.inner_loop_en = false;
    p.domain_mode = DomainMode::FeedbackPredict;
    p.predict_reset_hbm = false;
    p.sanitize();

    RnHybridCtrl<8> rn;
    rn.reset(p);

    // Issue txn 1 & txn 2 while predictor is L2_RD
    const Domain d1 = rn.classify(false, 0, false);
    const Domain d2 = rn.classify(false, 0, false);
    assert(d1 == Domain::L2_RD && d2 == Domain::L2_RD);
    rn.on_issue(1, false, 0, d1, 8, true);
    rn.on_issue(2, false, 0, d2, 8, true);
    assert(rn.inflight_beats(Domain::L2_RD) == 16);

    // Txn 1 returns with is_hbm_hint = true -> flips link 0 predictor to HBM_RD
    for (int b = 0; b < 8; ++b) rn.on_read_dat_beat(1, 0, /*is_hbm_hint=*/true);
    assert(rn.inflight_beats(Domain::L2_RD) == 8);
    assert(rn.inflight_beats(Domain::HBM_RD) == 0);

    // Txn 3 issues into HBM_RD while txn 2 (originally L2_RD) is still in flight
    const Domain d3 = rn.classify(false, 0, false);
    assert(d3 == Domain::HBM_RD);
    rn.on_issue(3, false, 0, d3, 8, true);
    assert(rn.inflight_beats(Domain::L2_RD) == 8);
    assert(rn.inflight_beats(Domain::HBM_RD) == 8);
    assert(rn.check_invariants() == 0);

    // Complete txn 2 & txn 3 -> both exit their original domains cleanly
    for (int b = 0; b < 8; ++b) rn.on_read_dat_beat(2, 0, /*is_hbm_hint=*/false);
    for (int b = 0; b < 8; ++b) rn.on_read_dat_beat(3, 0, /*is_hbm_hint=*/true);
    assert(rn.inflight_beats(Domain::L2_RD) == 0);
    assert(rn.inflight_beats(Domain::HBM_RD) == 0);
    assert(rn.check_invariants() == 0);
}

// T9: RetryAck refunds window beats immediately; AllowRetry=0 bypasses all admission blocks.
static void test_t9_retry_ack_and_allow_retry_zero() {
    Params p = make_test_params();
    p.win_init[0] = 16;
    p.win_min[0] = 16;
    p.bucket_cap_beats = 16;
    p.sanitize();

    RnHybridCtrl<8> rn;
    rn.reset(p);

    rn.on_issue(200, false, 0, Domain::L2_RD, 8, true);
    rn.on_issue(201, false, 0, Domain::L2_RD, 8, true);
    assert(rn.inflight_beats(Domain::L2_RD) == 16);
    assert(!rn.can_issue(false, 0, Domain::L2_RD, 8, true));
    assert(rn.block_reason(false, 0, Domain::L2_RD, 8, true) == 1);  // blocked by outer window

    // AllowRetry=0 (PCrdGrant reissue) MUST bypass both outer window and empty token bucket!
    assert(rn.can_issue(false, 0, Domain::L2_RD, 8, /*allow_retry=*/false));
    rn.on_issue(202, false, 0, Domain::L2_RD, 8, /*allow_retry=*/false);
    assert(rn.inflight_beats(Domain::L2_RD) == 16);  // AllowRetry=0 does not consume window

    // RetryAck on txn 201 refunds 8 beats immediately (window is no longer blocking)
    rn.on_retry_ack(201);
    assert(rn.inflight_beats(Domain::L2_RD) == 8);
    assert(rn.retry_ack_cnt() == 1);
    assert(rn.block_reason(false, 0, Domain::L2_RD, 8, true) == 2);  // only token bucket needs refill

    // Refill token bucket for 4 cycles (4 * 2.0 beats/cycle = 8 beats) -> can_issue becomes true
    std::array<uint8_t, 8> zero_sb{};
    for (int c = 0; c < 4; ++c) rn.tick_rn(zero_sb, zero_sb);
    assert(rn.can_issue(false, 0, Domain::L2_RD, 8, true));
    assert(rn.check_invariants() == 0);
}

// T10: DbidPacingValve gating, write DAT beat release, round-robin fairness, and anti-deadlock escape.
static void test_t10_dbid_pacing_valve() {
    Params p = make_test_params();
    p.tx_dat_safe_limit_beats = 8;
    p.default_wr_beats = 4;
    p.sanitize();

    DioBridgeCtrl dio;
    dio.reset(p);

    // RN 1 and RN 2 send 4-beat Write REQs
    dio.on_write_req_down(1, 10, 4);
    dio.on_write_req_down(1, 11, 4);
    dio.on_write_req_down(2, 20, 4);

    assert(dio.enqueue_dbid_rsp(1, 10, 1, 1001));
    assert(dio.enqueue_dbid_rsp(1, 11, 2, 1002));
    assert(dio.enqueue_dbid_rsp(2, 20, 3, 2001));

    uint64_t id = 0;
    // Grant 1: RN 1 txn 10 (pending 0 -> 4)
    assert(dio.try_pop_dbid_grant(/*tx_dat_occ=*/0, id) && id == 1001);
    assert(dio.pending_dbid_beats() == 4);

    // Grant 2: RR cursor is now 2, so RN 2 txn 20 wins ahead of RN 1 txn 11! (pending 4 -> 8)
    assert(dio.try_pop_dbid_grant(/*tx_dat_occ=*/0, id) && id == 2001);
    assert(dio.pending_dbid_beats() == 8);

    // Grant 3: blocked because pending(8) + 4 > limit(8)
    assert(!dio.try_pop_dbid_grant(/*tx_dat_occ=*/0, id));
    assert(dio.dbid_stalls() == 1);

    // Send 4 beats of NCBWrData -> pending drops 8 -> 4 -> Grant 3 succeeds
    for (int b = 0; b < 4; ++b) dio.on_write_dat_beat_sent();
    assert(dio.pending_dbid_beats() == 4);
    assert(dio.try_pop_dbid_grant(/*tx_dat_occ=*/0, id) && id == 1002);
    assert(dio.pending_dbid_beats() == 8);

    // Drain remaining 8 beats
    for (int b = 0; b < 8; ++b) dio.on_write_dat_beat_sent();
    assert(dio.pending_dbid_beats() == 0);

    // Anti-deadlock escape: an oversized 16-beat write (> safe limit 8) still grants when idle!
    dio.on_write_req_down(3, 30, 16);
    assert(dio.enqueue_dbid_rsp(3, 30, 4, 3001));
    assert(dio.try_pop_dbid_grant(/*tx_dat_occ=*/0, id) && id == 3001);
}

// T11: HiRD Injection Guarantee (ignores FC-blocked, triggers at threshold, RR across starving nodes).
static void test_t11_hird_injection_guarantee() {
    Params p = make_test_params();
    p.hird_inject_th = 4;
    p.sanitize();

    HirdRingGuard<64> hird;
    hird.reset(p);

    // FC-blocked cycles must NOT increment starvation counter
    for (int c = 0; c < 10; ++c) {
        hird.on_inject_cycle(2, 0, true, false, /*fc_blocked=*/true);
    }
    assert(hird.starving_mask(0) == 0);
    assert(!hird.should_throttle(5, 0));

    // 4 real ring-slot starvation cycles on node 2 and node 5
    for (int c = 0; c < 4; ++c) {
        hird.on_inject_cycle(2, 0, true, false, /*fc_blocked=*/false);
        hird.on_inject_cycle(5, 0, true, false, /*fc_blocked=*/false);
    }
    assert(hird.starving_mask(0) == ((1ull << 2) | (1ull << 5)));
    assert(hird.winner(0) == 2);
    assert(!hird.should_throttle(2, 0));  // winner node 2 allowed
    assert(hird.should_throttle(5, 0));   // peer starving node 5 throttled
    assert(hird.should_throttle(9, 0));   // non-starving node 9 throttled

    // Once node 2 succeeds in injecting, RR advances winner to node 5!
    hird.on_inject_cycle(2, 0, true, /*injected=*/true, false);
    assert(hird.winner(0) == 5);
    assert(!hird.should_throttle(5, 0));
    assert(hird.should_throttle(2, 0));

    // Node 5 injects -> mask becomes 0, normal injection resumes for all nodes
    hird.on_inject_cycle(5, 0, true, /*injected=*/true, false);
    assert(hird.starving_mask(0) == 0);
    assert(!hird.should_throttle(2, 0));
    assert(!hird.should_throttle(9, 0));
}

// T12: HiRD Transfer Guarantee (1-slot reservation protects last slot for bouncing flit).
static void test_t12_hird_transfer_reservation() {
    Params p = make_test_params();
    p.hird_transfer_th = 4;
    p.sanitize();

    TransferSlotReservation xfer;
    xfer.reset(p);

    // Below threshold: any flit can take the last slot
    xfer.on_eject_fail(500, 3);
    assert(!xfer.is_reserved());
    assert(xfer.can_accept_eject(999, /*free_slots=*/1));

    // At threshold: reserves for flit 500
    xfer.on_eject_fail(500, 4);
    assert(xfer.is_reserved());
    assert(xfer.reserved_flit_id() == 500);
    assert(!xfer.can_accept_eject(999, /*free_slots=*/1));  // other flit blocked on last slot
    assert(xfer.can_accept_eject(999, /*free_slots=*/2));   // other flit allowed if >= 2 slots free
    assert(xfer.can_accept_eject(500, /*free_slots=*/1));   // reserved flit admitted to last slot

    // Eject succeeds -> reservation released
    xfer.on_eject_success(500);
    assert(!xfer.is_reserved());
    assert(xfer.rescues() == 1);
    assert(xfer.can_accept_eject(999, /*free_slots=*/1));
}

int main() {
    test_t1_disabled_bypass();
    test_t2_feedforward_ewma_and_sideband_delay();
    test_t3_token_bucket_aimd_and_sanitize();
    test_t4_cbusy_pack_fuse_and_ring_merge();
    test_t5_outer_window_domain_isolation();
    test_t6_multi_beat_read_worst_cbusy();
    test_t7_write_lifecycle_separate_and_combined();
    test_t8_feedback_predict_midflight_flip();
    test_t9_retry_ack_and_allow_retry_zero();
    test_t10_dbid_pacing_valve();
    test_t11_hird_injection_guarantee();
    test_t12_hird_transfer_reservation();
    std::cout << "ALL 12 srcfc_dlh TESTS PASSED\n";
    return 0;
}
