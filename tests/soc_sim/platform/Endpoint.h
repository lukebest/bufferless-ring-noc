#pragma once
#include "Afifo.h"
#include "CHIPort.h"
#include "ChiModule.h"
#include "CongestionCtrl.h"
#include "TDaw.h++"
#include <cstdint>
#include <deque>
#include <string>
#include <type_traits>
#include <unordered_map>
#include <vector>

namespace soc_sim {

// Per-tick DAT tokens matching 3DIO mux egress (1 flit/link/tick), plus a
// bottom-NoC DAT occupancy cap. The reconstructed bufferless ring has no
// end-to-end DAT credit loop; unconstrained 8-beat/512-os inject fills
// ChangeRing output buffers and livelocks.
inline uint32_t g_cross_dat_tokens = 0;
inline uint32_t g_bottom_dat_inflight = 0;
inline uint32_t g_bottom_dat_cap = 48;
inline uint32_t g_bottom_dat_in[2] = {0, 0};
inline uint32_t g_bottom_dat_cap_each = 48;
inline uint32_t g_bottom_req_in[2] = {0, 0};
inline uint32_t g_bottom_req_cap_each = 48;
// Write DAT leaves the source before it is visible to the bottom-ring cap.
// Count it at injection so the cap can stop a top-ring backlog.
inline uint32_t g_src_dat_out = 0;
// Source-side DAT accounting changes write timing versus the historical
// cap-only baseline. Keep it opt-in so the default off run stays tick-identical.
inline bool g_src_account = false;

inline int bottom_dat_idx(uint32_t die_id) {
    if (die_id < 12) return -1;
    int idx = static_cast<int>(die_id - 12);
    return idx < 2 ? idx : -1;
}
inline bool bottom_dat_can_inject(uint32_t die_id) {
    if (!g_bottom_dat_cap_each) return true;
    int idx = bottom_dat_idx(die_id);
    if (idx < 0) return g_bottom_dat_inflight < g_bottom_dat_cap;
    return g_bottom_dat_in[idx] < g_bottom_dat_cap_each;
}
inline void bottom_dat_add(uint32_t die_id, int delta) {
    if (delta > 0) ++g_bottom_dat_inflight;
    else if (g_bottom_dat_inflight) --g_bottom_dat_inflight;
    int idx = bottom_dat_idx(die_id);
    if (idx < 0) return;
    if (delta > 0) ++g_bottom_dat_in[idx];
    else if (g_bottom_dat_in[idx]) --g_bottom_dat_in[idx];
}
inline bool bottom_req_can_inject(uint32_t die_id) {
    int idx = bottom_dat_idx(die_id);
    if (idx < 0) return true;
    return g_bottom_req_in[idx] < g_bottom_req_cap_each;
}
inline void bottom_req_add(uint32_t die_id, int delta) {
    int idx = bottom_dat_idx(die_id);
    if (idx < 0) return;
    if (delta > 0) ++g_bottom_req_in[idx];
    else if (g_bottom_req_in[idx]) --g_bottom_req_in[idx];
}

enum class EndpointRole { Aic, Coc, Ha, Dio, Sllc, Stars, Other };

struct PendingReply {
    uint64_t ready_tick = 0;
    uint32_t dat_beats = 0;
    bool send_rsp = false;
    bool hold_grant = false;
    chi_interface::CHIReqInfo req{};
};

class Endpoint : public chi_public_modules::ChiModule {
 public:
    EndpointRole role = EndpointRole::Other;
    uint32_t die_id = 0;
    uint32_t raw_port = 0;
    uint32_t encoded_port = 0;
    uint32_t freq_div = 1;
    uint32_t ha_service_delay = 8;
    uint32_t service_delay = 8;
    uint32_t beats_per_txn = 1;
    bool responder = false;
    uint64_t rx_req = 0, rx_rsp = 0, rx_snp = 0, rx_dat = 0;
    uint64_t tx_req = 0, tx_rsp = 0, tx_snp = 0, tx_dat = 0;
    uint64_t credit_grants = 0;
    uint64_t blocked_sends = 0;
    std::deque<chi_interface::CHIReqInfo> ingress_req;
    std::deque<chi_interface::CHIRspInfo> ingress_rsp;
    std::deque<chi_interface::CHISnpInfo> ingress_snp;
    std::deque<chi_interface::CHIDatInfo> ingress_dat;
    std::deque<PendingReply> replies;
    std::deque<uint32_t> completed_txns;
    std::deque<uint32_t> completed_dat;
    std::deque<uint32_t> completed_snp;
    std::unordered_map<uint32_t, uint32_t> write_beats_left;
    std::unordered_map<uint32_t, uint32_t> early_write_dat;
    bool dbid_mode = false;
    uint32_t dbid_depth = 8;
    uint32_t dbid_read_depth = 2;
    uint32_t dbid_min_depth = 1;
    uint32_t dbid_max_depth = 32;
    uint32_t dbid_adjust_window = 64;
    uint32_t dynamic_dbid_depth = 8;
    uint32_t dynamic_dbid_read_depth = 2;
    bool adaptive_dbid = false;
    std::string dbid_policy = "fcfs";
    static constexpr uint32_t kMaxSrc = 128;
    uint32_t my_cs = 0;
    const std::unordered_map<uint32_t, uint32_t>* port_to_core = nullptr;
    const std::unordered_map<uint32_t, uint32_t>* port_to_cs = nullptr;
    struct PendingWrite {
        chi_interface::CHIReqInfo req{};
        uint32_t src_core = 0;
        uint32_t hop_dist = 0;
        uint64_t arrive_tick = 0;
    };
    struct DbidGrant {
        uint32_t txn_id = 0;
        uint32_t tgt_enc = 0;
    };
    std::deque<PendingWrite> dbid_pending;
    std::deque<DbidGrant> dbid_grants;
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

    void configure_all_capacity(uint32_t cap) {
        for (uint32_t ch = 0; ch < 4; ++ch) {
            auto channel = static_cast<chi_interface::EChannelType>(ch);
            for (uint32_t sub = 0; sub < port()->sub_count(channel); ++sub)
                port()->configure_receive_capacity(channel, cap, sub);
        }
    }

    static void reset_route(chi_interface::CHIFlitFields& f) {
        f.flit_router = {};
        f.m_isVringDetour = false;
        f.ctrl = {};
    }

    template <class T>
    void accept_ingress(T flit) {
        reset_route(flit);
        if constexpr (std::is_same_v<T, chi_interface::CHIReqInfo>) ingress_req.push_back(flit);
        if constexpr (std::is_same_v<T, chi_interface::CHIRspInfo>) ingress_rsp.push_back(flit);
        if constexpr (std::is_same_v<T, chi_interface::CHISnpInfo>) ingress_snp.push_back(flit);
        if constexpr (std::is_same_v<T, chi_interface::CHIDatInfo>) ingress_dat.push_back(flit);
    }

    bool try_send_req(chi_interface::CHIReqInfo flit) {
        reset_route(flit);
        if ((role == EndpointRole::Dio && die_id >= 12 && !bottom_req_can_inject(die_id)) ||
            !chi_exist_credit(chi_interface::Req_CHANNEL)) {
            ++blocked_sends;
            return false;
        }
        chi_send_req(flit);
        ++tx_req;
        if (role == EndpointRole::Dio && die_id >= 12) bottom_req_add(die_id, 1);
        return true;
    }
    bool try_send_rsp(chi_interface::CHIRspInfo flit) {
        reset_route(flit);
        if (!chi_exist_credit(chi_interface::Rsp_CHANNEL)) {
            ++blocked_sends;
            return false;
        }
        chi_send_rsp(flit);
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
        if (!chi_exist_credit(chi_interface::Dat_CHANNEL)) {
            ++blocked_sends;
            return false;
        }
        chi_send_dat(flit);
        ++tx_dat;
        if (role == EndpointRole::Dio && die_id >= 12) bottom_dat_add(die_id, 1);
        return true;
    }

    void work_phase() override {
        drain_noc();
        schedule_dbid();
        service_replies();
        grant_credits();
    }

 private:
    static constexpr uint32_t kWriteOp = 1;
    static constexpr uint32_t kDbidOp = 2;

    static uint32_t hop_ring(uint32_t a, uint32_t b, uint32_t n = 21) {
        uint32_t d = (a + n - b) % n;
        uint32_t e = (b + n - a) % n;
        return d < e ? d : e;
    }

    uint32_t src_grant_count(uint32_t src) const {
        return src < kMaxSrc ? grants_by_src[src] : 0;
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
        if (dbid_policy == "maxdef") {
            size_t best = 0;
            for (size_t i = 1; i < dbid_pending.size(); ++i) {
                const auto& a = dbid_pending[i];
                const auto& b = dbid_pending[best];
                uint32_t ga = src_grant_count(a.src_core);
                uint32_t gb = src_grant_count(b.src_core);
                if (ga < gb || (ga == gb && a.arrive_tick < b.arrive_tick)) best = i;
            }
            return static_cast<int>(best);
        }
        if (dbid_policy == "age") {
            uint64_t now = static_cast<uint64_t>(g_soc_time);
            size_t best = 0;
            uint64_t best_age = now >= dbid_pending[0].arrive_tick
                                    ? now - dbid_pending[0].arrive_tick : 0;
            for (size_t i = 1; i < dbid_pending.size(); ++i) {
                uint64_t age = now >= dbid_pending[i].arrive_tick
                                   ? now - dbid_pending[i].arrive_tick : 0;
                if (age > best_age ||
                    (age == best_age && dbid_pending[i].hop_dist > dbid_pending[best].hop_dist)) {
                    best = i;
                    best_age = age;
                }
            }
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
                const auto sa = dbid_pending[i].src_core;
                const auto sb = dbid_pending[best].src_core;
                const int64_t da = sa < kMaxSrc ? wdrr_deficit[sa] : 0;
                const int64_t db = sb < kMaxSrc ? wdrr_deficit[sb] : 0;
                if (da > db ||
                    (da == db && dbid_pending[i].arrive_tick < dbid_pending[best].arrive_tick))
                    best = i;
            }
            return static_cast<int>(best);
        }
        if (dbid_policy == "far") {
            size_t best = 0;
            for (size_t i = 1; i < dbid_pending.size(); ++i) {
                const auto& a = dbid_pending[i];
                const auto& b = dbid_pending[best];
                if (a.hop_dist > b.hop_dist ||
                    (a.hop_dist == b.hop_dist && a.arrive_tick < b.arrive_tick))
                    best = i;
            }
            return static_cast<int>(best);
        }
        return 0;
    }

    void apply_write_beats(const chi_interface::CHIReqInfo& req) {
        uint32_t beats = req.flit_paid ? req.flit_paid : beats_per_txn;
        if (!beats) beats = 1;
        auto early = early_write_dat.find(req.flit_txnid);
        uint32_t already = early == early_write_dat.end() ? 0 : early->second;
        if (early != early_write_dat.end()) early_write_dat.erase(early);
        if (already >= beats) {
            enqueue_write_comp(req);
            if (dbid_mode && outstanding_grants) --outstanding_grants;
        } else {
            write_beats_left[req.flit_txnid] = beats - already;
        }
    }

    void schedule_dbid() {
        if (!dbid_mode) return;
        if (!responder && role != EndpointRole::Ha) return;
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
                avg_wait > static_cast<double>(service_delay * 8)) {
                depth = std::max(dbid_min_depth, static_cast<uint32_t>(depth * 3 / 4));
            } else if (!dbid_pending.empty() && grant_delta >= depth) {
                depth = std::min(dbid_max_depth, depth + 1);
            }
            dbid_last_adjust_grants = dbid_grants_issued;
            dbid_last_adjust_wait = dbid_wait_sum;
            ++dbid_adjustments;
        }
        const bool write_pending = !dbid_pending.empty() && dbid_pending.front().req.flit_opcode == kWriteOp;
        const uint32_t depth = adaptive_dbid
                                   ? (write_pending ? dynamic_dbid_depth : dynamic_dbid_read_depth)
                                   : (write_pending ? dbid_depth : dbid_read_depth);
        while (outstanding_grants < depth && !dbid_pending.empty()) {
            int idx = pick_dbid_index();
            if (idx < 0) break;
            PendingWrite pw = dbid_pending[static_cast<size_t>(idx)];
            dbid_pending.erase(dbid_pending.begin() + idx);
            const bool is_write = pw.req.flit_opcode == kWriteOp;
            if (is_write) {
                if (!chi_exist_credit(chi_interface::Rsp_CHANNEL)) {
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
                chi_send_rsp(rsp);
                ++tx_rsp;
                ++outstanding_grants;
                apply_write_beats(pw.req);
            } else {
                ++outstanding_grants;
                enqueue_read_reply(pw.req, true);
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

    void grant_credits() {
        for (uint32_t ch = 0; ch < 4; ++ch) {
            auto channel = static_cast<chi_interface::EChannelType>(ch);
            for (uint32_t sub = 0; sub < port()->sub_count(channel); ++sub) {
                if (port()->outstanding_reservations(channel, sub) < 512) {
                    try {
                        chi_send_credit(channel, 0, sub);
                        ++credit_grants;
                    } catch (...) {
                    }
                }
            }
        }
    }

    void enqueue_read_reply(const chi_interface::CHIReqInfo& req, bool hold_grant = false) {
        PendingReply reply;
        reply.ready_tick = static_cast<uint64_t>(g_soc_time) + service_delay;
        reply.dat_beats = req.flit_paid ? req.flit_paid : beats_per_txn;
        if (!reply.dat_beats) reply.dat_beats = 1;
        reply.hold_grant = hold_grant;
        reply.req = req;
        replies.push_back(reply);
    }

    void enqueue_write_comp(const chi_interface::CHIReqInfo& req) {
        PendingReply reply;
        reply.ready_tick = static_cast<uint64_t>(g_soc_time) + service_delay;
        reply.send_rsp = true;
        reply.req = req;
        replies.push_back(reply);
    }

    void drain_noc() {
        chi_interface::CHIReqInfo req{};
        chi_interface::CHIRspInfo rsp{};
        chi_interface::CHISnpInfo snp{};
        chi_interface::CHIDatInfo dat{};
        for (uint32_t sub = 0; sub < port()->sub_count(chi_interface::Req_CHANNEL); ++sub) {
            while (chi_get_flit(chi_interface::Req_CHANNEL, &req, 0, sub)) {
                ++rx_req;
                if (role == EndpointRole::Ha || responder) {
                    if (role == EndpointRole::Ha) bottom_req_add(die_id, -1);
                    if (req.flit_opcode == kWriteOp) {
                        if (dbid_mode) {
                            PendingWrite pw;
                            pw.req = req;
                            if (port_to_core) {
                                auto it = port_to_core->find(req.flit_srcid);
                                if (it != port_to_core->end()) pw.src_core = it->second;
                            }
                            if (port_to_cs) {
                                auto it = port_to_cs->find(req.flit_srcid);
                                uint32_t src_cs = it != port_to_cs->end() ? it->second : 0;
                                pw.hop_dist = hop_ring(src_cs, my_cs);
                            }
                            pw.arrive_tick = static_cast<uint64_t>(g_soc_time);
                            dbid_pending.push_back(pw);
                        } else {
                            apply_write_beats(req);
                        }
                    } else if (dbid_mode) {
                        PendingWrite pw;
                        pw.req = req;
                        if (port_to_core) {
                            auto it = port_to_core->find(req.flit_srcid);
                            if (it != port_to_core->end()) pw.src_core = it->second;
                        }
                        if (port_to_cs) {
                            auto it = port_to_cs->find(req.flit_srcid);
                            uint32_t src_cs = it != port_to_cs->end() ? it->second : 0;
                            pw.hop_dist = hop_ring(src_cs, my_cs);
                        }
                        pw.arrive_tick = static_cast<uint64_t>(g_soc_time);
                        dbid_pending.push_back(pw);
                    } else {
                        enqueue_read_reply(req);
                    }
                } else if (role == EndpointRole::Dio || role == EndpointRole::Sllc) {
                    ingress_req.push_back(req);
                }
            }
        }
        for (uint32_t sub = 0; sub < port()->sub_count(chi_interface::Rsp_CHANNEL); ++sub) {
            while (chi_get_flit(chi_interface::Rsp_CHANNEL, &rsp, 0, sub)) {
                ++rx_rsp;
                if ((role == EndpointRole::Aic || role == EndpointRole::Coc) && !responder) {
                    if (dbid_mode && rsp.flit_opcode == kDbidOp)
                        dbid_grants.push_back({rsp.flit_txnid, rsp.flit_srcid});
                    else
                        completed_txns.push_back(rsp.flit_txnid);
                }
                else if (role == EndpointRole::Dio || role == EndpointRole::Sllc)
                    ingress_rsp.push_back(rsp);
            }
        }
        for (uint32_t sub = 0; sub < port()->sub_count(chi_interface::Snp_CHANNEL); ++sub) {
            while (chi_get_flit(chi_interface::Snp_CHANNEL, &snp, 0, sub)) {
                ++rx_snp;
                if ((role == EndpointRole::Aic || role == EndpointRole::Coc) && !responder)
                    completed_snp.push_back(snp.flit_txnid);
                else if (role == EndpointRole::Dio || role == EndpointRole::Sllc)
                    ingress_snp.push_back(snp);
            }
        }
        for (uint32_t sub = 0; sub < port()->sub_count(chi_interface::Dat_CHANNEL); ++sub) {
            while (chi_get_flit(chi_interface::Dat_CHANNEL, &dat, 0, sub)) {
                ++rx_dat;
                if (role == EndpointRole::Ha || responder) {
                    if (role == EndpointRole::Ha) {
                        bottom_dat_add(die_id, -1);
                        if (g_src_dat_out) --g_src_dat_out;
                    }
                    auto it = write_beats_left.find(dat.flit_txnid);
                    if (it != write_beats_left.end()) {
                        if (it->second) --it->second;
                        if (it->second == 0) {
                            chi_interface::CHIReqInfo req{};
                            req.flit_srcid = dat.flit_srcid;
                            req.flit_tgtid = dat.flit_tgtid;
                            req.flit_txnid = dat.flit_txnid;
                            req.flit_addr = dat.flit_addr;
                            enqueue_write_comp(req);
                            write_beats_left.erase(it);
                            if (dbid_mode && outstanding_grants) --outstanding_grants;
                        }
                    } else {
                        ++early_write_dat[dat.flit_txnid];
                    }
                } else if (role == EndpointRole::Dio && die_id >= 12) {
                    bottom_dat_add(die_id, -1);
                    ingress_dat.push_back(dat);
                } else if (role == EndpointRole::Aic || (role == EndpointRole::Coc && !responder)) {
                    completed_dat.push_back(dat.flit_txnid);
                } else if (role == EndpointRole::Dio || role == EndpointRole::Sllc) {
                    ingress_dat.push_back(dat);
                }
            }
        }
    }

    void service_replies() {
        uint64_t now = static_cast<uint64_t>(g_soc_time);
        std::deque<PendingReply> keep;
        while (!replies.empty()) {
            auto reply = replies.front();
            replies.pop_front();
            if (reply.ready_tick > now) {
                keep.push_back(reply);
                continue;
            }
            bool stalled = false;
            if (reply.send_rsp) {
                if (!chi_exist_credit(chi_interface::Rsp_CHANNEL)) {
                    stalled = true;
                } else {
                    chi_interface::CHIRspInfo rsp{};
                    rsp.flit_srcid = encoded_port;
                    rsp.flit_tgtid = reply.req.flit_srcid;
                    rsp.flit_txnid = reply.req.flit_txnid;
                    rsp.flit_addr = reply.req.flit_addr;
                    reset_route(rsp);
                    chi_send_rsp(rsp);
                    ++tx_rsp;
                    reply.send_rsp = false;
                }
            }
            if (!stalled && reply.dat_beats) {
                const bool gate_bottom = role == EndpointRole::Ha &&
                    (!g_cross_dat_tokens || !bottom_dat_can_inject(die_id));
                const bool rate_hold =
                    !gate_bottom && chi_exist_credit(chi_interface::Dat_CHANNEL) &&
                    g_congestion && role == EndpointRole::Ha &&
                    !g_congestion->admit_raw(die_id, raw_port, true);
                if (rate_hold || gate_bottom || !chi_exist_credit(chi_interface::Dat_CHANNEL)) {
                    stalled = true;
                } else {
                    chi_interface::CHIDatInfo dat{};
                    dat.flit_srcid = encoded_port;
                    dat.flit_tgtid = reply.req.flit_srcid;
                    dat.flit_txnid = reply.req.flit_txnid;
                    dat.flit_addr = reply.req.flit_addr;
                    reset_route(dat);
                    chi_send_dat(dat);
                    ++tx_dat;
                    --reply.dat_beats;
                    if (role == EndpointRole::Ha) {
                        bottom_dat_add(die_id, 1);
                        if (g_cross_dat_tokens) --g_cross_dat_tokens;
                    }
                    if (!reply.dat_beats && reply.hold_grant && outstanding_grants)
                        --outstanding_grants;
                }
            }
            if (reply.send_rsp || reply.dat_beats) keep.push_back(reply);
        }
        replies.swap(keep);
    }
};

} // namespace soc_sim
