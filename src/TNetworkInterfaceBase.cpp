/* $$$!!Warning: Huawei key information asset. No spread without permission.$$$ */
/* CODEMARK:RKeR1B8WMAfemkt1tTDGp4eOEddgxKn4NOPmdw0w+6Q3n1pxgDEX+kGBiRV20e1NKuLwOh60qWwx
7DOUvTqsDvrq/dE8ffW/PWwRCL3YmtlMyfxpAUih8AM/wLP033RA1IpTc25Ez5kBG4blUNBIrpC7
7EVMlh5UuysAQO4V7rvlBloo1nKXHiirVqsytCRI4VItwyJS/YGlrUhoHE3JEg9YqzeYgiblQMxQ
AMU3dMXA8tv7jfZtzFzOSkq1NhgXPYJ5uQ1bHNImjJkUluuJEAZ1SXIgnm0PV4LJCd6Y/q/brY8i
1O0gcN3SrUGLH0gs# */
/* $$$!!Warning: Deleting or modifying the preceding information is prohibited.$$$ */
#include "TNetworkInterfaceBase.h"

#include "TCrossStation.h"
#include "TCsConfig.h"
#include "TCsHighWay.h"
#include "TNetwork.h"
#include "TReserveState.h"
#include "TRing.h"
#include "TRingConfig.h"

namespace totem_v2_chi_ring {
// basic component begin
TNetworkInterfaceBase::TNetworkInterfaceBase(std::string moduleName, TCrossStation* csTop, EChannelType channel, uint32_t subChannel, uint32_t port, std::string portCfgPath)
    : m_moduleName(moduleName), m_pBelongCS(csTop), m_channel(channel), m_subChannel(subChannel), m_port(port) {
    // basic component
    m_pBelongRing = csTop->m_pBelongRing;
    m_ringTime_work = 0.0;
    m_ringTime_xfer = 0.0;
    m_portConfig = new TPortConfig(portCfgPath, CHANNEL_INDEX_NAME[channel], csTop->m_pCsConfig->m_pSocCfg);
    m_direction = m_port;

    // port config validation (migrated from checkPortCfg)
    if (m_portConfig->m_singleSplitEn && m_portConfig->m_doubleSplitEn) {
        std::cout << "module: " << m_moduleName << std::endl;
        assert(0 && "single split and double split should NOT enable at the same time!");
    }
    if (!m_portConfig->m_singleSplitEn && !m_portConfig->m_doubleSplitEn && !m_portConfig->m_shareBufferEn && m_portConfig->m_inputheadBypass) {
        std::cout << "module: " << m_moduleName << std::endl;
        assert(0 && "head should not bypass when none of single split, double split, or share buffer is enabled!");
    }

    // propagate to CsConfig (migrated from setPortCfg)
    m_pBelongCS->m_pCsConfig->setInsertAfterRemove(m_portConfig->m_canInsertAfterRemove);
    m_pBelongCS->m_pCsConfig->setDirectConnect(m_portConfig->m_directConnect);
    if (m_portConfig->m_doubleSplitEn && m_portConfig->m_maxSplitNum == 1) {
        m_pBelongCS->m_pCsHighWay->setSpecialStructLatecny();
    }

    // inout begin
    // input
    m_successIntowayNum.clear();
    m_successIntowayNum.resize(HIGHWAY_DIRECTION_NUM, 0);
    for (int i = 0; i < HIGHWAY_DIRECTION_NUM; i++) {
        m_successIntowayNum.at(i) = 0;
    }
    // output
    m_mergeRR = false;
    m_isOutFull = false;
    m_rrMergeDirection = CC_DIRECTION;
    m_mergeInCnt = 0;
    // inout end

    // reserve slot begin
    m_pOutputReserve = new TReserveState();
    {
        uint32_t slots = 1;
        auto* ring_cfg = csTop->m_pCsConfig->m_pBelongRingConfig;
        if (ring_cfg && ring_cfg->m_etagMaxReserveSlots)
            slots = ring_cfg->m_etagMaxReserveSlots;
        m_pOutputReserve->setMaxReserveSlots(slots);
    }
    m_pOutputReserve->setInputPortNum(HIGHWAY_DIRECTION_NUM);
    m_pOutputReserve->m_top = csTop;
    if (csTop->m_pCsConfig->m_pBelongRingConfig->m_topology == HalfRing) {
        m_pOutputReserve->m_isHalfRing = true;
    }
    // reserve slot end

    // swap begin
    m_l1SwapState = false;
    m_l1SwapStateByIngress = false;
    m_l1SwapInputCurNum = 0;
    m_l1SwapInputAllNum = 0;
    m_l1SwapCurrDirection = CC_DIRECTION;
    m_l1SwapDirectionRR = CC_DIRECTION;
    m_l1SwapCandidateDir = CC_DIRECTION;
    // swap end

    // flow ctrl begin
    setFlowCtrlConfig();
    // flow ctrl end
}
// basic component end

// input begin
void TNetworkInterfaceBase::initInputBuffer() {
    m_shareBuffer.resize(m_portConfig->m_shareBufferDepth, nullptr);
    m_freeIdxOfShareBuffer.set_capacity(m_portConfig->m_shareBufferDepth);
    for (uint32_t i = 0; i < m_portConfig->m_shareBufferDepth; i++) {
        m_freeIdxOfShareBuffer.push_back(i);
    }
    m_usedIdxOfShareBuffer.resize(HIGHWAY_DIRECTION_NUM);
    for (auto& buf : m_usedIdxOfShareBuffer) {
        buf.set_capacity(m_portConfig->m_shareBufferDepth);
    }

    m_splitBuffer.clear();
    m_splitBuffer.resize(HIGHWAY_DIRECTION_NUM);
    for (auto& buf : m_splitBuffer) {
        buf.set_capacity(m_portConfig->m_splitBufferDepth);
    }

    m_inputHead.clear();
    m_inputHead.resize(HIGHWAY_DIRECTION_NUM);
    for (auto& buf : m_inputHead) {
        buf.set_capacity(1);
    }

    m_candidateVld.clear();
    m_candidateVld.resize(HIGHWAY_DIRECTION_NUM, false);
    m_candidateBuffDir.clear();
    m_candidateBuffDir.resize(HIGHWAY_DIRECTION_NUM, CC_DIRECTION);
    m_lastInputDir = CC_DIRECTION;

    m_shareCrdNum = m_portConfig->m_shareBufferDepth;
    m_crdRdyTimeForShare.clear();
    m_crdRdyTimeForShare.set_capacity(m_portConfig->m_shareBufferDepth);
    m_splitCrdNum.clear();
    m_splitCrdNum.resize(HIGHWAY_DIRECTION_NUM, m_portConfig->m_splitBufferDepth);
    m_crdRdyTimeForSplit.resize(HIGHWAY_DIRECTION_NUM);
    for (auto& buf : m_crdRdyTimeForSplit) {
        buf.set_capacity(m_portConfig->m_splitBufferDepth);
    }

    m_currInputBufOccu.clear();
    m_currInputBufOccu.resize(HIGHWAY_DIRECTION_NUM, 0);
    m_totalInputBufOccu.clear();
    m_totalInputBufOccu.resize(HIGHWAY_DIRECTION_NUM, 0);
    m_windowMaxInputBufOccu.clear();
    m_windowMaxInputBufOccu.resize(HIGHWAY_DIRECTION_NUM, 0);
    m_windowMaxInputBufOccuSum = 0;
    m_alltimeMaxInputBufOccu.clear();
    m_alltimeMaxInputBufOccu.resize(HIGHWAY_DIRECTION_NUM, 0);
    m_alltimeMaxInputBufOccuSum = 0;

    m_currOutputBufOccu = 0;
    m_totalOutputBufOccu = 0;
    m_windowMaxOutputBufOccu = 0;
    m_alltimeMaxOutputBufOccu = 0;

    m_lastInputBufStatus.clear();
    m_lastInputBufStatus.resize(HIGHWAY_DIRECTION_NUM, "empty");

    m_inputStatusQueue.clear();
    m_inputStatusQueue.set_capacity(m_portConfig->m_ubDynRoutingWinSize);
    m_inputStatusFailCnt = 0;
}

void TNetworkInterfaceBase::pushFlitToInBuffer(NetworkFlit* flit, HighwayDirection direction) {
    assert(flit);
    ESL_LOG_DEBUGI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time: {:d} {:s} push flit to input buffer, direction: {:d}, flit: {}.", m_pBelongCS->m_currentTime, m_moduleName, direction, *flit);

    flit->checked_time = m_pBelongCS->m_currentTime;
    flit->ready_time = m_pBelongCS->m_currentTime + m_portConfig->m_inLatency;
    if (m_portConfig->m_shareBufferEn) {
        pushShareBuffer(flit, direction);
        // m_currInputBufOccu.at(direction)++;
    } else if (m_portConfig->m_singleSplitEn) {
        pushSplitBuffer(flit, CC_DIRECTION);
        m_currInputBufOccu.at(CC_DIRECTION)++;
    } else if (m_portConfig->m_doubleSplitEn) {
        pushSplitBuffer(flit, direction);
        m_currInputBufOccu.at(direction)++;
    } else {  // head only structure
        m_inputHead.at(direction).push_back(flit);
        m_currInputBufOccu.at(direction)++;
    }
}

void TNetworkInterfaceBase::inputBufferFlow() {
    pushFlitFromShareToSplit();
    pushFlitToHead();
}

void TNetworkInterfaceBase::pushFlitFromShareToSplit() {
    if (!(m_portConfig->m_shareBufferEn && m_portConfig->m_doubleSplitEn)) {
        return;
    }
    for (uint32_t i = 0; i < HIGHWAY_DIRECTION_NUM; i++) {
        if (!m_splitBuffer.at(i).full()) {
            HighwayDirection dir = static_cast<HighwayDirection>(i);
            NetworkFlit* flit = peekShareBuffer(dir);
            if (flit != nullptr) {
                popShareBuffer(dir);
                pushSplitBuffer(flit, dir);
            }
        }
    }
}

void TNetworkInterfaceBase::pushFlitToHead() {
    NetworkFlit* flit = nullptr;
    if (m_portConfig->m_singleSplitEn) {
        HighwayDirection dir = CC_DIRECTION;
        flit = peekSplitBuffer(dir);
        if (!m_inputHead.at(dir).full() && flit && flit->ready_time <= m_pBelongCS->m_currentTime) {
            m_inputHead.at(dir).push_back(flit);
            popSplitBuffer(dir);
        }
    } else if (m_portConfig->m_doubleSplitEn) {
        for (uint32_t i = 0; i < HIGHWAY_DIRECTION_NUM; i++) {
            HighwayDirection dir = static_cast<HighwayDirection>(i);
            flit = peekSplitBuffer(dir);
            if (!m_inputHead.at(dir).full() && flit && flit->ready_time <= m_pBelongCS->m_currentTime) {
                m_inputHead.at(dir).push_back(flit);
                popSplitBuffer(dir);
            }
        }
    } else if (m_portConfig->m_shareBufferEn) {
        for (uint32_t i = 0; i < HIGHWAY_DIRECTION_NUM; i++) {
            HighwayDirection dir = static_cast<HighwayDirection>(i);
            flit = peekShareBuffer(dir);
            if (!m_inputHead.at(dir).full() && flit && flit->ready_time <= m_pBelongCS->m_currentTime) {
                m_inputHead.at(dir).push_back(flit);
                popShareBuffer(dir);
            }
        }
    }
    if (flit) {
        flit->checked_time = m_pBelongCS->m_currentTime;
    }
}

void TNetworkInterfaceBase::pushShareBuffer(NetworkFlit* flit, HighwayDirection direction) {
    assert(!m_freeIdxOfShareBuffer.empty());
    ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time: {:d} {:s} push flit to SHARE buffer, direction: {:d}, flit: {}.", m_pBelongCS->m_currentTime, m_moduleName, direction, *flit);
    uint32_t index = m_freeIdxOfShareBuffer.at(0);
    m_freeIdxOfShareBuffer.pop_front();

    if (m_portConfig->m_broadcastSplitEn && canSplit(flit)) {
        m_usedIdxOfShareBuffer.at(CC_DIRECTION).push_back(index);
        m_usedIdxOfShareBuffer.at(CW_DIRECTION).push_back(index);
        m_currInputBufOccu.at(CC_DIRECTION)++;
        m_currInputBufOccu.at(CW_DIRECTION)++;
    } else {
        m_usedIdxOfShareBuffer.at(direction).push_back(index);
        m_currInputBufOccu.at(direction)++;
    }

    m_shareBuffer.at(index) = flit;
    assert(m_shareCrdNum > 0);
    m_shareCrdNum--;
}

NetworkFlit* TNetworkInterfaceBase::peekShareBuffer(HighwayDirection direction) {
    if (m_usedIdxOfShareBuffer[direction].empty()) {
        return nullptr;
    }
    uint32_t index = m_usedIdxOfShareBuffer[direction][0];
    NetworkFlit* flit = m_shareBuffer[index];
    assert(flit != nullptr);
    return flit;
}

void TNetworkInterfaceBase::popShareBuffer(HighwayDirection direction) {
    assert(!m_usedIdxOfShareBuffer.at(direction).empty());
    uint32_t index = m_usedIdxOfShareBuffer.at(direction).at(0);
    HighwayDirection opposite_direction = (direction == CC_DIRECTION) ? CW_DIRECTION : CC_DIRECTION;

    if (std::count(m_usedIdxOfShareBuffer.at(opposite_direction).begin(), m_usedIdxOfShareBuffer.at(opposite_direction).end(), index)) {
        assert(m_portConfig->m_broadcastSplitEn);
        NetworkFlit* flit = peekShareBuffer(direction);
        NetworkFlit* split_flit = datFlitSplitProcess(flit);
        if (split_flit) {
            split_flit->outport_id = opposite_direction;
            m_shareBuffer.at(index) = split_flit;
            m_usedIdxOfShareBuffer.at(direction).pop_front();
            ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time: {:d} {:s} COC Flit Split End, direction: {:d}, flit: {}.", m_pBelongCS->m_currentTime, m_moduleName, direction, *flit);
        } else
            assert(0 && "split error");
    } else {
        m_usedIdxOfShareBuffer.at(direction).pop_front();
        m_freeIdxOfShareBuffer.push_back(index);
        m_shareBuffer.at(index) = nullptr;
        m_crdRdyTimeForShare.push_back(m_pBelongCS->m_currentTime + m_portConfig->m_crdReadyTime);
    }
}

void TNetworkInterfaceBase::pushSplitBuffer(NetworkFlit* flit, HighwayDirection direction) {
    ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time: {:d} {:s} push flit to SPLIT buffer, direction: {:d}, flit: {}.", m_pBelongCS->m_currentTime, m_moduleName, direction, *flit);
    assert(!m_splitBuffer.at(direction).full());
    m_splitBuffer.at(direction).push_back(flit);
    if (!m_portConfig->m_shareBufferEn) {
        // only consider share buffer credits when share buffer is enabled
        assert(m_splitCrdNum.at(direction) > 0);
        m_splitCrdNum.at(direction)--;
    }
}

NetworkFlit* TNetworkInterfaceBase::peekSplitBuffer(HighwayDirection direction) {
    if (m_splitBuffer.at(direction).empty()) {
        return nullptr;
    }
    return m_splitBuffer.at(direction).at(0);
}

void TNetworkInterfaceBase::popSplitBuffer(HighwayDirection direction) {
    assert(!m_splitBuffer.at(direction).empty());
    m_splitBuffer.at(direction).pop_front();
    if (m_portConfig->m_shareBufferEn) {
        // credit return time is zero, simulating vld & rdy process
        m_crdRdyTimeForSplit.at(direction).push_back(m_pBelongCS->m_currentTime);
    } else {
        m_crdRdyTimeForSplit.at(direction).push_back(m_pBelongCS->m_currentTime + m_portConfig->m_crdReadyTime);
    }
}

void TNetworkInterfaceBase::candidateArb(HighwayDirection& highway_dir, HighwayDirection& buffer_dir) {
    highway_dir = HIGHWAY_DIRECTION_NUM;
    buffer_dir = HIGHWAY_DIRECTION_NUM;
    if (m_portConfig->m_singleSplitEn) {
        if (m_inputHead[CC_DIRECTION].empty()) return;
        NetworkFlit* flit = m_inputHead.at(CC_DIRECTION).front();
        if (m_l1SwapState) {
            if (m_l1SwapCurrDirection < HIGHWAY_DIRECTION_NUM &&
                !m_pBelongCS->m_pCsHighWay->m_hasOutputFlit.at(m_l1SwapCurrDirection)) {
                m_l1SwapBlockInputCnt++;
                return;
            }
            highway_dir = m_l1SwapCurrDirection;
        } else {
            highway_dir = static_cast<HighwayDirection>(flit->outport_id);
        }
        buffer_dir = CC_DIRECTION;
        return;
    }
    // call CSHighway function to get highway_empty
    bool highway_empty[2];
    for (int i = 0; i < HIGHWAY_DIRECTION_NUM; i++) {
        NetworkFlit* highway_flit = m_pBelongCS->m_pCsHighWay->m_sendFlit.at(i);
        HighwayDirection dir = static_cast<HighwayDirection>(i);
        highway_empty[i] =
                (m_pBelongCS->m_pCsHighWay->isHighwayEmpty(dir) || (m_pBelongCS->m_pCsHighWay->canSendFlitToLocal(highway_flit, this, dir) && m_pBelongCS->m_pCsConfig->m_canInsertAfterRemove));
    }
    // Priority 1: If only one head has flit
    if (!m_inputHead[CC_DIRECTION].empty() && m_inputHead[CW_DIRECTION].empty()) {
        if (m_portConfig->m_inputHighwayRedirectEn && !highway_empty[CC_DIRECTION] && highway_empty[CW_DIRECTION]) {
            highway_dir = CW_DIRECTION;
        } else {
            highway_dir = CC_DIRECTION;
        }
        buffer_dir = CC_DIRECTION;
        return;
    }
    if (m_inputHead[CC_DIRECTION].empty() && !m_inputHead[CW_DIRECTION].empty()) {
        if (m_portConfig->m_inputHighwayRedirectEn && highway_empty[CC_DIRECTION] && !highway_empty[CW_DIRECTION]) {
            highway_dir = CC_DIRECTION;
        } else {
            highway_dir = CW_DIRECTION;
        }
        buffer_dir = CW_DIRECTION;
        return;
    }
    if (m_inputHead[CC_DIRECTION].empty() && m_inputHead[CW_DIRECTION].empty()) {
        // If both sides are invalid, no arbitration can be performed
        return;
    }

    // --- The following logic applies only when both heads are valid ---
    // Priority 2: Select based on i-tag
    // call CSHighway function to get highway_itag
    bool highway_itag[2];
    for (int i = 0; i < HIGHWAY_DIRECTION_NUM; i++) {
        highway_itag[i] = m_pBelongCS->m_pCsHighWay->isHighwayItag(static_cast<HighwayDirection>(i), m_port - UP_PORT);
    }
    if (highway_itag[CC_DIRECTION] && !highway_itag[CW_DIRECTION]) {
        highway_dir = CC_DIRECTION;
        buffer_dir = CC_DIRECTION;
        return;
    }
    if (!highway_itag[CC_DIRECTION] && highway_itag[CW_DIRECTION]) {
        highway_dir = CW_DIRECTION;
        buffer_dir = CW_DIRECTION;
        return;
    }

    if (m_l1SwapState) {
        if (m_l1SwapCurrDirection < HIGHWAY_DIRECTION_NUM &&
            !m_pBelongCS->m_pCsHighWay->m_hasOutputFlit.at(m_l1SwapCurrDirection)) {
            m_l1SwapBlockInputCnt++;
            return;
        }
        // Priority 3-swap: RR between two heads, switch direction every 2 successful packets
        highway_dir = m_l1SwapCurrDirection;
        buffer_dir = m_l1SwapDirectionRR;
        return;
    }

    // Priority 4: Direction with empty highway wins the arbitration
    if (highway_empty[CC_DIRECTION] && !highway_empty[CW_DIRECTION]) {
        highway_dir = CC_DIRECTION;
        buffer_dir = CC_DIRECTION;
        return;
    }
    if (!highway_empty[CC_DIRECTION] && highway_empty[CW_DIRECTION]) {
        highway_dir = CW_DIRECTION;
        buffer_dir = CW_DIRECTION;
        return;
    }

    // Priority 5: Select the direction with more elements, consider busy direction and thres
    bool cc_pure_prio = m_currInputBufOccu[CC_DIRECTION] > m_currInputBufOccu[CW_DIRECTION];
    bool cc_busy_prio = m_portConfig->m_busyDirectionEn && m_portConfig->m_busyDirection == 0 && m_portConfig->m_busyDirectionTh + m_currInputBufOccu[CC_DIRECTION] >= m_currInputBufOccu[CW_DIRECTION];
    if (cc_pure_prio || cc_busy_prio) {
        highway_dir = CC_DIRECTION;
        buffer_dir = CC_DIRECTION;
        return;
    }
    bool cw_pure_prio = m_currInputBufOccu[CW_DIRECTION] > m_currInputBufOccu[CC_DIRECTION];
    bool cw_busy_prio = m_portConfig->m_busyDirectionEn && m_portConfig->m_busyDirection == 1 && m_portConfig->m_busyDirectionTh + m_currInputBufOccu[CW_DIRECTION] >= m_currInputBufOccu[CC_DIRECTION];
    if (cw_pure_prio || cw_busy_prio) {
        highway_dir = CW_DIRECTION;
        buffer_dir = CW_DIRECTION;
        return;
    }

    // Priority 6: Tie-breaker logic for fairness (Round-Robin)
    // Default to CC_DIRECTION if no previous history exists, Select the opposite direction of the last dispatched packet to ensure fairness
    if (m_lastInputDir == CW_DIRECTION) {
        highway_dir = CC_DIRECTION;
        buffer_dir = CC_DIRECTION;
        return;
    } else {
        highway_dir = CW_DIRECTION;
        buffer_dir = CW_DIRECTION;
        return;
    }
}

void TNetworkInterfaceBase::setCandidate() {
    m_candidateVld.assign(2, false);
    m_candidateBuffDir.assign(2, HIGHWAY_DIRECTION_NUM);
    if (m_portConfig->m_maxSplitNum == 2) {
        // swap state should check one-in-one-out
        for (int i = 0; i < HIGHWAY_DIRECTION_NUM; i++) {
            if (!m_inputHead.at(i).empty()) {  // TODO: if bypass head should check ready time
                m_candidateVld[i] = true;
                m_candidateBuffDir[i] = static_cast<HighwayDirection>(i);
            }
        }
    } else {
        HighwayDirection highway_dir, buffer_dir;
        candidateArb(highway_dir, buffer_dir);
        if (highway_dir < HIGHWAY_DIRECTION_NUM) {
            // it is guaranteed that input head at direction has flit
            m_candidateVld[highway_dir] = true;
            m_candidateBuffDir[highway_dir] = buffer_dir;
        }
    }
}

NetworkFlit* TNetworkInterfaceBase::peekCandidate(uint32_t highway_dir) {
    assert(highway_dir < 2);
    if (!m_candidateVld[highway_dir]) {
        return nullptr;
    }
    HighwayDirection buffer_dir = m_candidateBuffDir[highway_dir];
    assert(!m_inputHead[buffer_dir].empty());
    return m_inputHead[buffer_dir].front();
}

void TNetworkInterfaceBase::popCandidate(uint32_t highway_dir) {
    assert(highway_dir < 2 && m_candidateVld[highway_dir]);
    HighwayDirection buffer_dir = m_candidateBuffDir[highway_dir];

    // real pop
    assert(!m_inputHead[buffer_dir].empty());
    NetworkFlit* flit = m_inputHead[buffer_dir].front();
    m_inputHead[buffer_dir].pop_front();
    m_candidateVld[highway_dir] = false;
    m_candidateBuffDir[highway_dir] = HIGHWAY_DIRECTION_NUM;

    // swap
    if (m_l1SwapState) {
        m_l1SwapInputCurNum++;
        m_l1SwapInputAllNum++;
        if ((m_l1SwapInputAllNum % 2) == 0) {
            m_l1SwapDirectionRR = static_cast<HighwayDirection>((m_l1SwapDirectionRR + 1) % HIGHWAY_DIRECTION_NUM);
        }
    }

    // statistics
    assert(m_currInputBufOccu.at(buffer_dir) > 0);
    m_currInputBufOccu.at(buffer_dir)--;
    m_successIntowayNum.at(buffer_dir)++;
    m_lastInputCycle = m_pBelongCS->m_currentTime;
    m_lastInputDir = static_cast<HighwayDirection>(buffer_dir);

    if(!m_l1SwapState && !m_l2SwapState && m_flowCtrlEn && !m_flowCtrlSteady) {
        assert(m_tokenBucketFc.at(0) >= 1);
        m_tokenBucketFc.at(0) = m_tokenBucketFc.at(0) - 1;
        ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} direction {} allow push by flowctrl : {} ",
                        m_pBelongCS->m_currentTime, m_moduleName, buffer_dir, m_tokenBucketFc.at(buffer_dir));

        // assert(m_tokenBucketFc.at(buffer_dir) >= 1);
        // m_tokenBucketFc.at(buffer_dir) = m_tokenBucketFc.at(buffer_dir) - 1;
        // if(m_pOutputReserve->m_isHalfRing) {
        //     m_tokenBucketFc.at(1-buffer_dir) = m_tokenBucketFc.at(1-buffer_dir) - 1;
        // }
        // ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} direction {} allow push by flowctrl : {} ",
        //                 m_pBelongCS->m_currentTime, m_moduleName, buffer_dir, m_tokenBucketFc.at(buffer_dir));
    }
}

void TNetworkInterfaceBase::updateInputCreditHelper(boost::circular_buffer<uint32_t>* crdRdyTimeQueue, uint32_t* crdCounter) {
    assert(crdRdyTimeQueue != nullptr && crdCounter != nullptr);
    while (!crdRdyTimeQueue->empty()) {
        uint64_t rdy_time = crdRdyTimeQueue->front();
        if (m_pBelongCS->m_currentTime < rdy_time) {
            break;
        }
        crdRdyTimeQueue->pop_front();
        (*crdCounter)++;
    }
}

void TNetworkInterfaceBase::updateInputCredit() {
    if (m_portConfig->m_shareBufferEn) {
        // process credit for share buffer
        updateInputCreditHelper(&m_crdRdyTimeForShare, &m_shareCrdNum);
    } else if (m_portConfig->m_singleSplitEn) {
        // process credit for cc split buffer
        updateInputCreditHelper(&m_crdRdyTimeForSplit.at(CC_DIRECTION), &m_splitCrdNum.at(CC_DIRECTION));
    } else if (m_portConfig->m_doubleSplitEn) {
        // process credit for all split buffer direction
        for (int i = 0; i < HIGHWAY_DIRECTION_NUM; i++) {
            updateInputCreditHelper(&m_crdRdyTimeForSplit.at(i), &m_splitCrdNum.at(i));
        }
    }
}

uint32_t TNetworkInterfaceBase::getCredit(HighwayDirection direction) {
    if (m_portConfig->m_shareBufferEn) {
        return m_shareCrdNum;
    } else if (m_portConfig->m_singleSplitEn) {
        return m_splitCrdNum[CC_DIRECTION];
    } else if (m_portConfig->m_doubleSplitEn) {
        return m_splitCrdNum[direction];
    } else {  // head only structure
        return m_inputHead[direction].reserve();
    }
}

uint32_t TNetworkInterfaceBase::getCreditNum() {
    if (m_portConfig->m_shareBufferEn) {
        return m_shareCrdNum;
    } else if (m_portConfig->m_singleSplitEn) {
        return m_splitCrdNum[CC_DIRECTION];
    } else if (m_portConfig->m_doubleSplitEn) {
        if (m_nocDeviceType == chi_interface::SLLC_D2D || m_nocDeviceType == chi_interface::SLLC_D2U) {
            std::vector<uint32_t>::iterator max = std::max_element(std::begin(m_splitCrdNum), std::end(m_splitCrdNum));
            return *max;
        } else {
            std::vector<uint32_t>::iterator min = std::min_element(std::begin(m_splitCrdNum), std::end(m_splitCrdNum));
            return *min;
        }
    } else {  // head only structure
        return std::min(m_inputHead[CC_DIRECTION].reserve(), m_inputHead[CW_DIRECTION].reserve());
    }
}

uint32_t TNetworkInterfaceBase::getInputBufferMaxFlitNum() {
    std::vector<uint32_t>::iterator max = std::max_element(std::begin(m_currInputBufOccu), std::end(m_currInputBufOccu));
    return *max;
}

bool TNetworkInterfaceBase::hasNoInputInLast(uint32_t timeTh) { return m_inputStallCycle >= timeTh; }

bool TNetworkInterfaceBase::isIntoWay() {
    if ((m_successIntowayNum[CC_DIRECTION] + m_successIntowayNum[CW_DIRECTION]) >= m_portConfig->m_maxSplitNum) {
        return false;
    }
    return true;
}

bool TNetworkInterfaceBase::isInjectFailed(uint32_t hw_direction) {
    assert(hw_direction < HIGHWAY_DIRECTION_NUM);
    return (m_successIntowayNum[hw_direction] == 0 && peekCandidate(hw_direction) != nullptr);
}

void TNetworkInterfaceBase::updateInjectFailCnt() {
    for(uint32_t direction = 0; direction < HIGHWAY_DIRECTION_NUM; direction ++){
    if(m_injectAttemptFlag[direction]){
        m_injectAttemptCnt[direction]++;
    }
    if(m_injectFailNoFlowCtrlFlag[direction]){
        m_injectFailCntNoFlowCtrl[direction]++;
    }
    if(m_injectFailAllFlag[direction]){
        m_injectFailCntAll[direction]++;
    }
    m_injectSuccCnt[direction] += m_successIntowayNum[direction];
    }
}

bool TNetworkInterfaceBase::isInputFull(HighwayDirection direction) { return m_splitBuffer[direction].full(); }

bool TNetworkInterfaceBase::isInputEmpty(HighwayDirection direction) { return m_splitBuffer[direction].empty(); }

void TNetworkInterfaceBase::printInputBufStatus() {
    if (!m_portConfig->m_doubleSplitEn || m_nocDeviceType != chi_interface::COC) {
        return;
    }
    std::string status = "";
    for (uint32_t i = 0; i < HIGHWAY_DIRECTION_NUM; i++) {
        HighwayDirection dir = static_cast<HighwayDirection>(i);
        std::string dir_str = dir == CC_DIRECTION ? "cc" : "cw";
        std::string dir_status = "partial";
        if (isInputFull(dir)) {
            dir_status = "full";
        } else if (isInputEmpty(dir)) {
            dir_status = "empty";
        }
        if (dir_status != m_lastInputBufStatus[i]) {
            ESL_LOG_DEBUGI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time: {:d} {:s} input buffer status change: dir={:s}, old={:s}, new={:s}.", m_pBelongCS->m_currentTime, m_moduleName, dir_str,
                           m_lastInputBufStatus[i], dir_status);
            m_lastInputBufStatus[i] = dir_status;
        }
    }
}
// input end

// output begin
bool TNetworkInterfaceBase::noReservedBuf(uint32_t direction) { return (m_isOutFull || (m_mergeRR && (direction != m_rrMergeDirection))); }

void TNetworkInterfaceBase::updateMerge() {
    int32_t lastMergeBufDepth = getOutBufDepth() + m_lastMergeInCnt - m_lastMergeOutCnt;
    bool isMerged = (m_lastMergeInCnt > 0);
    m_mergeRR = (isMerged && (lastMergeBufDepth == 3)) || ((lastMergeBufDepth == 1) && !isMerged);
    m_isOutFull = (isMerged && (lastMergeBufDepth == 2)) || ((lastMergeBufDepth == 1) && isMerged) || (getOutBufDepth() == 0) || (lastMergeBufDepth <= 0);

    if ((lastMergeBufDepth == 3) || (lastMergeBufDepth == 1)) {
        m_rrMergeDirection = (m_rrMergeDirection + 1) % HIGHWAY_DIRECTION_NUM;
    }
}
// output end

// i-tag begin
// i-tag end

// e-tag begin
void TNetworkInterfaceBase::tryClearEtag() {
    for (uint32_t i = 0; i < HIGHWAY_DIRECTION_NUM; i++) {
        if (m_pOutputReserve->m_inputsTag.at(i)) {
            uint32_t timeout = m_pOutputReserve->m_top->m_pCsConfig->m_pBelongRingConfig->m_oneCycleLatency + 3;
            if (m_pOutputReserve->m_tagTime.at(i) + timeout < m_pBelongCS->m_currentTime) {
                //time out due to the tag flit has gone another way to dest
                m_pOutputReserve->clearReserveBit(i);  //clear the reserved bit
                //possible performance loss due to that this flit might be able to get in but rejected here
            }
        }
    }
}
// e-tag end

// swap begin
void TNetworkInterfaceBase::updateSwapState() {
    // level-1 swap
    if (m_portConfig->m_l1SwapEn) {
        bool enter_c1, enter_c2, exit_c1, exit_c2, exit_c3;
        // enter condition 1: input fail
        enter_c1 = (m_portConfig->m_l1SwapEnterByIngress) && hasNoInputInLast(m_portConfig->m_l1SwapIngressTh * 8);
        // enter condition 2: out buffer remaining slot
        enter_c2 = (m_portConfig->m_l1SwapEnterByOutBuffer) && (getOutSlotWithCrd() < m_portConfig->m_l1SwapOutBufferThLow);
        // exit condition 1: no input fail, consider switch
        exit_c1 = (!m_portConfig->m_l1SwapExitByIngress || !m_l1SwapStateByIngress) || (m_l1SwapInputCurNum >= m_portConfig->m_l1SwapIngressTh);
        // exit condition 2: out buffer remaining slot, no switch
        exit_c2 = (getOutSlotWithCrd() > m_portConfig->m_l1SwapOutBufferThHigh);
        // exit condition 3: in buffer flit count, consider switch
        // exit_c3 = (!m_portConfig->m_l1SwapExitByInBuffer) || ( < m_portConfig->m_l1SwapInBufferTh);
        exit_c3 = true;
        // assert enter c1 and exit c1 cannot be true at the same time
        assert(!(enter_c1 && exit_c1));
        // assert enter c2 and exit c2 cannot be true at the same time
        assert(!(enter_c2 && exit_c2));
        if (!m_l1SwapState) {
            if (enter_c1 || enter_c2) {
                m_l1SwapState = true;
                m_l1SwapStateByIngress = enter_c1;
                m_l1SwapInputCurNum = 0;
                ESL_LOG_INFOI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} enter level 1 swap state. c1={}, c2={}.", m_pBelongCS->m_currentTime, m_moduleName, enter_c1, enter_c2);
            }
        } else {
            if (exit_c2 && (exit_c1 || exit_c3)) {
                m_l1SwapState = false;
                ESL_LOG_INFOI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} exit level 1 swap state. c1={}, c2={}, c3={}.", m_pBelongCS->m_currentTime, m_moduleName, exit_c1, exit_c2,
                              exit_c3);
            }
        }
    }
    // level-2 swap
    if (m_portConfig->m_l2SwapEn) {
        bool enter_c1, enter_c2, exit_c1;
        // enter condition 1: input fail
        enter_c1 = m_portConfig->m_l2SwapEnterByIngress && hasNoInputInLast(m_portConfig->m_l2SwapInOutTh * 8);
        // enter condition 2: egress fail
        enter_c2 = m_portConfig->m_l2SwapEnterByEgress && m_outputStallCycle >= (m_portConfig->m_l2SwapInOutTh * 8);
        if (!m_l2SwapState) {
            if (enter_c1 || enter_c2) {
                m_l2SwapState = true;
                m_l2SwapCycleRemain = m_portConfig->m_l2SwapDuration;
                ESL_LOG_INFOI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} enter level 2 swap state. c1={}, c2={}.", m_pBelongCS->m_currentTime, m_moduleName, enter_c1, enter_c2);
            }
        } else {
            assert(m_l2SwapCycleRemain > 0);
            m_l2SwapCycleRemain--;
            if (m_l2SwapCycleRemain == 0) {
                m_l2SwapState = false;
                ESL_LOG_INFOI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} exit level 2 swap state.", m_pBelongCS->m_currentTime, m_moduleName);
            }
        }
    }
}
// swap end

// flow ctrl begin
    void TNetworkInterfaceBase::workFc()
    {       
        if(m_flowCtrlEn){
            updateFlowCtrlCounter();
            getRecvFlowCtrl();
            genSendFlowCtrl();
            updateFlowCtrlResult();
            updateTokenBucket();
        }
    }
//=======================================================================================================================
    void TNetworkInterfaceBase::xferFc()
    {
        if(m_flowCtrlEn){
            for(uint32_t direction = 0; direction < HIGHWAY_DIRECTION_NUM; direction ++){
                updateFlowCtrlTable(direction);
                m_injectAttemptFlag.at(direction) = false;
                m_injectFailNoFlowCtrlFlag.at(direction) = false;
                m_injectFailAllFlag.at(direction) = false;
                m_injectFailByFc = false;
            }
        }
    }
//=======================================================================================================================
    void TNetworkInterfaceBase::setFlowCtrlConfig()
    {
        if(m_direction == UP_PORT)
        {
            m_flowCtrlEn =  m_pBelongCS->m_pCsConfig->m_upNiflowCtrlEn;
            m_flowCtrlCntWindow = m_pBelongCS->m_pCsConfig->m_upNiflowCtrlCntWindow;
            m_flowCtrlTimeOutLine = m_pBelongCS->m_pCsConfig->m_upNiflowCtrlTimeOutLine;
            m_flowCtrlTableUpMask = m_pBelongCS->m_pCsConfig->m_upNiflowCtrlTableUpMask;
            m_flowCtrlTableDownMask = m_pBelongCS->m_pCsConfig->m_upNiflowCtrlTableDownMask;
        }
        else
        {
            m_flowCtrlEn =  m_pBelongCS->m_pCsConfig->m_downNiflowCtrlEn;
            m_flowCtrlCntWindow = m_pBelongCS->m_pCsConfig->m_downNiflowCtrlCntWindow;
            m_flowCtrlTimeOutLine = m_pBelongCS->m_pCsConfig->m_downNiflowCtrlTimeOutLine;
            m_flowCtrlTableUpMask = m_pBelongCS->m_pCsConfig->m_downNiflowCtrlTableUpMask;
            m_flowCtrlTableDownMask = m_pBelongCS->m_pCsConfig->m_downNiflowCtrlTableDownMask;
        }

        initBufListFc();
    }
//=======================================================================================================================
    NetworkFlowCtrl* TNetworkInterfaceBase::getFlowCtrl(uint32_t direction)
    {
        return m_sendFlowCtrlList[direction];
    }
//=======================================================================================================================
    void TNetworkInterfaceBase::pushFlowCtrlToOut(NetworkFlowCtrl* fc, uint32_t direction)
    {
        m_outputFcBufList.at(direction).push_back(fc);
    }
//=======================================================================================================================
    void TNetworkInterfaceBase::popFlowCtrl(uint32_t direction)
    {
        m_sendFlowCtrlList.at(direction) = nullptr;
        return;
    }
//=======================================================================================================================
    void TNetworkInterfaceBase::updateFlowCtrlTable(uint32_t direction)
    {
        for(auto fc = m_outputFcBufList.at(direction).begin(); fc != m_outputFcBufList.at(direction).end();)
        {
            uint32_t csid = (*fc)->m_csId;
            assert((*fc)->m_csId <= m_pOutputReserve->m_top->m_pCsConfig->m_pBelongRingConfig->m_nodeNum);
            uint32_t localPort = (*fc)->m_localPort;

            if( (*fc)->m_fcSpreadCnt>0 ) {//fc valid
                m_flowCtrlTable.at(direction).at(localPort).at((*fc)->m_csId) = (*fc)->m_fcValue;
                ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s}  update flow ctrl table, fc csid: {}, fc value: {} ",
                                m_pBelongCS->m_currentTime, m_moduleName, (*fc)->m_csId, (*fc)->m_fcValue);
            }
            fc = m_outputFcBufList.at(direction).erase(fc);
        }

    }
//=======================================================================================================================
    void TNetworkInterfaceBase::getRecvFlowCtrl()
    {
        for(uint32_t direction = 0; direction < HIGHWAY_DIRECTION_NUM; direction ++)
        {
            uint32_t new_fcValue = 0;
            uint32_t old_fcValue = m_rcvFcValue.at(1 - direction);
            for(uint32_t i = 0; i < LOCAL_DIRECTION_NUM; i++)
            {
                for(uint32_t j = 0; j < m_flowCtrlTable.at(direction).at(i).size(); j++)
                {
                    if(i == UP_DIRECTION)
                    {
                        if(m_flowCtrlTable.at(direction).at(i).at(j) >= new_fcValue && BitValueInBool(m_flowCtrlTableUpMask, j))
                        {
                            new_fcValue = m_flowCtrlTable.at(direction).at(i).at(j);
                        }
                    }
                    else
                    {
                        if(m_flowCtrlTable.at(direction).at(i).at(j) >= new_fcValue && BitValueInBool(m_flowCtrlTableDownMask, j))
                        {
                            new_fcValue = m_flowCtrlTable.at(direction).at(i).at(j);
                        }
                    }

                }
            }

            if(new_fcValue!=old_fcValue)
            {
                m_rcvFcValue.at(1 - direction) = new_fcValue;
                ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} direction {} get flow ctrl, fc : {}",
                                    m_pBelongCS->m_currentTime, m_moduleName, direction, new_fcValue);//FOR_DEBUG
            }
        }

    }
//=======================================================================================================================
    void TNetworkInterfaceBase::genSendFlowCtrl()
    {
        //get window slide average
        for(uint32_t direction = 0; direction < HIGHWAY_DIRECTION_NUM; direction ++)
        {
            m_injectAttemptCntAvg.at(direction) = 0;
            m_injectFailCntAllAvg.at(direction) = 0;
            m_injectFailCntNoFlowCtrlAvg.at(direction) = 0;
            m_injectSuccCntAvg.at(direction) = 0;

            for(uint32_t i = 0; i < m_injectFailCntAllSlide.at(direction).size(); i++){
                m_injectFailCntAllAvg.at(direction) += m_injectFailCntAllSlide.at(direction).at(i);
            }
            if(m_injectFailCntAllSlide.at(direction).size() > 0){
                m_injectFailCntAllAvg.at(direction) = m_injectFailCntAllAvg.at(direction) / m_injectFailCntAllSlide.at(direction).size();
            }

            for(uint32_t i = 0; i < m_injectSuccCntSlide.at(direction).size(); i++){
                m_injectSuccCntAvg.at(direction) += m_injectSuccCntSlide.at(direction).at(i);
            }
            if(m_injectSuccCntSlide.at(direction).size() > 0){
                m_injectSuccCntAvg.at(direction) = m_injectSuccCntAvg.at(direction) / m_injectSuccCntSlide.at(direction).size();
            }

            for(uint32_t i = 0; i < m_injectAttemptCntSlide.at(direction).size(); i++){
                m_injectAttemptCntAvg.at(direction) += m_injectAttemptCntSlide.at(direction).at(i);
            }
            if(m_injectAttemptCntSlide.at(direction).size() > 0){
                m_injectAttemptCntAvg.at(direction) = m_injectAttemptCntAvg.at(direction) / m_injectAttemptCntSlide.at(direction).size();
            }

            for(uint32_t i = 0; i < m_injectFailCntNoFlowCtrlSlide.at(direction).size(); i++){
                m_injectFailCntNoFlowCtrlAvg.at(direction) += m_injectFailCntNoFlowCtrlSlide.at(direction).at(i);
            }
            if(m_injectFailCntNoFlowCtrlSlide.at(direction).size() > 0){
                m_injectFailCntNoFlowCtrlAvg.at(direction) = m_injectFailCntNoFlowCtrlAvg.at(direction) / m_injectFailCntNoFlowCtrlSlide.at(direction).size();
            }
        }

        uint32_t max_fcLevel = 0;
        for(uint32_t direction = 0; direction < HIGHWAY_DIRECTION_NUM; direction ++){
            uint32_t new_fcValue = 0;
            // double m_injectFailCntNoFlowCtrlAvg_fix;
            double m_injectFailCntAllAvg_fix;
            double m_injectSuccessCntAllAvg_fix;
            //generate flowctrl level for other cs
            // m_injectFailCntNoFlowCtrlAvg_fix = (double)m_injectFailCntNoFlowCtrlAvg.at(direction);
            m_injectFailCntAllAvg_fix = (double)m_injectFailCntAllAvg.at(direction);
            m_injectSuccessCntAllAvg_fix = (double)m_injectSuccCntAvg.at(direction);

            for(uint32_t i = m_pBelongCS->m_pBelongRing->m_pRingConfig->m_flowCtrlLevel.size(); i > 0; i--){
                if(m_injectFailCntAllAvg_fix > m_pBelongCS->m_pBelongRing->m_pRingConfig->m_flowCtrlLevel.at(i-1))
                {
                    new_fcValue = i;
                    break;
                }
            }

            max_fcLevel = std::max(max_fcLevel, new_fcValue);
            new_fcValue = 0;
            for(uint32_t i = m_pBelongCS->m_pBelongRing->m_pRingConfig->m_flowCtrlLevel.size(); i > 0; i--){
                if(m_injectFailCntAllAvg_fix > m_pBelongCS->m_pBelongRing->m_pRingConfig->m_flowCtrlLevel.at(i-1))
                {
                    //m_ownFcValue.at(direction) = i;
                    new_fcValue = i;
                    break;
                }
            }

            m_ownFcValue.at(direction) = new_fcValue;
            auto* ring_cfg = m_pBelongCS->m_pBelongRing->m_pRingConfig;
            if (ring_cfg && ring_cfg->m_etagFcEn && !ring_cfg->m_etagFcLevel.empty() && m_pOutputReserve) {
                const uint32_t window = std::max<uint32_t>(1, ring_cfg->m_etagFcWindow);
                if (m_etagFcStamp + window <= m_pBelongCS->m_currentTime) {
                    const uint64_t now = m_pOutputReserve->m_etagIssuedCnt;
                    m_etagFcAvg = static_cast<uint32_t>(now - m_etagFcBase);
                    m_etagFcBase = now;
                    m_etagFcStamp = m_pBelongCS->m_currentTime;
                }
                uint32_t level = 0;
                uint32_t signal = std::max(m_etagFcAvg, m_outputStallCycle);
                // 8-bit window counter. Inferred width; off unless etagUarch is set.
                if (ring_cfg->m_etagUarch && signal > 255) signal = 255;
                for (uint32_t i = ring_cfg->m_etagFcLevel.size(); i > 0; --i) {
                    if (signal > ring_cfg->m_etagFcLevel.at(i - 1)) {
                        level = i;
                        break;
                    }
                }
                if (level > m_ownFcValue.at(direction)) m_ownFcValue.at(direction) = level;
            }

            new_fcValue = 0;
            for(uint32_t i = m_pBelongCS->m_pBelongRing->m_pRingConfig->m_flowCtrlLevel.size(); i > 0; i--){
                if(m_injectSuccessCntAllAvg_fix > m_pBelongCS->m_pBelongRing->m_pRingConfig->m_flowCtrlLevel.at(i-1))
                {
                    new_fcValue = i;
                    break;
                }
            }
            m_ownSuccValue.at(direction) = new_fcValue;
        }

        for (uint32_t direction = 0; direction < HIGHWAY_DIRECTION_NUM; direction++){
            if(max_fcLevel != m_sendFcValue.at(direction)){
                if (m_sendFlowCtrlList.at(1 - direction)){
                    m_sendFlowCtrlList.at(1 - direction)->m_fcValue = max_fcLevel;
                }
                else{
                    NetworkFlowCtrl * newFc = new NetworkFlowCtrl();
                    newFc->m_csId = m_pBelongCS->m_csId;
                    newFc->m_localPort = m_direction - UP_PORT;
                    newFc->m_fcValue = max_fcLevel;
                    newFc->m_fcSpreadCnt = m_pBelongCS->m_pBelongRing->m_pRingConfig->m_flowCtrlSpreadCnt;
                    m_sendFlowCtrlList.at(1 - direction) = newFc;
                }
            }
            m_sendFcValue.at(direction) = max_fcLevel;
        }
    }
//=======================================================================================================================
    void TNetworkInterfaceBase::updateFlowCtrlCounter()
    {
        uint64_t m_injectFailCntNoFlowCtrlDiff = 0;
        uint64_t m_injectFailCntAllDiff = 0;
        uint64_t m_injectCntAttemptDiff = 0;
        uint64_t m_injectSuccCntDiff = 0;
        //slide window counter
        if(m_flowCtrlSlide >= m_flowCtrlCntWindow)
        {
            m_flowCtrlSlide = 0;
            for(uint32_t direction = 0; direction < HIGHWAY_DIRECTION_NUM; direction ++){
                m_injectFailCntNoFlowCtrlDiff = m_injectFailCntNoFlowCtrl.at(direction) - m_injectFailCntNoFlowCtrlOld.at(direction);
                ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time: {:d} {:s} updateFlowCtrlCounter: dir={}, m_injectFailCntNoFlowCtrlDiff={}, m_injectFailCntNoFlowCtrl={}, m_injectFailCntNoFlowCtrlOld={}.",
                    m_pBelongCS->m_currentTime, m_moduleName, direction, m_injectFailCntNoFlowCtrlDiff, m_injectFailCntNoFlowCtrl.at(direction), m_injectFailCntNoFlowCtrlOld.at(direction));//FOR_DEBUG
                m_injectFailCntNoFlowCtrlOld.at(direction) = m_injectFailCntNoFlowCtrl.at(direction);

                m_injectFailCntAllDiff = m_injectFailCntAll.at(direction) - m_injectFailCntAllOld.at(direction);
                ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time: {:d} {:s} updateFlowCtrlCounter: dir={}, m_injectFailCntAllDiff={}, m_injectFailCntAll={}, m_injectFailCntAllOld={}.",
                    m_pBelongCS->m_currentTime, m_moduleName, direction, m_injectFailCntAllDiff, m_injectFailCntAll.at(direction), m_injectFailCntAllOld.at(direction));//FOR_DEBUG
                m_injectFailCntAllOld.at(direction) = m_injectFailCntAll.at(direction);

                m_injectCntAttemptDiff = m_injectAttemptCnt.at(direction) - m_injectAttemptCntOld.at(direction);
                ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time: {:d} {:s} updateFlowCtrlCounter: dir={}, m_injectCntAttemptDiff={}, m_injectAttemptCnt={}, m_injectAttemptCntOld={}.",
                    m_pBelongCS->m_currentTime, m_moduleName, direction, m_injectCntAttemptDiff, m_injectAttemptCnt.at(direction), m_injectAttemptCntOld.at(direction));//FOR_DEBUG
                m_injectAttemptCntOld.at(direction) = m_injectAttemptCnt.at(direction);
                
                m_injectSuccCntDiff = m_injectSuccCnt.at(direction) - m_injectSuccCntOld.at(direction);
                ESL_LOG_TRACEI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time: {:d} {:s} updateFlowCtrlCounter: dir={}, m_injectSuccCntDiff={}, m_injectSuccCnt={}, m_injectSuccCntOld={}.",
                    m_pBelongCS->m_currentTime, m_moduleName, direction, m_injectSuccCntDiff, m_injectSuccCnt.at(direction), m_injectSuccCntOld.at(direction));//FOR_DEBUG
                m_injectSuccCntOld.at(direction) = m_injectSuccCnt.at(direction);

                if(m_injectFailCntNoFlowCtrlSlide.at(direction).full())
                {
                    m_injectFailCntNoFlowCtrlSlide.at(direction).pop_front();
                }
                if(m_injectFailCntAllSlide.at(direction).full())
                {
                    m_injectFailCntAllSlide.at(direction).pop_front();
                }
                if(m_injectAttemptCntSlide.at(direction).full())
                {
                    m_injectAttemptCntSlide.at(direction).pop_front();
                }
                if(m_injectSuccCntSlide.at(direction).full())
                {
                    m_injectSuccCntSlide.at(direction).pop_front();
                }
                m_injectFailCntNoFlowCtrlSlide.at(direction).push_back(m_injectFailCntNoFlowCtrlDiff);
                m_injectFailCntAllSlide.at(direction).push_back(m_injectFailCntAllDiff);
                m_injectAttemptCntSlide.at(direction).push_back(m_injectCntAttemptDiff);
                m_injectSuccCntSlide.at(direction).push_back(m_injectSuccCntDiff);

            }
        }
        else
        {
            m_flowCtrlSlide ++;
        }

        //timeout counter
        for(uint32_t direction = 0; direction < HIGHWAY_DIRECTION_NUM; direction ++)
        {
            m_flowCtrlTimeOutCnt.at(direction) ++;

            if(m_flowCtrlTimeOutCnt.at(direction) >= m_flowCtrlTimeOutLine)
            {
                m_flowCtrlTimeout.at(direction) = true;
                m_flowCtrlTimeOutCnt.at(direction) = 0;
            }
            else
            {
                m_flowCtrlTimeout.at(direction) = false;
            }

        }


    }
//=======================================================================================================================
    void TNetworkInterfaceBase::updateFlowCtrlResult()
    {
        double rateSum = 0;
        
        for(uint32_t direction = 0; direction < HIGHWAY_DIRECTION_NUM; direction ++)
        {
            m_lastFlowCtrl.at(direction) = m_flowCtrl.at(direction);
            m_flowCtrlTotal.at(direction) += m_lastFlowCtrl.at(direction);
            m_flowCtrlCreditRateTotal.at(direction) += m_flowCtrlCreditRate.at(direction);

            if ((m_rcvFcValue.at(0) + m_rcvFcValue.at(1)) > 1){
                m_flowCtrlCreditRate.at(0) = m_flowCtrlRateBase;
            }else {
                m_flowCtrlCreditRate.at(0) = 1;
            }

            if (m_flowCtrlTimeout.at(direction)){
                if(m_rcvFcValue.at(direction) == 0 && m_ownFcValue.at(direction) == 0) {
                    m_flowCtrlSteady = true;
                }else {
                    m_flowCtrlSteady = false;
                }
            }
            // if (m_flowCtrlTimeout.at(direction)){
            //     if(m_rcvFcValue.at(direction) == 0 && m_ownFcValue.at(direction) == 0) {               
            //         m_flowCtrlSteady = true;
            //     }else {
            //         m_flowCtrlSteady = false;
            //     }

            //     if (m_flowCtrlStaticEn){
            //         if ((m_rcvFcValue.at(0) + m_rcvFcValue.at(1)) > 1){
            //             m_flowCtrlCreditRate.at(0) = m_flowCtrlRateBase;
            //         }else {
            //             m_flowCtrlCreditRate.at(0) = 1;
            //         }
            //     }
            //     else {
            //         //when timeout, increase flowctrl by step
            //         if(m_flowCtrlTimeout.at(direction))
            //         {
            //             m_flowCtrl.at(direction) = m_rcvFcValue.at(direction) - m_ownFcValue.at(direction) + 7;
            //             m_flowCtrl.at(direction) = std::max((int)0, std::min((int)14, m_flowCtrl.at(direction)));

            //             if(m_rcvFcValue.at(direction) == 0 && m_ownFcValue.at(direction) == 0) {
            //                 m_flowCtrlSteady = true;
            //             }
            //             else {
            //                 m_flowCtrlSteady = false;
            //             }

            //             if(m_flowCtrl.at(direction) >= 14)
            //             {
            //                 m_flowCtrlCreditRate.at(direction) = m_flowCtrlCreditRate.at(direction) * (double)64.0/64.0;//0.75
            //             }
            //             else if(m_flowCtrl.at(direction) >= 14)
            //             {
            //                 m_flowCtrlCreditRate.at(direction) = m_flowCtrlCreditRate.at(direction) * (double)64.0/64.0;//0.875
            //             }
            //             else if(m_flowCtrl.at(direction) >= 14)
            //             {
            //                 m_flowCtrlCreditRate.at(direction) = m_flowCtrlCreditRate.at(direction) * (double)64.0/64.0;//0.9375
            //             }
            //             else if(m_flowCtrl.at(direction) >= 9)
            //             {
            //                 m_flowCtrlCreditRate.at(direction) = m_flowCtrlCreditRate.at(direction) + (double)1.0/128;
            //             }
            //             else if(m_flowCtrl.at(direction) >= 7)
            //             {
            //                 m_flowCtrlCreditRate.at(direction) = m_flowCtrlCreditRate.at(direction) + (double)2.0/128;
            //             }
            //             else if(m_flowCtrl.at(direction) >= 5)
            //             {
            //                 m_flowCtrlCreditRate.at(direction) = m_flowCtrlCreditRate.at(direction) + (double)4.0/128;
            //             }
            //             else
            //             {
            //                 m_flowCtrlCreditRate.at(direction) = m_flowCtrlCreditRate.at(direction) + (double)8.0/128;
            //             }

            //             m_flowCtrlCreditRate.at(direction) = std::min((double) 128.0/128, m_flowCtrlCreditRate.at(direction));
            //             m_flowCtrlCreditRate.at(direction) = std::max((double) 12.0/128, m_flowCtrlCreditRate.at(direction));
            //             rateSum += m_flowCtrlCreditRate.at(direction);
            //         }
            //     }
        }

        for (uint32_t direction = 0; direction < HIGHWAY_DIRECTION_NUM; direction ++){
            if (m_flowCtrlTimeout.at(direction)){
                ESL_LOG_INFOI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s}  calc flow ctrl, direction : {}, m_flowCtrl : {}, m_rcvFcValue : {} , m_ownFcValue : {}, m_flowCtrlCreditRate : {}, m_injectAttemptCntAvg : {}, m_injectSuccCntAvg : {}, m_injectFailCntAllAvg : {}, m_injectFailCntNoFlowCtrlAvg : {}",
                    m_pBelongCS->m_currentTime, m_moduleName, direction, m_flowCtrl.at(direction), m_rcvFcValue.at(direction), m_ownFcValue.at(direction), m_flowCtrlCreditRate.at(direction), m_injectAttemptCntAvg.at(direction), m_injectSuccCntAvg.at(direction), m_injectFailCntAllAvg.at(direction), m_injectFailCntNoFlowCtrlAvg.at(direction) );
            }
        }
    }


//=======================================================================================================================

//=======================================================================================================================
    void TNetworkInterfaceBase::updateTokenBucket()
    {   
        m_tokenBucketFc.at(0) += m_flowCtrlCreditRate.at(0);
        m_tokenBucketFc.at(0) = std::min(m_tokenBucketFc.at(0), (double)m_flowCtrlCredit);
   
    }
//=======================================================================================================================

    void TNetworkInterfaceBase::initBufListFc()
    {
        if( m_port == UP_PORT)
            m_flowCtrlRateBase = (double)m_pBelongCS->m_pCsConfig->m_upNiflowCtrlRate/128;
        else
            m_flowCtrlRateBase = (double)m_pBelongCS->m_pCsConfig->m_downNiflowCtrlRate/128;

        m_flowCtrlTable.clear();
        m_flowCtrlTable.resize(HIGHWAY_DIRECTION_NUM);

        m_tokenBucketFc.clear();
        m_tokenBucketFc.resize(HIGHWAY_DIRECTION_NUM, 4.0);
        m_flowCtrl.clear();
        m_flowCtrl.resize(HIGHWAY_DIRECTION_NUM, 0);

        m_rcvFcValue.clear();
        m_rcvFcValue.resize(HIGHWAY_DIRECTION_NUM, 0);
        m_sendFcValue.clear();
        m_sendFcValue.resize(HIGHWAY_DIRECTION_NUM, 0);
        m_ownFcValue.clear();
        m_ownFcValue.resize(HIGHWAY_DIRECTION_NUM, 0);
        m_ownSuccValue.clear();
        m_ownSuccValue.resize(HIGHWAY_DIRECTION_NUM, 0);
        m_flowCtrlTotal.clear();
        m_flowCtrlTotal.resize(HIGHWAY_DIRECTION_NUM, 0);
        m_flowCtrlTotalOld.clear();
        m_flowCtrlTotalOld.resize(HIGHWAY_DIRECTION_NUM, 0);
        m_flowCtrlCreditRateTotal.clear();
        m_flowCtrlCreditRateTotal.resize(HIGHWAY_DIRECTION_NUM, 0);
        m_flowCtrlCreditRateTotalOld.clear();
        m_flowCtrlCreditRateTotalOld.resize(HIGHWAY_DIRECTION_NUM, 0);
        m_lastFlowCtrl.clear();
        m_lastFlowCtrl.resize(HIGHWAY_DIRECTION_NUM, 0);
        m_flowCtrlCredit = m_pOutputReserve->m_top->m_pCsConfig->m_pBelongRingConfig->m_flowCtrlCredit;

        m_flowCtrlCreditRate.clear();
        m_flowCtrlCreditRate.resize(HIGHWAY_DIRECTION_NUM, 1);
        m_flowCtrlCreditRateOld.clear();
        m_flowCtrlCreditRateOld.resize(HIGHWAY_DIRECTION_NUM, 1);
        m_flowCtrlCreditRateEnterPunish.clear();
        m_flowCtrlCreditRateEnterPunish.resize(HIGHWAY_DIRECTION_NUM, 1);
        m_flowCtrlTimeOutCnt.clear();
        m_flowCtrlTimeOutCnt.resize(HIGHWAY_DIRECTION_NUM, 0);
        m_injectFailCntNoFlowCtrl.clear();
        m_injectFailCntNoFlowCtrl.resize(HIGHWAY_DIRECTION_NUM, 0);
        m_injectFailCntNoFlowCtrlOld.clear();
        m_injectFailCntNoFlowCtrlOld.resize(HIGHWAY_DIRECTION_NUM, 0);
        m_injectFailCntAll.clear();
        m_injectFailCntAll.resize(HIGHWAY_DIRECTION_NUM, 0);
        m_injectFailCntAllOld.clear();
        m_injectFailCntAllOld.resize(HIGHWAY_DIRECTION_NUM, 0);
        m_injectAttemptCnt.clear();
        m_injectAttemptCnt.resize(HIGHWAY_DIRECTION_NUM, 0);
        m_injectAttemptCntOld.clear();
        m_injectAttemptCntOld.resize(HIGHWAY_DIRECTION_NUM, 0);
        m_injectSuccCnt.clear();
        m_injectSuccCnt.resize(HIGHWAY_DIRECTION_NUM, 0);
        m_injectSuccCntOld.clear();
        m_injectSuccCntOld.resize(HIGHWAY_DIRECTION_NUM, 0);
        m_successIntowayNum.clear();
        m_successIntowayNum.resize(HIGHWAY_DIRECTION_NUM, 0);

        m_flowCtrlTimeout.clear();
        m_flowCtrlTimeout.resize(HIGHWAY_DIRECTION_NUM, false);
        m_injectAttemptFlag.clear();
        m_injectAttemptFlag.resize(HIGHWAY_DIRECTION_NUM, false);
        m_injectFailNoFlowCtrlFlag.clear();
        m_injectFailNoFlowCtrlFlag.resize(HIGHWAY_DIRECTION_NUM, false);
        m_injectFailAllFlag.clear();
        m_injectFailAllFlag.resize(HIGHWAY_DIRECTION_NUM, false);
        m_flowCtrlState.clear();
        m_flowCtrlState.resize(HIGHWAY_DIRECTION_NUM, 0);
        for(uint32_t i = 0; i < HIGHWAY_DIRECTION_NUM; i ++)
        {
            m_flowCtrlTable.at(i).resize(LOCAL_DIRECTION_NUM);
            for(uint32_t j = 0; j < LOCAL_DIRECTION_NUM; j ++)
            {
                m_flowCtrlTable.at(i).at(j).resize(m_pOutputReserve->m_top->m_pCsConfig->m_pBelongRingConfig->m_nodeNum);
            }
        }

        m_sendFlowCtrlList.clear();
        m_sendFlowCtrlList.resize(HIGHWAY_DIRECTION_NUM);
        m_outputFcBufList.clear();
        m_outputFcBufList.resize(HIGHWAY_DIRECTION_NUM);
        m_flowCtrlSlide = 0;
        m_flowCtrlSteady = true;

        m_injectFailCntAllAvg.clear();
        m_injectFailCntAllAvg.resize(HIGHWAY_DIRECTION_NUM, 0);
        m_injectFailCntNoFlowCtrlAvg.clear();
        m_injectFailCntNoFlowCtrlAvg.resize(HIGHWAY_DIRECTION_NUM, 0);

        m_injectFailNoFlowCtrlFlagWindow.clear();
        m_injectFailNoFlowCtrlFlagWindow.resize(HIGHWAY_DIRECTION_NUM);
        m_injectFailAllFlagWindow.clear();
        m_injectFailAllFlagWindow.resize(HIGHWAY_DIRECTION_NUM);

        m_injectFailCntNoFlowCtrlSlide.clear();
        m_injectFailCntNoFlowCtrlSlide.resize(HIGHWAY_DIRECTION_NUM);

        m_injectFailCntAllSlide.clear();
        m_injectFailCntAllSlide.resize(HIGHWAY_DIRECTION_NUM);

        m_injectSuccCntSlide.clear();
        m_injectSuccCntSlide.resize(HIGHWAY_DIRECTION_NUM);
        m_injectSuccCntAvg.clear();
        m_injectSuccCntAvg.resize(HIGHWAY_DIRECTION_NUM, 0);

        m_injectAttemptCntSlide.clear();
        m_injectAttemptCntSlide.resize(HIGHWAY_DIRECTION_NUM);
        m_injectAttemptCntAvg.clear();
        m_injectAttemptCntAvg.resize(HIGHWAY_DIRECTION_NUM, 0);


        for(uint32_t i = 0; i < HIGHWAY_DIRECTION_NUM; i ++)
        {
            m_injectFailCntNoFlowCtrlSlide.at(i).set_capacity( std::max((uint32_t)1, m_flowCtrlTimeOutLine / m_flowCtrlCntWindow) );
            m_injectFailCntAllSlide.at(i).set_capacity( std::max((uint32_t)1, m_flowCtrlTimeOutLine / m_flowCtrlCntWindow) );
            m_injectAttemptCntSlide.at(i).set_capacity( std::max((uint32_t)1, m_flowCtrlTimeOutLine / m_flowCtrlCntWindow) );
            m_injectSuccCntSlide.at(i).set_capacity( std::max((uint32_t)1, m_flowCtrlTimeOutLine / m_flowCtrlCntWindow) );
            m_injectFailNoFlowCtrlFlagWindow.at(i).set_capacity(m_flowCtrlCntWindow);
            m_injectFailAllFlagWindow.at(i).set_capacity(m_flowCtrlCntWindow);
        }

        return ;
    }
//=======================================================================================================================
void TNetworkInterfaceBase::printFlowCtrlCredit(uint32_t dir){
    return;
    if (!m_flowCtrlEn) return;
    ESL_LOG_INFOI(m_pBelongCS->m_pBelongRing->m_debugLogger, "Time : {:d} {:s} Direction : {} Credit : {}",
                    m_pBelongCS->m_currentTime, m_moduleName, dir, m_tokenBucketFc.at(dir));//FOR_DEBUG
}
// flow ctrl end
}  // namespace totem_v2_chi_ring