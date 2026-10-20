#pragma once
#include "TCsHighWay.h"
#include "TCrossStation.h"
#include "TMultiRing.h"
#include "TNetwork.h"
#include "TNetworkInterfaceRbrg.h"
#include "TRing.h"
#include "TRingConfig.h"
#include "CHIPort.h"
#include "ChiModule.h"
#include <deque>
#include <memory>
#include <string>
#include <vector>

namespace dram3d {

inline constexpr uint32_t kCores = 48;
inline constexpr uint32_t kRows = 6;
inline constexpr uint32_t kCols = 8;
inline constexpr uint32_t kRings = 14;
inline constexpr double kPeriodNs = 0.5;  // 2 GHz
inline constexpr uint32_t kFlitBytes = 64;
inline constexpr uint32_t kVaultLat = 40;
inline constexpr uint32_t kVaultBw = 2;       // 256 GB/s at 64 B, 2 GHz
inline constexpr uint32_t kRespQueue = 32;
inline constexpr uint32_t kStaging = 10;
inline constexpr uint32_t kPullPerCycle = 2;  // receive FIFO -> SRAM
inline constexpr uint32_t kTurnMark = 7;      // flit_cbusy_src value meaning a reserved turn

inline uint32_t row_of(uint32_t id) { return id / kCols; }
inline uint32_t col_of(uint32_t id) { return id % kCols; }
inline uint32_t h_ring(uint32_t row) { return row; }
inline uint32_t v_ring(uint32_t col) { return kRows + col; }

enum class Op { Read, Write };
enum class Pattern { Uniform, Hotspot };

struct CoreState {
    uint32_t generated = 0;
    uint32_t completed = 0;
    uint32_t inflight = 0;
    std::deque<uint32_t> waiting;
    uint32_t tokens[kRings] = {};
    uint64_t first_inject = ~0ull;
    uint64_t last_complete = 0;
    uint64_t lat_sum = 0;
    uint64_t rng = 1;
    bool hotspot_src = false;
};

struct Completion {
    uint64_t cycle = 0;
    uint32_t src = 0;
    uint32_t dst = 0;
    uint32_t lat = 0;
    bool hotspot_src = false;
};

class Soc3d {
 public:
    std::string config_root;
    std::string output_dir;
    std::string scheme = "doc";
    Op op = Op::Read;
    Pattern pattern = Pattern::Uniform;
    bool open_loop = false;
    double inject_prob = 0.1;
    uint64_t inject_seed = 1;
    uint64_t max_cycles = 20000;
    uint64_t warmup = 3000;
    uint32_t txns_per_core = 512;
    uint32_t window = 32;
    uint32_t hotspot_sources = 8;
    uint32_t hotspot_vault = 0;
    uint32_t epoch = 16;
    uint32_t ctrl_latency = 4;
    bool fix_routes = false;

    void configure(const std::string& cfg, const std::string& out);
    int probe();
    int run();

 private:
    struct Node {
        chi_public_modules::ChiModule mod;
        uint32_t raw = 0;
        uint32_t encoded = 0;
        explicit Node(std::string name) : mod(std::move(name)) {}
    };
    struct VaultItem {
        uint32_t src = 0;
        uint32_t txn = 0;
        uint64_t ready = 0;
        bool is_dat = false;
    };
    struct Live {
        uint32_t src = 0;
        uint32_t dst = 0;
        uint32_t txn = 0;
        uint64_t gen = 0;
    };
    struct DelayedGrant {
        uint64_t apply = 0;
        uint32_t core = 0;
        uint32_t macro = 0;
        uint32_t n = 0;
        uint32_t row = 0;
        uint32_t col = 0;
    };

    chi_interface::TSocCfg cfg_;
    std::vector<soc_platform::DIE_TYPE> die_types_;
    std::unique_ptr<totem_v2_chi_ring::TMultiRing> noc_;
    std::vector<std::unique_ptr<Node>> nodes_;
    CoreState cores_[kCores];
    std::deque<VaultItem> staging_[kCores];
    std::deque<VaultItem> vault_[kCores];
    std::deque<VaultItem> resp_[kCores];
    std::vector<Live> live_;
    std::vector<Completion> done_;
    std::deque<DelayedGrant> grants_;
    uint64_t ticks_ = 0;
    uint64_t offered_ = 0;
    uint64_t accepted_ = 0;
    uint64_t completed_ = 0;
    uint64_t blocked_ = 0;
    uint64_t token_blocked_ = 0;
    uint64_t vault_stall_ = 0;
    uint64_t measure_done_ = 0;
    uint64_t measure_lat_ = 0;
    uint64_t hw_occ_sum_ = 0;
    uint64_t hw_cap_sum_ = 0;
    uint64_t hw_samples_ = 0;
    uint32_t next_txn_ = 1;

    uint32_t encode(uint32_t raw) const;
    void build();
    void connect();
    void clear_fc();
    bool bernoulli(CoreState& c, double p);
    uint32_t pick_dst(uint32_t src);
    bool cross_ring(uint32_t src, uint32_t dst) const;
    uint32_t dst_macro(uint32_t src, uint32_t dst) const;
    totem_v2_chi_ring::TNetworkInterfaceRbrg* switch_at(uint32_t channel, uint32_t row, uint32_t col);
    void step();
    void inject();
    bool send_request(uint32_t src, uint32_t dst);
    void pull();
    void vaults();
    void arbitrate();
    void apply_grants();
    void sample_highway();
    void finish_one(uint32_t dst_core, uint32_t src, uint32_t txn);
    bool all_done() const;
    void write_outputs();
    static const char* port_name(uint32_t p);
};

}  // namespace dram3d
