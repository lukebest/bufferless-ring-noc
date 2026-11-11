#pragma once
#include "Afifo.h"
#include "CHIPort.h"
#include "ChiModule.h"
#include "LinkBusyWindow.h"
#include "MemModel.h"
#include "TDaw.h++"
#include <algorithm>
#include <cstdint>
#include <deque>
#include <queue>
#include <string>
#include <unordered_map>
#include <vector>

namespace soc_sim {

// Simulation step is only the time base. Each device runs on its own clock.
inline constexpr double kSimStepNs = 0.2;
inline constexpr double kTopNocPeriodNs = 0.4;          // noc_setup 9.1, 2.5 GHz
inline constexpr double kBottomNocPeriodNs = 1.0 / 1.8; // noc_setup 9.2, 1.8 GHz
inline constexpr double kAicPeriodNs = 1.0 / 1.5;       // TopologyAndIDMap aic_clk
inline constexpr double kHaPeriodNs = 1.0 / 1.8;        // bottom hha_clk; hardware_setup also says 2.2
inline constexpr double kMuxPeriodNs = 0.4;             // mux3dio p_frequency 2.5
inline constexpr double kAicBandwidthBPerNs = 600.0;    // hardware_setup 1.3, GB/s == B/ns
inline constexpr double kHaBandwidthBPerNs = 134.0;     // hardware_setup 2.2, per HA instance
inline constexpr uint32_t kHaTrackers = 512;            // hardware_setup 2.7 p_req_mem_size
inline constexpr uint32_t kDioBuffer = 5;               // noc_setup mux3dio rx/tx buffer
inline constexpr uint32_t kTerminalRx = 4;              // esl_wrapper contract; no AIC RX depth in the docs
inline constexpr uint32_t kBeatBytes = 64;              // top ai_flit_min_size
inline constexpr uint32_t kCbusySrcCoc = 3;             // flit_cbusy_src: DAT served by the COC from L1.5

enum class EndpointRole { Aic, Coc, Ha, Dio, Sllc, Stars, Other };

struct PendingReply {
    double ready_ns = 0;
    uint32_t dat_beats = 0;
    bool send_rsp = false;
    chi_interface::CHIReqInfo req{};
};

struct HeldReq {
    double ready_ns = 0;
    chi_interface::CHIReqInfo req{};
};

struct MemWait {
    double ready_ns = 0;
    uint64_t seq = 0;
    PendingReply reply{};
    bool operator>(const MemWait& o) const {
        return ready_ns != o.ready_ns ? ready_ns > o.ready_ns : seq > o.seq;
    }
};

class Endpoint : public chi_public_modules::ChiModule {
 public:
    EndpointRole role = EndpointRole::Other;
    uint32_t die_id = 0;
    uint32_t raw_port = 0;
    uint32_t encoded_port = 0;
    uint32_t beats_per_txn = 1;
    // DAT flit size on this endpoint's die: top die 64 B (kBeatBytes), bottom die 128 B by default.
    // flit_paid on a request is always counted in top-die (kBeatBytes) beats; the HA converts it
    // to its own flit count (txn_beats), and the DAT token bucket is charged flit_bytes per flit.
    uint32_t flit_bytes = kBeatBytes;
    bool clock_due = true;
    uint64_t rx_req = 0, rx_rsp = 0, rx_snp = 0, rx_dat = 0;
    uint64_t tx_req = 0, tx_rsp = 0, tx_snp = 0, tx_dat = 0;
    uint64_t credit_grants = 0;
    // DAT bytes sent per 1 us tumbling window (diagnostic: HA bandwidth check, no effect on behavior).
    uint64_t tx_dat_bytes = 0;
    uint64_t tx_win_idx = ~0ull;
    uint64_t tx_win_bytes = 0;
    uint64_t tx_win_max = 0;
    uint64_t blocked_sends = 0;
    double rd_bw = 0;
    double wr_bw = 0;
    std::deque<chi_interface::CHIReqInfo> ingress_req;
    std::deque<chi_interface::CHIRspInfo> ingress_rsp;
    std::deque<chi_interface::CHISnpInfo> ingress_snp;
    std::deque<chi_interface::CHIDatInfo> ingress_dat;
    // Experimental DBID layer. Off unless a DBID-family scheme is selected.
    bool dbid_mode = false;
    // Round-robin Rsp/Dat across CHI subchannels. Off keeps every send on sub 0.
    bool sub_rr = false;
    // Write data on DAT sub 1, read data on sub 0. With reads and writes crossing 3DIO in opposite
    // directions on one DAT lane, both rings can fill with data that only a full 3DIO port can sink
    // (each port waits on the other ring). Splitting the lanes by direction removes that cycle.
    bool dat_dir_sub = false;
    uint32_t sub_next_[4] = {0, 0, 0, 0};
    // Finite grant table and a 4-cycle HA grant pipe. Off keeps the ideal bypass.
    bool dbid_uarch = false;
    uint32_t dbid_depth = 8;
    uint32_t dbid_read_depth = 2;
    uint32_t dbid_min_depth = 1;
    uint32_t dbid_max_depth = 32;
    uint32_t dbid_adjust_window = 64;
    uint32_t dynamic_dbid_depth = 8;
    uint32_t dynamic_dbid_read_depth = 2;
    bool adaptive_dbid = false;
    std::string dbid_policy = "fcfs";
    static constexpr uint32_t kMaxSrc = 160;
    static constexpr uint32_t kDbidOp = 2;
    uint32_t my_cs = 0;
    const std::unordered_map<uint32_t, uint32_t>* port_to_core = nullptr;
    struct PendingWrite {
        chi_interface::CHIReqInfo req{};
        uint32_t src_core = 0;
        uint32_t hop_dist = 0;
        uint64_t arrive_tick = 0;
    };
    std::deque<PendingWrite> dbid_pending;
    struct GrantSlot {
        double ready_ns = 0;
        PendingWrite pw{};
    };
    std::deque<GrantSlot> grant_pipe_;
    std::deque<uint32_t> dbid_grants;
    uint32_t outstanding_grants = 0;
    uint32_t rr_cursor = 0;
    uint32_t grants_by_src[kMaxSrc] = {};
    int64_t wdrr_deficit[kMaxSrc] = {};
    uint32_t wdrr_weight[kMaxSrc] = {};
    uint32_t wdrr_quantum = 8;
    uint64_t dbid_grants_issued = 0;
    uint64_t dbid_wait_sum = 0;
    uint64_t dbid_max_wait = 0;
    uint64_t dbid_queue_depth_sum = 0;
    uint64_t dbid_schedule_ticks = 0;
    uint64_t dbid_adjustments = 0;
    uint64_t dbid_last_adjust_grants = 0;
    uint64_t dbid_last_adjust_wait = 0;

    Endpoint(std::string name, EndpointRole r, uint32_t die, uint32_t raw, uint32_t encoded,
             const std::vector<uint32_t>& subs)
        : ChiModule(std::move(name)), role(r), die_id(die), raw_port(raw), encoded_port(encoded) {
        initial_ports(1, 0, subs);
    }

    chi_interface::CHIPort* port() { return get_chi_port(0); }

    void configure_rx() {
        uint32_t rx[4] = {kTerminalRx, kTerminalRx, kTerminalRx, kTerminalRx};
        if (role == EndpointRole::Ha) {
            // hardware_setup 2.6 RX: req 10, rsp 13, snp 10, dat 13
            rx[0] = 10;
            rx[1] = 13;
            rx[2] = 10;
            rx[3] = 13;
        } else if (role == EndpointRole::Dio) {
            rx[0] = rx[1] = rx[2] = rx[3] = kDioBuffer;
        }
        for (uint32_t ch = 0; ch < 4; ++ch) {
            auto channel = static_cast<chi_interface::EChannelType>(ch);
            for (uint32_t sub = 0; sub < port()->sub_count(channel); ++sub)
                port()->configure_receive_capacity(channel, rx[ch], sub);
            rx_depth_[ch] = rx[ch];
        }
        if (role == EndpointRole::Ha) {
            // hardware_setup 2.6 TX
            tx_depth_[0] = 17;
            tx_depth_[1] = 16;
            tx_depth_[2] = 16;
            tx_depth_[3] = 20;
        }
    }

    void refill_bw() {
        const double step = kSimStepNs;
        double rate = 0, cap_ns = 0;
        if (role == EndpointRole::Aic) {
            rate = kAicBandwidthBPerNs;
            cap_ns = kAicPeriodNs * 4;
        } else if (role == EndpointRole::Ha) {
            rate = kHaBandwidthBPerNs;
            cap_ns = kHaPeriodNs * 4;
        } else if (l15_on()) {
            rate = mem.l15_bw;
            cap_ns = kAicPeriodNs * 4;
        } else {
            return;
        }
        rd_bw += step * rate;
        wr_bw += step * rate;
        const double cap = rate * cap_ns;
        if (rd_bw > cap) rd_bw = cap;
        if (wr_bw > cap) wr_bw = cap;
    }

    bool take_rd(uint32_t bytes) {
        if (rd_bw + 1e-9 < bytes) return false;
        rd_bw -= bytes;
        return true;
    }
    bool take_wr(uint32_t bytes) {
        if (wr_bw + 1e-9 < bytes) return false;
        wr_bw -= bytes;
        return true;
    }

    // DAT flits this endpoint exchanges for one transaction. flit_paid is in kBeatBytes units.
    uint32_t txn_beats(const chi_interface::CHIReqInfo& req) const {
        if (!req.flit_paid) return beats_per_txn ? beats_per_txn : 1;
        const uint32_t fb = flit_bytes ? flit_bytes : kBeatBytes;
        return std::max<uint32_t>(1, (req.flit_paid * kBeatBytes + fb - 1) / fb);
    }

    static void reset_route(chi_interface::CHIFlitFields& f) {
        f.flit_router = {};
        f.m_isVringDetour = false;
        f.ctrl = {};
    }

    int pick_sub(chi_interface::EChannelType ch) {
        const uint32_t n = port()->sub_count(ch);
        if (!sub_rr || n <= 1)
            return chi_exist_credit(ch, 0, 0) ? 0 : -1;
        const uint32_t start = sub_next_[static_cast<uint32_t>(ch)] % n;
        for (uint32_t i = 0; i < n; ++i) {
            const uint32_t sub = (start + i) % n;
            if (chi_exist_credit(ch, 0, sub))
                return static_cast<int>(sub);
        }
        return -1;
    }

    int pick_dat_sub(bool write) {
        if (!dat_dir_sub) return pick_sub(chi_interface::Dat_CHANNEL);
        const uint32_t sub = (write && port()->sub_count(chi_interface::Dat_CHANNEL) > 1) ? 1 : 0;
        return chi_exist_credit(chi_interface::Dat_CHANNEL, 0, sub) ? static_cast<int>(sub) : -1;
    }

    void send_rsp_on(const chi_interface::CHIRspInfo& flit, int sub) {
        chi_send_rsp(flit, 0, static_cast<uint32_t>(sub));
        if (sub_rr) {
            const uint32_t n = port()->sub_count(chi_interface::Rsp_CHANNEL);
            sub_next_[static_cast<uint32_t>(chi_interface::Rsp_CHANNEL)] =
                (static_cast<uint32_t>(sub) + 1) % n;
        }
    }

    void send_dat_on(const chi_interface::CHIDatInfo& flit, int sub) {
        chi_send_dat(flit, 0, static_cast<uint32_t>(sub));
        if (sub_rr) {
            const uint32_t n = port()->sub_count(chi_interface::Dat_CHANNEL);
            sub_next_[static_cast<uint32_t>(chi_interface::Dat_CHANNEL)] =
                (static_cast<uint32_t>(sub) + 1) % n;
        }
    }

    bool try_send_req(chi_interface::CHIReqInfo flit) {
        reset_route(flit);
        if (!chi_exist_credit(chi_interface::Req_CHANNEL)) {
            ++blocked_sends;
            return false;
        }
        chi_send_req(flit);
        ++tx_req;
        return true;
    }
    bool try_send_rsp(chi_interface::CHIRspInfo flit) {
        reset_route(flit);
        const int sub = pick_sub(chi_interface::Rsp_CHANNEL);
        if (sub < 0) {
            ++blocked_sends;
            return false;
        }
        send_rsp_on(flit, sub);
        ++tx_rsp;
        return true;
    }
    bool try_send_snp(chi_interface::CHISnpInfo flit) {
        reset_route(flit);
        if (!chi_exist_credit(chi_interface::Snp_CHANNEL)) {
            ++blocked_sends;
            return false;
        }
        chi_send_snp(flit);
        ++tx_snp;
        return true;
    }
    bool try_send_dat(chi_interface::CHIDatInfo flit) {
        reset_route(flit);
        const int sub = pick_dat_sub(flit.flit_opcode == kWriteOp);
        if (sub < 0) {
            ++blocked_sends;
            return false;
        }
        send_dat_on(flit, sub);
        ++tx_dat;
        return true;
    }

    void work_phase() override {
        if (!clock_due) return;
        drain_noc();
        schedule_dbid();
        service_replies();
        grant_credits();
    }

    uint32_t tracked() const {
        return static_cast<uint32_t>(held_.size() + replies_.size() + write_beats_left_.size() +
                                     dbid_pending.size() + grant_pipe_.size() + mem_wait_.size());
    }

    MemParams mem;
    HbmServer hbm;
    uint32_t tracked_max = 0;
    // COC busy monitor (L1.5 on): read beats this COC owes (REQs accepted, DAT not yet sent),
    // stamped as a level into the CBusy of every read DAT it sends. Off when coc_cb is false.
    bool coc_cb = false;
    lbw::Params coc_p{};
    lbw::DioMonitor coc_mon;
    uint32_t coc_owed_max = 0;
    uint64_t coc_level_sent[4] = {};
    // L1.5 hit mark: the COC tags every read DAT it serves from L1.5 with flit_cbusy_src = kCbusySrcCoc.
    bool coc_mark = false;

    bool l2_on() const { return role == EndpointRole::Ha && mem.l2_mode != 0; }
    bool l15_on() const { return role == EndpointRole::Coc && mem.l15; }

 private:
    std::priority_queue<MemWait, std::vector<MemWait>, std::greater<MemWait>> mem_wait_;
    uint64_t mem_seq_ = 0;
    std::unordered_map<uint32_t, double> write_gate_;

    uint32_t req_bytes(const chi_interface::CHIReqInfo& req) const {
        return req.flit_paid ? req.flit_paid * kBeatBytes : beats_per_txn * flit_bytes;
    }
    void mem_push(double ready, const PendingReply& reply) {
        MemWait w;
        w.ready_ns = ready;
        w.seq = mem_seq_++;
        w.reply = reply;
        w.reply.ready_ns = ready;
        mem_wait_.push(w);
    }
    void mem_read(const chi_interface::CHIReqInfo& req) {
        PendingReply reply;
        reply.dat_beats = txn_beats(req);
        reply.req = req;
        mem_push(mem_read_ready(mem, hbm, req_bytes(req), g_soc_time), reply);
    }
    void mem_write(const chi_interface::CHIReqInfo& req) {
        const double gate = mem_write_gate(mem, hbm, req_bytes(req), g_soc_time);
        if (gate > 0) write_gate_[req.flit_txnid] = gate;
    }
    void drain_mem_wait() {
        while (!mem_wait_.empty() && mem_wait_.top().ready_ns <= g_soc_time) {
            const PendingReply& r = mem_wait_.top().reply;
            if (r.dat_beats &&
                tx_queued(chi_interface::Dat_CHANNEL) + r.dat_beats > tx_depth_[chi_interface::Dat_CHANNEL])
                break;
            replies_.push_back(r);
            mem_wait_.pop();
        }
    }

    static constexpr uint32_t kWriteOp = 1;
    uint32_t rx_depth_[4] = {kTerminalRx, kTerminalRx, kTerminalRx, kTerminalRx};
    uint32_t tx_depth_[4] = {64, 64, 64, 64};
    std::deque<HeldReq> held_;
    std::deque<PendingReply> replies_;
    std::unordered_map<uint32_t, uint32_t> write_beats_left_;
    std::unordered_map<uint32_t, uint32_t> early_write_dat_;

    static double ha_delay_ns(uint32_t channel) {
        // hardware_setup 2.8, HA cycles. HBM access latency is not in the docs (0).
        static const uint32_t cycles[4] = {9, 2, 7, 2};
        return cycles[channel] * kHaPeriodNs;
    }

    uint32_t ingress_size(uint32_t ch) const {
        if (ch == 0) return static_cast<uint32_t>(ingress_req.size());
        if (ch == 1) return static_cast<uint32_t>(ingress_rsp.size());
        if (ch == 2) return static_cast<uint32_t>(ingress_snp.size());
        return static_cast<uint32_t>(ingress_dat.size());
    }

    uint32_t tx_queued(uint32_t ch) const {
        if (ch == chi_interface::Dat_CHANNEL) {
            uint32_t n = 0;
            for (const auto& r : replies_) n += r.dat_beats;
            return n;
        }
        if (ch == chi_interface::Rsp_CHANNEL) {
            uint32_t n = 0;
            for (const auto& r : replies_) n += r.send_rsp ? 1 : 0;
            return n;
        }
        return 0;
    }

    void grant_credits() {
        for (uint32_t ch = 0; ch < 4; ++ch) {
            auto channel = static_cast<chi_interface::EChannelType>(ch);
            for (uint32_t sub = 0; sub < port()->sub_count(channel); ++sub) {
                const uint64_t reserved = port()->outstanding_reservations(channel, sub);
                uint32_t held = ingress_size(ch) + port()->ready_count(channel, sub);
                if ((role == EndpointRole::Ha || l15_on()) && ch == chi_interface::Req_CHANNEL &&
                    tracked() >= kHaTrackers)
                    continue;
                if (held >= rx_depth_[ch] || reserved >= rx_depth_[ch]) continue;
                try {
                    chi_send_credit(channel, 0, sub);
                    ++credit_grants;
                } catch (...) {
                }
            }
        }
    }

    void accept_read(const chi_interface::CHIReqInfo& req) {
        HeldReq held;
        held.req = req;
        held.ready_ns = g_soc_time + ha_delay_ns(chi_interface::Req_CHANNEL);
        held_.push_back(held);
    }

    void accept_write_req(const chi_interface::CHIReqInfo& req) {
        uint32_t beats = txn_beats(req);
        auto early = early_write_dat_.find(req.flit_txnid);
        if (early != early_write_dat_.end()) {
            beats = beats > early->second ? beats - early->second : 0;
            early_write_dat_.erase(early);
        }
        if (beats) write_beats_left_[req.flit_txnid] = beats;
        else enqueue_write_comp(req);
    }

    int pick_dbid_index() {
        if (dbid_pending.empty()) return -1;
        if (dbid_policy == "rr") {
            for (uint32_t n = 0; n < kMaxSrc; ++n) {
                uint32_t src = (rr_cursor + n) % kMaxSrc;
                for (size_t i = 0; i < dbid_pending.size(); ++i)
                    if (dbid_pending[i].src_core == src) return static_cast<int>(i);
            }
            return 0;
        }
        if (dbid_policy == "age" || dbid_policy == "far") {
            size_t best = 0;
            uint64_t now = static_cast<uint64_t>(g_soc_time);
            auto score = [&](const PendingWrite& p) {
                uint64_t age = now >= p.arrive_tick ? now - p.arrive_tick : 0;
                return dbid_policy == "far" ? p.hop_dist : age;
            };
            for (size_t i = 1; i < dbid_pending.size(); ++i)
                if (score(dbid_pending[i]) > score(dbid_pending[best])) best = i;
            return static_cast<int>(best);
        }
        if (dbid_policy == "wdrr") {
            bool active[kMaxSrc] = {};
            for (const auto& pending : dbid_pending)
                if (pending.src_core < kMaxSrc) active[pending.src_core] = true;
            for (uint32_t src = 0; src < kMaxSrc; ++src)
                if (active[src]) {
                    const uint32_t w = wdrr_weight[src] ? wdrr_weight[src] : 1;
                    wdrr_deficit[src] = std::min<int64_t>(
                        wdrr_deficit[src] + int64_t(wdrr_quantum) * w,
                        int64_t(wdrr_quantum) * 32 * w);
                }
            size_t best = 0;
            for (size_t i = 1; i < dbid_pending.size(); ++i) {
                int64_t da = dbid_pending[i].src_core < kMaxSrc
                                 ? wdrr_deficit[dbid_pending[i].src_core] : 0;
                int64_t db = dbid_pending[best].src_core < kMaxSrc
                                 ? wdrr_deficit[dbid_pending[best].src_core] : 0;
                if (da > db) best = i;
            }
            return static_cast<int>(best);
        }
        if (dbid_policy == "maxdef") {
            size_t best = 0;
            for (size_t i = 1; i < dbid_pending.size(); ++i) {
                uint32_t ga = dbid_pending[i].src_core < kMaxSrc
                                  ? grants_by_src[dbid_pending[i].src_core] : 0;
                uint32_t gb = dbid_pending[best].src_core < kMaxSrc
                                  ? grants_by_src[dbid_pending[best].src_core] : 0;
                if (ga < gb) best = i;
            }
            return static_cast<int>(best);
        }
        return 0;
    }

    void drain_grant_pipe() {
        if (!dbid_uarch) return;
        while (!grant_pipe_.empty() && grant_pipe_.front().ready_ns <= g_soc_time) {
            const int sub = pick_sub(chi_interface::Rsp_CHANNEL);
            if (sub < 0) break;
            PendingWrite pw = grant_pipe_.front().pw;
            grant_pipe_.pop_front();
            chi_interface::CHIRspInfo rsp{};
            rsp.flit_srcid = encoded_port;
            rsp.flit_tgtid = pw.req.flit_srcid;
            rsp.flit_txnid = pw.req.flit_txnid;
            rsp.flit_addr = pw.req.flit_addr;
            rsp.flit_opcode = kDbidOp;
            reset_route(rsp);
            send_rsp_on(rsp, sub);
            ++tx_rsp;
            if (pw.req.flit_opcode == kWriteOp) {
                accept_write_req(pw.req);
            } else {
                uint32_t beats = txn_beats(pw.req);
                PendingReply reply;
                reply.ready_ns = g_soc_time;
                reply.dat_beats = beats;
                reply.req = pw.req;
                replies_.push_back(reply);
            }
        }
    }

    void schedule_dbid() {
        if (!dbid_mode || role != EndpointRole::Ha) return;
        drain_grant_pipe();
        ++dbid_schedule_ticks;
        dbid_queue_depth_sum += dbid_pending.size();
        if (adaptive_dbid && dbid_schedule_ticks % std::max<uint32_t>(1, dbid_adjust_window) == 0) {
            const bool read_phase =
                !dbid_pending.empty() && dbid_pending.front().req.flit_opcode != kWriteOp;
            uint32_t& depth = read_phase ? dynamic_dbid_read_depth : dynamic_dbid_depth;
            uint64_t grant_delta = dbid_grants_issued - dbid_last_adjust_grants;
            uint64_t wait_delta = dbid_wait_sum - dbid_last_adjust_wait;
            double avg_wait = grant_delta ? static_cast<double>(wait_delta) / grant_delta : 0.0;
            if (dbid_pending.size() > std::max<size_t>(2, size_t(depth) * 2) ||
                avg_wait > 8.0 * kHaPeriodNs) {
                depth = std::max(dbid_min_depth, depth * 3 / 4);
            } else if (!dbid_pending.empty() && grant_delta >= depth) {
                depth = std::min(dbid_max_depth, depth + 1);
            }
            dbid_last_adjust_grants = dbid_grants_issued;
            dbid_last_adjust_wait = dbid_wait_sum;
            ++dbid_adjustments;
        }
        const bool write_pending =
            !dbid_pending.empty() && dbid_pending.front().req.flit_opcode == kWriteOp;
        const uint32_t depth = adaptive_dbid
                                   ? (write_pending ? dynamic_dbid_depth : dynamic_dbid_read_depth)
                                   : (write_pending ? dbid_depth : dbid_read_depth);
        while (outstanding_grants < depth && !dbid_pending.empty()) {
            int idx = pick_dbid_index();
            if (idx < 0) break;
            PendingWrite pw = dbid_pending[static_cast<size_t>(idx)];
            dbid_pending.erase(dbid_pending.begin() + idx);
            if (dbid_uarch) {
                // 4 HA cycles. Inferred; hardware_setup does not give a DBID pipe depth.
                GrantSlot slot;
                slot.ready_ns = g_soc_time + 4.0 * kHaPeriodNs;
                slot.pw = pw;
                grant_pipe_.push_back(slot);
                ++outstanding_grants;
                ++dbid_grants_issued;
                if (pw.src_core < kMaxSrc) ++grants_by_src[pw.src_core];
                uint64_t now = static_cast<uint64_t>(g_soc_time);
                if (now >= pw.arrive_tick) {
                    uint64_t wait = now - pw.arrive_tick;
                    dbid_wait_sum += wait;
                    dbid_max_wait = std::max(dbid_max_wait, wait);
                }
                if (dbid_policy == "rr") rr_cursor = (pw.src_core + 1) % kMaxSrc;
                continue;
            }
            if (pw.req.flit_opcode == kWriteOp) {
                const int sub = pick_sub(chi_interface::Rsp_CHANNEL);
                if (sub < 0) {
                    dbid_pending.insert(dbid_pending.begin() + idx, pw);
                    break;
                }
                chi_interface::CHIRspInfo rsp{};
                rsp.flit_srcid = encoded_port;
                rsp.flit_tgtid = pw.req.flit_srcid;
                rsp.flit_txnid = pw.req.flit_txnid;
                rsp.flit_addr = pw.req.flit_addr;
                rsp.flit_opcode = kDbidOp;
                reset_route(rsp);
                send_rsp_on(rsp, sub);
                ++tx_rsp;
                ++outstanding_grants;
                accept_write_req(pw.req);
            } else {
                ++outstanding_grants;
                uint32_t beats = txn_beats(pw.req);
                PendingReply reply;
                reply.ready_ns = g_soc_time;
                reply.dat_beats = beats;
                reply.req = pw.req;
                replies_.push_back(reply);
            }
            ++dbid_grants_issued;
            if (pw.src_core < kMaxSrc) ++grants_by_src[pw.src_core];
            if (dbid_policy == "wdrr" && pw.src_core < kMaxSrc)
                wdrr_deficit[pw.src_core] -= static_cast<int64_t>(
                    std::max<uint32_t>(1, pw.req.flit_paid));
            uint64_t now = static_cast<uint64_t>(g_soc_time);
            if (now >= pw.arrive_tick) {
                uint64_t wait = now - pw.arrive_tick;
                dbid_wait_sum += wait;
                dbid_max_wait = std::max(dbid_max_wait, wait);
            }
            if (dbid_policy == "rr") rr_cursor = (pw.src_core + 1) % kMaxSrc;
        }
    }

    void enqueue_write_comp(const chi_interface::CHIReqInfo& req) {
        PendingReply reply;
        reply.ready_ns = g_soc_time + ha_delay_ns(chi_interface::Rsp_CHANNEL);
        reply.send_rsp = true;
        reply.req = req;
        if (l2_on()) {
            double ready = reply.ready_ns + mem.l2_hit_ns;
            auto it = write_gate_.find(req.flit_txnid);
            if (it != write_gate_.end()) {
                ready = std::max(ready, it->second);
                write_gate_.erase(it);
            }
            mem_push(ready, reply);
            return;
        }
        replies_.push_back(reply);
    }

    void promote_held() {
        // Requests are appended with a fixed HA delay, so ready_ns is
        // nondecreasing. The first one that is still waiting implies the rest are too.
        std::deque<HeldReq> keep;
        while (!held_.empty() && held_.front().ready_ns <= g_soc_time) {
            auto held = held_.front();
            held_.pop_front();
            if (dbid_mode) {
                // Inferred table depth: one pending table of dbid_depth entries.
                if (dbid_uarch && dbid_pending.size() >= dbid_depth) {
                    keep.push_back(held);
                    continue;
                }
                PendingWrite pw;
                pw.req = held.req;
                pw.arrive_tick = static_cast<uint64_t>(g_soc_time);
                if (port_to_core) {
                    auto it = port_to_core->find(held.req.flit_srcid);
                    if (it != port_to_core->end()) pw.src_core = it->second;
                }
                pw.hop_dist = pw.src_core;
                dbid_pending.push_back(pw);
                continue;
            }
            if (held.req.flit_opcode == kWriteOp) {
                if (l2_on()) mem_write(held.req);
                accept_write_req(held.req);
                continue;
            }
            if (l2_on()) {
                mem_read(held.req);
                continue;
            }
            uint32_t beats = txn_beats(held.req);
            if (tx_queued(chi_interface::Dat_CHANNEL) + beats > tx_depth_[chi_interface::Dat_CHANNEL]) {
                keep.push_back(held);
                continue;
            }
            PendingReply reply;
            reply.ready_ns = g_soc_time;
            reply.dat_beats = beats;
            reply.req = held.req;
            replies_.push_back(reply);
        }
        if (!keep.empty()) {
            keep.insert(keep.end(), held_.begin(), held_.end());
            held_.swap(keep);
        }
    }

    void drain_noc() {
        chi_interface::CHIReqInfo req{};
        chi_interface::CHIRspInfo rsp{};
        chi_interface::CHISnpInfo snp{};
        chi_interface::CHIDatInfo dat{};
        for (uint32_t sub = 0; sub < port()->sub_count(chi_interface::Req_CHANNEL); ++sub) {
            while ((role != EndpointRole::Dio && role != EndpointRole::Sllc ||
                    ingress_req.size() < rx_depth_[0]) &&
                   chi_get_flit(chi_interface::Req_CHANNEL, &req, 0, sub)) {
                ++rx_req;
                if (role == EndpointRole::Ha) {
                    accept_read(req);
                } else if (l15_on()) {
                    HeldReq held;
                    held.req = req;
                    held.ready_ns = g_soc_time + mem.l15_lat_ns;
                    held_.push_back(held);
                    if (coc_cb) {
                        coc_mon.on_read_req(coc_p, txn_beats(req));
                        coc_owed_max = std::max(coc_owed_max, coc_mon.owed_beats());
                    }
                } else if (role == EndpointRole::Dio || role == EndpointRole::Sllc) {
                    ingress_req.push_back(req);
                }
            }
        }
        for (uint32_t sub = 0; sub < port()->sub_count(chi_interface::Rsp_CHANNEL); ++sub) {
            while ((role != EndpointRole::Dio && role != EndpointRole::Sllc ||
                    ingress_rsp.size() < rx_depth_[1]) &&
                   chi_get_flit(chi_interface::Rsp_CHANNEL, &rsp, 0, sub)) {
                ++rx_rsp;
                if (role == EndpointRole::Aic || role == EndpointRole::Coc) {
                    if (rsp.flit_opcode == kDbidOp) dbid_grants.push_back(rsp.flit_txnid);
                    else {
                        completed_rsp_.push_back(rsp.flit_txnid);
                        completed_rsp_cbusy_.push_back(rsp.flit_cbusy);
                    }
                }
                else if (role == EndpointRole::Dio || role == EndpointRole::Sllc)
                    ingress_rsp.push_back(rsp);
            }
        }
        for (uint32_t sub = 0; sub < port()->sub_count(chi_interface::Snp_CHANNEL); ++sub) {
            while ((role != EndpointRole::Dio && role != EndpointRole::Sllc ||
                    ingress_snp.size() < rx_depth_[2]) &&
                   chi_get_flit(chi_interface::Snp_CHANNEL, &snp, 0, sub)) {
                ++rx_snp;
                if (role == EndpointRole::Aic || role == EndpointRole::Coc)
                    completed_snp_.push_back(snp.flit_txnid);
                else if (role == EndpointRole::Dio || role == EndpointRole::Sllc)
                    ingress_snp.push_back(snp);
            }
        }
        for (uint32_t sub = 0; sub < port()->sub_count(chi_interface::Dat_CHANNEL); ++sub) {
            while ((role != EndpointRole::Dio && role != EndpointRole::Sllc ||
                    ingress_dat.size() < rx_depth_[3]) &&
                   chi_get_flit(chi_interface::Dat_CHANNEL, &dat, 0, sub)) {
                ++rx_dat;
                if (role == EndpointRole::Ha) {
                    auto it = write_beats_left_.find(dat.flit_txnid);
                    if (it != write_beats_left_.end()) {
                        if (it->second) --it->second;
                        if (it->second == 0) {
                            chi_interface::CHIReqInfo done{};
                            done.flit_srcid = dat.flit_srcid;
                            done.flit_tgtid = dat.flit_tgtid;
                            done.flit_txnid = dat.flit_txnid;
                            done.flit_addr = dat.flit_addr;
                            enqueue_write_comp(done);
                            write_beats_left_.erase(it);
                        }
                    } else {
                        ++early_write_dat_[dat.flit_txnid];
                    }
                } else if (role == EndpointRole::Aic || role == EndpointRole::Coc) {
                    completed_dat_.push_back(dat.flit_txnid);
                    completed_dat_cbusy_.push_back(dat.flit_cbusy);
                    completed_dat_src_.push_back(dat.flit_cbusy_src);
                } else if (role == EndpointRole::Dio || role == EndpointRole::Sllc) {
                    ingress_dat.push_back(dat);
                }
            }
        }
        if (role == EndpointRole::Ha || l15_on()) promote_held();
        if (l2_on()) drain_mem_wait();
        if (role == EndpointRole::Ha || l15_on()) tracked_max = std::max(tracked_max, tracked());
    }

    void service_replies() {
        if (role != EndpointRole::Ha && role != EndpointRole::Coc) return;
        std::deque<PendingReply> keep;
        while (!replies_.empty()) {
            auto reply = replies_.front();
            replies_.pop_front();
            if (reply.ready_ns > g_soc_time) {
                keep.push_back(reply);
                continue;
            }
            bool stalled = false;
            if (reply.send_rsp) {
                const int sub = pick_sub(chi_interface::Rsp_CHANNEL);
                if (tx_queued(chi_interface::Rsp_CHANNEL) > tx_depth_[chi_interface::Rsp_CHANNEL] ||
                    sub < 0) {
                    stalled = true;
                } else {
                    chi_interface::CHIRspInfo rsp{};
                    rsp.flit_srcid = encoded_port;
                    rsp.flit_tgtid = reply.req.flit_srcid;
                    rsp.flit_txnid = reply.req.flit_txnid;
                    rsp.flit_addr = reply.req.flit_addr;
                    reset_route(rsp);
                    send_rsp_on(rsp, sub);
                    ++tx_rsp;
                    reply.send_rsp = false;
                }
            }
            if (!stalled && reply.dat_beats) {
                const int sub = pick_dat_sub(false);
                if (sub < 0 || !take_rd(flit_bytes)) {
                    stalled = true;
                } else {
                    chi_interface::CHIDatInfo dat{};
                    dat.flit_srcid = encoded_port;
                    dat.flit_tgtid = reply.req.flit_srcid;
                    dat.flit_txnid = reply.req.flit_txnid;
                    dat.flit_addr = reply.req.flit_addr;
                    // A transaction smaller than one flit marks how many top-die beats are valid.
                    if (reply.req.flit_paid && reply.req.flit_paid * kBeatBytes < flit_bytes)
                        dat.flit_paid = reply.req.flit_paid;
                    if (coc_cb && l15_on()) {
                        const uint32_t lv = coc_mon.stamp(coc_p, 0);
                        dat.flit_cbusy = lv;
                        ++coc_level_sent[lv];
                        coc_mon.on_read_dat();
                    }
                    if (coc_mark && l15_on()) dat.flit_cbusy_src = kCbusySrcCoc;
                    reset_route(dat);
                    send_dat_on(dat, sub);
                    ++tx_dat;
                    tx_dat_bytes += flit_bytes;
                    const uint64_t win = static_cast<uint64_t>(g_soc_time / 1000.0);
                    if (win != tx_win_idx) { tx_win_idx = win; tx_win_bytes = 0; }
                    tx_win_bytes += flit_bytes;
                    if (tx_win_bytes > tx_win_max) tx_win_max = tx_win_bytes;
                    --reply.dat_beats;
                }
            }
            if (reply.send_rsp || reply.dat_beats) keep.push_back(reply);
            else if (dbid_mode && outstanding_grants) --outstanding_grants;
        }
        replies_.swap(keep);
    }

 public:
    std::deque<uint32_t> completed_rsp_;
    std::deque<uint32_t> completed_dat_;
    // CBusy of each completed_dat_ entry, popped in lockstep (lbw reads the level of the last beat).
    std::deque<uint32_t> completed_dat_cbusy_;
    std::deque<uint32_t> completed_dat_src_;  // flit_cbusy_src of each completed_dat_ entry, same lockstep
    std::deque<uint32_t> completed_snp_;
    std::deque<uint32_t> completed_rsp_cbusy_;  // CBusy of each completed_rsp_ entry, in lockstep
};

} // namespace soc_sim
