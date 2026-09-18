#pragma once
#include <cstdint>
#include <deque>
#include <stdexcept>

// Cross-clock FIFO abstract: Latency 6, Depth 15 from noc_setup.md.
template <class T>
class Afifo {
 public:
  static constexpr uint32_t kLatency = 6;
  static constexpr uint32_t kDepth = 15;

  bool try_push(const T& value, uint64_t now) {
    if (pipe_.size() >= kDepth) return false;
    pipe_.push_back({value, now + kLatency});
    return true;
  }
  bool ready(uint64_t now) const { return !pipe_.empty() && pipe_.front().ready_at <= now; }
  T pop() {
    if (pipe_.empty()) throw std::logic_error("Afifo empty");
    T value = pipe_.front().value;
    pipe_.pop_front();
    return value;
  }
  uint32_t size() const { return static_cast<uint32_t>(pipe_.size()); }

 private:
  struct Item {
    T value;
    uint64_t ready_at = 0;
  };
  std::deque<Item> pipe_;
};
