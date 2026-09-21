#pragma once
#include <spdlog/spdlog.h>
#include <spdlog/sinks/basic_file_sink.h>
#include <spdlog/fmt/ostr.h>
#include <cmath>
#include <map>
#include <memory>
#include <stdexcept>
#include <string>
namespace SPD_LOGGER {
using p_logger_t = std::shared_ptr<spdlog::logger>;
class esl_log {
 public:
  static p_logger_t create_logger(const std::string& category,const std::string& path) {
    const std::string key = category + ":" + path;
    if (auto existing = spdlog::get(key)) return existing;
    auto logger = spdlog::basic_logger_mt(key,path,true);
    logger->set_pattern("%v");
    const bool perf = category == "RingPerf";
    logger->set_level(perf ? spdlog::level::info : spdlog::level::off);
    if (perf) logger->flush_on(spdlog::level::info);
    return logger;
  }
  // Source computes round(interval * nocFrequency) as modulo divisor.
  // Harness must select a positive interval yielding at least one cycle.
  static double get_interval(const std::string&) { return interval(); }
  static void set_interval(double value) {
    if (!(value > 0) || !std::isfinite(value)) throw std::invalid_argument("positive finite log interval required");
    interval() = value;
  }
 private:
  static double& interval() { static double value = 1000000.0; return value; }
};
} // namespace SPD_LOGGER
// Trace/debug logs are suppressed only; their arguments have no model state
// mutations in the imported sources. CSV interval/performance logs remain real.
#define ESL_LOG_TRACEI(...) ((void)0)
#define ESL_LOG_DEBUGI(...) ((void)0)
#define ESL_LOG_INFOI(logger, ...) (logger)->info(__VA_ARGS__)
#define ESL_LOG_INFO(logger, ...) (logger)->info(__VA_ARGS__)
#define ESL_LOG_ERRORI(logger, ...) (logger)->error(__VA_ARGS__)
