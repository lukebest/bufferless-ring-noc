#pragma once
#include <stdexcept>
namespace soc_platform {
// The optional SoC-level FCU is outside this test's scope. Its paths must remain
// disabled in TSocCfg; fail-fast detects accidental activation, never fabricates
// successful feedback. In-ring flow control in original NoC remains available.
class FlowControlUnit {
 public:
  template<class... Args> void addNoC(Args&&...) { throw std::logic_error("global SoC FCU excluded from ESL wrapper"); }
  template<class... Args> void writeNocStatus(Args&&...) { throw std::logic_error("global SoC FCU excluded from ESL wrapper"); }
};
}
