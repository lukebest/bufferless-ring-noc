#pragma once
// CHI transport used by soc_sim. Same credit/commit contract as the ESL wrapper,
// but unicast validation is relaxed so V-ring detour and DMT bits can pass.
#include "chi_common.h"
#include "TDaw.h++"
#include <algorithm>
#include <array>
#include <cstdint>
#include <deque>
#include <limits>
#include <memory>
#include <optional>
#include <stdexcept>
#include <string>
#include <variant>
#include <vector>

namespace chi_interface {
class CHIPort {
 public:
  using Flit = std::variant<CHIReqInfo, CHIRspInfo, CHISnpInfo, CHIDatInfo>;
  explicit CHIPort(const std::vector<uint32_t>& sub_counts = {1, 1, 1, 1}) {
    if (sub_counts.size() != 4) throw std::invalid_argument("CHIPort needs four channels");
    for (uint32_t ch = 0; ch < 4; ++ch) lanes_[ch].resize(sub_counts[ch]);
    registry().push_back(this);
  }
  ~CHIPort() {
    if (opposite_) opposite_->opposite_ = nullptr;
    auto& r = registry();
    r.erase(std::remove(r.begin(), r.end(), this), r.end());
  }
  CHIPort(const CHIPort&) = delete;
  CHIPort& operator=(const CHIPort&) = delete;
  void setOppositePort(CHIPort* other) {
    if (!other || other == this || opposite_ || other->opposite_)
      throw std::logic_error("CHIPort connection invalid or already connected");
    for (uint32_t ch = 0; ch < 4; ++ch)
      if (lanes_[ch].size() != other->lanes_[ch].size())
        throw std::invalid_argument("CHIPort subchannel mismatch");
    opposite_ = other;
    other->opposite_ = this;
  }
  void configure_receive_capacity(EChannelType channel, uint32_t capacity, uint32_t sub = 0) {
    auto& l = lane(channel, sub);
    if (capacity == 0 || l.granted_total || l.consumed_total)
      throw std::logic_error("configure positive receive capacity before any credit is granted");
    l.receive_capacity = capacity;
  }
  bool exist_credit(EChannelType ch, uint32_t sub = 0) const {
    const auto& l = lane(ch, sub);
    return l.tx_credit != 0 && !l.staged_data;
  }
  uint32_t peek_credit(EChannelType ch, uint32_t sub = 0) const { return lane(ch, sub).tx_credit; }
  bool check_flit(EChannelType ch, uint32_t sub = 0) const { return !lane(ch, sub).ready.empty(); }
  uint32_t ready_count(EChannelType ch, uint32_t sub = 0) const {
    return static_cast<uint32_t>(lane(ch, sub).ready.size());
  }
  uint64_t outstanding_reservations(EChannelType ch, uint32_t sub = 0) const {
    const auto& l = lane(ch, sub);
    return l.granted_total - l.consumed_total;
  }
  void send_credit(EChannelType ch, uint32_t sub = 0) {
    require_connection();
    auto& l = lane(ch, sub);
    if (l.staged_credit) throw std::logic_error("at most one credit per subchannel per cycle");
    if (l.granted_total - l.consumed_total >= l.receive_capacity)
      throw std::logic_error("credit grant exceeds configured receiver capacity");
    l.staged_credit = true;
    ++l.granted_total;
  }
  template <class T>
  bool send_flit(EChannelType ch, const T& value, uint32_t sub = 0) {
    require_connection();
    auto& l = lane(ch, sub);
    if (value.flit_srcid == UINT32_MAX || value.flit_tgtid == UINT32_MAX || value.flit_txnid == UINT32_MAX)
      throw std::runtime_error("CHI flit requires src/tgt/txn");
    if (static_cast<uint32_t>(ch) != Flit(value).index())
      throw std::invalid_argument("CHI flit type does not match channel");
    if (!exist_credit(ch, sub)) throw std::logic_error("send without credit or duplicate send in cycle");
    l.staged_data = Flit(value);
    --l.tx_credit;
    ++l.sent_total;
    return true;
  }
  template <class T>
  bool get_flit(EChannelType ch, T* value, uint32_t sub = 0) {
    if (!value) throw std::invalid_argument("null receive destination");
    auto& l = lane(ch, sub);
    if (l.ready.empty()) return false;
    auto* typed = std::get_if<T>(&l.ready.front());
    if (!typed) throw std::invalid_argument("CHI receive type does not match channel");
    *value = *typed;
    l.ready.pop_front();
    ++l.consumed_total;
    if (l.consumed_total > l.granted_total) throw std::logic_error("received data has no reservation");
    return true;
  }
  static void commit_all() {
    for (auto* port : registry()) {
      for (uint32_t ch = 0; ch < 4; ++ch) {
        for (uint32_t sub = 0; sub < port->lanes_[ch].size(); ++sub) {
          auto& l = port->lanes_[ch][sub];
          if (!l.staged_data && !l.staged_credit) continue;
          port->require_connection();
          auto& peer = port->opposite_->lanes_[ch][sub];
          if (l.staged_data) {
            if (peer.ready.size() >= peer.receive_capacity)
              throw std::logic_error("transport receive buffer overflow");
            peer.ready.push_back(std::move(*l.staged_data));
            l.staged_data.reset();
            ++peer.received_total;
            if (peer.received_total > peer.granted_total)
              throw std::logic_error("data exceeds granted receive credits");
          }
          if (l.staged_credit) {
            if (peer.tx_credit == std::numeric_limits<uint32_t>::max())
              throw std::overflow_error("CHI credit counter");
            ++peer.tx_credit;
            l.staged_credit = false;
          }
        }
      }
    }
  }
  std::vector<uint32_t> pending_req_ids() const {
    std::vector<uint32_t> ids;
    for (uint32_t ch = 0; ch < 4; ++ch) {
      for (const auto& l : lanes_[ch]) {
        auto take = [&](const Flit& f) {
          std::visit([&](const auto& typed) { ids.push_back(typed.flit_txnid); }, f);
        };
        if (l.staged_data) take(*l.staged_data);
        for (const auto& f : l.ready) take(f);
      }
    }
    return ids;
  }
  static void validate_all() {
    for (const auto* p : registry())
      for (uint32_t ch = 0; ch < 4; ++ch)
        for (uint32_t sub = 0; sub < p->lanes_[ch].size(); ++sub) {
          const auto& l = p->lanes_[ch][sub];
          if (l.consumed_total > l.received_total || l.received_total > l.granted_total ||
              l.granted_total - l.consumed_total > l.receive_capacity ||
              l.received_total - l.consumed_total != l.ready.size())
            throw std::logic_error("CHIPort receive credit invariant violated");
          if (p->opposite_) {
            const auto& peer = p->opposite_->lanes_[ch][sub];
            if (l.sent_total + l.tx_credit + (peer.staged_credit ? 1 : 0) != peer.granted_total)
              throw std::logic_error("CHIPort transmit credit conservation violated");
            if (l.sent_total != peer.received_total + (l.staged_data ? 1 : 0))
              throw std::logic_error("CHIPort data conservation violated");
          }
        }
  }
  static uint64_t staged_flit_count() {
    uint64_t total = 0;
    for (const auto* p : registry())
      for (const auto& ch : p->lanes_)
        for (const auto& l : ch) total += l.staged_data.has_value();
    return total;
  }
  uint32_t sub_count(EChannelType ch) const { return static_cast<uint32_t>(lanes_.at(static_cast<uint32_t>(ch)).size()); }

 private:
  struct Lane {
    uint32_t receive_capacity = 1;
    uint32_t tx_credit = 0;
    bool staged_credit = false;
    std::optional<Flit> staged_data;
    std::deque<Flit> ready;
    uint64_t granted_total = 0, sent_total = 0, received_total = 0, consumed_total = 0;
  };
  std::array<std::vector<Lane>, 4> lanes_;
  CHIPort* opposite_ = nullptr;
  static std::vector<CHIPort*>& registry() {
    static std::vector<CHIPort*> ports;
    return ports;
  }
  Lane& lane(EChannelType ch, uint32_t sub) { return lanes_.at(static_cast<uint32_t>(ch)).at(sub); }
  const Lane& lane(EChannelType ch, uint32_t sub) const { return lanes_.at(static_cast<uint32_t>(ch)).at(sub); }
  void require_connection() const {
    if (!opposite_) throw std::logic_error("unconnected CHI port");
  }
};
} // namespace chi_interface
