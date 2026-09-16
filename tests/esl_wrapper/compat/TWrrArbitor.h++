#pragma once
#include <cstdint>
#include <numeric>
#include <stdexcept>
#include <vector>
// External deterministic weighted round robin; original arbiter unavailable.
// Tested single-ring ordinary routes do not call getNext() on these arbiters.
class TWrrArbitor {
 public:
  void init(uint32_t count, const std::vector<uint32_t>& weights, uint32_t seed = 0) {
    if (count != weights.size() || !count) throw std::invalid_argument("WRR weight count");
    weights_ = weights; total_ = std::accumulate(weights.begin(),weights.end(),uint64_t{0});
    if (!total_) throw std::invalid_argument("WRR all weights zero");
    cursor_ = seed % total_;
  }
  uint32_t getNext() {
    if (weights_.empty()) return 0; // TBridge explicitly relies on this reset behavior.
    uint64_t slot = cursor_; cursor_ = (cursor_ + 1) % total_;
    for (uint32_t i = 0; i < weights_.size(); ++i) { if (slot < weights_[i]) return i; slot -= weights_[i]; }
    throw std::logic_error("WRR weight accounting");
  }
 private:
  std::vector<uint32_t> weights_;
  uint64_t total_ = 0, cursor_ = 0;
};
