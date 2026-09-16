#pragma once
#include <cstdint>
#include <vector>
// Activity records only: no power model, units, conversion, or power result.
enum PMC_NOC_CHANNEL_TYPE { PMC_REQ = 0, PMC_RSP = 1, PMC_SNP = 2, PMC_DAT = 3 };
struct NOC_POWER_INFO {
  uint32_t chip_id=0,die_id=0,ring_id=0,cs_id=0,cc_irs_num=0,cw_irs_num=0;
  PMC_NOC_CHANNEL_TYPE chnl_type=PMC_REQ;
  uint64_t cc_out_num=0,cc_out_valid_num=0,cw_out_num=0,cw_out_valid_num=0;
  uint64_t up_out_succ_num=0,down_out_succ_num=0,up_in_succ_num=0,down_in_succ_num=0;
  uint32_t up_is_rbrg=0,down_is_rbrg=0;
};
class POWER_MONITOR {
 public:
  struct ActivityRecord { double time; double interval; bool top_die; NOC_POWER_INFO activity; };
  std::vector<ActivityRecord> activity_records;
  static POWER_MONITOR* get_instance() { static POWER_MONITOR instance; return &instance; }
  void push_noc_power_info(double t,double interval,const NOC_POWER_INFO& info) { activity_records.push_back({t,interval,false,info}); }
  void push_topdie_noc_power_info(double t,double interval,const NOC_POWER_INFO& info) { activity_records.push_back({t,interval,true,info}); }
};
