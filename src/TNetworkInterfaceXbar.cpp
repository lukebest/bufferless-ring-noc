/* $$$!!Warning: Huawei key information asset. No spread without permission.$$$ */
/* CODEMARK:RKeR1B8WMAfemkt1tTDGp4eOEddgxKn4NOPmdw0w+6Q3n1pxgDEX+kGBiRV20e1NKuLwOh60qWwx
7DOUvTqsDvrq/dE8ffW/PWwRCL3YmtlMyfxpAUih8AM/wLP033RA1IpTc25Ez5kBG4blUNBIrpC7
7EVMlh5UuysAQO4V7rvlBloo1nKXHiirVqsytCRI4VItwyJS/YGlrUhoHE3JEsAx4ZvJHrd0YBHO
sMZylmnPt4IfNuxG4RsQxGN/6FvCxDoCldMIwalFaJpxFs9VA75TNBx+1KZ3n+gOz7eVNjlc1WcV
XyGE4YlBJTHA7SgU# */
/* $$$!!Warning: Deleting or modifying the preceding information is prohibited.$$$ */
#include "TNetworkInterfaceXbar.h"

#include <toml.hpp>

namespace totem_v2_chi_ring {
// ===================== class TXbarChannel ======================
TXbarChannel::TXbarChannel(std::string name, NIXbarMode mode, TNetworkInterfaceXbar* xbar, NIXbarDirection dir, EChannelType chn, uint32_t sub, uint32_t srcPortNum, uint32_t tgtPortNum,
                           std::vector<bool> srcPortEn, std::vector<bool> tgtPortEn)
    : m_name(name), m_mode(mode), m_xbar(xbar), m_dir(dir), m_chn(chn), m_sub(sub), m_srcPortNum(srcPortNum), m_tgtPortNum(tgtPortNum), m_srcPortEn(srcPortEn), m_tgtPortEn(tgtPortEn) {
    m_vldSrcPortNum = 0;
    for (const auto& vld : m_srcPortEn) {
        if (vld) {
            m_vldSrcPortNum++;
        }
    }
    m_vldTgtPortNum = 0;
    for (const auto& vld : m_tgtPortEn) {
        if (vld) {
            m_vldTgtPortNum++;
        }
    }

    // m_mode = NIXbarMode::NIXBAR_CROSSBAR;

    switch (m_mode) {
        case NIXbarMode::NIXBAR_PIPE: {
            initPipe();
            break;
        }
        case NIXbarMode::NIXBAR_CROSSBAR: {
            initCrossbar();
            break;
        }
        default:
            assert(0);
            break;
    }
}

TXbarChannel::~TXbarChannel() {}

void TXbarChannel::initPipe() {
    assert(m_srcPortNum == m_tgtPortNum);
    for (uint32_t i = 0; i < m_srcPortNum; i++) {
        assert(m_srcPortEn.at(i) == m_tgtPortEn.at(i));
    }
    m_pipeDepth = 12;
    m_pipeLatency = 1;
    m_pipe.resize(m_srcPortNum);  // TODO
    m_pipeCrdRemain.resize(m_srcPortNum);
    for (uint32_t i = 0; i < m_srcPortNum; i++) {
        m_pipe.at(i).set_capacity(m_pipeDepth);  // TODO
        m_pipeCrdRemain.at(i) = m_pipeDepth;
    }
}

void TXbarChannel::initCrossbar() {
    m_privateBufferDepth = m_xbar->m_xbarPrivateBufDepth;
    m_shareBufferDepth = m_xbar->m_xbarShareBufDepth;
    m_shareBufferLatency = m_xbar->m_xbarShareBufLatency;

    m_privateBuffer.clear();
    m_privateBuffer.resize(m_srcPortNum);
    for (auto& buf : m_privateBuffer) {
        buf.set_capacity(m_privateBufferDepth);
    }

    m_shareBuffer.resize(m_shareBufferDepth, nullptr);
    m_freeIdxOfShareBuffer.set_capacity(m_shareBufferDepth);
    for (uint32_t i = 0; i < m_shareBufferDepth; i++) {
        m_freeIdxOfShareBuffer.push_back(i);
    }
    m_usedIdxOfShareBuffer.resize(m_tgtPortNum);
    for (auto& buf : m_usedIdxOfShareBuffer) {
        buf.set_capacity(m_shareBufferDepth);
    }
    m_lastFlitRRIndex = 0;

    m_shareCrdDelay = 1;
    m_shareCrdQueue.clear();
    m_shareCrdQueue.set_capacity(m_shareBufferDepth);
    m_shareCrdRemain = m_shareBufferDepth;
    m_privateCrdAllocated.clear();
    m_privateCrdAllocated.resize(m_srcPortNum, 0);
    m_privateCrdSent.clear();
    m_privateCrdSent.resize(m_srcPortNum, 0);
    m_privateCrdAllTime.clear();
    m_privateCrdAllTime.resize(m_srcPortNum, 0);
    m_lastCrdRRIndex = 0;
}

void TXbarChannel::work_phase() {
    if (m_mode == NIXbarMode::NIXBAR_PIPE) {
        // do nothing
    } else if (m_mode == NIXbarMode::NIXBAR_CROSSBAR) {
        crossbarBufferFlow();
        crossbarUpdateCrd();
        crossbarAllocateCrd();
    }
}

void TXbarChannel::pushFlit(NetworkFlit* flit, uint32_t port_id) {
    switch (m_mode) {
        case NIXbarMode::NIXBAR_PIPE:
            pushFlitToPipe(flit, port_id);
            break;
        case NIXbarMode::NIXBAR_CROSSBAR:
            pushFlitToCrossbar(flit, port_id);
            break;
        default:
            assert(0);
            break;
    }
}

NetworkFlit* TXbarChannel::peekFlit(uint32_t port_id) {
    NetworkFlit* flit;
    switch (m_mode) {
        case NIXbarMode::NIXBAR_PIPE:
            flit = peekFlitFromPipe(port_id);
            break;
        case NIXbarMode::NIXBAR_CROSSBAR:
            flit = peekFlitFromCrossbar(port_id);
            break;
        default:
            assert(0);
            break;
    }
    return flit;
}

void TXbarChannel::popFlit(uint32_t port_id) {
    switch (m_mode) {
        case NIXbarMode::NIXBAR_PIPE:
            popFlitFromPipe(port_id);
            break;
        case NIXbarMode::NIXBAR_CROSSBAR:
            popFlitFromCrossbar(port_id);
            break;
        default:
            assert(0);
            break;
    }
}

uint32_t TXbarChannel::peekCredit(uint32_t port_id) {
    uint32_t crd_num;
    switch (m_mode) {
        case NIXbarMode::NIXBAR_PIPE:
            crd_num = peekCreditFromPipe(port_id);
            break;
        case NIXbarMode::NIXBAR_CROSSBAR:
            crd_num = peekCreditFromCrossbar(port_id);
            break;
        default:
            assert(0);
            break;
    }
    return crd_num;
}

void TXbarChannel::popCredit(uint32_t port_id) {
    switch (m_mode) {
        case NIXbarMode::NIXBAR_PIPE:
            popCreditFromPipe(port_id);
            break;
        case NIXbarMode::NIXBAR_CROSSBAR:
            popCreditFromCrossbar(port_id);
            break;
        default:
            assert(0);
            break;
    }
}

void TXbarChannel::pushFlitToPipe(NetworkFlit* flit, uint32_t port_id) {
    uint32_t pipe_id = port_id % m_srcPortNum;
    assert(m_srcPortEn[pipe_id]);
    assert(!m_pipe.at(pipe_id).full());
    flit->ready_time = m_xbar->m_cycleWork + m_pipeLatency;
    m_pipe.at(pipe_id).push_back(flit);
    ESL_LOG_DEBUGI(m_xbar->m_debugLogger, "Time: {:d} {:s} id={:d}, depth={:d}.", m_xbar->m_cycleWork, m_name, pipe_id, m_pipe.at(pipe_id).size());
}

NetworkFlit* TXbarChannel::peekFlitFromPipe(uint32_t port_id) {
    uint32_t pipe_id = port_id % m_tgtPortNum;
    assert(m_tgtPortEn[pipe_id]);
    if (m_pipe.at(pipe_id).empty()) {
        return nullptr;
    }
    NetworkFlit* flit = m_pipe.at(pipe_id).front();
    if (flit->ready_time <= m_xbar->m_cycleWork) {
        return flit;
    }
    return nullptr;
}

void TXbarChannel::popFlitFromPipe(uint32_t port_id) {
    uint32_t pipe_id = port_id % m_tgtPortNum;
    assert(m_tgtPortEn[pipe_id]);
    assert(!m_pipe.at(pipe_id).empty());
    assert(m_pipe.at(pipe_id).front()->ready_time <= m_xbar->m_cycleWork);
    m_pipe.at(pipe_id).pop_front();
    m_pipeCrdRemain.at(pipe_id)++;
    assert(m_pipeCrdRemain.at(pipe_id) <= m_pipe.at(pipe_id).capacity());
    ESL_LOG_DEBUGI(m_xbar->m_debugLogger, "Time: {:d} {:s} id={:d}, depth={:d}, crd_num={:d}.", m_xbar->m_cycleWork, m_name, pipe_id, m_pipe.at(pipe_id).size(), m_pipeCrdRemain.at(pipe_id));
}

uint32_t TXbarChannel::peekCreditFromPipe(uint32_t port_id) {
    uint32_t pipe_id = port_id % m_srcPortNum;
    assert(m_srcPortEn[pipe_id]);
    return m_pipeCrdRemain.at(pipe_id);
}

void TXbarChannel::popCreditFromPipe(uint32_t port_id) {
    uint32_t pipe_id = port_id % m_srcPortNum;
    assert(m_srcPortEn[pipe_id]);
    assert(m_pipeCrdRemain.at(pipe_id) > 0);
    m_pipeCrdRemain.at(pipe_id)--;
    ESL_LOG_TRACEI(m_xbar->m_debugLogger, "Time: {:d} {:s} id={:d}, crd_num={:d}.", m_xbar->m_cycleWork, m_name, pipe_id, m_pipeCrdRemain.at(pipe_id));
}

void TXbarChannel::pushFlitToCrossbar(NetworkFlit* flit, uint32_t port_id) {
    uint32_t src_id = port_id % m_srcPortNum;
    assert(m_srcPortEn[src_id]);
    auto& p_buf = m_privateBuffer.at(src_id);
    assert(!p_buf.full());
    p_buf.push_back(flit);
    // update credit
    m_privateCrdAllocated[src_id]--;
    m_privateCrdSent[src_id]--;
    ESL_LOG_DEBUGI(m_xbar->m_debugLogger, "Time: {:d} {:s} id={:d}, depth={:d}.", m_xbar->m_cycleWork, m_name, src_id, p_buf.size());
}

NetworkFlit* TXbarChannel::peekFlitFromCrossbar(uint32_t port_id) {
    uint32_t tgt_id = port_id % m_tgtPortNum;
    assert(m_tgtPortEn[tgt_id]);
    const auto& p_buf = m_usedIdxOfShareBuffer.at(tgt_id);
    if (p_buf.empty()) {
        return nullptr;
    }
    uint32_t idx = p_buf.front();
    NetworkFlit* flit = m_shareBuffer.at(idx);
    if (flit->ready_time <= m_xbar->m_cycleWork) {
        return flit;
    }
    return nullptr;
}

void TXbarChannel::popFlitFromCrossbar(uint32_t port_id) {
    uint32_t tgt_id = port_id % m_tgtPortNum;
    assert(m_tgtPortEn[tgt_id]);
    auto& p_buf = m_usedIdxOfShareBuffer.at(tgt_id);
    assert(!p_buf.empty());
    uint32_t idx = p_buf.front();
    p_buf.pop_front();
    m_shareBuffer.at(idx) = nullptr;
    m_freeIdxOfShareBuffer.push_back(idx);
    // update credit
    m_shareCrdQueue.push_back(m_xbar->m_cycleWork + m_shareCrdDelay);
    ESL_LOG_DEBUGI(m_xbar->m_debugLogger, "Time: {:d} {:s} tgt_id={:d}, used index size={:d}, free index size={:d}.", m_xbar->m_cycleWork, m_name, tgt_id, p_buf.size(), m_freeIdxOfShareBuffer.size());
}

uint32_t TXbarChannel::peekCreditFromCrossbar(uint32_t port_id) {
    uint32_t src_id = port_id % m_srcPortNum;
    assert(m_srcPortEn[src_id]);
    assert(m_privateCrdAllocated[src_id] >= m_privateCrdSent[src_id]);
    return m_privateCrdAllocated[src_id] - m_privateCrdSent[src_id];
}

void TXbarChannel::popCreditFromCrossbar(uint32_t port_id) {
    uint32_t src_id = port_id % m_srcPortNum;
    assert(m_srcPortEn[src_id]);
    assert(m_privateCrdAllocated[src_id] > m_privateCrdSent[src_id]);
    m_privateCrdSent[src_id]++;
    ESL_LOG_TRACEI(m_xbar->m_debugLogger, "Time: {:d} {:s} src_id={:d}, allocated credit num={:d}, sent credit num={:d}.", m_xbar->m_cycleWork, m_name, src_id, m_privateCrdAllocated[src_id],
                   m_privateCrdSent[src_id]);
}

void TXbarChannel::crossbarBufferFlow() {
    for (auto& p_buf : m_privateBuffer) {
        if (p_buf.empty()) {
            continue;
        }
        // inter-sllc LP: 若所有 tgt 动态禁用则不弹出（保留 flit 等待 tgt 恢复），避免 flit 丢失
        bool any_tgt_en = false;
        for (uint32_t t = 0; t < m_tgtPortNum; t++) {
            if (m_tgtPortEn[t] && isTgtDynEnabled(t)) {
                any_tgt_en = true;
                break;
            }
        }
        if (!any_tgt_en) {
            continue;
        }
        NetworkFlit* flit = p_buf.front();
        p_buf.pop_front();
        assert(!m_freeIdxOfShareBuffer.empty());
        uint32_t tgt_idx = crossbarTgtArbitration();
        uint32_t index = m_freeIdxOfShareBuffer.front();
        m_freeIdxOfShareBuffer.pop_front();
        m_usedIdxOfShareBuffer.at(tgt_idx).push_back(index);
        flit->ready_time = m_xbar->m_cycleWork + m_shareBufferLatency;
        m_shareBuffer.at(index) = flit;
    }
}

uint32_t TXbarChannel::getMinIndexRR(const std::vector<int>& values, uint32_t& last_idx) {
    if (values.empty()) return 0;

    int min_val = *std::min_element(values.begin(), values.end());
    std::vector<uint32_t> candidates;

    for (uint32_t i = 0; i < values.size(); i++) {
        if (values[i] == min_val) {
            candidates.push_back(i);
        }
    }

    if (candidates.size() == 1) {
        last_idx = candidates[0];
        return last_idx;
    }

    uint32_t select_idx = candidates[0];
    for (uint32_t idx : candidates) {
        if (idx > last_idx) {
            select_idx = idx;
            break;
        }
    }

    last_idx = select_idx;
    return last_idx;
}

uint32_t TXbarChannel::crossbarTgtArbitration() {
    std::string rank_mode = "crd&size";  // TODO: parameterize
    std::vector<int> values;
    values.reserve(m_usedIdxOfShareBuffer.size());
    uint32_t idx = 0;
    for (const auto& buf : m_usedIdxOfShareBuffer) {
        if (m_tgtPortEn[idx] && isTgtDynEnabled(idx)) {  // inter-sllc LP: 动态禁用的 tgt 不参与仲裁
            int buf_size, crd_num;
            if (rank_mode == "size") {
                buf_size = static_cast<int>(buf.size());
                values.push_back(buf_size);
            } else if (rank_mode == "crd") {
                // dir[0]idx[0] -> port2, dir[0]idx[1] -> port3, dir[1]idx[0] -> port0, idx[1] -> port1
                uint32_t port_id = (m_dir == NIXbarDirection::LEFT_TO_RIGHT) ? (idx + m_srcPortNum) : idx;
                crd_num = static_cast<int>(m_xbar->chi_peek_credit(m_chn, port_id, m_sub));
                values.push_back(0 - crd_num);
            } else if (rank_mode == "crd&size") {
                buf_size = static_cast<int>(buf.size());
                // dir[0]idx[0] -> port2, dir[0]idx[1] -> port3, dir[1]idx[0] -> port0, idx[1] -> port1
                uint32_t port_id = (m_dir == NIXbarDirection::LEFT_TO_RIGHT) ? (idx + m_srcPortNum) : idx;
                crd_num = static_cast<int>(m_xbar->chi_peek_credit(m_chn, port_id, m_sub));
                values.push_back(buf_size - crd_num);
            }
        } else {
            values.push_back(INT_MAX);
        }
        idx++;
    }
    uint32_t ret = getMinIndexRR(values, m_lastFlitRRIndex);
    ESL_LOG_DEBUGI(m_xbar->m_debugLogger, "Time: {:d} {:s} values[0]={:d}, values[1]={:d}, ret={:d}.", m_xbar->m_cycleWork, m_name, values[0], values[1], ret);
    return ret;
}

void TXbarChannel::crossbarUpdateCrd() {
    while (!m_shareCrdQueue.empty()) {
        if (m_shareCrdQueue.front() >= m_xbar->m_cycleWork) {
            m_shareCrdQueue.pop_front();
            m_shareCrdRemain++;
        }
    }
}

void TXbarChannel::crossbarAllocateCrd() {
    if (m_shareCrdRemain == 0) {
        return;
    }
    // total count balance
    uint32_t idx = (m_lastCrdRRIndex + 1) % m_srcPortNum;
    uint32_t stop_idx = idx;
    do {
        if (m_srcPortEn[idx] && m_privateCrdAllocated[idx] < m_shareBufferDepth / m_vldSrcPortNum) {
            m_shareCrdRemain--;
            m_privateCrdAllocated[idx]++;
            m_lastCrdRRIndex = idx;
        }
        idx = (idx + 1) % m_srcPortNum;
    } while (idx != stop_idx && m_shareCrdRemain > 0);
    // // reatime count balance
    // assert(m_privateCrdAllocated.size() == 2);
    // bool alloc_src0 = false;
    // bool alloc_src1 = false;
    // if (!m_srcPortEn[0] || !m_srcPortEn[1]) {
    //     // at least one port disabled
    //     if (!m_srcPortEn[0]) {
    //         alloc_src1 = true;
    //     }
    //     else {
    //         alloc_src0 = true;
    //     }
    // }
    // else {
    //     // both ports are enabled
    //     if (m_privateCrdAllocated[0] > m_privateCrdAllocated[1]) {
    //         alloc_src1 = true;
    //         m_lastCrdRRIndex = 1;
    //     }
    //     else if (m_privateCrdAllocated[1] > m_privateCrdAllocated[0]) {
    //         alloc_src0 = true;
    //         m_lastCrdRRIndex = 0;
    //     }
    //     else {
    //         if (m_shareCrdRemain >= 2) {
    //             alloc_src0 = true;
    //             alloc_src1 = true;
    //         }
    //         else {
    //             if (m_lastCrdRRIndex == 0) {
    //                 alloc_src1 = true;
    //                 m_lastCrdRRIndex = 1;
    //             }
    //             else if (m_lastCrdRRIndex == 1) {
    //                 alloc_src0 = true;
    //                 m_lastCrdRRIndex = 0;
    //             }
    //         }
    //     }
    // }
    // if (alloc_src0) {
    //     m_shareCrdRemain--;
    //     m_privateCrdAllocated[0]++;
    //     m_privateCrdAllTime[0]++;
    // }
    // if (alloc_src1) {
    //     m_shareCrdRemain--;
    //     m_privateCrdAllocated[1]++;
    //     m_privateCrdAllTime[1]++;
    // }
    // ESL_LOG_DEBUGI(m_xbar->m_debugLogger, "Time: {:d} {:s} crd_remain={:d}, alloc0={}, alloc1={}, cur0={:d}, cur1={:d}, alltime0={:d}, alltime1={:d}.",
    //     m_xbar->m_cycleWork, m_name, m_shareCrdRemain, alloc_src0, alloc_src1, m_privateCrdAllocated[0], m_privateCrdAllocated[1], m_privateCrdAllTime[0], m_privateCrdAllTime[1]);
}

// inter-sllc LP: 动态使能门控
// L2R: tgt=right port，受 m_rightPortTxEn 门控；src=left port，受 m_leftPortRxEn 门控
// R2L: tgt=left port，受 m_leftPortTxEn 门控；src=right port，受 m_rightPortRxEn 门控
bool TXbarChannel::isTgtDynEnabled(uint32_t tgt_port_id) const {
    if (!m_tgtPortEn.at(tgt_port_id)) {
        return false;  // 静态不使能
    }
    if (m_dir == NIXbarDirection::LEFT_TO_RIGHT) {
        return m_xbar->m_rightPortTxEn.at(tgt_port_id);
    } else {
        return m_xbar->m_leftPortTxEn.at(tgt_port_id);
    }
}

bool TXbarChannel::isSrcDynEnabled(uint32_t src_port_id) const {
    if (!m_srcPortEn.at(src_port_id)) {
        return false;  // 静态不使能
    }
    if (m_dir == NIXbarDirection::LEFT_TO_RIGHT) {
        return m_xbar->m_leftPortRxEn.at(src_port_id);
    } else {
        return m_xbar->m_rightPortRxEn.at(src_port_id);
    }
}

// inter-sllc LP: 排空检测 - tgt 侧在途 flit
bool TXbarChannel::isTgtPortInFlight(uint32_t tgt_port_id) const {
    if (m_mode == NIXbarMode::NIXBAR_PIPE) {
        return !m_pipe.at(tgt_port_id).empty();
    } else if (m_mode == NIXbarMode::NIXBAR_CROSSBAR) {
        // m_shareBuffer[tgt] 已仲裁待发送的 flit
        if (!m_usedIdxOfShareBuffer.at(tgt_port_id).empty()) {
            return true;
        }
        // m_privateBuffer[*] 中目标 tgtPort 为待关闭 port 的 flit（已 push 未仲裁弹出）
        // NetworkFlit 携带目标 port 信息；按 sub-chn 路由时 tgt 由仲裁决定，flit 本身不直接记录 tgt
        // 此处检查所有 privateBuffer 非空即视为有在途（保守判断：任一 src 的 private buffer 非空都可能路由到该 tgt）
        // 精确判断需 flit 记录 tgt，当前实现保守返回 private buffer 总非空状态
        for (const auto& p_buf : m_privateBuffer) {
            if (!p_buf.empty()) {
                return true;
            }
        }
        return false;
    }
    return false;
}

// inter-sllc LP: 排空检测 - src 侧在途 flit（对应 Rx 方向，src=port_id）
bool TXbarChannel::isSrcPortInFlight(uint32_t src_port_id) const {
    if (m_mode == NIXbarMode::NIXBAR_PIPE) {
        return !m_pipe.at(src_port_id).empty();
    } else if (m_mode == NIXbarMode::NIXBAR_CROSSBAR) {
        return !m_privateBuffer.at(src_port_id).empty();
    }
    return false;
}
// ===================== class TXbarChannel ======================

// ================= class TNetworkInterfaceXbar =================
TNetworkInterfaceXbar::TNetworkInterfaceXbar(std::string name, chi_interface::TSocCfg* socCfg, std::string cfgFileName, vector<uint32_t> subChnlCnt)
    : ChiModule(name), m_name(name), m_pSocCfg(socCfg), m_subChnlCnt(subChnlCnt) {
    readCfgFile(cfgFileName);

    m_totalPortNum = m_leftPortNum + m_rightPortNum;
    m_portEn.clear();
    m_portEn.reserve(m_totalPortNum);
    m_portEn.insert(m_portEn.end(), m_leftPortEn.begin(), m_leftPortEn.end());
    m_portEn.insert(m_portEn.end(), m_rightPortEn.begin(), m_rightPortEn.end());
    assert(m_portEn.size() == m_totalPortNum);

    // inter-sllc LP: 动态 tx/rx 使能初始化继承静态值
    m_rightPortTxEn = m_rightPortEn;
    m_rightPortRxEn = m_rightPortEn;
    m_leftPortTxEn = m_leftPortEn;
    m_leftPortRxEn = m_leftPortEn;

    m_timeWork = 0.0;
    m_cycleWork = 0;

    initial_ports(m_totalPortNum, 0, m_subChnlCnt);

    uint32_t dir_num = static_cast<uint32_t>(NIXbarDirection::NIXBAR_DIRECTION_NUM);
    m_pChnList.resize(dir_num);
    for (uint32_t d_idx = 0; d_idx < dir_num; d_idx++) {
        NIXbarDirection dir = static_cast<NIXbarDirection>(d_idx);
        uint32_t srcPortNum, tgtPortNum;
        std::vector<bool> srcPortEn, tgtPortEn;
        if (dir == NIXbarDirection::LEFT_TO_RIGHT) {
            srcPortNum = m_leftPortNum;
            tgtPortNum = m_rightPortNum;
            srcPortEn = m_leftPortEn;
            tgtPortEn = m_rightPortEn;
        } else if (dir == NIXbarDirection::RIGHT_TO_LEFT) {
            srcPortNum = m_rightPortNum;
            tgtPortNum = m_leftPortNum;
            srcPortEn = m_rightPortEn;
            tgtPortEn = m_leftPortEn;
        } else {
            assert(0 && "Invalid direction for Xbar channel");
        }
        m_pChnList.at(d_idx).resize(CHANNEL_NUM);
        for (uint32_t chn_id = 0; chn_id < CHANNEL_NUM; chn_id++) {
            EChannelType chn_type = (EChannelType)chn_id;
            uint32_t sub_cnt = m_subChnlCnt.at(chn_id);
            m_pChnList.at(d_idx).at(chn_id).resize(sub_cnt);
            for (uint32_t sub_id = 0; sub_id < sub_cnt; sub_id++) {
                std::string chn_name = "Channel_dir" + to_string(d_idx) + "_" + CHANNEL_INDEX_NAME[chn_id] + "_sub" + to_string(sub_id);
                m_pChnList.at(d_idx).at(chn_id).at(sub_id) = new TXbarChannel(chn_name, m_mode, this, dir, chn_type, sub_id, srcPortNum, tgtPortNum, srcPortEn, tgtPortEn);
            }
        }
    }

    std::string debug_log_path = m_name + "_Debug.txt";
    m_debugLogger = SPD_LOGGER::esl_log::create_logger("RingDebug", debug_log_path);
}

TNetworkInterfaceXbar::~TNetworkInterfaceXbar() {
    for (auto& second_layer : m_pChnList) {
        for (auto& third_layer : second_layer) {
            for (TXbarChannel* xp : third_layer) {
                if (xp != nullptr) {
                    delete xp;
                }
            }
        }
    }
}

void TNetworkInterfaceXbar::readCfgFile(std::string filePath) {
    try {
        const auto data = toml::parse(filePath);

        std::string mode = toml::find<std::string>(data, "mode");
        if (mode == "pipe") {
            m_mode = NIXbarMode::NIXBAR_PIPE;
        } else if (mode == "crossbar") {
            m_mode = NIXbarMode::NIXBAR_CROSSBAR;
        } else {
            assert(0 && "invalid value for mode");
        }

        m_leftPortNum = toml::find_or<uint32_t>(data, "left_port_num", 2);
        m_rightPortNum = toml::find_or<uint32_t>(data, "right_port_num", 2);
        m_leftPortEn = toml::find_or<std::vector<bool>>(data, "left_port_en", std::vector<bool>(2, true));
        m_rightPortEn = toml::find_or<std::vector<bool>>(data, "right_port_en", std::vector<bool>(2, true));

        m_xbarPrivateBufDepth = toml::find_or<uint32_t>(data, "xbar_private_buf_depth", 1);
        m_xbarShareBufDepth = toml::find_or<uint32_t>(data, "xbar_share_buf_depth", 12);
        m_xbarShareBufLatency = toml::find_or<uint32_t>(data, "xbar_share_buf_latency", 1);
    } catch (const toml::exception& e) {
        std::cerr << "Parsing Error: " << e.what() << std::endl;
    }
}

void TNetworkInterfaceXbar::work_phase() {
    while (m_timeWork < *(m_pSocCfg->m_pSocTime)) {
        m_timeWork += m_pSocCfg->m_nocClkPeriod;
        m_cycleWork++;
        for (auto& second_layer : m_pChnList) {
            for (auto& third_layer : second_layer) {
                for (TXbarChannel* xp : third_layer) {
                    xp->work_phase();
                }
            }
        }
        sendFlit();
        sendCredit();
        getFlit();
    }
}

void TNetworkInterfaceXbar::xfer_phase() {}

void TNetworkInterfaceXbar::getFlit() {
    NetworkFlit* flit;
    NIXbarDirection dir;
    TXbarChannel* chn;
    uint32_t chn_port_id;
    for (uint32_t port_id = 0; port_id < m_totalPortNum; port_id++) {
        if (!m_portEn.at(port_id)) {
            continue;
        }
        if (port_id < m_leftPortNum) {
            dir = NIXbarDirection::LEFT_TO_RIGHT;
            chn_port_id = port_id;
        } else {
            dir = NIXbarDirection::RIGHT_TO_LEFT;
            chn_port_id = port_id - m_leftPortNum;
        }
        // inter-sllc LP: 动态使能门控
        // getFlit 是从上游拉取 flit 入 xbar（对应 src port 接收方向）
        // L2R: src=left port，受 m_leftPortRxEn 门控
        // R2L: src=right port，受 m_rightPortRxEn 门控
        bool dyn_en = true;
        if (dir == NIXbarDirection::LEFT_TO_RIGHT) {
            dyn_en = m_leftPortRxEn.at(chn_port_id);
        } else {
            dyn_en = m_rightPortRxEn.at(chn_port_id);
        }
        if (!dyn_en) {
            continue;
        }
        for (uint32_t chn_id = 0; chn_id < CHANNEL_NUM; chn_id++) {
            EChannelType chn_type = (EChannelType)chn_id;
            for (uint32_t sub_id = 0; sub_id < m_subChnlCnt.at(chn_id); sub_id++) {
                if (!chi_check_flit(chn_type, port_id, sub_id)) {
                    continue;
                }
                switch (chn_id) {
                    case Req_CHANNEL: {
                        CHIReqInfo* chi_flit = new CHIReqInfo();
                        assert(chi_get_flit(chn_type, chi_flit, port_id, sub_id));
                        flit = new NetworkFlit(chi_flit);
                        break;
                    }
                    case Rsp_CHANNEL: {
                        CHIRspInfo* chi_flit = new CHIRspInfo();
                        assert(chi_get_flit(chn_type, chi_flit, port_id, sub_id));
                        flit = new NetworkFlit(chi_flit);
                        break;
                    }
                    case Snp_CHANNEL: {
                        CHISnpInfo* chi_flit = new CHISnpInfo();
                        assert(chi_get_flit(chn_type, chi_flit, port_id, sub_id));
                        flit = new NetworkFlit(chi_flit);
                        break;
                    }
                    case Dat_CHANNEL: {
                        CHIDatInfo* chi_flit = new CHIDatInfo();
                        assert(chi_get_flit(chn_type, chi_flit, port_id, sub_id));
                        flit = new NetworkFlit(chi_flit);
                        break;
                    }
                    default:
                        assert(0);
                }
                // TODO: mark inject_time something
                // TODO: some debug log
                ESL_LOG_DEBUGI(m_debugLogger, "Time: {:d} {:s} port={:d}, chn={:s}, sub={:d}.", m_cycleWork, m_name, port_id, CHANNEL_INDEX_NAME[chn_id], sub_id);

                uint32_t dir_idx = static_cast<uint32_t>(dir);
                chn = m_pChnList.at(dir_idx).at(chn_id).at(sub_id);
                chn->pushFlit(flit, chn_port_id);
            }
        }
    }
}

void TNetworkInterfaceXbar::sendFlit() {
    NetworkFlit* flit;
    NIXbarDirection dir;
    TXbarChannel* chn;
    uint32_t chn_port_id;
    for (uint32_t port_id = 0; port_id < m_totalPortNum; port_id++) {
        if (!m_portEn.at(port_id)) {
            continue;
        }
        if (port_id < m_leftPortNum) {
            dir = NIXbarDirection::RIGHT_TO_LEFT;
            chn_port_id = port_id;
        } else {
            dir = NIXbarDirection::LEFT_TO_RIGHT;
            chn_port_id = port_id - m_leftPortNum;
        }
        // inter-sllc LP: 动态使能门控
        // sendFlit 是把 flit 从 xbar 发给下游（对应 tgt port 发送方向）
        // R2L: tgt=left port，受 m_leftPortTxEn 门控
        // L2R: tgt=right port，受 m_rightPortTxEn 门控
        bool dyn_en = true;
        if (dir == NIXbarDirection::RIGHT_TO_LEFT) {
            dyn_en = m_leftPortTxEn.at(chn_port_id);
        } else {
            dyn_en = m_rightPortTxEn.at(chn_port_id);
        }
        if (!dyn_en) {
            continue;
        }
        for (uint32_t chn_id = 0; chn_id < CHANNEL_NUM; chn_id++) {
            EChannelType chn_type = (EChannelType)chn_id;
            for (uint32_t sub_id = 0; sub_id < m_subChnlCnt.at(chn_id); sub_id++) {
                uint32_t dir_idx = static_cast<uint32_t>(dir);
                chn = m_pChnList.at(dir_idx).at(chn_id).at(sub_id);
                flit = chn->peekFlit(chn_port_id);  // TODO: port id module move to chn class?
                if (!flit) {
                    continue;
                }
                if (!chi_exist_credit(chn_type, port_id, sub_id)) {
                    // TODO: debug log or perf log
                    ESL_LOG_DEBUGI(m_debugLogger, "Time: {:d} {:s} tx no credit port={:d} chn={:s} sub={:d}.", m_cycleWork, m_name, port_id, CHANNEL_INDEX_NAME[chn_id], sub_id);
                    continue;
                }
                switch (chn_id) {
                    case Req_CHANNEL:
                        chi_send_req(*(flit->Reqflit), port_id, sub_id);
                        delete_req_flit(flit->Reqflit);
                        break;
                    case Rsp_CHANNEL:
                        chi_send_rsp(*(flit->Rspflit), port_id, sub_id);
                        delete_rsp_flit(flit->Rspflit);
                        break;
                    case Snp_CHANNEL:
                        chi_send_snp(*(flit->Snpflit), port_id, sub_id);
                        delete_snp_flit(flit->Snpflit);
                        break;
                    case Dat_CHANNEL:
                        chi_send_dat(*(flit->Datflit), port_id, sub_id);
                        delete_dat_flit(flit->Datflit);
                        break;
                    default:
                        assert(0);
                }
                chn->popFlit(chn_port_id);
                ESL_LOG_DEBUGI(m_debugLogger, "Time: {:d} {:s} port={:d}, chn={:s}, sub={:d}.", m_cycleWork, m_name, port_id, CHANNEL_INDEX_NAME[chn_id], sub_id);
                delete_network_flit(flit);
            }
        }
    }
}

void TNetworkInterfaceXbar::sendCredit() {
    uint32_t credit_num;
    NIXbarDirection dir;
    TXbarChannel* chn;
    uint32_t chn_port_id;
    for (uint32_t port_id = 0; port_id < m_totalPortNum; port_id++) {
        if (!m_portEn.at(port_id)) {
            continue;
        }
        if (port_id < m_leftPortNum) {
            dir = NIXbarDirection::LEFT_TO_RIGHT;
            chn_port_id = port_id;
        } else {
            dir = NIXbarDirection::RIGHT_TO_LEFT;
            chn_port_id = port_id - m_leftPortNum;
        }
        // inter-sllc LP: 动态使能门控 - sendCredit 给 src port，对应 Rx 方向
        // L2R: src=left port，受 m_leftPortRxEn 门控
        // R2L: src=right port，受 m_rightPortRxEn 门控
        bool dyn_en = true;
        if (dir == NIXbarDirection::LEFT_TO_RIGHT) {
            dyn_en = m_leftPortRxEn.at(chn_port_id);
        } else {
            dyn_en = m_rightPortRxEn.at(chn_port_id);
        }
        if (!dyn_en) {
            continue;
        }
        for (uint32_t chn_id = 0; chn_id < CHANNEL_NUM; chn_id++) {
            EChannelType chn_type = (EChannelType)chn_id;
            for (uint32_t sub_id = 0; sub_id < m_subChnlCnt.at(chn_id); sub_id++) {
                uint32_t dir_idx = static_cast<uint32_t>(dir);
                chn = m_pChnList.at(dir_idx).at(chn_id).at(sub_id);
                credit_num = chn->peekCredit(chn_port_id);
                if (credit_num > 0) {
                    chn->popCredit(chn_port_id);
                    chi_send_credit(chn_type, port_id, sub_id);
                    ESL_LOG_TRACEI(m_debugLogger, "Time: {:d} {:s} port={:d}, chn={:s}, sub={:d}, crd_num={:d}.", m_cycleWork, m_name, port_id, CHANNEL_INDEX_NAME[chn_id], sub_id, credit_num);
                }
            }
        }
    }
}

// inter-sllc LP: 动态端口开关接口实现
bool TNetworkInterfaceXbar::setRightPortTxEnable(uint32_t port_id, bool en) {
    if (en) {
        // 开启时检查静态上界
        if (!m_rightPortEn.at(port_id)) {
            return false;  // 静态不使能，拒绝开启
        }
    }
    m_rightPortTxEn.at(port_id) = en;
    // 注: 允许同 Xbar 两个 right port Tx 同时关闭 (inter LP L3 场景: 从 Xbar 整体停用)
    return true;
}

bool TNetworkInterfaceXbar::setLeftPortTxEnable(uint32_t port_id, bool en) {
    if (en) {
        if (!m_leftPortEn.at(port_id)) {
            return false;
        }
    }
    m_leftPortTxEn.at(port_id) = en;
    return true;
}

bool TNetworkInterfaceXbar::setRightPortRxEnable(uint32_t port_id, bool en) {
    if (en) {
        if (!m_rightPortEn.at(port_id)) {
            return false;
        }
    }
    m_rightPortRxEn.at(port_id) = en;
    return true;
}

bool TNetworkInterfaceXbar::setLeftPortRxEnable(uint32_t port_id, bool en) {
    if (en) {
        if (!m_leftPortEn.at(port_id)) {
            return false;
        }
    }
    m_leftPortRxEn.at(port_id) = en;
    return true;
}

// 排空检测：tx=true 查 tgt 侧（LEFT_TO_RIGHT for right / RIGHT_TO_LEFT for left）在途 flit
// tx=false 查 src 侧（RIGHT_TO_LEFT for right / LEFT_TO_RIGHT for left）在途 flit
bool TNetworkInterfaceXbar::isRightPortDrained(uint32_t port_id, bool tx) const {
    // right port 作为 tgt: LEFT_TO_RIGHT 方向 (tx=true)
    // right port 作为 src: RIGHT_TO_LEFT 方向 (tx=false)
    uint32_t dir_idx = tx ? static_cast<uint32_t>(NIXbarDirection::LEFT_TO_RIGHT)
                          : static_cast<uint32_t>(NIXbarDirection::RIGHT_TO_LEFT);
    for (const auto& second_layer : m_pChnList.at(dir_idx)) {
        for (TXbarChannel* chn : second_layer) {
            if (tx) {
                if (chn->isTgtPortInFlight(port_id)) {
                    return false;
                }
            } else {
                if (chn->isSrcPortInFlight(port_id)) {
                    return false;
                }
            }
        }
    }
    return true;
}

bool TNetworkInterfaceXbar::isLeftPortDrained(uint32_t port_id, bool tx) const {
    // left port 作为 tgt: RIGHT_TO_LEFT 方向 (tx=true)
    // left port 作为 src: LEFT_TO_RIGHT 方向 (tx=false)
    uint32_t dir_idx = tx ? static_cast<uint32_t>(NIXbarDirection::RIGHT_TO_LEFT)
                          : static_cast<uint32_t>(NIXbarDirection::LEFT_TO_RIGHT);
    for (const auto& second_layer : m_pChnList.at(dir_idx)) {
        for (TXbarChannel* chn : second_layer) {
            if (tx) {
                if (chn->isTgtPortInFlight(port_id)) {
                    return false;
                }
            } else {
                if (chn->isSrcPortInFlight(port_id)) {
                    return false;
                }
            }
        }
    }
    return true;
}

bool TNetworkInterfaceXbar::isRightPortTxEnabled(uint32_t port_id) const { return m_rightPortTxEn.at(port_id); }
bool TNetworkInterfaceXbar::isRightPortRxEnabled(uint32_t port_id) const { return m_rightPortRxEn.at(port_id); }
bool TNetworkInterfaceXbar::isLeftPortTxEnabled(uint32_t port_id) const { return m_leftPortTxEn.at(port_id); }
bool TNetworkInterfaceXbar::isLeftPortRxEnabled(uint32_t port_id) const { return m_leftPortRxEn.at(port_id); }
// ================= class TNetworkInterfaceXbar =================
}  // namespace totem_v2_chi_ring