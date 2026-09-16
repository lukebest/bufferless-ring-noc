#pragma once
#include <algorithm>
#include <cctype>
#include <sstream>
#include <stdexcept>
#include <string>
#include <type_traits>
#include <vector>
// Explicit wrapper parser: comma/whitespace separated fields, # or // comments,
// optional caller-supplied delimiter characters. Numeric fields accept 0x hex.
class TStringTool {
 public:
  void AddSplitToken(const std::string& delimiters) { delimiters_ += delimiters; }
  std::vector<std::string> split(std::string line) const {
    auto comment = std::min(line.find('#'),line.find("//"));
    if (comment != std::string::npos) line.resize(comment);
    for (char& c : line) if (delimiters_.find(c) != std::string::npos) c = ' ';
    std::istringstream stream(line); std::string token; std::vector<std::string> values;
    while (stream >> token) values.push_back(token);
    return values;
  }
  template<class T> T to(const std::string& value) const {
    if constexpr (std::is_same_v<T,bool>) {
      if (value == "true" || value == "1") return true;
      if (value == "false" || value == "0") return false;
      throw std::invalid_argument("invalid boolean: " + value);
    } else if constexpr (std::is_integral_v<T>) {
      size_t used = 0; auto converted = std::stoull(value,&used,0);
      if (used != value.size()) throw std::invalid_argument("invalid integer: " + value);
      return static_cast<T>(converted);
    } else { std::istringstream s(value); T converted{}; if (!(s >> converted)) throw std::invalid_argument("invalid value: " + value); return converted; }
  }
 private:
  std::string delimiters_ = ",\t\r\n";
};
