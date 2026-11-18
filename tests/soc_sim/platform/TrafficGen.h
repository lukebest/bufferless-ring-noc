#pragma once
#include "CongestionCtrl.h"
#include "Endpoint.h"
#include "LinkBusyWindow.h"
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <fstream>
#include <stdexcept>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>

namespace soc_sim {

enum class TrafficOp { Read, Write };

struct Transaction {
    uint32_t id = 0;
    uint32_t src_die = 0;
    uint32_t src_port = 0;
    uint32_t dst_die = 0;
    uint32_t dst_port = 0;
    uint32_t group = 0;
    uint32_t phase = 0;
    uint32_t peer = 0;
    // 3DIO link (index on the source top die) that the data of this txn crosses.
    uint32_t link = 0;
    bool link_counted = false;
    uint32_t link_w = 1;  // units this txn holds in link_inflight (beats under alw_beats)
    bool local_counted = false;  // holds beats_total in Core::local_inflight[link]
    uint32_t local_w = 0;        // units charged to Core::local_inflight[link] (released exactly)
    TrafficOp op = TrafficOp::Read;
    uint32_t bytes = 0;
    uint32_t beats_total = 1;
    uint32_t beats_done = 0;
    uint64_t offer = 0;
    uint64_t accepted = 0;
    uint64_t rsp_at = 0;
    uint64_t dat_at = 0;
    uint64_t done_at = 0;
};

struct GroupSnap {
    uint64_t bytes_done = 0;
    uint64_t txns_done = 0;
    uint64_t inflight = 0;
    uint64_t first_issue = 0;
    uint64_t last_done = 0;
    std::vector<uint64_t> latencies;
};

class TrafficGen {
 public:
    TrafficOp op = TrafficOp::Read;
    // 0 selects the hardware_setup outstanding for the op: read 512, write 256.
    uint32_t max_outstanding = 0;
    uint32_t txns_per_pair = 4;
    uint32_t bytes_per_txn = 512;
    uint32_t beat_bytes = kBeatBytes;
    uint32_t beats_per_txn = 8;
    // Closed-loop uniform/hotspot only: each port alternates read and write targets (1:1), with
    // separate read/write outstanding limits. op stays Read and selects nothing else.
    bool mixed_rw = false;
    // Write DAT flit_paid: valid top beats of a txn shorter than one bottom flit (0 = full flits).
    uint32_t partial_beats = 0;
    uint64_t accepted = 0;
    uint64_t completed_rsp = 0;
    uint64_t completed_dat = 0;
    uint64_t completed_snp = 0;
    uint64_t completed_txns = 0;
    uint64_t bytes_done = 0;
    uint64_t blocked = 0;
    uint64_t offered = 0;
    uint64_t lat_sum = 0;
    uint64_t lat_n = 0;
    bool open_loop = false;
    double inject_prob = 1.0;
    uint64_t inject_seed = 1;
    bool dbid_mode = false;
    double hotspot_frac = 0;
    uint32_t hotspot_partition = 0;
    uint32_t hotspot_ha_count = 6;  // test knob: restrict the hotspot to the first N HAs of the partition (1..6)
    // Per-(core, 3DIO link) outstanding window at the AIC. 0 = unlimited for that op;
    // both 0 disables the feature (bit-identical to the unwindowed generator).
    uint32_t dst_win_read = 0;
    uint32_t dst_win_write = 0;
    // 1 = a window block holds only that port's head (per-port HOL); the other port
    // keeps issuing. 0 = whole-core HOL (legacy). Ignored when dstwin is off.
    uint32_t dst_win_port = 0;
    // dstwin lookahead: a window-blocked head may be bypassed by the first later entry whose
    // link has room, within L entries (collective plans) or the first L entries of the core's
    // pre-generated target sequence (non-collective closed loop, dst_win_port 1). The sequence
    // is generated once, independent of L. 0 or 1 = strictly in order; ignored in open loop.
    uint32_t dst_win_lookahead = 0;
    uint64_t look_bypassed = 0;
    uint64_t look_dist_sum = 0;
    uint32_t look_dist_max = 0;
    // Start-jitter perturbation: nonzero seed gives each core a deterministic start delay
    // in [0, 15] cycles (splitmix64 of seed, core index and collective phase), applied at the
    // start of every collective phase. 0 = off, bit-identical.
    uint32_t start_jitter_seed = 0;
    uint64_t dstwin_blocked = 0;
    uint32_t dstwin_max_seen = 0;
    uint64_t dstwin_violations = 0;
    static constexpr uint32_t kMaxLinks = 8;
    // alw: adaptive per-(core, 3DIO link) read window. Starts at alw_wmax and closes
    // multiplicatively only on a congestion signal. 0 = off (bit-identical).
    //   1 = rtt: one tagged probe read per link, congested if probe RTT > alw_rtt_ns
    //   2 = mux: congestion mark set at the 3DIO Mux on read DAT flits (see Mux3dio.h)
    //   3 = psw: private window P per link plus one shared pool S of extra in-flight reads.
    //       A link may exceed P only by borrowing from the pool, and only while it is healthy.
    //       selfc > 0: a core whose completions in an epoch reach selfc is self-limited next
    //       epoch (selfmode 1 admits every read; selfmode 2 ignores congestion).
    //       hyst: consecutive epochs the congestion test must hold before psw_cong (default 1).
    //   5 = pcb: psw's private window P and shared pool S, but a link may borrow only while the CBusy
    //       level of the last read DAT beat it received is below alw_gate (3DIO owed-beat level,
    //       LinkBusyWindow.h DioMonitor). No epoch, no completion counters.
    //   4 = lbw: link-busy window (LinkBusyWindow.h). The top-side 3DIO stamps a 2-bit busy level
    //       (owed read beats on the link vs t1/t2/t3) into the CBusy of read DAT; on the last beat of
    //       each read, W_L grows (level 0, window full), holds (1) or is cut (2, 3). W_L in [wmin, wmax].
    // Issue/blocking is dstwin's (link_inflight, per-port HOL via dst_win_port, whole-core
    // in-order for collectives, release on the last DAT beat); only the per-link limit W_L
    // moves. Reads only; writes keep dst_win_write. psw keeps that issue path and replaces
    // the read admission check (link_ok) rather than moving W_L.
    uint32_t alw_sig = 0;
    uint32_t alw_wmin = 4;
    uint32_t alw_wmax = 512;
    uint32_t alw_winit = 0;        // initial W_L; 0 = alw_wmax (fully open)
    uint32_t alw_md_shift = 1;     // cut: W -= W >> shift
    uint32_t alw_ai = 1;           // add per clean sample
    uint32_t alw_ai_shift = 0;     // >0: clean step is max(alw_ai, W >> alw_ai_shift)
    uint32_t alw_cut_gap = 500;    // min sim cycles (0.2 ns each) between cuts on one link
    uint32_t alw_rtt_ns = 200;     // rtt: congested if probe RTT above this
    uint32_t alw_rtt0_ns = 100;    // rtt+share: unloaded RTT
    uint32_t alw_share = 0;        // rtt: cut only if own in-flight < frac * estimated queue
    double alw_share_frac = 0.5;
    const std::vector<uint8_t>* alw_marks = nullptr;  // mux: per-txn-id mark table (Mux3dio)
    uint64_t alw_issues = 0;
    uint64_t alw_issue_w_sum = 0;
    uint64_t alw_samples = 0;
    uint64_t alw_congested = 0;    // congested samples (before cut-gap filtering)
    uint64_t alw_cuts = 0;
    uint64_t alw_cut_gated = 0;    // congested samples dropped by the cut gap
    uint64_t alw_incs = 0;
    uint64_t alw_recoveries = 0;   // increases that started below Wmax
    uint64_t alw_probes = 0;       // rtt: completed probes
    uint64_t alw_probes_over = 0;  // rtt: probes over threshold (before share filter)
    uint64_t alw_share_suppressed = 0;
    uint64_t alw_marked_txns = 0;  // mux: completed reads that carried a mark
    uint64_t alw_w_sum = 0;        // sum of W_L after each sample
    uint32_t alw_w_min_seen = 0;
    uint32_t alw_w_max_seen = 0;
    // psw (alw_sig == 3). Unused by rtt/mux; defaults match the robust-config field.
    uint32_t alw_priv = 8;
    uint32_t alw_pool = 16;
    uint32_t alw_epoch_ns = 256;
    uint32_t alw_k = 1;
    uint32_t alw_kshift = 0;
    uint32_t alw_halve = 0;
    uint32_t alw_selfc = 0;      // completions/epoch at which a core is self-limited; 0 = off
    uint32_t alw_selfmode = 1;   // 1 = no window while self-limited; 2 = ignore cong, keep P and pool
    uint32_t alw_hyst = 1;       // consecutive epochs the congestion test must hold; 1 = immediate
    uint64_t psw_epoch_cycles = 0;  // E = round(epoch_ns / 0.2)
    uint64_t psw_borrow_issues = 0;
    uint64_t psw_link_epochs = 0;
    uint64_t psw_cong_epochs = 0;
    uint64_t psw_half_epochs = 0;
    uint64_t psw_self_epochs = 0;  // core-epochs with psw_self true
    uint32_t psw_pool_max = 0;
    // lbw (alw_sig == 4). w_min / w_max / w_init are taken from alw_wmin / alw_wmax / alw_winit.
    lbw::Params lbw_p;
    uint64_t lbw_updates = 0;
    uint64_t lbw_grows = 0;
    uint64_t lbw_cuts = 0;
    uint64_t lbw_level_seen[4] = {};
    // pcb (alw_sig == 5): P = alw_priv, S = alw_pool. State per core is lbw::PcbCore; these are its
    // parameters and the diagnostic counters. Copied into pcb_p by alw_init().
    uint32_t alw_gate = 1;
    // alw_hold > 0: a beat with level >= alw_gate loads hold[L] = alw_hold; the gate is open only
    // while hold[L] == 0. hold[L] counts down on a strobe every alw_hold_div AIC cycles.
    uint32_t alw_hold = 0;
    uint32_t alw_hold_div = 48;     // 48 AIC cycles at 1.5 GHz = 32 ns
    lbw::PcbParams pcb_p;
    // pcb only. alw_beats: link_inflight, P and S count read beats (64 B) instead of read txns, so a
    // 64/128 B read takes 1/8 or 1/4 of a 512 B read's window. local_exempt: a target that does not
    // cross 3DIO (HaTarget::local, the L1.5 COC) bypasses the link window. local_win > 0: such reads
    // instead have their own per-(core, link group) window of local_win beats (local_inflight).
    uint32_t alw_beats = 0;
    uint32_t local_exempt = 0;
    uint32_t local_win = 0;
    uint32_t local_floor = 0;  // local_win: an L1.5 read weighs max(beats, local_floor) beats
    // local_win: a group at or above local_win may still issue while the core's L1.5 beats above
    // local_win, summed over groups, stay within local_pool.
    uint32_t local_pool = 0;
    // alw_beats: a read weighs max(beats, read_floor) beats in its link window (any target; the AIC
    // knows the size at issue, not whether the read will hit the COC).
    uint32_t read_floor = 0;
    // local_win: a read is an L1.5 read when the last read DAT of its link group came back with the COC's
    // L1.5-hit mark (kCbusySrcCoc), not by its target (the AIC cannot tell a COC hit at issue).
    // 1: marks reset to "3DIO"; 2: marks reset to "L1.5" (a group's first reads use the L1.5 window).
    uint32_t local_pred = 0;
    // local_pred: ltmo_ns > 0 arms a per-(core, group) timer when a read goes to the L1.5 window; any read DAT
    // on the group disarms it, and on expiry an L1.5 mark falls back to 3DIO (stale-mark guard). 0 = off.
    uint32_t ltmo_ns = 0;
    uint64_t ltmo_cycles = 0;
    // local_pred: lunf 1 charges an L1.5 read on a group with no COC-marked DAT seen yet (not "confirmed")
    // beats_per_txn instead of the lfloor floor. 0 = off.
    uint32_t lunf = 0;
    // local_pred + ltmo: ltmode 1 arms the timer only while the group is not confirmed. 0 = always arm.
    uint32_t ltmode = 0;
    // local_pred: lsize > 0 makes a read with beats_per_txn >= lsize on an unconfirmed group a 3DIO read (not L1.5-exempt),
    // overriding the group mark. Confirmed groups and smaller reads are unchanged. 0 = off.
    uint32_t lsize = 0;
    // mixed_rw + lookahead: rdpri > 0 issues the first issuable Read within the first max(lookahead, rdpri)
    // queue entries before falling back to the plain first-issuable-any-op scan. 0 = off.
    uint32_t rdpri = 0;
    uint64_t rdpri_picks = 0;  // issued reads the deeper read scan chose differently from the plain scan
    // rdlat > 0 (ns) with rdpri active: the deeper read scan runs only while the core's read-latency EWMA exceeds
    // its write-latency EWMA by more than rdlat (both need >= 8 samples). 0 = rdpri unconditional (as before).
    uint32_t rdlat = 0;
    uint64_t rdlat_cycles = 0;
    // Gate-on count, summed over per-core look_pick calls made by issue() (room check and pick both count).
    mutable uint64_t rdpri_on_cycles = 0;
    // hwla 1 + closed-loop lookahead (look_pre): one-cycle hardware lookahead. Admission checks of one issue() call
    // evaluate a snapshot of the core's window state taken at its start, and each port accepts at most one txn per call.
    // Live counters still update on accept, so the second pick can overshoot a window by one txn (hwla_overshoot).
    uint32_t hwla = 0;
    uint64_t hwla_overshoot = 0;
    // Accepts per (core, AIC cycle) with >= 1 accept (any hwla): buckets 1, 2, 3, 4+; max accepts on one port in one call.
    uint64_t issue_per_cycle_hist[4] = {0, 0, 0, 0};
    uint32_t issue_per_port_cycle_max = 0;
    uint64_t l15_mark_flips = 0, l15_mispredict = 0, l15_mark_timeouts = 0, l15_unconf_issues = 0;
    // pcb writes: dst_win_write is the per-link private write window; wpool > 0 adds a per-core pool
    // of write units above it. wgate 1: a borrow needs the link's read gate open; 2: it needs the
    // link's write gate open (hold loaded by the CBusy of write Comp, stamped from the 3DIO's owed
    // write-data counter, Mux3dio lbw_wr).
    uint32_t wpool = 0;
    uint32_t wgate = 0;
    // wtot > 0 replaces the pool: above dst_win_write a write may borrow while the core's writes on
    // all links stay within wtot units (so a core spread over every link never borrows).
    uint32_t wtot = 0;
    // wbusy > 0: no write borrow while the core holds more than wbusy write-data beats it has not yet
    // handed to its ports (awaiting DBID, or granted but the port is full).
    uint32_t wbusy = 0;
    uint64_t aic_cycle = 0;         // AIC cycles seen by tick() (prescaler time base)
    uint64_t pcb_hold_loads = 0;    // (core, link) cycles in which a busy beat (re)loaded hold
    uint64_t pcb_closed_cycles = 0; // sum over AIC cycles of (core, link) pairs with the gate closed
    uint64_t pcb_first_busy = 0;    // AIC tick a core first latched a busy level (0 = never)
    uint64_t pcb_pool_mismatch = 0; // incremental pool counter != derived sum (must stay 0)
    uint64_t pcbw_closed_cycles = 0;  // wgate 2: as pcb_closed_cycles, for the write gate
    uint64_t wlevel_seen[4] = {};     // wgate 2: CBusy levels of write Comp responses
    uint64_t lbw_first_cut = 0;     // AIC tick of the first window cut (0 = none)
    uint64_t psw_first_cong = 0;    // AIC tick of the first psw congested link-epoch (0 = none)
    // dlywin: delay-based adaptive per-core outstanding window. One RTT probe per core.
    // Targets are in ns (0 = disabled for that op; both 0 = feature off, bit-identical).
    // One TrafficGen cycle is one simulator step = kSimStepNs (0.2 ns), the same unit
    // as lat_sum, so the cycle threshold is lround(target_ns / kSimStepNs).
    uint32_t dly_target_read = 0;
    uint32_t dly_target_write = 0;
    uint32_t dly_init = 16;
    uint32_t dly_min = 2;
    uint32_t dly_add = 1;
    uint64_t dlywin_updates = 0;
    uint64_t dlywin_cuts = 0;
    uint64_t dlywin_over_target = 0;
    uint32_t dlywin_win_min_seen = 0;
    uint32_t dlywin_win_max_seen = 0;
    uint64_t dlywin_win_sum = 0;   // sum over ticks of sum over cores of win
    uint64_t dlywin_ticks = 0;
    struct DlySample {
        uint64_t tick = 0;
        double mean_win = 0;
        uint32_t min_win = 0;
        uint32_t max_win = 0;
        double mean_inflight = 0;
    };
    std::vector<DlySample> dly_samples;
    CongestionCtrl* congestion = nullptr;
    uint64_t expected_uniform = 0;
    std::vector<Transaction> txns;
    std::unordered_map<uint32_t, size_t> by_id;
    std::ofstream* events = nullptr;
    std::array<GroupSnap, 160> groups{};
    std::string traffic_pattern = "uniform";
    uint32_t collective_root = 0;
    // Repeat each collective cell this many 512 B chunks. 1 keeps the original plans.
    uint32_t collective_chunks = 1;
    uint32_t collective_phase = 0;
    uint64_t phase_start_cycle = 0;  // cycle at which the current collective phase began
    uint32_t collective_phases = 0;
    uint64_t expected_txns = 0;
    uint64_t expected_bytes = 0;

    struct HaTarget {
        uint32_t encoded = 0;
        uint32_t die = 0;
        uint32_t raw = 0;
        // 3DIO link index (0..7) on the core's top die, derived from the HA partition.
        uint32_t link = 0;
        TrafficOp op = TrafficOp::Read;  // mixed_rw only
        bool local = false;  // served on the core's own die (COC), never crosses 3DIO
    };

    struct Core {
        uint32_t group = 0;
        uint32_t rank = 0;
        // --active-cores: false ranks stay in the vector (rank order unchanged) but issue nothing.
        bool active = true;
        Endpoint* ports[2] = {nullptr, nullptr};
        uint32_t port_rr = 0;
        uint32_t issued = 0;
        // rdlat gate: per-op completion-latency EWMAs (sim cycles, scaled by 16, alpha 1/16) and saturating counts.
        uint32_t lat_rd_ewma = 0, lat_wr_ewma = 0;
        uint32_t n_rd_done = 0, n_wr_done = 0;
        uint32_t inflight = 0;
        uint32_t inflight_w = 0;      // mixed_rw: writes among inflight
        uint32_t rw_seq[2] = {0, 0};  // mixed_rw: targets generated per port
        uint32_t cursor[2] = {0, 0};
        uint32_t issued_port[2] = {0, 0};
        uint32_t quota_port[2] = {0, 0};
        uint32_t quota = 0;
        uint32_t awaiting_grant = 0;
        struct WriteBurst {
            Endpoint* port = nullptr;
            uint32_t tgt_enc = 0;
            uint32_t tgt_die = 0;
            uint32_t txn_id = 0;
            uint32_t beats_left = 0;
            bool granted = true;
        };
        std::vector<WriteBurst> write_q;
        uint32_t wq_beats = 0;  // write data beats in write_q (awaiting DBID or the port), wbusy only
        uint64_t rng = 0;
        std::vector<HaTarget> targets[2];
        // dstwin: in-flight txns per 3DIO link (shared by both ports) and the held
        // head-of-line target per port (so blocked requests are not re-rolled).
        uint32_t link_inflight[kMaxLinks] = {};
        uint32_t local_inflight[kMaxLinks] = {};  // local_win: in-flight L1.5 read beats per link group
        lbw::L15Mark<kMaxLinks> l15_mark;  // local_pred: COC hit mark of the last read DAT per link group
        uint32_t link_inflight_w[kMaxLinks] = {}; // pcb with a write window: in-flight writes per link
        bool pending_valid[2] = {false, false};
        HaTarget pending_tgt[2] = {};
        std::vector<HaTarget> lookq[2];  // port_hol: held targets per port; lookq[0] = L >= 2 sequence
        bool look_ready = false;
        struct PlannedTxn {
            TrafficOp op = TrafficOp::Read;
            HaTarget target{};
            uint64_t address = 0;
            uint32_t peer = 0;
        };
        std::vector<std::vector<PlannedTxn>> plans;
        uint32_t phase_cursor = 0;
        // alw: per-link window, last cut time, per-link RTT probe, touched flag.
        uint32_t alw_w[kMaxLinks] = {};
        uint64_t alw_last_cut[kMaxLinks] = {};
        bool alw_cut_valid[kMaxLinks] = {};
        bool alw_probe_valid[kMaxLinks] = {};
        uint32_t alw_probe_id[kMaxLinks] = {};
        uint64_t alw_probe_t0[kMaxLinks] = {};
        bool alw_touched[kMaxLinks] = {};
        // psw: completions this epoch, congestion, consecutive-over run, and the severe-congestion halve flag.
        uint16_t psw_c[kMaxLinks] = {};
        bool psw_cong[kMaxLinks] = {};
        uint8_t psw_over_run[kMaxLinks] = {};  // saturates at 255; 0 until the congestion test holds
        bool psw_half[kMaxLinks] = {};
        // Own read-return port is the bottleneck this epoch (set at the epoch boundary).
        bool psw_self = false;
        // pcb: private window, shared pool and the latched CBusy gate (LinkBusyWindow.h PcbCore).
        lbw::PcbCore<kMaxLinks> pcb;
        lbw::PcbCore<kMaxLinks> pcbw;  // wgate 2: write gate only (hold per link); pool is wpool_used
        // dlywin: current window and the single in-flight RTT probe.
        uint32_t win = 0;
        bool probe_valid = false;
        uint32_t probe_id = 0;
        uint64_t probe_t0 = 0;
    };
    std::vector<Core> cores;
    Core hwla_snap;  // hwla: scratch snapshot of the admission-visible fields of one core
    uint32_t next_id = 1;

    uint32_t outstanding_limit() const {
        if (max_outstanding) return max_outstanding;
        if (mixed_rw) return op_limit(TrafficOp::Read) + op_limit(TrafficOp::Write);
        return op_limit(op);
    }
    // hardware_setup 1.3: Rd 128 x 4 ports, Wr 64 x 4 ports.
    static uint32_t op_limit(TrafficOp o) { return o == TrafficOp::Write ? 256u : 512u; }
    TrafficOp op_of(const HaTarget& t) const { return mixed_rw ? t.op : op; }
    bool op_full(const Core& core, TrafficOp o) const {
        if (!mixed_rw) return false;
        const uint32_t n = o == TrafficOp::Write ? core.inflight_w : core.inflight - core.inflight_w;
        return n >= op_limit(o);
    }

    void add_core(uint32_t group, Endpoint* even, Endpoint* odd,
                  const std::vector<HaTarget>& even_tgts, const std::vector<HaTarget>& odd_tgts,
                  uint32_t even_start = 0, uint32_t odd_start = 0) {
        Core c;
        c.group = group;
        c.rank = static_cast<uint32_t>(cores.size());
        c.ports[0] = even;
        c.ports[1] = odd;
        c.targets[0] = even_tgts;
        c.targets[1] = odd_tgts;
        c.cursor[0] = even_tgts.empty() ? 0 : (even_start % static_cast<uint32_t>(even_tgts.size()));
        c.cursor[1] = odd_tgts.empty() ? 0 : (odd_start % static_cast<uint32_t>(odd_tgts.size()));
        c.quota_port[0] = static_cast<uint32_t>(even_tgts.size()) * txns_per_pair;
        c.quota_port[1] = static_cast<uint32_t>(odd_tgts.size()) * txns_per_pair;
        c.quota = c.quota_port[0] + c.quota_port[1];
        c.rng = inject_seed + c.rank * 0x9e3779b97f4a7c15ull;
        cores.push_back(c);
    }

    bool collective() const { return traffic_pattern != "uniform"; }
    bool alw_enabled() const { return alw_sig != 0; }
    bool dstwin_enabled() const { return dst_win_read > 0 || dst_win_write > 0 || alw_sig != 0; }
    uint32_t dstwin_window(TrafficOp o) const {
        return o == TrafficOp::Read ? dst_win_read : dst_win_write;
    }
    // Effective private window. Halving is per link and never drops below 1.
    uint32_t psw_peff(const Core& core, uint32_t link) const {
        uint32_t p = alw_priv;
        if (link < kMaxLinks && core.psw_half[link]) p = std::max<uint32_t>(1, p >> 1);
        return p;
    }
    // Derived pool occupancy: extra in-flight reads above each link's private window.
    uint32_t psw_pool_used(const Core& core) const {
        uint32_t used = 0;
        for (uint32_t i = 0; i < kMaxLinks; ++i) {
            const uint32_t pe = psw_peff(core, i);
            if (core.link_inflight[i] > pe) used += core.link_inflight[i] - pe;
        }
        return used;
    }
    // Window for (core, link, op): the adaptive W_L for alw reads, else the static dstwin one.
    // psw returns P_eff+S, a nonzero cap so the issue path still counts the txn in link_inflight
    // even while psw_self (selfmode 1) admits every read. Inflight may then exceed this cap;
    // that only increments dstwin_violations. Admission itself is link_ok, not this cap.
    uint32_t link_window(const Core& core, uint32_t link, TrafficOp o) const {
        if (alw_sig == 5 && o == TrafficOp::Read) return core.pcb.window_limit(pcb_p);
        if (alw_sig == 3 && o == TrafficOp::Read) {
            const uint32_t l = link < kMaxLinks ? link : 0;
            return psw_peff(core, l) + alw_pool;
        }
        if (alw_sig != 0 && o == TrafficOp::Read) return core.alw_w[link];
        return dstwin_window(o);
    }
    // Units a txn of op o holds in its per-link count (beats under alw_beats).
    uint32_t link_weight(TrafficOp o) const {
        if (!(alw_beats && alw_sig == 5)) return 1;
        const uint32_t b = std::max<uint32_t>(1, beats_per_txn);
        return o == TrafficOp::Read ? std::max(b, read_floor) : b;
    }
    // pcb counts writes (dst_win_write) apart from reads, so the read pool sees reads only. Other
    // schemes share one per-link count between the ops.
    static uint32_t& link_count(Core& core, uint32_t link, TrafficOp o, uint32_t sig) {
        return (sig == 5 && o == TrafficOp::Write) ? core.link_inflight_w[link] : core.link_inflight[link];
    }
    uint32_t wsum(const Core& core) const {
        uint32_t s = 0;
        for (uint32_t i = 0; i < kMaxLinks; ++i) s += core.link_inflight_w[i];
        return s;
    }
    // pcb write pool occupancy: write units above dst_win_write summed over links.
    uint32_t wpool_used(const Core& core) const {
        uint32_t used = 0;
        for (uint32_t i = 0; i < kMaxLinks; ++i)
            if (core.link_inflight_w[i] > dst_win_write) used += core.link_inflight_w[i] - dst_win_write;
        return used;
    }
    // Room under the window for a txn of op o to the given link?
    bool link_ok(const Core& core, uint32_t link, TrafficOp o) const {
        const uint32_t l = link < kMaxLinks ? link : 0;
        if (alw_sig == 5 && o == TrafficOp::Read) {
            // Private slot, or a borrow while the pool has room and the link's last level is idle.
            return core.pcb.can_issue(pcb_p, l, core.link_inflight[l], link_weight(o));
        }
        if (alw_sig == 5) {
            const uint32_t win = dstwin_window(o);
            const uint32_t n = core.link_inflight_w[l];
            if (!win || n < win) return true;
            if (wbusy && core.wq_beats > wbusy) return false;
            if (wtot) return wsum(core) + link_weight(o) <= wtot;
            if (!wpool) return false;
            if (wgate == 1 && !core.pcb.open(pcb_p, l)) return false;
            if (wgate == 2 && !core.pcbw.open(pcb_p, l)) return false;
            return wpool_used(core) + (n + link_weight(o) - win) - (n - win) <= wpool;
        }
        if (alw_sig == 3 && o == TrafficOp::Read) {
            // Self-limited core: the window cannot help, and only causes head-of-line blocking.
            if (core.psw_self && alw_selfmode == 1) return true;
            const uint32_t pe = psw_peff(core, l);
            // selfmode 2 keeps P and the pool, but treats the congestion flag as false.
            const bool cong = (core.psw_self && alw_selfmode == 2) ? false : core.psw_cong[l];
            // Private slot, or a borrow from the pool while this link is healthy.
            return core.link_inflight[l] < pe ||
                   (psw_pool_used(core) < alw_pool && !cong);
        }
        const uint32_t win = link_window(core, l, o);
        return !win || core.link_inflight[l] < win;
    }
    uint32_t local_weight() const { return std::max(beats_per_txn, local_floor); }
    bool unconf_read(const Core& core, uint32_t link) const {
        return lunf == 1 && local_pred && !core.l15_mark.confirmed(link);
    }
    // Units an L1.5 read on `link` holds in local_inflight (call only for L1.5-classified reads).
    uint32_t local_w_for(const Core& core, uint32_t link) const {
        return unconf_read(core, link) ? beats_per_txn : local_weight();
    }
    bool tgt_exempt(const Core& core, const HaTarget& t) const {
        if (local_pred)
            return local_win && op_of(t) == TrafficOp::Read && core.l15_mark.is_l15(t.link) &&
                   !(lsize && beats_per_txn >= lsize && !core.l15_mark.confirmed(t.link));
        return (local_exempt || local_win) && t.local;
    }
    bool local_ok(const Core& core, const HaTarget& t) const {
        if (!local_win) return true;
        const uint32_t n = core.local_inflight[t.link < kMaxLinks ? t.link : 0];
        if (n < local_win) return true;
        if (!local_pool) return false;
        uint32_t used = 0;
        for (uint32_t v : core.local_inflight) used += v > local_win ? v - local_win : 0;
        return used + (n + local_w_for(core, t.link < kMaxLinks ? t.link : 0) - local_win) - (n - local_win) <= local_pool;
    }
    bool tgt_ok(const Core& core, const HaTarget& t) const {
        return tgt_exempt(core, t) ? local_ok(core, t) : link_ok(core, t.link, op_of(t));
    }
    void note_bypass(uint32_t dist) {
        ++look_bypassed;
        look_dist_sum += dist;
        if (dist > look_dist_max) look_dist_max = dist;
    }
    // Call once after cores are added and the parameters are set.
    void alw_init() {
        rdlat_cycles = static_cast<uint64_t>(std::llround(static_cast<double>(rdlat) / kSimStepNs));
        if (!alw_enabled()) return;
        if (alw_sig == 3)
            psw_epoch_cycles = static_cast<uint64_t>(
                std::llround(static_cast<double>(alw_epoch_ns) / kSimStepNs));
        ltmo_cycles = local_pred ? static_cast<uint64_t>(std::llround(static_cast<double>(ltmo_ns) / kSimStepNs)) : 0;
        alw_wmin = std::max<uint32_t>(1, alw_wmin);
        alw_wmax = std::max(alw_wmax, alw_wmin);
        const uint32_t w0 = alw_winit ? std::min(std::max(alw_winit, alw_wmin), alw_wmax) : alw_wmax;
        if (alw_sig == 4) {
            lbw_p.w_min = alw_wmin;
            lbw_p.w_max = alw_wmax;
            lbw_p.w_init = w0;
        }
        if (alw_sig == 5) {
            pcb_p.priv = alw_priv;
            pcb_p.pool = alw_pool;
            pcb_p.gate = alw_gate;
            pcb_p.hold = alw_hold;
            pcb_p.hold_div = alw_hold_div;
        }
        for (auto& c : cores) {
            for (auto& w : c.alw_w) w = w0;
            if (local_pred >= 2) c.l15_mark.reset(true);
        }
        alw_w_min_seen = w0;
        alw_w_max_seen = w0;
    }
    // Final W_L over (core, link) pairs that carried at least one windowed read.
    void alw_final(double& mean, uint32_t& mn, uint32_t& mx, uint64_t& n) const {
        uint64_t sum = 0;
        n = 0;
        mn = ~0u;
        mx = 0;
        for (const auto& c : cores)
            for (uint32_t l = 0; l < kMaxLinks; ++l)
                if (c.alw_touched[l]) {
                    sum += c.alw_w[l];
                    mn = std::min(mn, c.alw_w[l]);
                    mx = std::max(mx, c.alw_w[l]);
                    ++n;
                }
        if (!n) mn = 0;
        mean = n ? static_cast<double>(sum) / static_cast<double>(n) : 0.0;
    }
    bool dlywin_enabled() const { return dly_target_read > 0 || dly_target_write > 0; }
    uint32_t dly_target_ns(TrafficOp o) const {
        return o == TrafficOp::Read ? dly_target_read : dly_target_write;
    }
    // Call once after cores are added and the parameters are set.
    void dlywin_init() {
        if (!dlywin_enabled()) return;
        const uint32_t limit = outstanding_limit();
        const uint32_t wmin = std::max<uint32_t>(1, dly_min);
        uint32_t w0 = std::min(std::max(dly_init, wmin), std::max(limit, wmin));
        for (auto& c : cores) c.win = w0;
        dlywin_win_min_seen = dlywin_win_max_seen = w0;
    }

    void build_collective(const std::string& pattern, uint32_t root) {
        traffic_pattern = pattern;
        collective_root = root;
        const uint32_t ranks = static_cast<uint32_t>(cores.size());
        if (!ranks) throw std::runtime_error("collective requires at least one rank");
        if (root >= ranks) throw std::runtime_error("collective root is outside rank count");
        if (pattern == "broadcast") collective_phases = 2;
        else if (pattern == "gather" || pattern == "reduce" || pattern == "allgather" ||
                 pattern == "alltoall")
            collective_phases = 2;
        else if (pattern == "allreduce") collective_phases = 4;
        else throw std::runtime_error("unknown collective " + pattern);
        for (auto& core : cores) {
            core.group = core.rank;
            core.issued = 0;
            core.inflight = 0;
            core.quota = 0;
            core.phase_cursor = 0;
            core.plans.assign(collective_phases, {});
        }
        auto target_for = [&](Core& core, uint64_t cell) -> HaTarget {
            const auto& candidates = !core.targets[0].empty() ? core.targets[0] : core.targets[1];
            if (candidates.empty()) throw std::runtime_error("collective rank has no HA target");
            return candidates[static_cast<size_t>(cell % candidates.size())];
        };
        const uint64_t stride = std::max<uint32_t>(64, bytes_per_txn);
        const uint64_t base = 0x30000000ull;
        const uint32_t chunks = std::max<uint32_t>(1, collective_chunks);
        auto add = [&](uint32_t rank, uint32_t phase, TrafficOp operation, uint64_t cell, uint32_t peer) {
            auto& core = cores.at(rank);
            for (uint32_t chunk = 0; chunk < chunks; ++chunk) {
                // Keep every chunk of a cell on that cell's HA. Spreading chunks
                // across HAs stays at the closed-loop knee and never collapses.
                const uint64_t id = cell * chunks + chunk;
                core.plans.at(phase).push_back(
                    {operation, target_for(core, cell), base + id * stride, peer});
                ++core.quota;
                ++expected_txns;
                expected_bytes += bytes_per_txn;
            }
        };
        if (pattern == "broadcast") {
            add(root, 0, TrafficOp::Write, 0, root);
            for (uint32_t rank = 0; rank < ranks; ++rank)
                if (rank != root) add(rank, 1, TrafficOp::Read, 0, root);
        } else if (pattern == "gather" || pattern == "reduce") {
            for (uint32_t rank = 0; rank < ranks; ++rank) add(rank, 0, TrafficOp::Write, rank, rank);
            for (uint32_t src = 0; src < ranks; ++src) add(root, 1, TrafficOp::Read, src, src);
        } else if (pattern == "allgather") {
            for (uint32_t rank = 0; rank < ranks; ++rank) add(rank, 0, TrafficOp::Write, rank, rank);
            for (uint32_t rank = 0; rank < ranks; ++rank)
                for (uint32_t src = 0; src < ranks; ++src) add(rank, 1, TrafficOp::Read, src, src);
        } else if (pattern == "allreduce") {
            for (uint32_t rank = 0; rank < ranks; ++rank) add(rank, 0, TrafficOp::Write, rank, rank);
            for (uint32_t src = 0; src < ranks; ++src) add(root, 1, TrafficOp::Read, src, src);
            add(root, 2, TrafficOp::Write, ranks, root);
            for (uint32_t rank = 0; rank < ranks; ++rank)
                if (rank != root) add(rank, 3, TrafficOp::Read, ranks, root);
        } else if (pattern == "alltoall") {
            for (uint32_t src = 0; src < ranks; ++src)
                for (uint32_t dst = 0; dst < ranks; ++dst)
                    add(src, 0, TrafficOp::Write, uint64_t(src) * ranks + dst, dst);
            for (uint32_t dst = 0; dst < ranks; ++dst)
                for (uint32_t src = 0; src < ranks; ++src)
                    add(dst, 1, TrafficOp::Read, uint64_t(src) * ranks + dst, src);
        }
        uint64_t expected = 0;
        if (pattern == "broadcast") expected = ranks;
        else if (pattern == "gather" || pattern == "reduce") expected = 2ull * ranks;
        else if (pattern == "allgather") expected = uint64_t(ranks) + uint64_t(ranks) * ranks;
        else if (pattern == "allreduce") expected = 3ull * ranks;
        else if (pattern == "alltoall") expected = 2ull * ranks * ranks;
        expected *= chunks;
        if (expected_txns != expected)
            throw std::runtime_error("collective planner transaction-count mismatch");
    }

    bool all_done() const {
        if (cores.empty()) return false;
        if (open_loop) return false;
        if (collective()) {
            if (collective_phase < collective_phases) return false;
            for (const auto& c : cores)
                if (c.inflight || !c.write_q.empty()) return false;
            return completed_txns == expected_txns;
        }
        for (const auto& c : cores)
            if (c.issued < c.quota || c.inflight || !c.write_q.empty() || c.awaiting_grant) return false;
        return true;
    }

    void tick(uint64_t cycle) {
        // psw health is a snapshot at the epoch boundary, before this cycle issues.
        if (alw_sig == 3 && psw_epoch_cycles && cycle > 0 && cycle % psw_epoch_cycles == 0)
        {
            psw_now = cycle;
            psw_epoch_update();
        }
        if (alw_sig == 5 && alw_hold) {
            // Strobe first: hold values registered at the end of the previous cycle count down.
            const bool fire = lbw::Prescaler::strobe(pcb_p, aic_cycle);
            for (auto& core : cores) pcb_closed_cycles += core.pcb.strobe(pcb_p, fire);
            if (wgate == 2)
                for (auto& core : cores) pcbw_closed_cycles += core.pcbw.strobe(pcb_p, fire);
        }
        ++aic_cycle;
        if (dbid_mode) harvest_dbid();
        for (auto& core : cores) flush_write_data(core);
        if (ltmo_cycles)
            for (auto& core : cores)
                for (uint32_t g = 0; g < kMaxLinks; ++g)
                    if (core.l15_mark.expire(g, cycle)) {
                        ++l15_mark_timeouts;
                        ++l15_mark_flips;
                    }
        for (auto& core : cores) issue(core, cycle);
        for (auto& core : cores) complete(core, cycle);
        if (collective()) advance_collective_phase(cycle);
        if (dlywin_enabled()) {
            uint64_t sum = 0;
            for (const auto& core : cores) sum += core.win;
            dlywin_win_sum += sum;
            ++dlywin_ticks;
        }
    }

    // Time series snapshot (called by the SoC at sample_every).
    void dlywin_sample(uint64_t tick) {
        if (!dlywin_enabled() || cores.empty()) return;
        DlySample s;
        s.tick = tick;
        uint64_t wsum = 0, isum = 0;
        s.min_win = ~0u;
        for (const auto& core : cores) {
            wsum += core.win;
            isum += core.inflight;
            s.min_win = std::min(s.min_win, core.win);
            s.max_win = std::max(s.max_win, core.win);
        }
        s.mean_win = static_cast<double>(wsum) / static_cast<double>(cores.size());
        s.mean_inflight = static_cast<double>(isum) / static_cast<double>(cores.size());
        dly_samples.push_back(s);
    }

 private:
    // May this core issue its next txn under the delay window? The gate applies only
    // when the target for the core's next op is > 0 (per-op, op-agnostic otherwise).
    bool dly_gate_ok(const Core& core) const {
        if (!dlywin_enabled()) return true;
        TrafficOp o = op;
        if (collective()) {
            if (collective_phase >= collective_phases ||
                core.phase_cursor >= core.plans[collective_phase].size())
                return true;
            o = core.plans[collective_phase][core.phase_cursor].op;
        }
        if (!dly_target_ns(o)) return true;
        return core.inflight < std::min(outstanding_limit(), core.win);
    }

    // Probe completed (same points where core.inflight is decremented).
    void dly_probe_done(Core& core, const Transaction& t, uint64_t cycle) {
        if (!core.probe_valid || core.probe_id != t.id) return;
        core.probe_valid = false;
        const uint64_t target_cycles = static_cast<uint64_t>(
            std::llround(static_cast<double>(dly_target_ns(t.op)) / kSimStepNs));
        const uint64_t rtt = cycle - core.probe_t0;
        const uint32_t wmin = std::max<uint32_t>(1, dly_min);
        const uint32_t old = core.win;
        if (rtt > target_cycles) {
            ++dlywin_over_target;
            core.win = std::max(wmin, old - (old >> 2));
            if (core.win < old) ++dlywin_cuts;
        } else {
            core.win = std::min(outstanding_limit(), old + std::max(dly_add, old >> 3));
        }
        ++dlywin_updates;
        dlywin_win_min_seen = std::min(dlywin_win_min_seen, core.win);
        dlywin_win_max_seen = std::max(dlywin_win_max_seen, core.win);
    }

    // (inflight << kshift) in a wide integer. kshift 0 is the plain in-flight count.
    static uint64_t psw_scaled_inflight(uint32_t inflight, uint32_t kshift) {
        if (!inflight) return 0;
        if (kshift >= 63) return ~uint64_t{0};
        return static_cast<uint64_t>(inflight) << kshift;
    }
    // End of a psw epoch, before issue(). The instantaneous congestion test is Little's law
    // on local counters: in-flight > k * completions  <=>  estimated RTT > epoch. psw_cong
    // waits until that test has held for max(1, alw_hyst) consecutive epochs (hyst 1 is the
    // immediate rule). Halving stays on the instantaneous severe test, not the run. Then c[L]
    // resets. Self-limit is the sum of completions across the 8 links, taken before that reset.
    uint64_t psw_now = 0;
    void psw_epoch_update() {
        for (auto& core : cores) {
            uint32_t sum_c = 0;
            for (uint32_t L = 0; L < kMaxLinks; ++L) sum_c += core.psw_c[L];
            core.psw_self = alw_selfc > 0 && sum_c >= alw_selfc;
            if (core.psw_self) ++psw_self_epochs;
            for (uint32_t L = 0; L < kMaxLinks; ++L) {
                const uint32_t inf = core.link_inflight[L];
                const uint32_t c = core.psw_c[L];
                if (inf > 0 || c > 0) ++psw_link_epochs;
                const uint64_t lhs = psw_scaled_inflight(inf, alw_kshift);
                const uint64_t rhs = static_cast<uint64_t>(c) * static_cast<uint64_t>(alw_k);
                const bool over = inf > 0 && lhs > rhs;
                uint8_t& run = core.psw_over_run[L];
                if (over) {
                    if (run < 255) ++run;
                } else {
                    run = 0;
                }
                const bool cong = run >= std::max<uint32_t>(1, alw_hyst);
                core.psw_cong[L] = cong;
                if (cong && !psw_first_cong) psw_first_cong = psw_now;
                if (cong) ++psw_cong_epochs;
                if (alw_halve) {
                    const uint64_t severe = rhs > (~uint64_t{0} / 4) ? ~uint64_t{0} : rhs * 4;
                    const bool half = inf > 0 && lhs > severe;
                    core.psw_half[L] = half;
                    if (half) ++psw_half_epochs;
                }
                core.psw_c[L] = 0;
            }
        }
    }
    // A windowed read finished on link t.link (last DAT beat). Called before release_link,
    // so link_inflight still counts this txn.
    // lbw: per-cycle merge (lbw::CycleMerge). complete() calls lbw_begin before any release,
    // lbw_note for the last DAT beat of each windowed read, and lbw_end after all ports.
    lbw::CycleMerge lbw_m_[kMaxLinks];
    void lbw_begin(const Core& core) {
        for (uint32_t L = 0; L < kMaxLinks; ++L) lbw_m_[L].begin(core.link_inflight[L]);
    }
    void lbw_note(const Transaction& t, uint32_t level) {
        lbw_m_[t.link].note(level);
        ++lbw_level_seen[std::min<uint32_t>(level, 3)];
    }
    void lbw_end(Core& core, uint64_t cycle) {
        for (uint32_t L = 0; L < kMaxLinks; ++L) {
            if (lbw_m_[L].lv_max < 0) continue;
            uint32_t& w = core.alw_w[L];
            const uint32_t old = w;
            w = lbw_m_[L].apply(lbw_p, old);
            ++lbw_updates;
            if (w > old) ++lbw_grows;
            if (w < old) {
                ++lbw_cuts;
                if (!lbw_first_cut) lbw_first_cut = cycle;
            }
            ++alw_samples;
            alw_w_sum += w;
            alw_w_min_seen = std::min(alw_w_min_seen, w);
            alw_w_max_seen = std::max(alw_w_max_seen, w);
        }
    }
    void alw_read_done(Core& core, const Transaction& t, uint64_t cycle) {
        if (alw_sig >= 3) return;
        const uint32_t L = t.link;
        bool cong = false;
        if (alw_sig == 2) {
            cong = alw_marks && t.id < alw_marks->size() && (*alw_marks)[t.id];
            if (cong) ++alw_marked_txns;
        } else {
            if (!core.alw_probe_valid[L] || core.alw_probe_id[L] != t.id) return;
            core.alw_probe_valid[L] = false;
            ++alw_probes;
            const double rtt_ns = static_cast<double>(cycle - core.alw_probe_t0[L]) * kSimStepNs;
            cong = rtt_ns > static_cast<double>(alw_rtt_ns);
            if (cong) {
                ++alw_probes_over;
                if (alw_share) {
                    // 512 B per 80 B/ns link service time; queue estimated from RTT excess.
                    const double q = std::max(0.0, (rtt_ns - static_cast<double>(alw_rtt0_ns)) / 6.4);
                    if (static_cast<double>(core.link_inflight[L]) >= alw_share_frac * q) {
                        cong = false;
                        ++alw_share_suppressed;
                    }
                }
            }
        }
        ++alw_samples;
        uint32_t& w = core.alw_w[L];
        const uint32_t old = w;
        if (cong) {
            ++alw_congested;
            if (!core.alw_cut_valid[L] || cycle - core.alw_last_cut[L] >= alw_cut_gap) {
                w = std::max(alw_wmin, old - (old >> alw_md_shift));
                if (w > old) w = old;
                core.alw_last_cut[L] = cycle;
                core.alw_cut_valid[L] = true;
                if (w < old) ++alw_cuts;
            } else {
                ++alw_cut_gated;
            }
        } else {
            uint32_t step = alw_ai;
            if (alw_ai_shift) step = std::max(step, old >> alw_ai_shift);
            w = std::min(alw_wmax, old + step);
            if (w > old) {
                ++alw_incs;
                if (old < alw_wmax) ++alw_recoveries;
            }
        }
        alw_w_sum += w;
        alw_w_min_seen = std::min(alw_w_min_seen, w);
        alw_w_max_seen = std::max(alw_w_max_seen, w);
    }

    static constexpr uint32_t kReadOp = 0;
    static constexpr uint32_t kWriteOp = 1;

    void advance_collective_phase(uint64_t cycle) {
        if (collective_phase >= collective_phases) return;
        for (const auto& core : cores) {
            if (core.phase_cursor < core.plans[collective_phase].size() || core.inflight ||
                !core.write_q.empty())
                return;
        }
        ++collective_phase;
        phase_start_cycle = cycle;
        for (auto& core : cores) core.phase_cursor = 0;
    }

    void record_event(const char* ev, uint64_t cycle, const Transaction& t, uint64_t rsp_lat,
                      uint64_t dat_lat) {
        if (!events) return;
        *events << ev << ',' << cycle << ',' << t.id << ',' << t.src_die << ',' << t.dst_die << ','
                << t.offer << ',' << t.accepted << ',' << rsp_lat << ',' << dat_lat << ",0,"
                << t.phase << ',' << t.peer << '\n';
    }

    void mark_done(Transaction& t, uint64_t cycle) {
        if (t.done_at) return;
        t.done_at = cycle;
        ++completed_txns;
        bytes_done += t.bytes;
        auto& g = groups[t.group];
        g.bytes_done += t.bytes;
        ++g.txns_done;
        if (g.inflight) --g.inflight;
        g.last_done = cycle;
        if (t.accepted) {
            g.latencies.push_back(cycle - t.accepted);
            lat_sum += cycle - t.accepted;
            ++lat_n;
        }
    }

    void harvest_dbid() {
        for (auto& core : cores) {
            for (int i = 0; i < 2; ++i) {
                auto* port = core.ports[i];
                if (!port) continue;
                while (!port->dbid_grants.empty()) {
                    uint32_t txn = port->dbid_grants.front();
                    port->dbid_grants.pop_front();
                    for (auto& burst : core.write_q) {
                        if (burst.txn_id == txn && burst.beats_left && !burst.granted) {
                            burst.granted = true;
                            if (core.awaiting_grant) --core.awaiting_grant;
                            break;
                        }
                    }
                }
            }
        }
    }

    bool admit(Endpoint* port) {
        if (!congestion || !port) return true;
        return congestion->admit_raw(port->die_id, port->raw_port, port->role == EndpointRole::Ha);
    }

    void flush_write_data(Core& core) {
        std::vector<Core::WriteBurst> keep;
        keep.reserve(core.write_q.size());
        for (auto burst : core.write_q) {
            while (burst.beats_left && (!dbid_mode || burst.granted)) {
                if (!admit(burst.port) || !burst.port || !burst.port->take_wr(beat_bytes) ||
                    burst.port->pick_dat_sub(true) < 0) {
                    ++blocked;
                    break;
                }
                chi_interface::CHIDatInfo dat{};
                dat.flit_srcid = burst.port->encoded_port;
                dat.flit_tgtid = burst.tgt_enc;
                dat.flit_txnid = burst.txn_id;
                dat.flit_opcode = kWriteOp;
                dat.flit_paid = partial_beats;
                if (!burst.port->try_send_dat(dat)) {
                    burst.port->wr_bw += beat_bytes;
                    ++blocked;
                    break;
                }
                --burst.beats_left;
                if (core.wq_beats) --core.wq_beats;
            }
            if (burst.beats_left) keep.push_back(burst);
        }
        core.write_q.swap(keep);
    }

    static bool bernoulli(Core& core, double prob) {
        core.rng = core.rng * 6364136223846793005ull + 1;
        const double u = static_cast<double>(core.rng >> 11) * (1.0 / 9007199254740992.0);
        return u < prob;
    }

    HaTarget next_target(Core& core, int pick) const {
        const auto n = static_cast<uint32_t>(core.targets[pick].size());
        const uint32_t hot_lo = 0x200 + hotspot_partition * 6;
        uint32_t hot[6];
        uint32_t hot_n = 0;
        if (hotspot_frac > 0 && bernoulli(core, hotspot_frac)) {
            const uint32_t hot_cap = std::min<uint32_t>(6, std::max<uint32_t>(1, hotspot_ha_count));
            for (uint32_t i = 0; i < n && hot_n < hot_cap; ++i) {
                const uint32_t raw = core.targets[pick][i].raw;
                if (raw >= hot_lo && raw < hot_lo + hot_cap) hot[hot_n++] = i;
            }
        }
        HaTarget tgt;
        if (hot_n)
            tgt = core.targets[pick][hot[core.cursor[pick] % hot_n]];
        else
            tgt = core.targets[pick][core.cursor[pick] % n];
        core.cursor[pick] = (core.cursor[pick] + 1) % n;
        if (mixed_rw) {
            // Alternate per port, and flip the phase every lap so each HA sees both ops.
            const uint32_t s = core.rw_seq[pick]++;
            tgt.op = ((s + s / n) & 1) ? TrafficOp::Write : TrafficOp::Read;
        }
        return tgt;
    }

    uint32_t start_delay(const Core& core) const {
        uint64_t s = static_cast<uint64_t>(start_jitter_seed) * 0x9e3779b97f4a7c15ull + core.rank +
                     static_cast<uint64_t>(collective_phase) * 0xd1b54a32d192ed03ull;
        uint64_t z = (s += 0x9e3779b97f4a7c15ull);
        z = (z ^ (z >> 30)) * 0xbf58476d1ce4e5b9ull;
        z = (z ^ (z >> 27)) * 0x94d049bb133111ebull;
        return static_cast<uint32_t>((z ^ (z >> 31)) % 16);
    }

    // First issuable queue entry: plain scan over the first look_cap entries (any op); with rdpri on, the first
    // issuable Read within the first max(look_cap, rdpri) entries wins when there is one.
    static void lat_note(uint32_t& ewma, uint32_t& n, uint64_t lat_cycles) {
        const uint32_t x = static_cast<uint32_t>(std::min<uint64_t>(lat_cycles, 0x0fffffffull)) << 4;
        if (n == 0) ewma = x;
        else if (x >= ewma) ewma += (x - ewma) >> 4;
        else ewma -= (ewma - x) >> 4;
        if (n < 0xffffffffu) ++n;
    }
    bool rdpri_on(const Core& core) const {
        return core.n_rd_done >= 8 && core.n_wr_done >= 8 &&
               static_cast<uint64_t>(core.lat_rd_ewma) > static_cast<uint64_t>(core.lat_wr_ewma) + (rdlat_cycles << 4);
    }

    // Copy of the Core fields the admission checks read (tgt_ok / op_full / rdpri_on); the queues stay empty.
    static void hwla_snapshot(Core& s, const Core& c) {
        s.inflight = c.inflight;
        s.inflight_w = c.inflight_w;
        s.wq_beats = c.wq_beats;
        std::copy(std::begin(c.link_inflight), std::end(c.link_inflight), std::begin(s.link_inflight));
        std::copy(std::begin(c.link_inflight_w), std::end(c.link_inflight_w), std::begin(s.link_inflight_w));
        std::copy(std::begin(c.local_inflight), std::end(c.local_inflight), std::begin(s.local_inflight));
        std::copy(std::begin(c.alw_w), std::end(c.alw_w), std::begin(s.alw_w));
        std::copy(std::begin(c.psw_cong), std::end(c.psw_cong), std::begin(s.psw_cong));
        std::copy(std::begin(c.psw_half), std::end(c.psw_half), std::begin(s.psw_half));
        s.psw_self = c.psw_self;
        s.l15_mark = c.l15_mark;
        s.pcb = c.pcb;
        s.pcbw = c.pcbw;
        s.lat_rd_ewma = c.lat_rd_ewma;
        s.lat_wr_ewma = c.lat_wr_ewma;
        s.n_rd_done = c.n_rd_done;
        s.n_wr_done = c.n_wr_done;
    }

    int look_pick(const Core& core, const std::vector<HaTarget>& q, size_t look_cap) const {
        if (mixed_rw && rdpri > 0 && (rdlat == 0 || rdpri_on(core))) {
            if (rdlat) ++rdpri_on_cycles;
            const size_t ndeep = std::min(q.size(), std::max(look_cap, static_cast<size_t>(rdpri)));
            for (size_t e = 0; e < ndeep; ++e)
                if (op_of(q[e]) == TrafficOp::Read && tgt_ok(core, q[e]) && !op_full(core, TrafficOp::Read))
                    return static_cast<int>(e);
        }
        const size_t nwin = std::min(q.size(), look_cap);
        for (size_t e = 0; e < nwin; ++e)
            if (tgt_ok(core, q[e]) && !op_full(core, op_of(q[e]))) return static_cast<int>(e);
        return -1;
    }

    void issue(Core& core, uint64_t cycle) {
        if (!core.active) return;
        if (start_jitter_seed != 0 && cycle < phase_start_cycle + start_delay(core)) return;
        uint32_t issued_now = 0;
        const uint32_t limit = outstanding_limit();
        if (open_loop) {
            if (!bernoulli(core, inject_prob)) return;
            ++offered;
            if (core.inflight >= limit) {
                ++blocked;
                return;
            }
        }
        // Closed/open-loop traffic is single-op: with no window for that op (e.g. writes under a
        // read-only window) the whole dstwin machinery, lookahead queue included, is bypassed so
        // the run is bit-identical to the same config with no window at all.
        const bool op_windowed =
            collective() || (alw_sig != 0 && op == TrafficOp::Read) || dstwin_window(op) > 0 ||
            (mixed_rw && dstwin_window(TrafficOp::Write) > 0);
        const bool dstwin_on = dstwin_enabled() && op_windowed;
        const bool port_hol = dst_win_port && dstwin_on && !collective();
        const bool look_pre = port_hol && dst_win_lookahead > 1 && !open_loop;
        const size_t look_cap = look_pre ? dst_win_lookahead : 1;
        const bool coll_look = dst_win_lookahead > 1 && dstwin_on && collective();
        if (look_pre && !core.look_ready) {
            // The whole core quota up front, alternating the two port generators.
            core.look_ready = true;
            for (uint32_t k = 0; k < core.quota; ++k) {
                const int g = (k & 1) && !core.targets[1].empty() ? 1 : 0;
                if (!core.targets[g].empty()) core.lookq[0].push_back(next_target(core, g));
            }
        }
        unsigned win_blocked_mask = 0;  // ports found window-blocked in this call
        // hwla: admission reads `adm` (start-of-call snapshot); everything else reads the live core.
        const bool hwla_on = hwla == 1 && look_pre;
        if (hwla_on) hwla_snapshot(hwla_snap, core);
        const Core& adm = hwla_on ? hwla_snap : core;
        unsigned issued_port_mask = 0;   // hwla: ports that already accepted in this call
        uint32_t accepted_port[2] = {0, 0};
        while (core.inflight < limit && dly_gate_ok(core) &&
               (open_loop || core.issued < core.quota)) {
            if (open_loop && issued_now) break;
            if (collective() &&
                (collective_phase >= collective_phases ||
                 core.phase_cursor >= core.plans[collective_phase].size()))
                break;
            int pick = -1;
            bool any_credit_miss = false;
            for (int k = 0; k < 2; ++k) {
                int i = static_cast<int>((core.port_rr + static_cast<uint32_t>(k)) & 1);
                if (hwla_on && (issued_port_mask & (1u << i))) continue;
                if (!core.ports[i] ||
                    (!open_loop && !collective() && core.issued_port[i] >= core.quota_port[i]) ||
                    core.targets[i].empty())
                    continue;
                if (port_hol) {
                    if (win_blocked_mask & (1u << i)) continue;
                    const auto& q = core.lookq[look_pre ? 0 : i];
                    const bool room = look_pick(adm, q, look_cap) >= 0;
                    const bool can_grow =
                        !look_pre && q.size() < look_cap &&
                        (open_loop || core.issued_port[i] + q.size() < core.quota_port[i]);
                    if (!room && !can_grow) {
                        win_blocked_mask |= 1u << i;
                        continue;
                    }
                }
                if (!core.ports[i]->chi_exist_credit(chi_interface::Req_CHANNEL)) {
                    any_credit_miss = true;
                    continue;
                }
                pick = i;
                break;
            }
            if (pick < 0) {
                if (any_credit_miss) ++blocked;
                break;
            }
            core.port_rr = static_cast<uint32_t>(pick + 1) & 1u;
            Endpoint* port = core.ports[pick];
            const bool dstwin = dstwin_on;
            HaTarget tgt;
            TrafficOp txn_op = op;
            uint64_t address = 0;
            uint32_t peer = core.group;
            int qi = -1;           // port_hol: index of the queued target being issued
            const int lq = look_pre ? 0 : pick;  // port_hol: queue holding it
            bool gen_new = false;  // port_hol: target freshly generated this iteration
            bool rdpri_diff = false;  // port_hol: rdpri chose an entry the plain scan would not have
            if (collective()) {
                auto& plan = core.plans[collective_phase];
                if (coll_look) {
                    const size_t cur = core.phase_cursor;
                    const size_t end = std::min(cur + dst_win_lookahead, plan.size());
                    size_t j = cur;
                    while (j < end && !link_ok(core, plan[j].target.link, plan[j].op)) ++j;
                    if (j < end && j > cur) {
                        std::rotate(plan.begin() + cur, plan.begin() + j, plan.begin() + j + 1);
                        note_bypass(static_cast<uint32_t>(j - cur));
                    }
                }
                const auto& planned = plan[core.phase_cursor];
                tgt = planned.target;
                txn_op = planned.op;
                address = planned.address;
                peer = planned.peer;
            } else if (port_hol) {
                auto& q = core.lookq[lq];
                qi = look_pick(adm, q, look_cap);
                if (qi >= 0 && look_pre && mixed_rw && rdpri > 0) {
                    // Count when the deeper read scan picked something the plain scan would not have.
                    const size_t nwin = std::min(q.size(), look_cap);
                    int plain = -1;
                    for (size_t e = 0; e < nwin; ++e)
                        if (tgt_ok(adm, q[e]) && !op_full(adm, op_of(q[e]))) {
                            plain = static_cast<int>(e);
                            break;
                        }
                    rdpri_diff = (plain != qi);
                }
                if (qi >= 0) {
                    tgt = q[qi];
                } else {
                    tgt = next_target(core, pick);
                    gen_new = true;
                }
            } else if ((dstwin || mixed_rw) && core.pending_valid[pick]) {
                // Re-issue the held head exactly: no bernoulli re-roll, no cursor advance.
                tgt = core.pending_tgt[pick];
                core.pending_valid[pick] = false;
            } else {
                tgt = next_target(core, pick);
            }
            if (!collective()) txn_op = op_of(tgt);
            const uint32_t link = tgt.link < kMaxLinks ? tgt.link : 0;
            const bool exempt = tgt_exempt(core, tgt);
            const uint32_t win = (dstwin && !exempt) ? link_window(core, link, txn_op) : 0;
            // sig 3 admits with link_ok; win (P_eff+S) only makes the txn link-counted.
            const bool over_window = op_full(adm, txn_op) ||
                                     (exempt ? !local_ok(adm, tgt)
                                      : ((alw_sig == 5 || (alw_sig == 3 && txn_op == TrafficOp::Read))
                                           ? !link_ok(adm, link, txn_op)
                                           : (win && adm.link_inflight[link] >= win)));
            // hwla: would the live window state have refused this txn at accept time?
            const bool hwla_live_bad = hwla_on && (!tgt_ok(core, tgt) || op_full(core, txn_op));
            if (over_window) {
                ++dstwin_blocked;
                if (port_hol) {
                    // Per-port HOL: queue the target; try the other port this cycle.
                    core.lookq[lq].push_back(tgt);
                    continue;
                }
                if (!collective()) {
                    core.pending_valid[pick] = true;
                    core.pending_tgt[pick] = tgt;
                }
                // In-order head-of-line stall: retry the same port first next cycle.
                core.port_rr = static_cast<uint32_t>(pick) & 1u;
                break;
            }
            Transaction t;
            t.id = next_id++;
            t.link = link;
            t.link_w = link_weight(txn_op);
            t.src_die = port->die_id;
            t.src_port = port->encoded_port;
            t.dst_die = tgt.die;
            t.dst_port = tgt.encoded;
            t.group = core.group;
            t.phase = collective() ? collective_phase : 0;
            t.peer = peer;
            t.op = txn_op;
            t.bytes = bytes_per_txn;
            t.beats_total = beats_per_txn;
            t.offer = cycle;
            chi_interface::CHIReqInfo req{};
            req.flit_srcid = port->encoded_port;
            req.flit_tgtid = tgt.encoded;
            req.flit_txnid = t.id;
            req.flit_addr = collective() ? address : 0x100000ull + uint64_t(t.id) * 64;
            req.flit_opcode = (txn_op == TrafficOp::Write) ? kWriteOp : kReadOp;
            req.flit_paid = beats_per_txn;
            const bool gated = !(mixed_rw && txn_op == TrafficOp::Read);
            if ((gated && !admit(port)) || !port->try_send_req(req)) {
                ++blocked;
                if (dstwin || mixed_rw) {
                    // Hold the head: today's re-roll would change the workload mix.
                    if (port_hol) {
                        if (gen_new) core.lookq[lq].push_back(tgt);
                    } else if (!collective()) {
                        core.pending_valid[pick] = true;
                        core.pending_tgt[pick] = tgt;
                    }
                    core.port_rr = static_cast<uint32_t>(pick) & 1u;
                }
                break;
            }
            if (port_hol) {
                auto& q = core.lookq[lq];
                const uint32_t dist = qi >= 0 ? static_cast<uint32_t>(qi)
                                              : static_cast<uint32_t>(q.size());
                if (dist) note_bypass(dist);
                if (qi >= 0) q.erase(q.begin() + qi);
            }
            t.accepted = cycle;
            ++accepted;
            if (hwla_live_bad) ++hwla_overshoot;
            issued_port_mask |= 1u << pick;
            ++accepted_port[pick];
            if (rdpri_diff) ++rdpri_picks;
            if (local_pred && txn_op == TrafficOp::Read && exempt != tgt.local) ++l15_mispredict;
            ++core.issued;
            ++core.issued_port[pick];
            if (collective()) ++core.phase_cursor;
            ++issued_now;
            ++core.inflight;
            if (mixed_rw && txn_op == TrafficOp::Write) ++core.inflight_w;
            if (dlywin_enabled() && !core.probe_valid && dly_target_ns(txn_op)) {
                core.probe_valid = true;
                core.probe_id = t.id;
                core.probe_t0 = cycle;
            }
            if (alw_sig != 0 && txn_op == TrafficOp::Read && !exempt) {
                core.alw_touched[link] = true;
                ++alw_issues;
                alw_issue_w_sum += win;
                if (alw_sig == 1 && !core.alw_probe_valid[link]) {
                    core.alw_probe_valid[link] = true;
                    core.alw_probe_id[link] = t.id;
                    core.alw_probe_t0[link] = cycle;
                }
                if (alw_sig == 3 && core.link_inflight[link] >= psw_peff(core, link))
                    ++psw_borrow_issues;
                if (alw_sig == 5 && core.link_inflight[link] + t.link_w > alw_priv) {
                    ++psw_borrow_issues;
                    core.pcb.on_issue(pcb_p, link, core.link_inflight[link], t.link_w);  // takes pool slots
                }
            }
            if (exempt && local_win) {
                if (ltmo_cycles && !(ltmode == 1 && core.l15_mark.confirmed(link))) core.l15_mark.arm(link, cycle + ltmo_cycles);
                t.local_counted = true;
                t.local_w = local_w_for(core, link);
                if (unconf_read(core, link)) ++l15_unconf_issues;
                core.local_inflight[link] += t.local_w;
            }
            if (win) {
                t.link_counted = true;
                const uint32_t now_in = (link_count(core, link, txn_op, alw_sig) += t.link_w);
                if (now_in > dstwin_max_seen) dstwin_max_seen = now_in;
                if (now_in > win) ++dstwin_violations;
                if (alw_sig == 5 && txn_op == TrafficOp::Read) {
                    if (core.pcb.pool_used() > psw_pool_max) psw_pool_max = core.pcb.pool_used();
                    if (core.pcb.pool_used() != psw_pool_used(core)) ++pcb_pool_mismatch;
                }
                if (alw_sig == 3 && txn_op == TrafficOp::Read) {
                    const uint32_t used = psw_pool_used(core);
                    if (used > psw_pool_max) psw_pool_max = used;
                }
            }
            auto& g = groups[core.group];
            ++g.inflight;
            if (!g.first_issue) g.first_issue = cycle;
            by_id[t.id] = txns.size();
            txns.push_back(t);
            record_event("accepted", cycle, t, 0, 0);
            if (txn_op == TrafficOp::Write) {
                core.write_q.push_back(
                    {port, tgt.encoded, tgt.die, t.id, beats_per_txn, !dbid_mode});
                if (dbid_mode) ++core.awaiting_grant;
                core.wq_beats += beats_per_txn;
            }
        }
        if (issued_now) {
            ++issue_per_cycle_hist[std::min<uint32_t>(issued_now, 4) - 1];
            issue_per_port_cycle_max = std::max({issue_per_port_cycle_max, accepted_port[0], accepted_port[1]});
        }
    }

    void release_link(Core& core, Transaction& t) {
        if (t.local_counted) {
            t.local_counted = false;
            uint32_t& n = core.local_inflight[t.link];
            n = n > t.local_w ? n - t.local_w : 0;
        }
        if (!t.link_counted) return;
        t.link_counted = false;
        // pcb: a completion above P frees one pool slot (keeps pool_used == sum of excess over P).
        if (alw_sig == 5 && t.op == TrafficOp::Read)
            core.pcb.on_release(pcb_p, t.link, core.link_inflight[t.link], t.link_w);
        uint32_t& n = link_count(core, t.link, t.op, alw_sig);
        n = n > t.link_w ? n - t.link_w : 0;
    }

    void complete(Core& core, uint64_t cycle) {
        if (alw_sig == 4) lbw_begin(core);
        for (Endpoint* port : core.ports) {
            if (!port) continue;
            while (!port->completed_rsp_.empty()) {
                uint32_t id = port->completed_rsp_.front();
                port->completed_rsp_.pop_front();
                uint32_t rsp_cbusy = 0;
                if (!port->completed_rsp_cbusy_.empty()) {
                    rsp_cbusy = port->completed_rsp_cbusy_.front();
                    port->completed_rsp_cbusy_.pop_front();
                }
                auto it = by_id.find(id);
                if (it == by_id.end()) continue;
                auto& t = txns[it->second];
                if (alw_sig == 5 && wgate == 2 && t.op == TrafficOp::Write && t.link_counted) {
                    core.pcbw.on_read_beat(t.link, rsp_cbusy);
                    ++wlevel_seen[std::min<uint32_t>(rsp_cbusy, 3)];
                }
                if (!t.rsp_at) {
                    t.rsp_at = cycle;
                    ++completed_rsp;
                }
                if (t.op == TrafficOp::Write && !t.done_at) {
                    if (core.inflight) --core.inflight;
                    if (mixed_rw && core.inflight_w) --core.inflight_w;
                    release_link(core, t);
                    mark_done(t, cycle);
                    lat_note(core.lat_wr_ewma, core.n_wr_done, cycle - t.accepted);
                    if (dlywin_enabled()) dly_probe_done(core, t, cycle);
                    record_event("rsp", cycle, t, cycle - t.accepted, 0);
                }
            }
            while (!port->completed_dat_.empty()) {
                if (!port->take_rd(beat_bytes)) break;
                uint32_t id = port->completed_dat_.front();
                port->completed_dat_.pop_front();
                uint32_t cbusy = 0, src = 0;
                if (!port->completed_dat_cbusy_.empty()) {
                    cbusy = port->completed_dat_cbusy_.front();
                    port->completed_dat_cbusy_.pop_front();
                }
                if (!port->completed_dat_src_.empty()) {
                    src = port->completed_dat_src_.front();
                    port->completed_dat_src_.pop_front();
                }
                auto it = by_id.find(id);
                if (it == by_id.end()) continue;
                auto& t = txns[it->second];
                ++t.beats_done;
                ++completed_dat;
                if (local_pred && t.op == TrafficOp::Read && core.l15_mark.on_read_dat(t.link, src == kCbusySrcCoc))
                    ++l15_mark_flips;
                if (ltmo_cycles && t.op == TrafficOp::Read) core.l15_mark.disarm(t.link);
                // pcb: every read DAT beat refreshes its link's level; same-cycle beats keep the max.
                if (alw_sig == 5 && t.op == TrafficOp::Read && t.link < kMaxLinks &&
                    (t.link_counted || !local_exempt)) {
                    core.pcb.on_read_beat(t.link, cbusy);
                    ++lbw_level_seen[std::min<uint32_t>(cbusy, 3)];
                }
                t.dat_at = cycle;
                if (t.op == TrafficOp::Read && t.beats_done >= t.beats_total && !t.done_at) {
                    if (core.inflight) --core.inflight;
                    if (alw_sig == 3) {
                        if (t.link_counted && t.link < kMaxLinks && core.psw_c[t.link] < 65535)
                            ++core.psw_c[t.link];
                    } else if (alw_sig == 4) {
                        if (t.link_counted && t.link < kMaxLinks) lbw_note(t, cbusy);
                    } else if (alw_sig != 0 && t.link_counted)
                        alw_read_done(core, t, cycle);
                    release_link(core, t);
                    mark_done(t, cycle);
                    lat_note(core.lat_rd_ewma, core.n_rd_done, cycle - t.accepted);
                    if (dlywin_enabled()) dly_probe_done(core, t, cycle);
                    record_event("dat", cycle, t, t.rsp_at ? t.rsp_at - t.accepted : 0,
                                 cycle - t.accepted);
                }
            }
            while (!port->completed_snp_.empty()) {
                port->completed_snp_.pop_front();
                ++completed_snp;
            }
        }
        if (alw_sig == 4) lbw_end(core, cycle);
        if (alw_sig == 5) {
            // Registered: issue() of the next AIC cycle sees the new levels.
            const lbw::PcbLatch lat = core.pcb.end_complete(pcb_p);
            if (lat.busy && !pcb_first_busy) pcb_first_busy = cycle;
            pcb_hold_loads += lat.loads;
            if (wgate == 2) core.pcbw.end_complete(pcb_p);
        }
    }
};

} // namespace soc_sim
