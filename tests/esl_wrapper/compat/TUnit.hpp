#pragma once
#include <string>
#include <utility>
// Explicit SoC clock used only by imported performance log timestamps.
// Harness binds TSocCfg::m_pSocTime to this same value.
inline double g_soc_time = 0.0;

// Minimal scheduling identity. The wrapper explicitly schedules TRing objects.
class TUnit {
 public:
  explicit TUnit(std::string name) : unit_name(std::move(name)) {}
  virtual ~TUnit() = default;
  virtual void work() {}
  virtual void xfer() {}
  int priority = 0;
  std::string unit_name;
};
