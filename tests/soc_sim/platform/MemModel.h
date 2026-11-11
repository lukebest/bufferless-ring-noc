#pragma once
// Behavioural L2 at the HA (the bottom-die home) and L1.5 hit service at a top-die COC.
//
// l2_mode 0 keeps the legacy HA (fixed pipeline, no memory). Every request of a run sees the same
// outcome: 1 hit, 2 miss with allocate and a clean victim (no write-back), 3 miss with allocate and a
// dirty victim of the request size (one HBM write-back). The HBM behind each HA is one FIFO server:
// an access of B bytes holds it for B / hbm_bw and read data comes back hbm_lat_ns after its slot.
// Misses fill whole sectors; a write smaller than a sector first reads the sector (partial_fill).
//
// Nothing here depends on the simulator; Endpoint (role Ha) calls these with the current time.
#include <algorithm>
#include <cstdint>

namespace soc_sim {

struct MemParams {
    uint32_t l2_mode = 0;
    double l2_hit_ns = 20;
    double hbm_lat_ns = 100;
    double hbm_bw = 134;          // B/ns per HA, shared by reads and writes (hardware_setup 2.2)
    uint32_t sector_bytes = 128;  // 512 B line, 4 sectors (hardware_setup 2.5)
    bool partial_fill = true;
    bool l15 = false;       // COC answers reads itself (all L1.5 hits)
    double l15_lat_ns = 20;
    double l15_bw = 160;    // B/ns per COC port: one 64 B flit per 2.5 GHz top-ring cycle
};

struct HbmServer {
    double free_ns = 0;
    double busy_ns = 0;
    uint64_t rd_bytes = 0;
    uint64_t wr_bytes = 0;

    // Queue one access behind the earlier ones; returns the end of its slot.
    double slot(const MemParams& p, uint32_t bytes, bool write, double earliest) {
        const double start = std::max(earliest, free_ns);
        const double xfer = bytes / p.hbm_bw;
        free_ns = start + xfer;
        busy_ns += xfer;
        (write ? wr_bytes : rd_bytes) += bytes;
        return free_ns;
    }
};

inline uint32_t sector_round(const MemParams& p, uint32_t bytes) {
    const uint32_t s = p.sector_bytes ? p.sector_bytes : 1;
    return (bytes + s - 1) / s * s;
}

// Time the data of a read of `bytes`, looked up at `now`, is ready to leave the HA.
inline double mem_read_ready(const MemParams& p, HbmServer& hbm, uint32_t bytes, double now) {
    const double lookup = now + p.l2_hit_ns;
    if (p.l2_mode < 2) return lookup;
    const double ready = hbm.slot(p, sector_round(p, bytes), false, lookup) + p.hbm_lat_ns;
    if (p.l2_mode == 3) hbm.slot(p, bytes, true, lookup);
    return ready;
}

// Miss-allocate work a write accepted at `now` must finish before its Comp: the sector fill of a
// partial write and the victim write-back that frees the line. 0 = nothing to wait for.
inline double mem_write_gate(const MemParams& p, HbmServer& hbm, uint32_t bytes, double now) {
    if (p.l2_mode < 2) return 0;
    const double lookup = now + p.l2_hit_ns;
    double gate = 0;
    if (p.partial_fill && bytes % (p.sector_bytes ? p.sector_bytes : 1))
        gate = hbm.slot(p, sector_round(p, bytes), false, lookup) + p.hbm_lat_ns;
    if (p.l2_mode == 3) gate = std::max(gate, hbm.slot(p, bytes, true, lookup));
    return gate;
}

}  // namespace soc_sim
