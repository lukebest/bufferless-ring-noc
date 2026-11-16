// 源端流控算法研究：任职资格责任贡献描述 deck（16:9）。
// Run: NODE_PATH=<dir with pptxgenjs> node build_qual_deck.js && soffice --headless --convert-to pdf <out>.pptx
// 数字全部取自 docs/srcfc_ca_model 下的设计文档、研究 deck 与 JSON；每页页脚给出出处。
const path = require("path");
const pptxgen = require("pptxgenjs");

const HERE = __dirname;
const FIGS = path.join(HERE, "..", "figs");
const OUT = process.env.DECK_OUT || path.join(HERE, "源端流控_算法研究_责任贡献.pptx");

const FONT = "Noto Sans CJK SC";
const C = {
  navy: "1B2A41", teal: "0F7C82", amber: "D98E2B", red: "C8553D", gray: "6B7280", ink: "1F2937",
  line: "D5DCE4", bg: "F5F7FA", white: "FFFFFF",
  navyL: "E8EEF5", tealL: "E3F2F2", amberL: "FBF0DF", redL: "F8E5E1", grayL: "EEF0F3",
};
const MINUS = "−";

const TAG = {
  A: { t: "全流程", c: C.navy },
  B: { t: "阶段成果", c: C.teal },
  C: { t: "多路径探索", c: C.amber },
  D: { t: "难题攻关", c: C.red },
};

const pptx = new pptxgen();
pptx.layout = "LAYOUT_WIDE"; // 13.333 x 7.5 in
pptx.title = "NoC 源端流控算法研究：责任贡献描述";
pptx.author = "Luke Liu";
pptx.subject = "算法研究任职资格 · 责任贡献描述";

const W = 13.333;
let pageNo = 0;

// ------------------------------------------------------------ primitives
function T(slide, text, x, y, w, h, o = {}) {
  slide.addText(text, Object.assign({
    x, y, w, h, fontFace: FONT, fontSize: 12, color: C.ink, valign: "top", margin: 0.04,
    paraSpaceAfter: 2,
  }, o));
}
function R(slide, x, y, w, h, fill, o = {}) {
  slide.addShape(pptx.ShapeType.rect, Object.assign({
    x, y, w, h, fill: { color: fill }, line: { color: o.lineColor || fill, width: o.lineWidth || 0.75 },
  }, o.rect || {}));
}
function RR(slide, x, y, w, h, fill, lineColor) {
  slide.addShape(pptx.ShapeType.roundRect, {
    x, y, w, h, fill: { color: fill }, line: { color: lineColor || fill, width: 1 }, rectRadius: 0.08,
  });
}
function arrow(slide, x1, y1, x2, y2, color = C.gray, width = 1.5) {
  slide.addShape(pptx.ShapeType.line, {
    x: Math.min(x1, x2), y: Math.min(y1, y2), w: Math.abs(x2 - x1) || 0.001, h: Math.abs(y2 - y1) || 0.001,
    flipH: x2 < x1, flipV: y2 < y1,
    line: { color, width, endArrowType: "triangle" },
  });
}
// runs: array of [text, opts] or strings; joined into one paragraph list
function runs(list) {
  return list.map((r) => (typeof r === "string" ? { text: r, options: {} } : { text: r[0], options: r[1] || {} }));
}
function bullets(items, o = {}) {
  // items: string | [string, {sub:true}] | array of run tuples
  const out = [];
  items.forEach((it) => {
    let sub = false; let parts;
    if (Array.isArray(it) && it.length === 2 && typeof it[0] === "string" && it[1] && it[1].sub) { sub = true; parts = [it[0]]; }
    else parts = Array.isArray(it) ? it : [it];
    parts.forEach((p, i) => {
      const isRun = Array.isArray(p);
      const text = isRun ? p[0] : p;
      const ro = isRun ? Object.assign({}, p[1]) : {};
      // pptxgenjs writes pPr per run and splits paragraphs on every bulleted run unless align is set.
      ro.bullet = sub ? { indent: 14, characterCode: "2013" } : { indent: 12, characterCode: "25AA" };
      ro.align = "left";
      if (sub) ro.indentLevel = 1;
      if (i === parts.length - 1) ro.breakLine = true;
      if (sub) ro.fontSize = ro.fontSize || (o.subSize || 10.5);
      out.push({ text, options: ro });
    });
  });
  return out;
}

function header(slide, section, title, tags) {
  slide.background = { color: C.white };
  R(slide, 0, 0, W, 0.08, C.navy);
  T(slide, section, 0.5, 0.22, 6, 0.3, { fontSize: 11, color: C.teal, bold: true });
  T(slide, title, 0.5, 0.48, 10.2, 0.62, { fontSize: 21, bold: true, color: C.navy, valign: "middle" });
  let x = W - 0.45;
  (tags || []).slice().reverse().forEach((k) => {
    const tg = TAG[k]; const w = 0.24 + tg.t.length * 0.165;
    x -= w;
    RR(slide, x, 0.27, w, 0.3, tg.c);
    T(slide, tg.t, x, 0.27, w, 0.3, { fontSize: 10, color: C.white, bold: true, align: "center", valign: "middle", margin: 0 });
    x -= 0.08;
  });
  slide.addShape(pptx.ShapeType.line, { x: 0.5, y: 1.14, w: W - 1.0, h: 0, line: { color: C.line, width: 0.75 } });
}
function footer(slide, src) {
  pageNo += 1;
  slide.addShape(pptx.ShapeType.line, { x: 0.5, y: 7.02, w: W - 1.0, h: 0, line: { color: C.line, width: 0.5 } });
  T(slide, "数据与代码依据：" + src, 0.5, 7.06, 11.4, 0.36, { fontSize: 8.5, color: C.gray, valign: "middle" });
  T(slide, String(pageNo), W - 1.0, 7.06, 0.5, 0.36, { fontSize: 9, color: C.gray, align: "right", valign: "middle" });
}
function takeaway(slide, text, y = 6.38, color = C.navy, fill = C.navyL) {
  R(slide, 0.5, y, W - 1.0, 0.54, fill);
  R(slide, 0.5, y, 0.07, 0.54, color);
  T(slide, text, 0.7, y, W - 1.35, 0.54, { fontSize: 12.5, bold: true, color, valign: "middle" });
}
function card(slide, x, y, w, h, title, body, color, fill, o = {}) {
  R(slide, x, y, w, h, fill || C.white, { lineColor: o.border || C.line });
  R(slide, x, y, w, 0.06, color);
  T(slide, title, x + 0.12, y + 0.12, w - 0.24, o.titleH || 0.36, { fontSize: o.titleSize || 13, bold: true, color });
  if (body) T(slide, body, x + 0.12, y + 0.12 + (o.titleH || 0.36), w - 0.24, h - 0.3 - (o.titleH || 0.36), Object.assign({ fontSize: o.size || 11 }, o.bodyOpts || {}));
}
function table(slide, rows, x, y, w, colW, o = {}) {
  const hdrFill = o.hdrFill || C.navy;
  const data = rows.map((r, ri) => r.map((cell, ci) => {
    const isObj = cell && typeof cell === "object" && !Array.isArray(cell);
    const text = isObj ? cell.t : String(cell);
    const co = isObj ? Object.assign({}, cell) : {};
    delete co.t;
    const base = ri === 0
      ? { bold: true, color: C.white, fill: { color: hdrFill }, align: ci === 0 ? "left" : (o.hdrAlign || "center") }
      : { color: C.ink, fill: { color: (o.zebra !== false && ri % 2 === 0) ? C.bg : C.white }, align: ci === 0 ? "left" : (o.align || "center") };
    return { text, options: Object.assign(base, co) };
  }));
  slide.addTable(data, Object.assign({
    x, y, w, colW, fontFace: FONT, fontSize: o.fontSize || 10.5, valign: "middle",
    border: { type: "solid", pt: 0.5, color: C.line }, margin: [2, 5, 2, 5], autoPage: false,
  }, o.rowH ? { rowH: o.rowH } : {}));
}
const good = (t) => ({ t, color: C.teal, bold: true });
const bad = (t) => ({ t, color: C.red, bold: true });

// ============================================================ 1. cover
{
  const s = pptx.addSlide();
  s.background = { color: C.navy };
  R(s, 0, 0, 0.18, 7.5, C.teal);
  T(s, "算法研究任职资格 · 责任贡献描述", 0.8, 0.75, 9, 0.4, { fontSize: 15, color: "9FC9CC", bold: true });
  T(s, "NoC 源端流控（SRCFC）算法研究", 0.8, 1.3, 11.5, 0.9, { fontSize: 38, bold: true, color: C.white });
  T(s, "从需求分析、概念研究，到算法开发、验证与 ESL 交付的全流程工作", 0.8, 2.2, 11.5, 0.5, { fontSize: 18, color: "D5DEE8" });
  T(s, runs([
    ["申请人：", { color: "9FC9CC" }], ["Luke Liu", { color: C.white, breakLine: true }],
    ["工作周期：", { color: "9FC9CC" }], ["2026-09-15 — 2026-11-11（仓库 bufferless-ring-noc，73 次提交中 72 次本人）", { color: C.white, breakLine: true }],
    ["研究对象：", { color: "9FC9CC" }], ["DV200 多裸片（12 计算 + 2 存储）无缓存多环片上网络，96 条跨芯片 3DIO 通道的源端流控", { color: C.white }],
  ]), 0.8, 2.95, 11.8, 1.2, { fontSize: 13.5, paraSpaceAfter: 6 });

  const tiles = [
    [MINUS + "44%", "hotspot 读 makespan", "压到理论下限的 1.02×"],
    ["+40.9% → 0", "单核读单节点耗时变化", "少核轻载场景恢复零损耗"],
    ["256 → ~50 ns", "拥塞检测延迟", "欠拍计数信号，不加线"],
    [MINUS + "16%", "均匀写 makespan", "新增写侧保护（dfw）"],
  ];
  const tw = 2.85, gap = 0.18, x0 = 0.8;
  tiles.forEach((t, i) => {
    const x = x0 + i * (tw + gap);
    R(s, x, 4.55, tw, 1.65, "24395A", { lineColor: "34507A" });
    T(s, t[0], x + 0.15, 4.65, tw - 0.3, 0.7, { fontSize: 26, bold: true, color: "F2C46D", valign: "middle" });
    T(s, t[1], x + 0.15, 5.33, tw - 0.3, 0.35, { fontSize: 12.5, bold: true, color: C.white });
    T(s, t[2], x + 0.15, 5.68, tw - 0.3, 0.35, { fontSize: 11, color: "C5D2E0" });
  });
  T(s, "注：数据来自本人搭建的周期精确级（CA）全芯片仿真（同随机种子配对；任务总耗时 makespan 相对无流控 off 的变化，负值代表提速）；硬件开销按新增状态寄存器位数折算（架构设计阶段通用评估口径）。",
    0.8, 6.55, 11.8, 0.4, { fontSize: 10.5, color: "9FB0C4" });
  pageNo += 1;
}

// ============================================================ 2. overview
{
  const s = pptx.addSlide();
  header(s, "贡献总览", "一页纸：对照任职资格三项要求的主要贡献", ["A", "B", "C", "D"]);
  const cols = [
    { tag: "A", title: "全流程完成复杂系统的流控算法", color: C.navy, fill: C.navyL, items: [
      [["需求分析：", { bold: true }], "梳理 ESL 现有 srcfc 算法与 DV200 硬件参数，建立容量上限 / 理论下限模型，定位 3DIO Mux 80 B/ns 为瓶颈"],
      [["概念研究：", { bold: true }], "用开环 / 闭环两套方法确认读崩塌机理，得出“控制量必须按目的链路区分”的结论"],
      [["算法开发：", { bold: true }], "5 代方案 w12 → aw2 → psw → pcb → dfw，每代针对上一代的实测短板迭代优化"],
      [["验证交付：", { bold: true }], "自建 12+2 die 周期级仿真平台；逐位回归、不变式、单测 / 差分 / 变异测试；pcb 已移植进 ESL 模型 src/"],
    ] },
    { tag: "B·C", title: "关键算法的阶段成果与多路径探索", color: C.teal, fill: C.tealL, items: [
      "11 个候选 × 8 个场景统一比较：只有按链路的窗口类方案把 hotspot 读压到下限的 1.00–1.05×",
      [["srcfc_pcb：", { bold: true }], "hotspot 读 " + MINUS + "44.1%，少核无损，10 核均匀读 " + MINUS + "26.7%，面积代理 1.29（判据 1.3）"],
      [["srcfc_dfw：", { bold: true }], "22 个数据流用例，12 个均匀用例全部优于 off 和 srcfc；写 " + MINUS + "16%，L1.5 读 " + MINUS + "15.5%"],
      "约 40 个候选 / 变体完成量化比选，取舍依据写入交付文档的“已评估方案”清单，避免下游重复试错",
    ] },
    { tag: "D", title: "发现并攻关高难度算法问题", color: C.red, fill: C.redL, items: [
      [["读崩塌机理：", { bold: true }], "返回数据绕环占满环路 → 新请求无法上环 → 跨芯片通道反而变闲（101.1 → 67.5 消息/ns）"],
      [["快速响应：", { bold: true }], "在跨芯片瓶颈口直接感知拥塞，信号随返回数据包带回计算核，检测延迟 256 → 45–73 ns（快约 4 倍）"],
      [["精准控制：", { bold: true }], "按 96 条跨芯片通道分别限流，只抑制发往拥塞通道的读，空闲通道照常全速；hotspot 读逼近下限，单核读零损耗"],
      [["稳定不振荡：", { bold: true }], "保底额度常开、拥塞时只收共享池；128 ns 保持时长匹配排空周期，避免频繁开关"],
    ] },
  ];
  const cw = 3.95, gap = 0.17;
  cols.forEach((c, i) => {
    const x = 0.5 + i * (cw + gap);
    R(s, x, 1.35, cw, 4.85, C.white, { lineColor: C.line });
    R(s, x, 1.35, cw, 0.62, c.color);
    T(s, c.title, x + 0.15, 1.35, cw - 0.3, 0.62, { fontSize: 13.5, bold: true, color: C.white, valign: "middle" });
    T(s, bullets(c.items), x + 0.12, 2.08, cw - 0.24, 4.05, { fontSize: 11.5, paraSpaceAfter: 7 });
  });
  takeaway(s, "方法论（需求建模 → 机理分析 → 多路径比选 → 迭代验证 → ESL 交付）获 HS 客户认可，并已在 DV2XX 项目中落入规划。");
  footer(s, "docs/srcfc_ca_model/源端流控_CA_model_研究.pdf；srcfc_pcb_design.md；srcfc_dfw_design.md；git log（2026-09-15 至 11-11）");
}

// ============================================================ 3. timeline
{
  const s = pptx.addSlide();
  header(s, "工作全景", "8 周、6 个阶段：从读懂现状到交付可移植的算法", ["A"]);
  const d0 = Date.UTC(2026, 8, 13), d1 = Date.UTC(2026, 10, 13);
  const bx0 = 3.55, bx1 = 12.8;
  const X = (m, d) => bx0 + (Date.UTC(2026, m - 1, d) - d0) / (d1 - d0) * (bx1 - bx0);
  const ticks = [[9, 15], [9, 22], [9, 29], [10, 6], [10, 13], [10, 20], [10, 27], [11, 3], [11, 10]];
  ticks.forEach(([m, d]) => {
    const x = X(m, d);
    s.addShape(pptx.ShapeType.line, { x, y: 1.55, w: 0, h: 4.75, line: { color: C.line, width: 0.5, dashType: "dash" } });
    T(s, `${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}`, x - 0.35, 1.27, 0.7, 0.25, { fontSize: 9, color: C.gray, align: "center" });
  });
  const phases = [
    ["① 需求与现状分析", [9, 15], [9, 24], C.navy, "noc_setup / flowcontrol_setup / hardware_setup / topology 四份分析文档；梳理 ESL srcfc（注入失败 → FC 等级 → 反向传播 → 令牌桶）"],
    ["② 自建 CA 仿真平台", [9, 18], [9, 28], C.navy, "tests/soc_sim：12 top + 2 bottom 闭环 harness（首版 2,770 行）、拥塞控制框架、逐位一致的提速、makespan 报告与诊断"],
    ["③ 多机制探索", [9, 20], [9, 29], C.amber, "deficit / aimd / hat / ecn / tagwin / dbid 速率与 HA 侧机制、i-tag / e-tag 环级机制；负载点诊断与根因分析"],
    ["④ CA model 系统研究", [10, 12], [10, 20], C.teal, "dstwin 首个窗口方案；瓶颈与崩塌机理、8 场景 × 11 候选比较 → srcfc_w12；少核问题 → aw2 / psw；34 页研究报告"],
    ["⑤ srcfc_pcb + ESL 移植", [10, 30], [11, 7], C.teal, "欠拍计数 CBusy 信号；微架构 / ESL 交接 / 移植手册；移植进 include/ + src/（TSrcfcPcb.h、TBridge）"],
    ["⑥ srcfc_dfw", [11, 10], [11, 12], C.red, "22 个数据流用例；按硬件确认 v1 → v2；C++17 参考实现、差分与变异测试、实现指南"],
  ];
  const rh = 0.78;
  phases.forEach((p, i) => {
    const y = 1.6 + i * rh;
    T(s, p[0], 0.5, y, 3.0, 0.32, { fontSize: 12.5, bold: true, color: p[3] });
    const ds = (a) => `${String(a[0]).padStart(2, "0")}-${String(a[1]).padStart(2, "0")}`;
    T(s, ds(p[1]) + " — " + ds(p[2]), 0.5, y + 0.3, 3.0, 0.28, { fontSize: 10, color: C.gray });
    const xa = X(p[1][0], p[1][1]), xb = X(p[2][0], p[2][1]);
    R(s, xa, y + 0.04, Math.max(xb - xa, 0.12), 0.2, p[3]);
    const tx = i >= 4 ? bx0 : xa;
    const tw = i >= 4 ? (xa - bx0 - 0.1) : (bx1 - xa);
    T(s, p[4], tx, y + 0.27, tw, 0.48, { fontSize: 10, color: C.ink, align: i >= 4 ? "right" : "left" });
  });
  takeaway(s, "需求分析、建模、算法、验证、交付全部由本人完成：仓库 73 次提交中 72 次本人；out/ 下留存约 1,500 组仿真结果。");
  footer(s, "git log --format='%ad %an %s'；tests/soc_sim（a198b10 首版）；docs/*.md；.cursor/plans/soc_仿真提速.plan.md");
}

// ============================================================ 4. requirement analysis 1
{
  const s = pptx.addSlide();
  header(s, "① 需求分析", "建立容量上限与理论下限模型，定位瓶颈：3DIO Mux 链路每方向 80 B/ns", ["A"]);
  s.addImage({ path: path.join(FIGS, "topology.png"), x: 0.5, y: 1.35, w: 5.6, h: 3.3 });
  T(s, "读数据路径各级每方向最大吞吐（B/ns）", 0.5, 4.75, 5.6, 0.3, { fontSize: 11.5, bold: true, color: C.navy });
  table(s, [
    ["级", "HA 读出", "bottom 环站点", "3DIO Mux", "top 环站点", "AIC 端口"],
    ["B/ns", "1,608", "230", bad("80（最窄）"), "160", "240"],
  ], 0.5, 5.07, 5.6, [0.6, 0.9, 1.2, 1.1, 0.95, 0.85], { fontSize: 10, rowH: 0.32 });
  T(s, "单链路实测 79.3（读）/ 79.7（写）B/ns，与推导一致。", 0.5, 5.75, 5.6, 0.3, { fontSize: 10, color: C.gray });

  T(s, "上限 → 下限 → 现状差距（12 die，闭环工作量 23.6 MB）", 6.45, 1.35, 6.4, 0.3, { fontSize: 11.5, bold: true, color: C.navy });
  table(s, [
    ["操作", "容量上限 B/ns", "理论下限 ns", "off ns", "off ÷ 下限"],
    ["均匀读", "7,680", "3,072", "4,334", "1.41×"],
    ["均匀写", "7,680", "3,072", "4,769", "1.55×"],
    ["hotspot 读", "1,707", "13,821", "26,845", bad("1.94×")],
    ["hotspot 写", "1,707", "13,821", "14,105", good("1.02×")],
  ], 6.45, 1.68, 6.4, [1.35, 1.35, 1.25, 1.2, 1.25], { fontSize: 10.5, rowH: 0.36 });
  T(s, "需求结论", 6.45, 3.72, 6.4, 0.3, { fontSize: 12, bold: true, color: C.red });
  T(s, bullets([
    [["hotspot 读离下限最远（1.94×）", { bold: true }], "：流控要争取的主要空间"],
    [["hotspot 写已在 1.02×", { bold: true }], "：写不需要流控，但方案不得让写变差"],
    "下限按场景推导：max(8 链路均分, 最忙链路 T_L, 最忙 HA T_HA)，据此设计三级 incast 场景，区分“卡链路”与“卡 HA”",
    "参数审计：每个硬件取值标注“真实 / 推断 / 假设 / 实验配置”，未确认项只影响绝对值，不影响瓶颈推导",
  ]), 6.45, 4.04, 6.4, 2.25, { fontSize: 11.5, paraSpaceAfter: 5 });
  takeaway(s, "需求被量化为可验收的目标：把 hotspot 读压向下限，同时写、均匀负载与少核场景不退化。");
  footer(s, "研究报告第 3、5、8、32 页；docs/topology.md、noc_setup.md、hardware_setup.md、bottom_daw.cfg；out/cfg_cap");
}

// ============================================================ 5. requirement analysis 2 — collapse
{
  const s = pptx.addSlide();
  header(s, "① 需求分析 · 发现问题", "开环实验发现：读超过峰值后崩塌，写只进入平台 —— 读必须做源端流控", ["A", "D"]);
  s.addImage({ path: path.join(FIGS, "curve_goodput.png"), x: 0.45, y: 1.3, w: 6.3, h: 4.0 });
  T(s, "均匀读开环峰值 5,765 B/ns（上限的 75%），P ≥ 1/8 后跌到 3,192–3,713；hotspot 读峰值 1,445，之后跌到 654–924。写在 5,460–5,529 稳定。",
    0.5, 5.35, 6.2, 0.75, { fontSize: 10.5, color: C.gray });
  T(s, "崩塌机理链（均匀读 P=1/16 → P=1，同时出现的计数）", 7.0, 1.35, 5.85, 0.3, { fontSize: 12, bold: true, color: C.navy });
  const steps = [
    ["① 突发超过上限", "前几 µs goodput 达 7,608（上限 99%），在途触顶 61,438 = 120 × 512"],
    ["② Dat flit 在 bottom 环绕圈", "环上 Dat flit 1,274 → 7,197；平均弹出失败 1.0 → 8.9 次"],
    ["③ AIC 的 Req 进不了环", "credit 为 0 的 AIC 端口 0 → 236 / 240；请求接受率 100% → 4.4%"],
    ["④ Mux 反而变闲", "Mux 消息率 101.1 → 67.5 /ns；goodput 5,765 → 3,192"],
  ];
  steps.forEach((st, i) => {
    const y = 1.75 + i * 0.98;
    R(s, 7.0, y, 5.85, 0.82, i === 3 ? C.redL : C.bg, { lineColor: C.line });
    R(s, 7.0, y, 0.07, 0.82, i === 3 ? C.red : C.teal);
    T(s, st[0], 7.18, y + 0.06, 5.6, 0.3, { fontSize: 12, bold: true, color: i === 3 ? C.red : C.navy });
    T(s, st[1], 7.18, y + 0.38, 5.6, 0.4, { fontSize: 10.5 });
    if (i < 3) arrow(s, 9.9, y + 0.82, 9.9, y + 0.98, C.gray, 1.25);
  });
  T(s, "对照：写 P=1 不崩塌，多余流量停在 top Dat NI 入口（环外 2,422 flit），环上不绕圈。", 7.0, 5.7, 5.85, 0.5, { fontSize: 10.5, color: C.gray });
  takeaway(s, "关键认识：bufferless 环上没有队列可以反压，等待的 flit 只能绕圈占槽 —— 只能在源端限住“飞向拥塞链路”的读。", 6.38, C.red, C.redL);
  footer(s, "研究报告第 6、7、34 页；load_curve_v3.json（40 个开环点）、mech_v3.json（make_mech_v3.py 汇总 ring_occ / aic_counts 等）");
}

// ============================================================ 6. requirements & methodology
{
  const s = pptx.addSlide();
  header(s, "① 需求分析 · 验收体系", "把需求写成验收判据，并在看数据前确定比较方法与选择规则", ["A"]);
  T(s, "设计目标 / 验收判据", 0.5, 1.32, 6.0, 0.3, { fontSize: 13, bold: true, color: C.navy });
  table(s, [
    ["编号", "要求", "判据"],
    ["R1", "hotspot 读接近理论下限", "makespan ≤ 下限的 1.05×"],
    ["R2", "少核不退化", "F1–F4、F2w 对 off 最差 ≤ +2%"],
    ["R3", "写与均匀负载不劣化", "对 off / srcfc 配对均值 ≤ 0，最差种子 ≤ +3%"],
    ["R4", "面积可控", "面积代理 = 1 + 新增状态位 / 10⁵ ≤ 1.3"],
    ["R5", "可落地", "默认关闭时逐位相同；不加线，复用现有 CHI 字段"],
  ], 0.5, 1.65, 6.0, [0.65, 2.1, 3.25], { fontSize: 10.5, align: "left", hdrAlign: "left", rowH: 0.5 });

  T(s, "评估方法", 6.85, 1.32, 6.0, 0.3, { fontSize: 13, bold: true, color: C.navy });
  T(s, bullets([
    [["闭环比方案、开环找瓶颈：", { bold: true }], "芯片跑算子是闭环，方案一律按固定工作量的 makespan 比较；开环只用来定位饱和点与崩塌"],
    [["场景集逐步扩展：", { bold: true }], "4 种基本操作 + 三级 incast（8 场景）→ 6 个少核场景 → 22 个数据流用例 → HBM 延迟 0 / 100 / 200 ns"],
    [["统计口径：", { bold: true }], "同种子配对、多种子、报告最差种子；参数选定后用留出种子复核"],
    [["选择规则先于数据：", { bold: true }], "性能 → 面积 → 改动量（L0 改参数 < L1 加计数器 < L2 换机制）"],
    [["快速验证：", { bold: true }], "用 1 bottom + 6 top 做方案比较（快 2.3–3.2 倍），12 die 做方向核对"],
  ]), 6.85, 1.65, 6.0, 3.6, { fontSize: 11.2, paraSpaceAfter: 6 });

  R(s, 0.5, 4.85, 6.0, 1.38, C.amberL, { lineColor: C.amberL });
  T(s, "方法上的一个发现", 0.65, 4.9, 5.7, 0.3, { fontSize: 12, bold: true, color: C.amber });
  T(s, "12 die 均匀读同一配置、同一种子在不同批次结果不同（3,490 / 3,943 / 4,060 ns，极差 16%）；逐一排除了路径长度、二进制、ASLR，观察到与批次并发度相关。据此规定：所有判断只用同种子配对 + 多种子，小于噪声（约 ±8%）的差异不下结论。",
    0.65, 5.2, 5.7, 1.0, { fontSize: 10.5 });
  T(s, "R3 的 mean / worst 判据用于 dfw 阶段；之前各阶段按“小于噪声不判断”执行。", 6.85, 5.4, 6.0, 0.7, { fontSize: 10, color: C.gray });
  takeaway(s, "验收判据贯穿全部 5 代方案；比较规则先定后看数据，避免事后挑选结论。");
  footer(s, "研究报告第 4、11、24、31 页（决策规则、可复现性核查）；srcfc_dfw_design.md §3 验收口径；out/noc_ctl_*_v3 对照批");
}

// ============================================================ 7. concept research — multi-path
{
  const s = pptx.addSlide();
  header(s, "② 概念研究 · 多路径探索", "11 候选 × 8 场景：只有按链路的在途窗口能把 hotspot 读压到下限", ["B", "C"]);
  const cats = ["srcfc", "srcfc_rA", "srcfc_rB", "etag_fc", "itag_age", "itag_deficit", "dstwin12", "srcfc_w8", "srcfc_w12", "srcfc_w16"];
  const data = [
    { name: "HR1 轻度 incast", labels: cats, values: [-7.0, -2.0, -7.0, -7.0, -0.5, 3.3, -23.8, -23.4, -23.8, -24.2] },
    { name: "HR2 当前 hotspot", labels: cats, values: [4.7, 6.2, 3.1, -4.0, 3.6, -6.6, -44.0, -44.0, -44.0, -44.2] },
    { name: "HR3 重度 incast", labels: cats, values: [2.5, 1.4, 2.5, -0.5, 3.0, 5.3, -34.8, -34.7, -34.8, -35.0] },
  ];
  T(s, "hotspot 读 makespan 对 off（%，负 = 更快；1 bottom + 6 top，n = 3–6 个种子）", 0.5, 1.28, 7.4, 0.3, { fontSize: 11, bold: true, color: C.navy });
  s.addChart(pptx.ChartType.bar, data, {
    x: 0.45, y: 1.55, w: 7.5, h: 4.7, barDir: "col", barGrouping: "clustered", barGapWidthPct: 60,
    chartColors: ["7FB8BC", C.teal, C.navy], valAxisMinVal: -50, valAxisMaxVal: 10, valAxisMajorUnit: 10,
    valAxisLabelFontSize: 9, catAxisLabelFontSize: 9, catAxisLabelRotate: -35, catAxisLabelFontFace: FONT, valAxisLabelFontFace: FONT,
    showLegend: true, legendPos: "t", legendFontSize: 9.5, legendFontFace: FONT,
    valGridLine: { color: "E5E7EB", size: 0.5 }, catGridLine: { style: "none" },
  });
  const groups = [
    ["速率类（srcfc、rA / rB 调限速）", "每核总注入限速，不区分目的链路：压住热链路就压住全部 → " + MINUS + "7% ~ +6%，无稳定收益", C.gray, C.grayL],
    ["环级机制（e-tag、i-tag）", "作用在环的注入 / 弹出口，管不到 3DIO 前的堆积 → " + MINUS + "7% ~ +5%", C.amber, C.amberL],
    ["窗口类（dstwin12、srcfc_w8/12/16）", "每核每条 3DIO 链路限在途读：热链路只限制自己 → " + MINUS + "23% ~ " + MINUS + "44%，到下限 1.00–1.05×", C.teal, C.tealL],
  ];
  groups.forEach((g, i) => {
    const y = 1.4 + i * 1.32;
    R(s, 8.2, y, 4.65, 1.2, g[3], { lineColor: g[3] });
    R(s, 8.2, y, 0.07, 1.2, g[2]);
    T(s, g[0], 8.37, y + 0.06, 4.4, 0.3, { fontSize: 11.5, bold: true, color: g[2] === C.gray ? C.ink : g[2] });
    T(s, g[1], 8.37, y + 0.38, 4.4, 0.8, { fontSize: 10.5 });
  });
  T(s, "另有 deficit / aimd / hat / ecn / tagwin / dbid 6 个早期方案经通路核查确认控制量未作用于读，单独分析（见下页）。", 8.2, 5.4, 4.65, 0.7, { fontSize: 10, color: C.gray });
  takeaway(s, "概念结论：拥塞发生在特定 3DIO 链路，控制量必须按目的链路区分。后续 4 代方案都建立在这个结论上。");
  footer(s, "研究报告第 9–11 页；v4.json（make_v4.py，1 bottom + 6 top，237 / 237 个运行）；方案定义见 collapse_batch.py、CongestionCtrl.h");
}

// ============================================================ 8. trial-and-error: inert baselines
{
  const s = pptx.addSlide();
  header(s, "② 概念研究 · 探索价值", "“未显现收益”不等于“机制无效”：查明 6 个早期方案的作用通路", ["C", "D"]);
  T(s, "现象：这些方案在 hotspot 读上与 srcfc 或 off 结果逐位相同。逐个查代码与运行目录后的结论：", 0.5, 1.3, 12.3, 0.35, { fontSize: 12 });
  table(s, [
    ["方案", "作用位置", "机制（一句话）", "核查结论"],
    ["deficit", "每核速率", "高于均值的核限速（固定赤字律）", "读结果由静态速率决定，控制器速率没有作用于读"],
    ["aimd", "每核速率", "注入失败率 EWMA > 0.20 时乘性降速", "控制器位于存储裸片 HA 侧，输出未送达读请求发起端"],
    ["hat", "每核速率", "拥塞 EWMA > 0.50 且本核高于均值才降速", "速率在 0.25–1.0 间变化，但结果不变"],
    ["ecn", "每核速率", "目的端 / Mux 压力 EWMA > 0.25 按比例降速", "均匀读四个方案彼此逐位相同（已核对）"],
    ["tagwin", "每核速率", "e-tag 压力 EWMA 驱动每核速率", "4/4 基本操作与 off 逐位相同：压力低于目标；另发现成员索引隐患"],
    ["dbid", "HA 侧", "DBID 授权队列，读深度 1，FCFS", "专为写通道设计，读与 off 一致；hotspot 写 +146.8%，不纳入读方案"],
  ], 0.5, 1.7, 12.3, [1.2, 1.25, 4.3, 5.55], { fontSize: 10.5, align: "left", hdrAlign: "left", rowH: 0.38 });
  card(s, 0.5, 4.6, 4.0, 1.6, "核查方法", "以“与对照逐位相同”作为未生效判据，再回到代码定位控制量是否到达读路径；不只看均值差异。", C.navy, C.white, { size: 10.8 });
  card(s, 4.67, 4.6, 4.0, 1.6, "避免的误判", "若只比较均值，容易误判“速率类、ECN 类机制对 NoC 无效”；实际是当前接入点未覆盖读请求，接入读通路后可再评估。", C.amber, C.white, { size: 10.8 });
  card(s, 8.84, 4.6, 3.96, 1.6, "节约的成本", "6 个方案移出 8 × 11 主比较矩阵，仿真预算集中到有效候选上；结论写入报告局限页与附录 A2。", C.teal, C.white, { size: 10.8 });
  takeaway(s, "多路径探索的价值在于查到根因：区分“机制本身的局限”与“控制量未接入读通路”，避免误判后放弃整类方案。", 6.38, C.amber, C.amberL);
  footer(s, "研究报告第 24、29 页（附录 A2：代码与运行目录核查）；tests/soc_sim/collapse_batch.py、platform/CongestionCtrl.h、src/TCsHighWay.cpp");
}

// ============================================================ 9. algorithm evolution
{
  const s = pptx.addSlide();
  header(s, "③ 算法开发 · 演进路线", "5 代方案：每一代针对上一代的实测短板迭代优化", ["A", "B", "C"]);
  const gens = [
    ["srcfc_w12", "静态窗口", "每核每链路在途读 ≤ 12", "下一步：释放单核带宽（单核读单 HA +40.9%）"],
    ["srcfc_aw2", "RTT 探针自适应", "探针 RTT > 400 ns 收窗", "下一步：提升 10 核收益、压缩面积 1.86"],
    ["srcfc_psw", "私有窗 + 共享池", "本地 Little 判定拥塞", "下一步：缩短 256 ns 检测延迟"],
    ["srcfc_pcb", "欠拍计数信号", "3DIO 欠读拍数 → CBusy", "扩展需求：数据流用例、写、L1.5"],
    ["srcfc_dfw", "按拍计 + 写 + L1.5", "COC 回标记分类", "交付：参考实现 + 实现指南"],
  ];
  const gw = 2.33, gg = 0.16;
  gens.forEach((g, i) => {
    const x = 0.5 + i * (gw + gg);
    const col = [C.navy, C.gray, C.amber, C.teal, C.red][i];
    R(s, x, 1.35, gw, 1.95, C.white, { lineColor: C.line });
    R(s, x, 1.35, gw, 0.42, col);
    T(s, g[0], x + 0.1, 1.35, gw - 0.2, 0.42, { fontSize: 13, bold: true, color: C.white, valign: "middle" });
    T(s, g[1], x + 0.1, 1.82, gw - 0.2, 0.3, { fontSize: 11.5, bold: true, color: col === C.gray ? C.ink : col });
    T(s, g[2], x + 0.1, 2.12, gw - 0.2, 0.5, { fontSize: 10.5 });
    T(s, g[3], x + 0.1, 2.68, gw - 0.2, 0.55, { fontSize: 10, color: C.teal, bold: true });
    if (i < 4) arrow(s, x + gw + 0.01, 2.3, x + gw + gg - 0.01, 2.3, C.gray, 1.5);
  });
  table(s, [
    ["方案", "HR2 hotspot 读", "F2 单核 → 1 HA", "F5 同 die 10 核", "均匀读 UR", "拥塞检测", "面积代理"],
    ["srcfc（基线）", "+4.7%", "0", "+0.1%", MINUS + "1.9%", "—", "1.0552"],
    ["srcfc_w12", MINUS + "44.0%", bad("+40.9%"), MINUS + "23.9%", "+1.8%", "静态，无检测", "1.1416"],
    ["srcfc_aw2", MINUS + "44.1%", "+0.3%", bad(MINUS + "2.9%"), "+0.4%", "RTT 探针", bad("1.863")],
    ["srcfc_psw", MINUS + "42.9%", "0", MINUS + "25.0%", MINUS + "3.5%", "256 ns", "1.3036"],
    [{ t: "srcfc_pcb", bold: true }, good(MINUS + "44.1%"), good("0"), good(MINUS + "26.7%"), good(MINUS + "4.6%"), good("45–73 ns"), good("1.2938")],
    ["srcfc_dfw v2", MINUS + "42.8%", "0", MINUS + "26.2%", MINUS + "4.6%", "同 pcb", "2.5574 *"],
  ], 0.5, 3.48, 12.3, [1.9, 1.75, 1.75, 1.75, 1.5, 1.85, 1.8], { fontSize: 10.5, rowH: 0.34 });
  T(s, "* dfw 面向新的数据流用例（含写与 L1.5），面积已经硬件侧确认可接受；TxnID 分段可降到 1.943。旧 8 场景 / 少核口径相同：1 bottom + 6 top，同种子配对。",
    0.5, 5.92, 12.3, 0.4, { fontSize: 9.5, color: C.gray });
  takeaway(s, "pcb 在所有 hotspot 读上达到或超过静态窗口，少核无损，面积低于 psw；检测延迟缩短到约 1/4。");
  footer(s, "研究报告第 10、14、17–23 页；v4.json / v5.json；srcfc_pcb_design.md §3、§5；srcfc_dfw_design.md §3.4、§5");
}

// ============================================================ 10. key algo 1: window & BDP
{
  const s = pptx.addSlide();
  header(s, "③ 算法开发 · 关键算法 1", "srcfc_w12 达成第一个阶段成果，同时识别出静态窗口的固有取舍", ["B", "D"]);
  card(s, 0.5, 1.35, 6.0, 1.78, "机制：每核、每条 3DIO 链路的在途读 ≤ W", null, C.teal, C.white);
  T(s, bullets([
    "发 REQ 前查 HA → 链路表，在途计数 < W 才发；读数据最后一拍返回时计数 −1",
    "队头被挡时只阻塞本端口，另一端口可继续（消除整核阻塞造成的掉队核）",
    "写窗口为 0：写与 srcfc 逐位相同；每核新增 72 bit，面积代理 1.1416",
  ]), 0.62, 1.8, 5.8, 1.3, { fontSize: 11.3, paraSpaceAfter: 5 });
  table(s, [
    ["场景", "off ÷ 下限", "w12 对 off", "w12 ÷ 下限"],
    ["HR1 轻度 incast", "1.38×", good(MINUS + "23.8%"), "1.05×"],
    ["HR2 当前 hotspot", "1.77×", good(MINUS + "44.0%"), "1.02×"],
    ["HR3 重度 incast", "1.54×", good(MINUS + "34.8%"), "1.01×"],
  ], 0.5, 3.3, 6.0, [2.1, 1.25, 1.35, 1.3], { fontSize: 10.5, rowH: 0.46 });
  T(s, "1 bottom + 6 top，n = 3 个种子，逐种子同向（最差种子 " + MINUS + "19%）。12 die 交叉核对：同一读窗口使 hotspot 读 " + MINUS + "45.7%，与 6 top die 同向同量级。",
    0.5, 5.25, 6.0, 0.9, { fontSize: 10.5, color: C.gray });

  card(s, 6.85, 1.35, 6.0, 4.85, "进一步分析：单核读单个 HA 的带宽受限（+40.9%）", null, C.amber, C.white);
  T(s, runs([
    ["带宽时延积分析", { bold: true, color: C.navy, breakLine: true }],
    ["一条链路上的速率 ≤ W × 512 B ÷ RTT。空载 RTT 109.5 ns：", { breakLine: true }],
    ["W = 12 → 56 B/ns（实测 54.5），低于链路 80 B/ns", { bold: true, breakLine: true }],
    ["吃满一条链路需要 W_min = 80 × 109.5 ÷ 512 = 17.1 → 18 笔", { bold: true, breakLine: true }],
    [" ", { breakLine: true, fontSize: 6 }],
    ["静态 W 调不出两全", { bold: true, color: C.navy, breakLine: true }],
    ["W 取 24 / 32：单核修好（0 / 0），但 10 核均匀读的保护消失（+1.6% / +2.6%，W=12 时为 " + MINUS + "23.9%）", { breakLine: true }],
    ["W 取小：保护多核，但单核吃不满链路；W=16 时 F2 仍 +7.3%", { breakLine: true }],
    [" ", { breakLine: true, fontSize: 6 }],
    ["由此提出的技术方向", { bold: true, color: C.red, breakLine: true }],
    ["窗口必须随“链路是否在排队”而变：不排队就放到 ≥ 18，多核争用时收回 12 附近。这成为 aw2 → psw → pcb 三代方案的共同目标。"],
  ]), 6.97, 1.85, 5.76, 4.3, { fontSize: 11.2, paraSpaceAfter: 3 });
  takeaway(s, "阶段成果：hotspot 读到下限 1.01–1.05×；同时用带宽时延积量化了少核带宽受限，并提出自适应方向。");
  footer(s, "研究报告第 12–17 页；v4.json、v5.json（make_v5.py，out/noc_v5_few、noc_v5_scrw）；robust_v3.json（12 die 核对）");
}

// ============================================================ 11. key algo 2: pcb
{
  const s = pptx.addSlide();
  header(s, "③ 算法开发 · 关键算法 2（核心创新）", "srcfc_pcb：以“链路欠读拍数”作拥塞信号，检测快约 4 倍且不加线", ["B", "D"]);
  // architecture diagram
  R(s, 0.5, 1.35, 6.3, 4.85, C.bg, { lineColor: C.line });
  T(s, "架构", 0.65, 1.42, 2, 0.3, { fontSize: 12, bold: true, color: C.navy });
  // AIC core box
  R(s, 0.7, 1.8, 2.5, 3.4, C.white, { lineColor: C.teal, lineWidth: 1.25 });
  T(s, "AIC 核（每核一份）", 0.78, 1.85, 2.35, 0.3, { fontSize: 11, bold: true, color: C.teal });
  T(s, bullets([
    "每链路私有窗 P = 12 笔",
    "每核共享池 S = 12 笔",
    "准入：在途 < P；或池有余且 hold = 0",
    "收到等级 ≥ 1 → hold ← 4（128 ns）",
    "4 项前瞻：队头被挡跳到下一条链路",
  ]), 0.78, 2.2, 2.35, 2.9, { fontSize: 10, paraSpaceAfter: 4 });
  // 3DIO box
  R(s, 4.1, 1.8, 2.5, 3.4, C.white, { lineColor: C.amber, lineWidth: 1.25 });
  T(s, "3DIO 链路（每条一份）", 4.18, 1.85, 2.35, 0.3, { fontSize: 11, bold: true, color: C.amber });
  T(s, bullets([
    "欠拍计数 cnt（12 bit 饱和）",
    "读 REQ 下行：+8 拍",
    "读 DAT 上行：−1 拍",
    "等级 = cnt>>3 对阈值 40 / 64 / 128 → 0..3",
  ]), 4.18, 2.2, 2.35, 2.9, { fontSize: 10, paraSpaceAfter: 4 });
  arrow(s, 3.22, 2.85, 4.08, 2.85, C.navy, 1.75);
  T(s, "读 REQ", 3.2, 2.52, 0.9, 0.28, { fontSize: 9.5, color: C.navy, align: "center", bold: true });
  arrow(s, 4.08, 3.95, 3.22, 3.95, C.red, 1.75);
  T(s, "读 DAT\nCBusy = 等级", 3.15, 4.02, 1.0, 0.5, { fontSize: 9, color: C.red, align: "center", bold: true });
  T(s, "等级写进 CHI DAT 已有的 flit_cbusy（2 bit），3DIO → AIC 这段没有其他写入者 —— 不加线。", 0.7, 5.3, 5.95, 0.8, { fontSize: 10.5, color: C.ink });

  T(s, "为什么这个信号有效", 7.05, 1.35, 5.8, 0.3, { fontSize: 12.5, bold: true, color: C.navy });
  T(s, bullets([
    [["包含在途、绕圈和返程上的读：", { bold: true }], "正是源端要压的量。用 Mux FIFO 占用做信号（muxk24）只有约 5 项，hotspot 读仅 " + MINUS + "6.2%、均匀读 +16.3%"],
    [["检测延迟 256 ns → 45–73 ns：", { bold: true }], "欠读达到 40 笔后，下一拍回来的 DAT 就带等级"],
    [["只门控借池：", { bold: true }], "私有 12 笔始终可用，多核争用时停在 12，单核时借到 24 ≥ 18"],
    [["面积反而更小：", { bold: true }], "删掉 psw 的完成计数、Little 比较、epoch 计时器，每核少 25 bit"],
  ]), 7.05, 1.68, 5.8, 1.85, { fontSize: 10.8, paraSpaceAfter: 5 });
  table(s, [
    ["场景（对 off）", "w12", "psw", "pcb"],
    ["UR 均匀读", "+1.8%", MINUS + "3.5%", good(MINUS + "4.6%")],
    ["HR2 hotspot 读", MINUS + "44.0%", MINUS + "42.9%", good(MINUS + "44.1%")],
    ["F1 单核均匀读", bad("+6.1%"), MINUS + "2.0%", good(MINUS + "1.1%")],
    ["F2 单核 → 1 HA", bad("+40.9%"), "0", good("0")],
    ["F5 同 die 10 核", MINUS + "23.9%", MINUS + "25.0%", good(MINUS + "26.7%")],
    ["面积代理", "1.1416", "1.3036", good("1.2938")],
  ], 7.05, 3.55, 5.8, [2.2, 1.2, 1.2, 1.2], { fontSize: 10.5, rowH: 0.36 });
  takeaway(s, "阶段成果：pcb 同时满足 R1–R5，hotspot 读全部达到或超过静态窗口，比 psw 快 0.8–2.1 个点。");
  footer(s, "srcfc_pcb_design.md §2–§5；srcfc_pcb_uarch.md；out/rwc_full_8s、rwc_full_few（8 场景 n=3，少核 n=2，与 v4 / v5 同种子）");
}

// ============================================================ 12. pcb trial and error
{
  const s = pptx.addSlide();
  header(s, "③ 算法开发 · 多路径比选", "pcb 的每个设计选择都经过备选方案的定量比选", ["C"]);
  T(s, "静态窗口 + 4 项前瞻（单种子筛选，对 off %）", 0.5, 1.32, 6.0, 0.3, { fontSize: 12, bold: true, color: C.navy });
  table(s, [
    ["W", "UR 均匀读", "HR1", "HR2", "F5 10 核"],
    ["4", bad("+95.2"), MINUS + "21.0", MINUS + "45.0", bad("+38.4")],
    ["6", bad("+24.7"), MINUS + "23.8", MINUS + "46.6", MINUS + "10.1"],
    ["8", "+4.0", MINUS + "24.6", MINUS + "47.2", MINUS + "29.2"],
    ["12", "+4.2", MINUS + "25.4", MINUS + "47.2", MINUS + "33.1"],
  ], 0.5, 1.65, 6.0, [0.8, 1.35, 1.25, 1.25, 1.35], { fontSize: 10.5 });
  T(s, "根因：HA → 链路是分块映射，连续 12 笔落在同一链路；W < 12 时前瞻 4 项也够不到下一条链路。", 0.5, 3.15, 6.0, 0.55, { fontSize: 10.5, color: C.gray });

  T(s, "保持时间 hold（对 off %）", 6.85, 1.32, 6.0, 0.3, { fontSize: 12, bold: true, color: C.navy });
  table(s, [
    ["hold", "UR", "HR2", "HR3", "F5"],
    ["64 ns", MINUS + "3.3", MINUS + "44.9", MINUS + "36.3", MINUS + "18.3"],
    [good("128 ns（定稿）"), MINUS + "4.4", MINUS + "47.2", MINUS + "36.3", good(MINUS + "24.3")],
    ["256 ns", MINUS + "4.9", MINUS + "47.2", MINUS + "36.5", MINUS + "20.2"],
    ["128 ns + 阈值 40/64/128", good(MINUS + "4.6"), MINUS + "47.2", MINUS + "36.3", good(MINUS + "26.7")],
  ], 6.85, 1.65, 6.0, [2.2, 0.95, 0.95, 0.95, 0.95], { fontSize: 10.5 });
  T(s, "256 ns 反而差：排队结束后池子还关着，均匀读下池子关闭时间占 75–86%。结论：保持要够长以压住突发，但不能长过排队本身。", 6.85, 3.15, 6.0, 0.6, { fontSize: 10.5, color: C.gray });

  const alts = [
    ["一级自适应窗口 lbw", "等级驱动每链路窗口 ±1/±2。incast 与少核都满足，但 10 核均匀读只有 " + MINUS + "14.2%：初始窗口 24，要等第一笔高等级数据回来才收。保留为面积更小的备选。"],
    ["无保持（只看最近一拍等级）", "检测快，但 F5 只有 " + MINUS + "17.8%：链路一闲几十 ns 就被下一波突发借满。"],
    ["去掉 4 项前瞻", "F1 单核均匀读 +11.7%（保留时 " + MINUS + "0.2%）：一个堵住的端口拖住整个核。保留。"],
    ["阈值抬高 / Mux FIFO 信号", "64/96/160 与 96/128/192：incast 与 F5 收益都下降；FIFO 占用信号偏晚偏弱，未采用。"],
  ];
  alts.forEach((a, i) => {
    const x = 0.5 + (i % 2) * 6.35, y = 3.95 + Math.floor(i / 2) * 1.2;
    R(s, x, y, 6.0, 1.08, C.amberL, { lineColor: C.amberL });
    T(s, a[0], x + 0.12, y + 0.05, 5.8, 0.3, { fontSize: 11.5, bold: true, color: C.amber });
    T(s, a[1], x + 0.12, y + 0.35, 5.8, 0.7, { fontSize: 10.2 });
  });
  takeaway(s, "比选结论写进实现指南的“已评估备选方案”清单，下游实现者不必重走这些路。", 6.38, C.amber, C.amberL);
  footer(s, "srcfc_pcb_design.md §4.1–§4.5；srcfc_pcb_uarch.md §5 参数敏感度；srcfc_pcb_impl_guide.md §13 替代方案比选");
}

// ============================================================ 13. key algo 3: dfw
{
  const s = pptx.addSlide();
  header(s, "③ 算法开发 · 关键算法 3", "srcfc_dfw：面对新的数据流用例重新做需求分析，重做源端流控", ["A", "B"]);
  T(s, "新需求下需要扩展解决的 5 个问题（22 个用例：L2 hit、miss + evict、HBM、L1.5，64 / 128 / 512 B）", 0.5, 1.3, 6.3, 0.5, { fontSize: 11.5, bold: true, color: C.navy });
  table(s, [
    ["问题", "实测", "dfw 的对策"],
    ["srcfc 静态限速拖累双向流量", "mc_rw +9.1%，写 +6.5%", "底座换 off（硬件确认可去掉）"],
    ["笔数窗口对 64 / 128 B 不对", "pcb 在 128 B rw hotspot +7.5%", "窗口按 64 B 拍计"],
    ["写完全没有保护", "off 写在下限的 1.44–1.48×", "写窗口 32 拍 + 本地借用条件"],
    ["L1.5 读离下限最远", "off 2.47×，pcb 只 " + MINUS + "2.5%", "COC 命中标记 + 独立窗口"],
    ["跨 3DIO 均匀读收益小", "pcb 仅 " + MINUS + "3.7 ~ " + MINUS + "4.1%", "P = 24 拍（3 笔）+ 池 192 拍"],
  ], 0.5, 1.82, 6.3, [2.25, 2.0, 2.05], { fontSize: 9.8, align: "left", hdrAlign: "left", rowH: 0.45 });
  T(s, "hotspot 读保住 pcb 的收益：" + MINUS + "34% ~ " + MINUS + "40%，下限的 1.03–1.04×；128 B rw hotspot 比 pcb 快 3.6–7.1%。", 0.5, 4.75, 6.3, 0.55, { fontSize: 10.5, color: C.gray });
  T(s, "HBM 延迟敏感性：200 ns 下固定阈值使 HBM 读 +3.5%，阈值 ×2 后恢复到 " + MINUS + "0.3% → 提出阈值必须可编程。", 0.5, 5.3, 6.3, 0.6, { fontSize: 10.5, color: C.gray });

  const cats = ["mc_rw", "mc_rw128", "mc_rw64", "l2_rw", "l2_rw128", "l15_rd", "l15_rd64", "l2_rd", "l2_rd128", "mc_hbmrd", "mc_l2wr", "md_hbmwr"];
  T(s, "12 个均匀用例：对 off 的 makespan（%，n = 3）", 7.05, 1.3, 5.8, 0.3, { fontSize: 11.5, bold: true, color: C.navy });
  s.addChart(pptx.ChartType.bar, [
    { name: "srcfc", labels: cats, values: [9.1, -0.9, 0.0, 2.9, 0.1, -0.7, -0.6, 3.6, 1.7, 0.6, 6.5, 6.5] },
    { name: "pcb", labels: cats, values: [0.7, 2.7, 2.1, -0.2, -0.1, -2.5, -6.2, -3.7, -3.7, -4.1, 6.5, 6.5] },
    { name: "dfw", labels: cats, values: [-10.8, -1.3, -0.7, -12.8, -0.2, -15.5, -3.1, -7.4, -3.8, -15.2, -16.3, -16.5] },
  ], {
    x: 7.0, y: 1.55, w: 5.9, h: 4.45, barDir: "col", barGrouping: "clustered", barGapWidthPct: 50,
    chartColors: ["B8C0CC", "7FB8BC", C.red], valAxisMinVal: -20, valAxisMaxVal: 10, valAxisMajorUnit: 5,
    valAxisLabelFontSize: 9, catAxisLabelFontSize: 8.5, catAxisLabelRotate: -45, catAxisLabelFontFace: FONT, valAxisLabelFontFace: FONT,
    showLegend: true, legendPos: "t", legendFontSize: 9.5, legendFontFace: FONT,
    valGridLine: { color: "E5E7EB", size: 0.5 }, catGridLine: { style: "none" },
  });
  takeaway(s, "阶段成果：12 / 12 均匀用例对 off 和 srcfc 均值都为负，最差种子 ≤ +1.1%；写 " + MINUS + "16%，L1.5 读 " + MINUS + "15.5%，HBM 读 " + MINUS + "15.2%。");
  footer(s, "srcfc_dfw_design.md §1–§3；dfw.json（make_dfw.py 生成）；out/nfc_base、out/nfc_final5*（构建 6e6340d6143010ad）");
}

// ============================================================ 14. hard problems in dfw
{
  const s = pptx.addSlide();
  header(s, "④ 难题攻关", "dfw 中的三个高难度问题：每个都试了多条路径，用数据选出可落地的解", ["C", "D"]);
  const probs = [
    { t: "难题 1：小粒度流量下笔数窗口计量失准", c: C.navy, f: C.navyL,
      p: "笔数窗口按 512 B 定，64 B 流量吃不满链路；按小粒度定，512 B 又超量。",
      tried: [["静态读窗口 4 笔 + 前瞻 16：64 B rw +153.7%，128 B 读 +174.7%"], ["pcb 原样放到 off 底座：64 B rw +3.1%"]],
      sol: "窗口改按 64 B 拍计数：同一个 P 对所有粒度都是同一字节量。读侧 P = 24 拍、池 192 拍（三组候选 n=3 比较选出：池 96 时 HBM 读最差种子 +13.6%；阈值 56 时 hotspot 读比 pcb 差 4.1%）。" },
    { t: "难题 2：写的拥塞信号天然滞后", c: C.amber, f: C.amberL,
      p: "静态 4 笔写窗口：均匀写 " + MINUS + "26%，但单核写单 HA 变成 4.2 倍，hotspot 写 +7.7%，必须能借。",
      tried: [["写池常开：均匀写只剩 " + MINUS + "16.5%，读写混合 +4.4%"], ["3DIO 欠写计数经 Comp 回传：滞后一个写 RTT，阈值调低更差"]],
      sol: "改用只在 AIC / NI 内部可见的本地量：未发出写数据 ≤ 64 拍才允许借（wbusy），全链路写总量 ≤ 384 拍封顶（wtot）。均匀写 " + MINUS + "16.3%（n=3），单核写单 HA 只慢 1.1%；不需要新增 3DIO 计数器。" },
    { t: "难题 3：L1.5 命中在发起时无法预知", c: C.red, f: C.redL,
      p: "硬件评审明确：AIC 发射时无法预知读是否命中同 die COC 的 L1.5，需在不预知的前提下分流（原型 v1 据此升级为 v2）。",
      tried: [["COC 欠拍 CBusy + 读权重下限：留出种子上对 srcfc +3.2 / +5.4%"], ["标记初始态设为 L1.5：128 B 读写混合有 4 个场景未达验收线"]],
      sol: "COC 在命中的读 DAT 上写源编码（已有字段），AIC 每链路组记 1 bit，复位为“3DIO”。l15_rd " + MINUS + "15.5%；9 个种子（含新留出 6/7/8）全部通过；L1.5 以外 60 格与 v1 逐位相同。" },
  ];
  const cw = 4.0, gap = 0.15;
  probs.forEach((p, i) => {
    const x = 0.5 + i * (cw + gap);
    R(s, x, 1.33, cw, 4.92, C.white, { lineColor: C.line });
    R(s, x, 1.33, cw, 0.5, p.c);
    T(s, p.t, x + 0.12, 1.33, cw - 0.24, 0.5, { fontSize: 12.5, bold: true, color: C.white, valign: "middle" });
    T(s, p.p, x + 0.12, 1.9, cw - 0.24, 0.85, { fontSize: 10.5 });
    R(s, x + 0.12, 2.78, cw - 0.24, 1.18, C.grayL, { lineColor: C.grayL });
    T(s, "对比评估过的备选路线", x + 0.2, 2.8, cw - 0.4, 0.26, { fontSize: 10, bold: true, color: C.gray });
    T(s, bullets(p.tried.map((r) => r[0])), x + 0.2, 3.05, cw - 0.4, 0.9, { fontSize: 9.8, paraSpaceAfter: 2 });
    T(s, "优选定稿", x + 0.12, 4.02, cw - 0.24, 0.26, { fontSize: 10.5, bold: true, color: p.c });
    T(s, p.sol, x + 0.12, 4.28, cw - 0.24, 1.95, { fontSize: 10.3 });
  });
  takeaway(s, "共同的方法：把约束（硬件可实现性、信号时延）先确认清楚，再并行试多条路径，用留出种子决定取舍。");
  footer(s, "srcfc_dfw_design.md §4.1–§4.5、§6（留出种子 3–5、6–8）、§8 硬件确认；srcfc_dfw_impl_guide.md §13");
}

// ============================================================ 15. verification & delivery
{
  const s = pptx.addSlide();
  header(s, "⑤ 验证与交付", "多层验证保证算法正确，交付物让 ESL / 硬件团队可以直接落地", ["A", "B"]);
  T(s, "验证", 0.5, 1.3, 6.1, 0.32, { fontSize: 13, bold: true, color: C.navy });
  table(s, [
    ["层次", "做法", "结果"],
    ["默认关闭不变", "新开关全关时与原模型逐字段比较", good("pcb 7 格、dfw 15 / 15 逐位相同")],
    ["结构不变式", "池计数 = Σ max(0, 在途 − P)；欠拍计数结束归零", good("119 格全部成立，23,040 笔完成")],
    ["留出种子", "参数选定后在新种子上重跑", good("L1.5 种子 3–5、6–8 通过")],
    ["单元测试", "交付头文件 10 组断言（含 2 万步随机）", good("20,160 次检查通过")],
    ["差分测试", "参考实现与仿真器真实函数逐拍比较", good("75,693,266 次检查一致")],
    ["变异测试", "人为植入 14 种单点故障", good("13 种被差分抓到，1 种被单测抓到")],
  ], 0.5, 1.65, 6.1, [1.35, 2.55, 2.2], { fontSize: 10.2, align: "left", hdrAlign: "left", rowH: 0.6 });

  T(s, "交付", 6.95, 1.3, 5.9, 0.32, { fontSize: 13, bold: true, color: C.navy });
  T(s, bullets([
    [["pcb 移植进 ESL 模型 include/ + src/：", { bold: true }], "TSrcfcPcb.h 与 TBridge 五个钩子；关闭时 summary.json byte-identical；hotspot 读 " + MINUS + "45.1%，无死锁"],
    [["设计与实现文档：", { bold: true }], "方案说明 ×2、微架构、ESL 交接、移植手册、实现规格、实现指南 ×2（含 C++17 参考实现与单测）"],
    [["面向实现者的约束：", { bold: true }], "先回答 8–14 个先决问题、逐拍时序是语义的一部分、排查表、禁止事项、已评估方案清单"],
    [["与硬件侧闭环：", { bold: true }], "dfw 按 4 条硬件确认从 v1 修订到 v2；列出仍需确认的 6 项"],
    [["可复现：", { bold: true }], "每个结论附数据 JSON、生成脚本、构建哈希与命令"],
  ]), 6.95, 1.65, 5.9, 3.2, { fontSize: 11.2, paraSpaceAfter: 7 });
  const kpis = [["75,693,266", "次差分检查一致"], ["14 / 14", "植入故障被检出"], [MINUS + "45.1%", "ESL 上 hotspot 读"]];
  kpis.forEach((k, i) => {
    const x = 6.95 + i * 1.98;
    R(s, x, 4.95, 1.86, 1.25, C.tealL, { lineColor: C.tealL });
    T(s, k[0], x + 0.08, 5.02, 1.7, 0.55, { fontSize: 17, bold: true, color: C.teal, align: "center", valign: "middle" });
    T(s, k[1], x + 0.08, 5.6, 1.7, 0.5, { fontSize: 10.5, align: "center" });
  });
  takeaway(s, "从仿真模型到真实 ESL 代码：pcb 在 ESL 模型上复现了 −45% 的 hotspot 读收益，关闭时与原模型逐位相同。");
  footer(s, "srcfc_pcb_port_playbook.md §8；srcfc_pcb_src_impl_spec.md；srcfc_dfw_impl_guide.md §9.7；srcfc_dfw/diff_vs_soc_sim.cpp、test_srcfc_dfw.cpp");
}

// ============================================================ 16. milestones
{
  const s = pptx.addSlide();
  header(s, "阶段成果汇总", "6 个里程碑，每个都有可量化的结果", ["B"]);
  table(s, [
    ["里程碑", "完成时间", "成果", "量化结果"],
    ["dstwin（首个窗口方案）", "10-13", "按目的链路的在途窗口 + 按端口阻塞", "hotspot 读对 srcfc " + MINUS + "43.3%，下限倍数 1.84× → 1.04×；面积 1.0864"],
    ["CA model 系统研究", "10-16", "瓶颈与崩塌机理；8 场景 × 11 候选统一比较", "选出 srcfc_w12：HR1 / HR2 / HR3 " + MINUS + "24% / " + MINUS + "44% / " + MINUS + "35%"],
    ["少核修复（aw2 / psw）", "10-20", "带宽时延积分析 → 自适应窗口", "F2 单核读单 HA +40.9% → 0；psw 面积 1.30"],
    ["srcfc_pcb", "10-30", "欠拍计数 CBusy 信号 + 保持门控借池", "检测 256 → 45–73 ns；F5 " + MINUS + "26.7%；面积 1.2938 < 1.3"],
    ["ESL 移植", "11-02 — 11-07", "移植进真实 ESL 模型代码，单测 2 万次检查", "hotspot 读 " + MINUS + "45.1%；关闭时逐位相同"],
    ["srcfc_dfw", "11-11", "22 个数据流用例；写窗口；L1.5 标记；参考实现", "均匀 12 / 12 通过；写 " + MINUS + "16%；L1.5 读 " + MINUS + "15.5%；HBM 读 " + MINUS + "15.2%"],
  ], 0.5, 1.4, 12.3, [2.55, 1.45, 4.0, 4.3], { fontSize: 11.5, align: "left", hdrAlign: "left", rowH: [0.45, 0.7, 0.7, 0.7, 0.7, 0.7, 0.7] });
  takeaway(s, "从 hotspot 读 1.94× 下限到 1.02×，并逐步覆盖少核、写、小粒度、L1.5 与 HBM 延迟，适用范围持续扩大。");
  footer(s, "docs/cc_dstwin/report.md §0；研究报告第 14、17–23 页；srcfc_pcb_design.md；srcfc_pcb_port_playbook.md §8；srcfc_dfw_design.md §3");
}

// ============================================================ 17. evidence boundary & next directions
{
  const s = pptx.addSlide();
  header(s, "结论适用范围与后续方向", "明确结论的适用条件，并给出已有数据支撑的下一步技术方向", ["A", "D"]);
  card(s, 0.5, 1.35, 6.0, 3.7, "结论适用范围", null, C.navy, C.white);
  T(s, bullets([
    "结论基于周期精确级全芯片仿真；硬件开销按新增寄存器位数折算，RTL 综合面积在后续实现阶段评估",
    "部分硬件参数（core 数、HA 时钟、COC 带宽、HBM 延迟）待硬件最终确认，仅影响绝对耗时，不影响方案间相对结论",
    "评测采用 HA → 链路分块映射；真实地址交织下的参数重调列为后续工作",
    "每格 2–3 个随机种子配对比较；L1.5 关键参数已在留出种子 3–5、6–8 上复核通过",
    "L1.5 分流适用于同组相邻读命中特征一致的负载；命中 / 不命中交替的混合负载列为下一步验证",
    "dfw 扩展写与 L1.5 保护后，旧热点读口径与 pcb 相差 1.7 / 2.2 个点；已达极限的热点写 +0.2 ~ +0.5%，均经硬件评审接受",
  ]), 0.62, 1.82, 5.8, 3.2, { fontSize: 10.8, paraSpaceAfter: 4 });
  card(s, 6.85, 1.35, 6.0, 3.7, "后续技术方向（已有初步数据支撑）", null, C.teal, C.white);
  T(s, bullets([
    [["阈值随 RTT 可编程：", { bold: true }], "HBM 200 ns 下阈值 ×2 把 HBM 读从 +3.5% 拉回 " + MINUS + "0.3%"],
    [["面积压缩：", { bold: true }], "TxnID 分段省掉每笔读 1 bit（2.56 → 1.94）；前瞻 16 → 8 项（1.81，性能待测）；预分频全片共享"],
    [["真实地址交织：", { bold: true }], "重调 P / S / 写窗口 / L1.5 窗口；分块映射是前瞻需要 16 项的原因之一"],
    [["混合负载：", { bold: true }], "验证 L1.5 命中与不命中交替时标记的准确率"],
    [["RTL 与硬件确认：", { bold: true }], "3DIO 欠读计数写 CBusy、COC 源编码、16 项前瞻的单拍可实现性"],
  ]), 6.97, 1.82, 5.76, 3.2, { fontSize: 10.8, paraSpaceAfter: 5 });
  R(s, 0.5, 5.18, 12.35, 1.05, C.bg, { lineColor: C.line });
  T(s, runs([
    ["硬件侧已确认（dfw v2 据此修订）：", { bold: true, color: C.teal }],
    ["AIC / NI 可按拍计在途；未发出写数据拍数可在 NI 实现；srcfc 顶层环静态限速可去掉；L1.5 命中只能由 COC 判断；hotspot 写小幅劣化与面积可接受。", { breakLine: true }],
    ["待联调确认：", { bold: true, color: C.amber }],
    ["3DIO 欠读计数写入读 DAT 的 CBusy；COC 在命中 DAT 上写源编码；AIC 每组 1 bit 标记；16 项前瞻单拍跳选；阈值可编程；真实地址交织下重调参数。"],
  ]), 0.65, 5.24, 12.1, 0.95, { fontSize: 10.5, paraSpaceAfter: 3 });
  takeaway(s, "每份结论都注明适用条件，待确认项随交付物同步给下游，结论可审计、可复现。");
  footer(s, "研究报告第 24、25 页；srcfc_pcb_design.md §6、§8；srcfc_dfw_design.md §3.3、§5、§6、§8");
}

// ============================================================ 18. summary vs criteria
{
  const s = pptx.addSlide();
  header(s, "总结", "对照任职资格要求的自评", ["A", "B", "C", "D"]);
  table(s, [
    ["任职资格要求", "本人贡献", "关键证据"],
    [{ t: "全流程完成复杂算法系统流控的需求分析、概念研究、算法开发和验证", bold: true, color: C.navy },
      "独立完成现状梳理 → 上限 / 下限建模 → 崩塌机理 → 5 代算法 → 多层验证 → ESL 移植与实现指南",
      "4 份 setup 分析文档；自建 12+2 die CA 仿真平台；34 页研究报告；9 份设计 / 实现文档"],
    [{ t: "关键算法设计达成重要阶段成果", bold: true, color: C.navy },
      "srcfc_w12 → srcfc_pcb → srcfc_dfw 三个关键算法，逐步覆盖 hotspot、少核、写、小粒度、L1.5",
      "hotspot 读 " + MINUS + "44%（下限 1.02×）；少核 +40.9% → 0；写 " + MINUS + "16%；ESL 上 " + MINUS + "45.1%"],
    [{ t: "实现重要的多路径探索价值和试错价值", bold: true, color: C.navy },
      "11 候选 × 8 场景统一比较；约 40 个候选 / 变体完成量化比选；查明 6 个早期方案未作用于读的根因",
      "得出“按目的链路控制”的概念结论；比选结论写入实现指南，避免下游重复试错"],
    [{ t: "发现并解决难度较高的算法问题 / 提出方向并攻关阻塞问题", bold: true, color: C.navy },
      "揭示读吞吐崩塌机理；快速响应：在跨芯片瓶颈口直接感知拥塞并随返回数据带回；精准控制：按 96 条通道分别限流，保底额度 + 共享池避免振荡",
      "拥塞检测 256 → 45–73 ns（快约 4 倍），不新增连线；只抑制发往拥塞通道的读：热点读逼近下限，单核读零损耗，10 核均匀读 " + MINUS + "26.7%"],
  ], 0.5, 1.4, 12.3, [3.3, 4.6, 4.4], { fontSize: 11, align: "left", hdrAlign: "left", rowH: [0.42, 1.08, 1.08, 1.08, 1.08] });
  takeaway(s, "具备独立承担复杂片上网络流控算法从需求到交付全流程研究的能力，并能在关键阻塞点上提出方向、攻关解决。");
  footer(s, "本 deck 第 2–17 页；仓库 bufferless-ring-noc（docs/srcfc_ca_model、docs/cc_dstwin、tests/soc_sim、include/TSrcfcPcb.h）");
}

pptx.writeFile({ fileName: OUT }).then((f) => console.log("wrote " + f));
