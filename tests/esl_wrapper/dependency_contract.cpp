// Independent circular_buffer dependency check. No imported NoC code included.
// Golden std::deque models documented capacity and overwrite semantics.
#include <algorithm>
#include <boost/circular_buffer.hpp>
#include <cstdint>
#include <deque>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

static uint64_t checks = 0;
static void require(bool condition,const char* message) {
  if (!condition) throw std::runtime_error(message);
  ++checks;
}
static void verify(const boost::circular_buffer<uint32_t>& ring,const std::deque<uint32_t>& golden) {
  require(ring.size()==golden.size(),"size mismatch");
  require(ring.size()<=ring.capacity(),"capacity exceeded");
  require(ring.empty()==golden.empty(),"empty mismatch");
  require(ring.full()==(golden.size()==ring.capacity()),"full mismatch");
  for (size_t i=0;i<golden.size();++i) {
    // Every index satisfies at()'s bounds. Wrapped physical positions expose
    // Boost 1.60's signed/unsigned pointer-offset issue even on valid access.
    require(ring.at(i)==golden.at(i),"at order mismatch");
    require(ring[i]==golden[i],"operator[] order mismatch");
  }
  if (!golden.empty()) {
    require(ring.front()==golden.front(),"front mismatch");
    require(ring.back()==golden.back(),"back mismatch");
  }
  std::vector<uint32_t> forward(ring.begin(),ring.end());
  require(std::equal(forward.begin(),forward.end(),golden.begin(),golden.end()),"iterator mismatch");
  std::vector<uint32_t> reverse(ring.rbegin(),ring.rend());
  require(std::equal(reverse.begin(),reverse.end(),golden.rbegin(),golden.rend()),"reverse iterator mismatch");
  bool rejected=false;
  try { (void)ring.at(ring.size()); } catch(const std::out_of_range&) {rejected=true;}
  require(rejected,"at(size) must reject out-of-bounds index");
}
static void minimal_reproducer() {
  boost::circular_buffer<uint32_t> ring(2);
  ring.push_back(11); ring.push_back(22); ring.pop_front(); ring.push_back(33);
  std::cout << "valid access: capacity=" << ring.capacity() << ", size=" << ring.size()
            << ", logical values=[22,33], read at(1)\n" << std::flush;
  require(ring.at(1)==33,"minimal wraparound mismatch");
}
int main(int argc,char** argv) {
  minimal_reproducer();
  if(argc>1 && std::string(argv[1])=="--minimal") {
    std::cout << "PASS minimal circular_buffer wraparound\n"; return 0;
  }
  for (uint32_t capacity : {1u,2u,3u,4u,7u,16u}) {
    boost::circular_buffer<uint32_t> ring(capacity);
    std::deque<uint32_t> golden;
    verify(ring,golden);
    for (uint32_t step=0;step<1024;++step) {
      // Exercise normal push/pop and documented overwrite-on-full independently.
      ring.push_back(step);
      if(golden.size()==capacity) golden.pop_front();
      golden.push_back(step); verify(ring,golden);
      if(step%3==0 && !golden.empty()) {
        ring.pop_front(); golden.pop_front(); verify(ring,golden);
      }
      if(step%7==0) {
        ring.push_front(10000+step);
        if(golden.size()==capacity) golden.pop_back();
        golden.push_front(10000+step); verify(ring,golden);
      }
      if(step%11==0 && !golden.empty()) {
        ring.pop_back(); golden.pop_back(); verify(ring,golden);
      }
    }
    ring.clear(); golden.clear(); verify(ring,golden);
  }
  std::cout << "PASS dependency_contract: " << checks
            << " golden checks, capacities 1/2/3/4/7/16, 1024 steps each\n";
}
