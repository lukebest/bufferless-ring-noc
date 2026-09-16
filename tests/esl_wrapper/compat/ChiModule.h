#pragma once
#include "CHIPort.h"
#include "TUnit.hpp"
#include <memory>
#include <stdexcept>
#include <vector>
namespace chi_public_modules {
class ChiModule : public TUnit {
 public:
  explicit ChiModule(std::string name) : TUnit(std::move(name)) {}
  virtual ~ChiModule() = default;
  void initial_ports(uint32_t count, uint32_t auxiliary_count, const std::vector<uint32_t>& sub_counts) {
    if (auxiliary_count || !ports_.empty()) throw std::logic_error("unsupported CHI auxiliary/reinitialization");
    for (uint32_t i = 0; i < count; ++i) ports_.push_back(std::make_unique<chi_interface::CHIPort>(sub_counts));
  }
  chi_interface::CHIPort* get_chi_port(uint32_t port) { return ports_.at(port).get(); }
  bool chi_exist_credit(chi_interface::EChannelType ch, uint32_t port = 0, uint32_t sub = 0) const { return ports_.at(port)->exist_credit(ch,sub); }
  uint32_t chi_peek_credit(chi_interface::EChannelType ch, uint32_t port = 0, uint32_t sub = 0) const { return ports_.at(port)->peek_credit(ch,sub); }
  bool chi_check_flit(chi_interface::EChannelType ch, uint32_t port = 0, uint32_t sub = 0) const { return ports_.at(port)->check_flit(ch,sub); }
  template<class T> bool chi_get_flit(chi_interface::EChannelType ch, T* value, uint32_t port = 0, uint32_t sub = 0) { return ports_.at(port)->get_flit(ch,value,sub); }
  void chi_send_credit(chi_interface::EChannelType ch, uint32_t port = 0, uint32_t sub = 0) { ports_.at(port)->send_credit(ch,sub); }
  bool chi_send_req(const chi_interface::CHIReqInfo& f, uint32_t port = 0, uint32_t sub = 0) { return ports_.at(port)->send_flit(chi_interface::Req_CHANNEL,f,sub); }
  bool chi_send_rsp(const chi_interface::CHIRspInfo& f, uint32_t port = 0, uint32_t sub = 0) { return ports_.at(port)->send_flit(chi_interface::Rsp_CHANNEL,f,sub); }
  bool chi_send_snp(const chi_interface::CHISnpInfo& f, uint32_t port = 0, uint32_t sub = 0) { return ports_.at(port)->send_flit(chi_interface::Snp_CHANNEL,f,sub); }
  bool chi_send_dat(const chi_interface::CHIDatInfo& f, uint32_t port = 0, uint32_t sub = 0) { return ports_.at(port)->send_flit(chi_interface::Dat_CHANNEL,f,sub); }
  // Assumed missing-framework order, preserved outside vendor sources.
  void work() override { work_phase(); }
  void xfer() override { preXfer(); xfer_phase(); }
  virtual void work_phase() {}
  virtual void preXfer() {}
  virtual void xfer_phase() {}
 private:
  std::vector<std::unique_ptr<chi_interface::CHIPort>> ports_;
};
} // namespace chi_public_modules
