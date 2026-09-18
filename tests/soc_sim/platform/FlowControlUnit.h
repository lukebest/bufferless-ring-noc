#pragma once
#include <string>
#include <vector>
namespace soc_platform {
// Record-only SoC FCU. Global enable stays false; methods never throw.
class FlowControlUnit {
 public:
  std::vector<std::string> notes;
  template <class... Args>
  void addNoC(Args&&...) { notes.emplace_back("addNoC"); }
  template <class... Args>
  void writeNocStatus(Args&&...) { notes.emplace_back("writeNocStatus"); }
};
}
