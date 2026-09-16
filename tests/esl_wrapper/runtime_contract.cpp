#include "ChiModule.h"
#include <cassert>
#include <iostream>
#include <stdexcept>
using namespace chi_interface;
using chi_public_modules::ChiModule;
template<class F> void rejects(F f) { bool failed=false; try {f();} catch(const std::exception&) {failed=true;} assert(failed); }
int main() {
  ChiModule source("contract_source"), sink("contract_sink");
  source.initial_ports(1,0,{1,1,1,1}); sink.initial_ports(1,0,{1,1,1,1});
  auto* tx=source.get_chi_port(0); auto* rx=sink.get_chi_port(0);
  tx->setOppositePort(rx); rx->configure_receive_capacity(Req_CHANNEL,2);
  CHIReqInfo req; req.flit_srcid=1; req.flit_tgtid=2; req.flit_txnid=7;
  rejects([&]{source.chi_send_req(req);});
  sink.chi_send_credit(Req_CHANNEL); assert(!source.chi_exist_credit(Req_CHANNEL));
  rejects([&]{sink.chi_send_credit(Req_CHANNEL);});
  CHIPort::validate_all(); CHIPort::commit_all(); CHIPort::validate_all();
  assert(source.chi_peek_credit(Req_CHANNEL)==1);
  source.chi_send_req(req); assert(source.chi_peek_credit(Req_CHANNEL)==0);
  assert(!sink.chi_check_flit(Req_CHANNEL));
  req.flit_txnid=999; // Transport snapshot is independent of source object lifetime.
  sink.chi_send_credit(Req_CHANNEL);
  CHIPort::validate_all(); CHIPort::commit_all(); CHIPort::validate_all();
  assert(sink.chi_check_flit(Req_CHANNEL)); assert(rx->pending_req_ids()==std::vector<uint32_t>{7});
  rejects([&]{sink.chi_send_credit(Req_CHANNEL);}); // Both receive reservations outstanding.
  req.flit_txnid=8; source.chi_send_req(req); CHIPort::commit_all(); CHIPort::validate_all();
  assert(rx->ready_count(Req_CHANNEL)==2); assert(!source.chi_exist_credit(Req_CHANNEL));
  CHIReqInfo got; assert(sink.chi_get_flit(Req_CHANNEL,&got)); assert(got.flit_txnid==7);
  // Consuming alone must not replenish the source. This is real receiver backpressure.
  for(int i=0;i<8;++i) { CHIPort::commit_all(); assert(!source.chi_exist_credit(Req_CHANNEL)); }
  sink.chi_send_credit(Req_CHANNEL); CHIPort::commit_all(); CHIPort::validate_all();
  assert(source.chi_peek_credit(Req_CHANNEL)==1);
  assert(sink.chi_get_flit(Req_CHANNEL,&got)); assert(got.flit_txnid==8);
  assert(!sink.chi_get_flit(Req_CHANNEL,&got));
  req.ctrl.m_isDmtBroadcast=true; rejects([&]{source.chi_send_req(req);});
  assert(source.chi_peek_credit(Req_CHANNEL)==1);
  CHIPort::validate_all();
  std::cout << "PASS runtime_contract: credit latency, data latency, bounded capacity, payload snapshot, backpressure, recovery, unicast scope\n";
}
