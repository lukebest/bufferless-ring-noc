#pragma once
// External compatibility model, not the unavailable original CHI transport.
// Every channel/subchannel has one staging slot and explicitly bounded receive
// reservations. Only commit_all() publishes writes at a global clock boundary.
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
  explicit CHIPort(const std::vector<uint32_t>& sub_counts = {1,1,1,1}) {
    if (sub_counts.size() != 4) throw std::invalid_argument("CHIPort needs four channels");
    for (uint32_t ch = 0; ch < 4; ++ch) {
      lanes_[ch].resize(sub_counts[ch]);
    }
    registry().push_back(this);
  }
  ~CHIPort() {
    if (opposite_) opposite_->opposite_ = nullptr;
    auto& r = registry(); r.erase(std::remove(r.begin(), r.end(), this), r.end());
  }
  CHIPort(const CHIPort&) = delete;
  CHIPort& operator=(const CHIPort&) = delete;
  void setOppositePort(CHIPort* other) {
    if (!other || other == this || opposite_ || other->opposite_)
      throw std::logic_error("CHIPort connection invalid or already connected");
    for (uint32_t ch = 0; ch < 4; ++ch)
      if (lanes_[ch].size() != other->lanes_[ch].size())
        throw std::invalid_argument("CHIPort subchannel mismatch");
    opposite_ = other; other->opposite_ = this;
  }
  void configure_receive_capacity(EChannelType channel, uint32_t capacity, uint32_t sub = 0) {
    auto& l = lane(channel, sub);
    if (capacity == 0 || l.granted_total || l.consumed_total)
      throw std::logic_error("configure positive receive capacity before any credit is granted");
    l.receive_capacity = capacity;
  }
  // Per-cycle link width for one channel lane, both directions. Default 1 is the
  // single-flit CHI link; a TBridge configured with endpoint*PerCycle widens it.
  void set_link_width(EChannelType ch, uint32_t sub, uint32_t to_peer, uint32_t from_peer) {
    require_connection();
    if (to_peer == 0 || from_peer == 0) throw std::invalid_argument("CHI link width must be positive");
    auto& l = lane(ch, sub);
    auto& p = opposite_->lane(ch, sub);
    l.tx_width = to_peer;
    p.credit_width = to_peer;
    p.tx_width = from_peer;
    l.credit_width = from_peer;
  }
  uint32_t credit_room(EChannelType ch, uint32_t sub = 0) const {
    const auto& l = lane(ch, sub);
    return l.credit_width - l.staged_credits;
  }
  bool exist_credit(EChannelType ch, uint32_t sub = 0) const {
    const auto& l = lane(ch,sub); return l.tx_credit != 0 && l.staged_data.size() < l.tx_width;
  }
  uint32_t peek_credit(EChannelType ch, uint32_t sub = 0) const { return lane(ch,sub).tx_credit; }
  bool check_flit(EChannelType ch, uint32_t sub = 0) const { return !lane(ch,sub).ready.empty(); }
  uint32_t ready_count(EChannelType ch, uint32_t sub = 0) const { return static_cast<uint32_t>(lane(ch,sub).ready.size()); }
  uint64_t outstanding_reservations(EChannelType ch, uint32_t sub = 0) const {
    const auto& l = lane(ch,sub); return l.granted_total - l.consumed_total;
  }
  void send_credit(EChannelType ch, uint32_t sub = 0) {
    require_connection(); auto& l = lane(ch,sub);
    if (l.staged_credits >= l.credit_width) throw std::logic_error("credit grants exceed the per-cycle link width");
    if (l.granted_total - l.consumed_total >= l.receive_capacity)
      throw std::logic_error("credit grant exceeds configured receiver capacity");
    ++l.staged_credits; ++l.granted_total;
  }
  template<class T> bool send_flit(EChannelType ch, const T& value, uint32_t sub = 0) {
    require_connection(); auto& l = lane(ch,sub);
    value.validate_unicast();
    if (static_cast<uint32_t>(ch) != Flit(value).index())
      throw std::invalid_argument("CHI flit type does not match channel");
    if (!exist_credit(ch,sub)) throw std::logic_error("send without credit or duplicate send in cycle");
    l.staged_data.push_back(Flit(value)); --l.tx_credit; ++l.sent_total;
    return true;
  }
  template<class T> bool get_flit(EChannelType ch, T* value, uint32_t sub = 0) {
    if (!value) throw std::invalid_argument("null receive destination");
    auto& l = lane(ch,sub);
    if (l.ready.empty()) return false;
    auto* typed = std::get_if<T>(&l.ready.front());
    if (!typed) throw std::invalid_argument("CHI receive type does not match channel");
    *value = *typed; l.ready.pop_front(); ++l.consumed_total;
    if (l.consumed_total > l.granted_total) throw std::logic_error("received data has no reservation");
    return true;
  }
  // Harness calls once, after all module work/xfer phases. New data and credits
  // cannot be observed until the next cycle's work, regardless of module order.
  static void commit_all() {
    for (auto* port : registry()) {
      for (uint32_t ch = 0; ch < 4; ++ch) {
        for (uint32_t sub = 0; sub < port->lanes_[ch].size(); ++sub) {
          auto& l = port->lanes_[ch][sub];
          if (l.staged_data.empty() && !l.staged_credits) continue;
          port->require_connection(); auto& peer = port->opposite_->lanes_[ch][sub];
          for (auto& flit : l.staged_data) {
            if (peer.ready.size() >= peer.receive_capacity)
              throw std::logic_error("transport receive buffer overflow");
            peer.ready.push_back(std::move(flit)); ++peer.received_total;
            if (peer.received_total > peer.granted_total) throw std::logic_error("data exceeds granted receive credits");
          }
          l.staged_data.clear();
          if (l.staged_credits) {
            if (peer.tx_credit > std::numeric_limits<uint32_t>::max() - l.staged_credits) throw std::overflow_error("CHI credit counter");
            peer.tx_credit += l.staged_credits; l.staged_credits = 0;
          }
        }
      }
    }
  }
  std::vector<uint32_t> pending_req_ids() const {
    std::vector<uint32_t> ids;
    for (const auto& l : lanes_[0]) {
      for (const auto& f : l.staged_data) ids.push_back(std::get<CHIReqInfo>(f).flit_txnid);
      for (const auto& f : l.ready) ids.push_back(std::get<CHIReqInfo>(f).flit_txnid);
    }
    return ids;
  }
  static void validate_all() {
    for (const auto* p : registry()) for (uint32_t ch = 0; ch < 4; ++ch)
      for (uint32_t sub = 0; sub < p->lanes_[ch].size(); ++sub) {
        const auto& l = p->lanes_[ch][sub];
        if (l.consumed_total > l.received_total || l.received_total > l.granted_total ||
            l.granted_total - l.consumed_total > l.receive_capacity ||
            l.received_total - l.consumed_total != l.ready.size())
          throw std::logic_error("CHIPort receive credit invariant violated");
        if (p->opposite_) {
          const auto& peer = p->opposite_->lanes_[ch][sub];
          if (l.sent_total + l.tx_credit + peer.staged_credits != peer.granted_total)
            throw std::logic_error("CHIPort transmit credit conservation violated");
          if (l.sent_total != peer.received_total + l.staged_data.size())
            throw std::logic_error("CHIPort data conservation violated");
        }
      }
  }
  static uint64_t staged_flit_count() {
    uint64_t total = 0;
    for (const auto* p : registry()) for (const auto& ch : p->lanes_) for (const auto& l : ch) total += l.staged_data.size();
    return total;
  }
 private:
  struct Lane {
    uint32_t receive_capacity = 1;
    uint32_t tx_credit = 0;
    uint32_t staged_credits = 0;
    uint32_t tx_width = 1;
    uint32_t credit_width = 1;
    std::vector<Flit> staged_data;
    std::deque<Flit> ready;
    uint64_t granted_total = 0, sent_total = 0, received_total = 0, consumed_total = 0;
  };
  std::array<std::vector<Lane>,4> lanes_;
  CHIPort* opposite_ = nullptr;
  static std::vector<CHIPort*>& registry() { static std::vector<CHIPort*> ports; return ports; }
  Lane& lane(EChannelType ch, uint32_t sub) { return lanes_.at(static_cast<uint32_t>(ch)).at(sub); }
  const Lane& lane(EChannelType ch, uint32_t sub) const { return lanes_.at(static_cast<uint32_t>(ch)).at(sub); }
  void require_connection() const { if (!opposite_) throw std::logic_error("unconnected CHI port"); }
};
} // namespace chi_interface
