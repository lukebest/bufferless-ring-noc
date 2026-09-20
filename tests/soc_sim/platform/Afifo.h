#pragma once
#include <cstdint>
#include <deque>
#include <stdexcept>

// Cross-clock FIFO: Latency 6, Depth 15 from noc_setup.md.
template <class T>
class Afifo {
 public:
    uint32_t latency = 6;
    uint32_t depth = 15;

    bool try_push(const T& value, uint64_t ready_at) {
        if (pipe_.size() >= depth) return false;
        pipe_.push_back({value, ready_at});
        return true;
    }
    void push_front(const T& value, uint64_t ready_at) {
        pipe_.push_front({value, ready_at});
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
