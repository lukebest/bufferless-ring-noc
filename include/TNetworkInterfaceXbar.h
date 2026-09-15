#ifndef RING_INCLUDE_TNETWORKINTERFACEXBAR_H_
#define RING_INCLUDE_TNETWORKINTERFACEXBAR_H_

#include <boost/circular_buffer.hpp>
#include <string>
#include <vector>

#include "ChiModule.h"
#include "TSpdLogger.h"
#include "chi_common.h"
#include "chi_ring_common.h"

namespace chi_interface {
class TSocCfg;
}

namespace totem_v2_chi_ring {
class TNetworkInterfaceXbar;
class TNetworkInterfaceBase;

enum class NIXbarMode { NIXBAR_PIPE, NIXBAR_CROSSBAR };

enum class NIXbarDirection { LEFT_TO_RIGHT, RIGHT_TO_LEFT, NIXBAR_DIRECTION_NUM };

class TXbarChannel {
   public:
    TXbarChannel(std::string name, NIXbarMode mode, TNetworkInterfaceXbar* xbar, NIXbarDirection dir, EChannelType chn, uint32_t sub, uint32_t srcPortNum, uint32_t tgtPortNum,
                 std::vector<bool> srcPortEn, std::vector<bool> tgtPortEn);
    virtual ~TXbarChannel();

    void work_phase();

    void pushFlit(NetworkFlit* flit, uint32_t port_id);
    NetworkFlit* peekFlit(uint32_t port_id);
    void popFlit(uint32_t port_id);

    uint32_t peekCredit(uint32_t port_id);
    void popCredit(uint32_t port_id);

    // inter-sllc LP: 查询本 channel 中某 tgt port 是否有在途 flit（排空检测用）
    // 仅检查 tgt 侧 buffer（PIPE: m_pipe[tgt]; CROSSBAR: m_shareBuffer[tgt] + m_privateBuffer 中目标为 tgt 的 flit）
    bool isTgtPortInFlight(uint32_t tgt_port_id) const;
    // 查询本 channel 中某 src port 是否有在途 flit（排空检测用，对应 Rx 方向）
    // 检查 src 侧 buffer（PIPE: m_pipe[src]; CROSSBAR: m_privateBuffer[src]）
    bool isSrcPortInFlight(uint32_t src_port_id) const;

   private:
    std::string m_name;
    NIXbarMode m_mode;
    TNetworkInterfaceXbar* m_xbar;
    NIXbarDirection m_dir;
    EChannelType m_chn;
    uint32_t m_sub;
    uint32_t m_srcPortNum;
    uint32_t m_tgtPortNum;
    std::vector<bool> m_srcPortEn;
    std::vector<bool> m_tgtPortEn;
    uint32_t m_vldSrcPortNum;
    uint32_t m_vldTgtPortNum;

    // pipe begin
    uint32_t m_pipeDepth;
    uint32_t m_pipeLatency;
    std::vector<boost::circular_buffer<NetworkFlit*>> m_pipe;
    std::vector<uint32_t> m_pipeCrdRemain;

    void initPipe();
    void pushFlitToPipe(NetworkFlit* flit, uint32_t port_id);
    NetworkFlit* peekFlitFromPipe(uint32_t port_id);
    void popFlitFromPipe(uint32_t port_id);
    uint32_t peekCreditFromPipe(uint32_t port_id);
    void popCreditFromPipe(uint32_t port_id);
    // pipe end

    // share buffer begin
    uint32_t m_privateBufferDepth;
    uint32_t m_shareBufferDepth;
    uint32_t m_shareBufferLatency;
    std::vector<boost::circular_buffer<NetworkFlit*>> m_privateBuffer;  // for src ports
    std::vector<NetworkFlit*> m_shareBuffer;                            // for tgt ports
    boost::circular_buffer<uint32_t> m_freeIdxOfShareBuffer;
    std::vector<boost::circular_buffer<uint32_t>> m_usedIdxOfShareBuffer;
    uint32_t m_lastFlitRRIndex;

    uint32_t m_shareCrdDelay;
    boost::circular_buffer<uint32_t> m_shareCrdQueue;
    uint32_t m_shareCrdRemain;
    std::vector<uint32_t> m_privateCrdAllocated;
    std::vector<uint32_t> m_privateCrdSent;
    std::vector<uint32_t> m_privateCrdAllTime;
    uint32_t m_lastCrdRRIndex;

    void initCrossbar();
    void pushFlitToCrossbar(NetworkFlit* flit, uint32_t port_id);
    NetworkFlit* peekFlitFromCrossbar(uint32_t port_id);
    void popFlitFromCrossbar(uint32_t port_id);
    uint32_t peekCreditFromCrossbar(uint32_t port_id);
    void popCreditFromCrossbar(uint32_t port_id);

    void crossbarBufferFlow();
    uint32_t getMinIndexRR(const std::vector<int>& values, uint32_t& last_idx);
    uint32_t crossbarTgtArbitration();
    void crossbarAllocateCrd();
    void crossbarUpdateCrd();
    // share buffer end

    // inter-sllc LP: 动态使能门控辅助
    // 返回 tgt port 在动态使能下是否可路由（静态 m_tgtPortEn AND 动态 m_*PortTxEn[tgt]）
    bool isTgtDynEnabled(uint32_t tgt_port_id) const;
    // 返回 src port 在动态使能下是否可接收（静态 m_srcPortEn AND 动态 m_*PortRxEn[src]）
    bool isSrcDynEnabled(uint32_t src_port_id) const;
};

class TNetworkInterfaceXbar : public chi_public_modules::ChiModule {
   public:
    TNetworkInterfaceXbar(std::string name, chi_interface::TSocCfg* socCfg, std::string cfgFileName, vector<uint32_t> subChnlCnt);
    virtual ~TNetworkInterfaceXbar();
    void readCfgFile(std::string filePath);

    std::string m_name;
    NIXbarMode m_mode;
    chi_interface::TSocCfg* m_pSocCfg;
    std::vector<uint32_t> m_subChnlCnt;
    uint32_t m_leftPortNum;
    uint32_t m_rightPortNum;
    uint32_t m_totalPortNum;
    std::vector<bool> m_leftPortEn;
    std::vector<bool> m_rightPortEn;
    std::vector<bool> m_portEn;
    std::vector<std::vector<std::vector<TXbarChannel*>>> m_pChnList;  // Direction, CHANNEL_NUM, subChnlCnt
    SPD_LOGGER::p_logger_t m_debugLogger;

    // channel cfg
    uint32_t m_xbarPrivateBufDepth;
    uint32_t m_xbarShareBufDepth;
    uint32_t m_xbarShareBufLatency;

    // inter-sllc LP: 动态 tx/rx 使能，与静态 m_*PortEn 解耦
    // 初始化继承静态值，运行期由低功耗切换；动态不可超越静态上界（静态 false 则动态必 false）
    // m_rightPortTxEn[tgt] 门控 LEFT_TO_RIGHT 方向（tgt=right port，flit 流入 right 侧 SLLC 发送通道）
    // m_rightPortRxEn[src] 门控 RIGHT_TO_LEFT 方向（src=right port，flit 从 right 侧 SLLC 出来上 ring）
    // m_leftPortTxEn / m_leftPortRxEn 对称
    std::vector<bool> m_rightPortTxEn;
    std::vector<bool> m_rightPortRxEn;
    std::vector<bool> m_leftPortTxEn;
    std::vector<bool> m_leftPortRxEn;

    // inter-sllc LP: xbar left port 对接的 NI 指针 (swap 检测用)
    // 由 SoC.cpp 在 connectDevice 后填充 (xbar 每个 left port 对接一个 NI 集合)
    std::vector<TNetworkInterfaceBase*> m_connectedNis;
    void addConnectedNi(TNetworkInterfaceBase* ni) { if (ni) m_connectedNis.push_back(ni); }
    const std::vector<TNetworkInterfaceBase*>& getConnectedNis() const { return m_connectedNis; }

    void work_phase();
    void xfer_phase();

    uint64_t m_cycleWork;
    double m_timeWork;

    void getFlit();
    void sendFlit();
    void sendCredit();

    // inter-sllc LP: 动态端口开关接口
    // setRightPortTxEnable(port, false): 关闭 LEFT_TO_RIGHT 方向去往该 right port 的路由（排空后在途 flit），RIGHT_TO_LEFT 不受影响
    // setRightPortTxEnable(port, true):  恢复路由；先检查静态 m_rightPortEn[port]，false 则拒绝
    bool setRightPortTxEnable(uint32_t port_id, bool en);
    bool setLeftPortTxEnable(uint32_t port_id, bool en);
    bool setRightPortRxEnable(uint32_t port_id, bool en);
    bool setLeftPortRxEnable(uint32_t port_id, bool en);

    // 查询某 port 某方向是否已排空（无在途 flit），覆盖 PIPE/CROSSBAR 两模式
    // tx=true: 查 LEFT_TO_RIGHT(for right, tgt=port_id) / RIGHT_TO_LEFT(for left, tgt=port_id) 的在途 flit
    // tx=false: 查 RIGHT_TO_LEFT(for right, src=port_id) / LEFT_TO_RIGHT(for left, src=port_id) 的在途 flit
    bool isRightPortDrained(uint32_t port_id, bool tx) const;
    bool isLeftPortDrained(uint32_t port_id, bool tx) const;

    // 查询动态使能状态
    bool isRightPortTxEnabled(uint32_t port_id) const;
    bool isRightPortRxEnabled(uint32_t port_id) const;
    bool isLeftPortTxEnabled(uint32_t port_id) const;
    bool isLeftPortRxEnabled(uint32_t port_id) const;
};
}  // namespace totem_v2_chi_ring

#endif