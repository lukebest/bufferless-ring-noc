// ============================================================================
// Phosphor V660 CHI Ring Architecture Fabric Cycle-based model
//
// file     : ChiRingFabric.cpp
// describe : this file defines the basic data structure for the whole CHI
//            protocol architecture verification platform
//
// author   : Kangjian
// contract : Kangjian@huawei.com
// log      : code start @ 2012/12/23
// ============================================================================

#ifndef _PhosphorV660_COMMON_H_
#define _PhosphorV660_COMMON_H_

#if SOCD_PLATFORM
#define CASI_NO_ENDIANESS_DETECTION
#define Mx_NO_ENDIANESS_DETECTION
#endif

#include <assert.h>
#include <math.h>
#include <stdint.h>

#include <boost/circular_buffer.hpp>
#include <iomanip>
#include <map>
#include <queue>  // std::queue
#include <sstream>
#include <string>
#include <vector>
//#include "enum_with_string_conversion.h"

using namespace std;

namespace totem_v2_chi_ring {

typedef uint64_t tick;
#define DEBUG_CHECK_ERROR 1
// ============================================================================
// general macros for the message output control
// ============================================================================

inline string int_to_string(int number) {
    ostringstream temp;
    temp << number;
    return temp.str();
}

inline string int_to_hex_string(int number) {
    ostringstream temp;
    temp << "0x" << std::hex << number;
    return temp.str();
}

inline int string_to_int(string str) {
    int result = 0;

    if (str.substr(0, 2) == "0x" || str.substr(0, 2) == "0X")  //hex
    {
        std::stringstream ss;
        std::transform(str.begin(), str.end(), str.begin(), ::tolower);
        ss << std::hex << str;
        if (!(ss >> result)) {
            result = 0;
        }
    } else  //if not, we assume it is decimal
    {
        istringstream convert(str);

        if (!(convert >> result)) {
            result = 0;  //string_to_int(inputs.at(1));
        }
    }

    return result;
}

inline bool is_number(const std::string &s) {
    std::string::const_iterator it = s.begin();

    while (it != s.end() && isdigit(*it)) {
        ++it;
    }

    return !s.empty() && it == s.end();
}

inline void FloyedShortestPath(const vector<vector<uint32_t>> &Graph, vector<vector<uint32_t>> &NextNode, vector<vector<uint32_t>> &Dist) {
    uint32_t V = Graph.size();

    if (V > 0) {
        assert(Graph.at(0).size() == V);
    }

    Dist = Graph;
    NextNode.resize(V);

    for (uint32_t i = 0; i < V; i++) {
        NextNode.at(i).resize(V);
    }

    for (uint32_t i = 0; i < V; i++) {
        for (uint32_t j = 0; j < V; j++) {
            NextNode[i][j] = j;
        }
    }

    for (uint32_t k = 0; k < V; k++) {
        for (uint32_t i = 0; i < V; i++) {
            for (uint32_t j = 0; j < V; j++) {
                if (Dist[i][k] + Dist[k][j] < Dist[i][j]) {
                    Dist[i][j] = Dist[i][k] + Dist[k][j];
                    NextNode[i][j] = NextNode[i][k];
                }
            }
        }
    }
}

inline void MultiFloyedShortestPath(const vector<vector<uint32_t>> &Graph, vector<vector<vector<uint32_t>>> &NextNode, vector<vector<uint32_t>> &Dist) {
    uint32_t V = Graph.size();

    if (V > 0) {
        assert(Graph.at(0).size() == V);
    }

    Dist = Graph;
    NextNode.resize(V);

    for (uint32_t i = 0; i < V; i++) {
        NextNode.at(i).resize(V);
    }

    for (uint32_t i = 0; i < V; i++) {
        for (uint32_t j = 0; j < V; j++) {
            NextNode.at(i).at(j).push_back(j);
        }
    }

    for (uint32_t k = 0; k < V; k++) {
        for (uint32_t i = 0; i < V; i++) {
            for (uint32_t j = 0; j < V; j++) {
                if (Dist[i][k] + Dist[k][j] < Dist[i][j]) {
                    Dist[i][j] = Dist[i][k] + Dist[k][j];
                    NextNode[i][j] = NextNode[i][k];
                } else if (Dist[i][k] + Dist[k][j] == Dist[i][j]) {
                    for (uint32_t s = 0; s < NextNode.at(i).at(k).size(); s++) {
                        if (std::find(NextNode.at(i).at(j).begin(), NextNode.at(i).at(j).end(), NextNode.at(i).at(k).at(s)) == NextNode.at(i).at(j).end()) {
                            NextNode.at(i).at(j).push_back(NextNode.at(i).at(k).at(s));
                        }
                    }
                }
            }
        }
    }
}

#define MSG_BUFFER_SIZE 400

// ============================================================================
// data structure : the parameter of p_xxx to setParameter
//
// ============================================================================

/*struct ParamAttrInfo
{
    string      name;               // parameter name
    string      value;              // default value for the parameter
};
*/
//typedef vector<ParamAttrInfo> ParamAttrBuf;

// ============================================================================
// parameter conversion function
// ============================================================================

//extern void LoadParamFile( string file_name, ParamAttrBuf *buffer );
//extern string GetIdxStr( uint8_t index );/
//extern string GetNumStr( uint64_t num );
//extern string GetChnlStr( uint8_t chnl );

// ============================================================================
// some useful operation function macro definitions
// ============================================================================

template <typename T>
inline T *ptr(T &obj) {
    return &obj;  //turn reference into pointer!
}

template <typename T>
inline T *ptr(T *obj) {
    return obj;  //obj is already pointer, return it!
}

//BitsValue: get the bit value between [start, start_length)
#ifndef BitsValue
#define BitsValue(data, start, length) (((data) >> (start)) & ((1 << (length)) - 1))
#endif

// BitValue : receive a specific bit value from a data
#ifndef BitValue
#define BitValue(data, bit) (((data) >> (bit)) & (0x1))
#endif

// BitValueInBool : receive a specific bit value from a data, and then
// convert this value into bool format
#ifndef BitValueInBool
#define BitValueInBool(data, bit) (bool)BitValue(data, bit)
#endif

// SetBitValue : set a specific bit value to '1' in a data
#ifndef SetBitValue
#define SetBitValue(data, bit) ((data) = (data) | ((0x1ULL) << (bit)))
#endif

// ClrBitValue : set a specific bit value to '0' in a data
#ifndef ClrBitValue
#define ClrBitValue(data, bit) ((data) = (data) & (~((0x1ULL) << (bit))))
#endif

// isHWordAlign : check address aligned with half-word
#ifndef isHWordAlign
#define isHWordAlign(addr) (((addr) & (0x1UL)) == (0x0))
#endif

// isWordAlign : check address aligned with word
#ifndef isWordAlign
#define isWordAlign(addr) (((addr) & (0x3UL)) == (0x0))
#endif

// isDWordAlign : check address aligned with double-word
#ifndef isDWordAlign
#define isDWordAlign(addr) (((addr) & (0x7UL)) == (0x0))
#endif

// is128BitAlign : check address aligned with 128bit
#ifndef is128BitAlign
#define is128BitAlign(addr) (((addr) & (0xfUL)) == (0x0))
#endif

// is256BitAlign : check address aligned with 256bit
#ifndef is256BitAlign
#define is256BitAlign(addr) (((addr) & (0x1fUL)) == (0x0))
#endif

// SetByteAlign : set address aligned with byte
#ifndef SetByteAlign
#define SetByteAlign(addr) ((addr))
#endif

// SetHWordAlign : set address aligned with half-word
#ifndef SetHWordAlign
#define SetHWordAlign(addr) ((addr) & ~0x1UL)
#endif

// SetWordAlign : set address aligned with word
#ifndef SetWordAlign
#define SetWordAlign(addr) ((addr) & ~0x3UL)
#endif

// SetDWordAlign : set address aligned with double-word
#ifndef SetDWordAlign
#define SetDWordAlign(addr) ((addr) & ~0x7UL)
#endif

// Set128BitAlign : set address aligned with 128-bit
#ifndef Set128BitAlign
#define Set128BitAlign(addr) ((addr) & ~0xfUL)
#endif

// Set256BitAlign : set address aligned with 256-bit
#ifndef Set256BitAlign
#define Set256BitAlign(addr) ((addr) & ~0x1fUL)
#endif

// isCacheLineAligned : check whether the address is cache-line aligned
#ifndef isCacheLineAligned
#define isCacheLineAligned(addr) (((addr) & (CHI_RING_CACHELINE_MASK)) == (0x0))
#endif

// setCacheLineAligned : set the address is cache-line aligned
#ifndef setCacheLineAligned
#define setCacheLineAligned(addr) ((addr) & (~(uint64_t)(CHI_RING_CACHELINE_MASK)))
#endif

// isSlvDataBusAligned : check if the address is aligned with slave data bus
#ifndef isSlvDataBusAligned
#define isSlvDataBusAligned(addr) is128BitAlign(addr)
#endif

// setSlvDataBusAligned : set the address aligned with the slave data bus
#ifndef setSlvDataBusAligned
#define setSlvDataBusAligned(addr) Set128BitAlign(addr)
#endif

// isMstDataBusAligned : check if the address is aligned with master data bus
#ifndef isMstDataBusAligned
#define isMstDataBusAligned(addr) is256BitAlign(addr)
#endif

// setMstDataBusAligned : set the address aligned with the master data bus
#ifndef setMstDataBusAligned
#define setMstDataBusAligned(addr) Set256BitAlign(addr)
#endif
}  // namespace totem_v2_chi_ring
#endif
