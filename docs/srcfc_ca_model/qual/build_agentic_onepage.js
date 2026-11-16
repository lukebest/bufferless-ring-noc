// Builds qual/agentic_算法研究流程.pptx: one-slide (Chinese, native shapes) on the agentic algorithm-research workflow + suggestions + outlook.
// Run: cd docs/srcfc_ca_model/qual && NODE_PATH=/home/luke/Work/noc-simulator/slides/node_modules node build_agentic_onepage.js
// Style/helpers reused from ../build_dfw_onepage.js. All numbers are typed from the user's verified project results.
const path = require("path");
const pptxgen = require("pptxgenjs");

const FONT = "Noto Sans CJK SC";
const C = {
  navy: "1B2A41", teal: "0F7C82", amber: "E09F3E", red: "C8553D", gray: "6B7280", ink: "1F2937",
  bg: "F5F7FA", line: "D5DCE4", white: "FFFFFF",
  tealLight: "E3F2F2", amberLight: "FBF0DF", redLight: "F8E5E1", navyLight: "E8EEF5",
  amberDark: "9A6A1F",
};
const OUT = process.env.AGENTIC_OUT || path.join(__dirname, "agentic_算法研究流程.pptx");

const pres = new pptxgen();
pres.layout = "LAYOUT_16x9";
pres.author = "bufferless-ring-noc";
pres.title = "Agentic 算法研究：人定问题与标尺，智能体并行探索，独立验证闭环";
const s = pres.addSlide();
s.background = { color: C.white };

// ---------------------------------------------------------------- helpers
function T(t, x, y, w, h, o = {}) {
  s.addText(t, Object.assign({ x, y, w, h, margin: 0, fontFace: FONT, fontSize: 9, color: C.ink, valign: "top" }, o));
}
function R(x, y, w, h, fill, line, o = {}) {
  s.addShape(o.round ? pres.shapes.ROUNDED_RECTANGLE : pres.shapes.RECTANGLE, Object.assign({
    x, y, w, h, fill: { color: fill }, line: { color: line, width: o.lw || 0.75, dashType: o.dash || "solid" },
  }, o.round ? { rectRadius: o.round } : {}));
}
function L(x1, y1, x2, y2, color, width = 1, o = {}) {
  s.addShape(pres.shapes.LINE, {
    x: Math.min(x1, x2), y: Math.min(y1, y2), w: Math.abs(x2 - x1), h: Math.abs(y2 - y1),
    flipH: x2 < x1, flipV: y2 < y1,
    line: Object.assign({ color, width, dashType: o.dash || "solid" }, o.arrow ? { endArrowType: "triangle" } : {}),
  });
}
function dot(cx, cy, r, fill, line, o = {}) {
  s.addShape(pres.shapes.OVAL, {
    x: cx - r, y: cy - r, w: 2 * r, h: 2 * r,
    fill: { color: fill }, line: { color: line, width: o.lw || 1, dashType: o.dash || "solid" },
  });
}
function header(label, x, y, w) {
  R(x, y + 0.03, 0.05, 0.17, C.teal, C.teal, { lw: 0.25 });
  T(label, x + 0.1, y, w - 0.1, 0.23, { fontSize: 10.5, bold: true, color: C.navy, valign: "middle" });
}
const B = (t, o = {}) => ({ text: t, options: Object.assign({ bold: true }, o) });
const N = (t, o = {}) => ({ text: t, options: o });

// ---------------------------------------------------------------- title + takeaway
T("Agentic 算法研究：人定问题与标尺，智能体并行探索，独立验证闭环", 0.35, 0.15, 9.3, 0.42, { fontSize: 19, bold: true, color: C.navy, valign: "middle" });
T("把研究者从写代码、跑实验中解放出来，把精力放在定义问题、设计标尺和判断取舍上；速度来自并行，可信来自独立验证。",
  0.35, 0.6, 9.3, 0.26, { fontSize: 10.5, valign: "middle" });

// ---------------------------------------------------------------- left column: workflow
const LX = 0.35, LW = 5.5;
header("① 研究流程", LX, 0.93, 1.3);

// role legend (header line, right-aligned)
const ROLE = {
  res: { name: "研究者", color: C.navy, light: C.navyLight, txt: C.white, num: C.navy },
  plan: { name: "规划智能体", color: C.teal, light: C.tealLight, txt: C.white, num: C.teal },
  exec: { name: "执行智能体群", color: C.amber, light: C.amberLight, txt: C.ink, num: C.amberDark },
  ver: { name: "验证", color: C.red, light: C.redLight, txt: C.white, num: C.red },
};
{
  const items = [["res", 0.5], ["plan", 0.8], ["exec", 0.95], ["ver", 0.4]];
  let x = LX + LW - items.reduce((a, b) => a + b[1] + 0.17, 0);
  items.forEach(([k, w]) => {
    R(x, 0.99, 0.1, 0.1, ROLE[k].color, ROLE[k].color, { round: 0.02, lw: 0.25 });
    T(ROLE[k].name, x + 0.14, 0.96, w, 0.16, { fontSize: 8, color: C.gray, valign: "middle", wrap: false });
    x += w + 0.17;
  });
}

function flag(x, y) {
  // little pennant: pole + amber triangle
  L(x, y, x, y + 0.11, C.navy, 0.75);
  s.addShape(pres.shapes.ISOSCELES_TRIANGLE, { x: x, y: y + 0.005, w: 0.05, h: 0.07, rotate: 90, fill: { color: C.amber }, line: { color: C.amber, width: 0.25 } });
}
const BH = 0.9;
function stage(n, x, y, w, role, title, desc, human) {
  const r = ROLE[role];
  R(x, y, w, BH, r.light, r.color, { round: 0.06, lw: 1.25 });
  R(x + 0.04, y + 0.04, w - 0.08, 0.17, r.color, r.color, { round: 0.04, lw: 0.25 });
  dot(x + 0.135, y + 0.125, 0.07, C.white, C.white, { lw: 0.25 });
  T(String(n), x + 0.065, y + 0.055, 0.14, 0.14, { fontSize: 8, bold: true, color: r.num, align: "center", valign: "middle" });
  T(r.name, x + 0.25, y + 0.04, 0.9, 0.17, { fontSize: 8, bold: true, color: r.txt, valign: "middle", wrap: false });
  if (human) {
    const px = x + w - 0.04 - 0.66;
    R(px - 0.03, y + 0.06, 0.66, 0.13, C.white, C.white, { round: 0.06, lw: 0.25 });
    flag(px + 0.04, y + 0.075);
    T("人工确认", px + 0.12, y + 0.06, 0.5, 0.13, { fontSize: 8, bold: true, color: C.navy, valign: "middle", wrap: false });
  }
  T(title, x + 0.07, y + 0.24, w - 0.14, 0.17, { fontSize: 9.5, bold: true, color: C.ink, valign: "middle" });
  T(desc, x + 0.07, y + 0.41, w - 0.14, 0.47, { fontSize: 9, color: C.ink });
}

const SW = 1.65, GAP = 0.275;
const X1 = LX, X2 = LX + SW + GAP, X3 = LX + 2 * (SW + GAP);
const Y1 = 1.2, Y2 = 2.65;

// stage 3: stacked ghost boxes to suggest parallel agents
const S3W = 1.55;
R(X3 + 0.1, Y1 + 0.1, S3W, BH, C.amberLight, C.amber, { round: 0.06, lw: 1 });
R(X3 + 0.05, Y1 + 0.05, S3W, BH, C.amberLight, C.amber, { round: 0.06, lw: 1 });

stage(1, X1, Y1, SW, "res", "问题与标尺", "理论下界、验收判据、面积代理；规则在看数据前固定", true);
stage(2, X2, Y1, SW, "plan", "规划与拆解", "提出假设、设计实验矩阵、给每个执行者写任务书");
stage(3, X3, Y1, S3W, "exec", "并行执行", "实现候选、跑周期级仿真批次、生成图表与文档");
stage(4, X3, Y2, SW, "exec", "工具链", "C++ 周期级模型\n求解器 · 结构化 JSON");
stage(5, X2, Y2, SW, "ver", "独立验证关口", "关键数字从原始数据复算、留出种子、逐位回归、不变量、渲染检查");
stage(6, X1, Y2, SW, "res", "取舍与沉淀", "保留 / 否证，记录证据边界与被否原因", true);

// forward arrows (clockwise)
const ym1 = Y1 + BH / 2, ym2 = Y2 + BH / 2;
L(X1 + SW + 0.02, ym1, X2 - 0.02, ym1, C.navy, 1.5, { arrow: true });
L(X2 + SW + 0.02, ym1, X3 - 0.02, ym1, C.navy, 1.5, { arrow: true });
L(X3 + S3W / 2 + 0.05, Y1 + BH + 0.1, X3 + S3W / 2 + 0.05, Y2 - 0.02, C.navy, 1.5, { arrow: true });
L(X3 - 0.02, ym2, X2 + SW + 0.02, ym2, C.navy, 1.5, { arrow: true });
L(X2 - 0.02, ym2, X1 + SW + 0.02, ym2, C.navy, 1.5, { arrow: true });

// return arrow: stage 6 top -> up -> right -> up into stage 2 bottom
const RY = 2.5;
const rx6 = X1 + SW / 2, rx2 = X2 + SW / 2;
L(rx6, Y2, rx6, RY, C.amber, 1.75);
L(rx6, RY, rx2, RY, C.amber, 1.75);
L(rx2, RY, rx2, Y1 + BH + 0.02, C.amber, 1.75, { arrow: true });
T("否证与发现写回知识库，驱动下一轮假设", LX, 2.26, rx2 - LX - 0.08, 0.2, { bold: true, color: C.amberDark, align: "right", valign: "middle" });

// knowledge base (slim box under the loop, dashed links to stages 6 and 2)
const KY = 3.7, KH = 0.24;
R(LX, KY, LW, KH, C.white, C.amber, { round: 0.05, lw: 1.25, dash: "dash" });
T([B("知识库：", { color: C.amberDark }), N("设计文档 · results/*.json · 持久记忆")], LX, KY, LW, KH, { align: "center", valign: "middle" });
L(rx6, Y2 + BH + 0.01, rx6, KY - 0.01, C.amber, 1.25, { dash: "dash", arrow: true });
T("写入", rx6 + 0.06, Y2 + BH + 0.01, 0.4, 0.14, { fontSize: 8, color: C.amberDark, valign: "middle" });
L(rx2, KY - 0.01, rx2, Y2 + BH + 0.01, C.amber, 1.25, { dash: "dash", arrow: true });
T("读取", rx2 + 0.06, Y2 + BH + 0.01, 0.4, 0.14, { fontSize: 8, color: C.amberDark, valign: "middle" });

// ---- practice evidence
header("实践证据", LX, 4.02, 1.3);
const tiles = [
  ["30+", "候选配置实测否证（源端流控 dfw）", C.red],
  ["15/15", "新开关关闭时与原模型逐位一致", C.teal],
  ["7,569 万", "逐拍差分检查全部通过", C.teal],
  ["63", "种方案同标尺比选\n4 套平台交叉验证", C.teal],
];
const TW = (LW - 3 * 0.1) / 4, TY = 4.28, TH = 0.62;
tiles.forEach((t, i) => {
  const x = LX + i * (TW + 0.1);
  R(x, TY, TW, TH, C.bg, C.line, { round: 0.05 });
  T(t[0], x + 0.07, TY + 0.03, TW - 0.14, 0.22, { fontSize: 14, bold: true, color: t[2], valign: "middle" });
  T(t[1], x + 0.07, TY + 0.25, TW - 0.12, 0.36, { fontSize: 9, color: C.ink });
});
R(LX, 4.96, LW, 0.4, C.redLight, C.red, { round: 0.04 });
T([B("验证关口拦截实例  ", { color: C.red }),
  N("4-reticle 方案初报 240 拍，复算 JSON 发现需 40 flit 边界 FIFO（预算 5）→ 改用预算内 260 拍；面积位宽少算 20 bit/核 → 改正")],
  LX + 0.08, 4.96, LW - 0.16, 0.4, { valign: "middle" });

// ---------------------------------------------------------------- column divider
L(5.99, 0.97, 5.99, 5.3, C.line, 0.75);

// ---------------------------------------------------------------- right column
const RX = 6.12, RW = 3.53;
header("② 对算法研究的建议", RX, 0.93, RW);
const sugg = [
  ["标尺先于数据", "先推下界与判据再搜索，避免“优化指标而非问题”"],
  ["执行与验证分离", "产出者不评判自己；关键数字从原始数据独立复算"],
  ["否证也是产出", "保留被否方案与实测原因，形成可检索的负结果库"],
  ["一切可复现", "脚本 + 结构化数据 + 构建哈希，结论一键重跑"],
  ["人把关问题与取舍", "可实现性、证据边界、最终选型由研究者拍板"],
];
const SP = 0.385;
sugg.forEach((e, i) => {
  const y = 1.2 + i * SP;
  dot(RX + 0.1, y + 0.1, 0.1, C.teal, C.teal, { lw: 0.25 });
  T(String(i + 1), RX, y, 0.2, 0.2, { fontSize: 9, bold: true, color: C.white, align: "center", valign: "middle" });
  T(e[0], RX + 0.26, y, RW - 0.26, 0.19, { fontSize: 9.5, bold: true, color: C.navy, valign: "middle" });
  T(e[1], RX + 0.26, y + 0.19, RW - 0.26, 0.17, { color: C.gray, valign: "middle" });
});

header("③ 展望", RX, 3.17, RW);
const outlook = [
  ["研究者角色转变", "从“写代码、跑实验”转向“定义问题与评价体系”"],
  ["自动化设计空间探索", "智能体 + 仿真 + 求解器闭环，候选覆盖从数十到数百"],
  ["从抽样到证明", "接入形式化验证，无死锁、保序等红线由机器证明"],
  ["算法–硬件协同", "面积/时序代理直连 RTL 与综合，缩短算法到硅的周期"],
];
outlook.forEach((e, i) => {
  const y = 3.45 + i * SP;
  s.addShape(pres.shapes.CHEVRON, { x: RX + 0.02, y: y + 0.03, w: 0.14, h: 0.14, fill: { color: C.amber }, line: { color: C.amber, width: 0.25 } });
  T(e[0], RX + 0.26, y, RW - 0.26, 0.19, { fontSize: 9.5, bold: true, color: C.navy, valign: "middle" });
  T(e[1], RX + 0.26, y + 0.19, RW - 0.26, 0.17, { color: C.gray, valign: "middle" });
});

R(RX, 4.96, RW, 0.4, C.amberLight, C.amber, { round: 0.04, lw: 1 });
T([B("风险与对策：", { color: C.amberDark }), N("幻觉数字 → 独立复算；种子过拟合 → 留出集；算力成本 → 强模型只做规划与验证，执行交给轻量模型")],
  RX + 0.07, 4.96, RW - 0.14, 0.4, { valign: "middle" });

// ---------------------------------------------------------------- footer
T("实践来源：堆叠 NoC 源端流控（srcfc_pcb / srcfc_dfw）、众核 NoC 通信算法（集合通信 / 容错路由 / Request-Grant）", 0.35, 5.42, 9.3, 0.13, { fontSize: 8, color: C.gray, valign: "middle" });

// ---------------------------------------------------------------- speaker notes
s.addNotes([
  "【流程】整个研究是一个闭环。第一步由研究者定义问题与标尺：理论下界、验收判据和面积代理，规则在看数据之前固定，避免事后挑指标。第二步规划智能体提出假设、设计实验矩阵，并给每个执行者写清楚的任务书。第三步一批执行智能体并行实现候选、跑周期级仿真、生成图表和文档，依托 C++ 模型、求解器和结构化 JSON 工具链。第四步是独立验证关口，关键数字从原始数据复算，使用留出种子、逐位回归、不变量和渲染检查。最后研究者决定保留还是否证，并把证据边界与被否原因写回知识库，驱动下一轮假设。",
  "【为什么执行与验证分离】产出结果的智能体容易对自己的数字过于乐观，所以验证必须独立复算。实例：4-reticle 方案初报 240 拍，复算 JSON 发现需要 40 flit 的边界 FIFO，而预算只有 5，于是改用预算内的 260 拍；另有面积位宽每核少算 20 bit，也被拦下改正。实践证据包括：30 多个候选配置被实测否证，15/15 开关关闭时与原模型逐位一致，7569 万拍差分检查全部通过，63 种方案在同一标尺下比选。",
  "【建议与展望】建议五条：标尺先于数据；执行与验证分离；否证也是产出；一切可复现；人把关问题与取舍。展望：研究者从写代码转向定义问题与评价体系，设计空间探索自动化，从抽样走向形式化证明，算法与硬件协同缩短到硅的周期。风险方面，幻觉数字靠独立复算，种子过拟合靠留出集，算力成本靠强模型只做规划与验证。",
].join("\n\n"));

pres.writeFile({ fileName: OUT }).then(() => console.log("wrote " + OUT));
