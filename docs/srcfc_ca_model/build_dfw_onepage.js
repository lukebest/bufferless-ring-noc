// Builds docs/srcfc_ca_model/srcfc_dfw_onepage.pptx: one-slide plain-language summary of srcfc_dfw (Chinese, native shapes/charts).
// Run: cd docs/srcfc_ca_model && NODE_PATH=/home/luke/Work/noc-simulator/slides/node_modules node build_dfw_onepage.js
// All numbers are typed from the verified list in srcfc_dfw_design.md / dfw.json (no computed results on this slide).
const path = require("path");
const fs = require("fs");
const pptxgen = require("pptxgenjs");
const JSZip = require("jszip");

const FONT = "Noto Sans CJK SC";
const C = {
  navy: "1B2A41", teal: "0F7C82", amber: "E09F3E", red: "C8553D", gray: "6B7280", ink: "1F2937",
  bg: "F5F7FA", line: "D5DCE4", white: "FFFFFF",
  tealLight: "E3F2F2", amberLight: "FBF0DF", redLight: "F8E5E1", navyLight: "E8EEF5",
  amberDark: "9A6A1F",
};
const OUT = process.env.DFW_OUT || path.join(__dirname, "srcfc_dfw_onepage.pptx");

const pres = new pptxgen();
pres.layout = "LAYOUT_16x9";
pres.author = "bufferless-ring-noc";
pres.title = "源端流控 srcfc_dfw：让每个核按需取用带宽";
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
function header(label, x, y, w, extra) {
  R(x, y + 0.03, 0.05, 0.17, C.teal, C.teal, { lw: 0.25 });
  T(label, x + 0.1, y, w - 0.1, 0.23, { fontSize: 10.5, bold: true, color: C.navy, valign: "middle" });
  if (extra) T(extra, x + w - 2.3, y, 2.3, 0.23, { fontSize: 8, color: C.gray, align: "right", valign: "middle" });
}
const B = (t, o = {}) => ({ text: t, options: Object.assign({ bold: true }, o) });
const N = (t, o = {}) => ({ text: t, options: o });

// ---------------------------------------------------------------- title + takeaway
T("源端流控 srcfc_dfw：让每个核“按需取用”带宽，链路吃满又不堵", 0.35, 0.15, 9.3, 0.42, { fontSize: 19, bold: true, color: C.navy, valign: "middle" });
T([
  N("60 核共享少数跨芯片链路。新算法平均缩短任务完成时间 "), B("13.4%", { color: C.teal }),
  N("，热点场景最高 "), B("40%", { color: C.teal }), N("，且没有一个场景明显变慢。"),
], 0.35, 0.6, 9.3, 0.26, { fontSize: 11, valign: "middle" });

// ---------------------------------------------------------------- left column
const LX = 0.35, LW = 4.55;

// ---- ① open-loop study: goodput vs offered load (log x)
header("① 开环研究：超载后吞吐反而崩塌", LX, 0.95, LW);
const OX0 = LX + 0.62, OX1 = LX + LW - 0.04, OY0 = 1.21, OY1 = 2.34;
const OXMIN = Math.log10(2), OXMAX = Math.log10(6000), OYMAX = 105;
const ox = (x) => OX0 + (Math.log10(x) - OXMIN) / (OXMAX - OXMIN) * (OX1 - OX0);
const oy = (y) => OY1 - y / OYMAX * (OY1 - OY0);
R(OX0, OY0, OX1 - OX0, OY1 - OY0, C.white, C.line, { lw: 0.75 });
[10, 100, 1000].forEach((v) => {
  L(ox(v), OY0, ox(v), OY1, "EDF0F4", 0.5);
  T(v + "%", ox(v) - 0.3, OY1 + 0.01, 0.6, 0.12, { fontSize: 8, color: C.gray, align: "center", valign: "middle" });
});
[0, 50, 100].forEach((v) => {
  if (v > 0) L(OX0, oy(v), OX1, oy(v), "EDF0F4", 0.5);
  T(String(v), OX0 - 0.3, oy(v) - 0.07, 0.26, 0.14, { fontSize: 8, color: C.gray, align: "right", valign: "middle" });
});
T("注入负载（占理论容量 %，对数轴）", OX0, OY1 + 0.13, OX1 - OX0, 0.14, { align: "center", valign: "middle", color: C.gray });
T("无流控开环扫描，120 核模型，40 个负载点", OX1 - 2.53, OY1 - 0.16, 2.5, 0.14, { fontSize: 8, wrap: false, align: "right", valign: "middle", color: C.gray });
T("实际吞吐\n（占理论容量 %）", LX, OY0 - 0.04, 0.3, OY1 - OY0 + 0.08, { vert: "vert270", align: "center", valign: "middle", color: C.gray, wrap: false });

function series(pts, color, w, o = {}) {
  for (let i = 0; i + 1 < pts.length; i++) L(ox(pts[i][0]), oy(pts[i][1]), ox(pts[i + 1][0]), oy(pts[i + 1][1]), color, w, o);
}
const ideal = [];
for (let k = 0; k <= 12; k++) { const x = 2 * Math.pow(50, k / 12); ideal.push([x, x]); }
ideal.push([6000, 100]);
const S = {
  uni: [[2, 2], [5, 5], [9, 9], [19, 19], [38, 38], [75, 75], [150, 48], [300, 48], [600, 47], [1200, 42]],
  hot: [[11, 11], [21, 21], [43, 43], [85, 85], [169, 52], [338, 50], [676, 44], [1349, 42], [2700, 38], [5399, 54]],
  wr: [[2, 2], [5, 5], [9, 9], [19, 19], [38, 38], [75, 71], [150, 71], [300, 72], [600, 72], [1200, 72]],
};
series(ideal, "B8C0CC", 0.75, { dash: "sysDot" });
series(S.wr, C.gray, 1.5, { dash: "dash" });
series(S.hot, C.red, 2);
series(S.uni, C.navy, 2);
S.hot.forEach((p) => dot(ox(p[0]), oy(p[1]), 0.028, C.red, C.red, { lw: 0.25 }));
S.uni.forEach((p) => dot(ox(p[0]), oy(p[1]), 0.028, C.navy, C.navy, { lw: 0.25 }));

// legend (inside plot, top-left)
[["均匀读", C.navy, 2, "solid"], ["热点读", C.red, 2, "solid"], ["均匀写", C.gray, 1.5, "dash"], ["理想", "B8C0CC", 1, "sysDot"]].forEach((e, i) => {
  const y = OY0 + 0.07 + i * 0.14;
  L(OX0 + 0.06, y + 0.07, OX0 + 0.3, y + 0.07, e[1], e[2], { dash: e[3] });
  T(e[0], OX0 + 0.35, y, 0.5, 0.14, { valign: "middle" });
});
// annotations
T("峰值 75%", ox(75) - 0.68, oy(75) - 0.14, 0.62, 0.14, { align: "right", valign: "middle" });
T("热点峰值 85% → 跌到 38–54%", ox(85) + 0.22, oy(90) - 0.07, 1.9, 0.14, { valign: "middle" });
L(ox(600), oy(34) - 0.03, ox(600), oy(47) + 0.05, C.gray, 0.75);
T("超载后跌到 42–48%", ox(600) - 0.75, oy(34) + 0.0, 1.5, 0.14, { align: "center", valign: "middle" });

// conclusion
R(LX, 2.64, LW, 0.33, C.tealLight, C.teal, { lw: 0.75 });
T([B("结论：", { color: C.teal }), N("读请求发得越多，完成得越少（崩塌约一半），写只会饱和不会崩塌 → 必须在源端把注入量控制在峰值附近，并按拥塞动态调节。")],
  LX + 0.06, 2.64, LW - 0.12, 0.33, { valign: "middle" });

// ---- ② scheme: before / after pictures
header("② 方案：每个核按需取用", LX, 3.01, LW);

function cores(ox_, oy_, withBar) {
  for (let r = 0; r < 2; r++) for (let c = 0; c < 3; c++) {
    const x = ox_ + c * 0.47, y = oy_ + r * 0.19;
    R(x, y, 0.42, 0.17, C.navyLight, C.navy, { round: 0.04, lw: 0.75 });
    if (withBar) {
      T("核", x + 0.02, y, 0.2, 0.17, { align: "center", valign: "middle", color: C.navy });
      R(x + 0.25, y + 0.055, 0.12, 0.06, C.teal, C.teal, { lw: 0.25 });
    } else {
      T("核", x, y, 0.42, 0.17, { align: "center", valign: "middle", color: C.navy });
    }
  }
}
function pill(txt, x, y, w, fill) {
  R(x, y, w, 0.17, fill, fill, { round: 0.06, lw: 0.25 });
  T(txt, x, y, w, 0.17, { bold: true, color: C.white, align: "center", valign: "middle" });
}

// panel 1: no control
const P1y = 3.26, P1h = 0.67;
R(LX, P1y, LW, P1h, C.bg, C.line, { round: 0.05 });
pill("不加控制", LX + 0.08, P1y + 0.03, 0.85, C.red);
T("实测：离理论最快还差 1.3×，热点时 1.7×", LX + 1.0, P1y + 0.03, LW - 1.08, 0.17, { bold: true, color: C.red, align: "right", valign: "middle" });
cores(LX + 0.1, P1y + 0.24, false);
[0.29, 0.36, 0.48, 0.55].forEach((dy) => L(LX + 1.5, P1y + dy, LX + 1.82, P1y + 0.44, C.gray, 1, { arrow: true }));
for (let r = 0; r < 2; r++) for (let c = 0; c < 4; c++) R(LX + 1.84 + c * 0.095, P1y + 0.35 + r * 0.095, 0.08, 0.08, C.red, C.red, { lw: 0.25 });
T("排队堆积 → 反而更慢", LX + 1.88, P1y + 0.21, 1.7, 0.14, { bold: true, color: C.red, valign: "middle" });
R(LX + 2.25, P1y + 0.39, 0.7, 0.1, C.line, C.gray, { lw: 0.75 });
T("跨芯片链路", LX + 2.1, P1y + 0.51, 1.0, 0.14, { align: "center", valign: "middle" });
L(LX + 2.95, P1y + 0.44, LX + 3.62, P1y + 0.44, C.gray, 1, { arrow: true });
R(LX + 3.65, P1y + 0.27, 0.8, 0.34, C.navyLight, C.navy, { lw: 1 });
T("内存/缓存", LX + 3.65, P1y + 0.27, 0.8, 0.34, { bold: true, color: C.navy, align: "center", valign: "middle" });

// panel 2: srcfc_dfw
const P2y = 3.96, P2h = 0.8;
R(LX, P2y, LW, P2h, C.tealLight, C.teal, { round: 0.05, lw: 0.75 });
pill("srcfc_dfw", LX + 0.08, P2y + 0.03, 0.85, C.teal);
T("离理论最快只差 1.12×，热点时 1.03×", LX + 1.0, P2y + 0.03, LW - 1.08, 0.17, { bold: true, color: C.teal, align: "right", valign: "middle" });
R(LX + 0.1, P2y + 0.22, 1.37, 0.15, C.white, C.teal, { dash: "dash", lw: 1 });
T("公共额度池", LX + 0.1, P2y + 0.22, 1.37, 0.15, { bold: true, color: C.teal, align: "center", valign: "middle" });
cores(LX + 0.1, P2y + 0.4, true);
[0.49, 0.67].forEach((dy) => L(LX + 1.5, P2y + dy, LX + 2.2, P2y + 0.59, C.teal, 1.25, { arrow: true }));
R(LX + 2.25, P2y + 0.54, 0.7, 0.1, C.white, C.gray, { lw: 0.75 });
[2.33, 2.58, 3.1, 3.35].forEach((x) => R(LX + x, P2y + 0.55, 0.08, 0.08, C.teal, C.teal, { lw: 0.25 }));
T("跨芯片链路", LX + 2.1, P2y + 0.65, 1.0, 0.13, { align: "center", valign: "middle" });
L(LX + 2.95, P2y + 0.59, LX + 3.62, P2y + 0.59, C.teal, 1.25, { arrow: true });
R(LX + 3.65, P2y + 0.44, 0.8, 0.3, C.navyLight, C.navy, { lw: 1 });
T("内存/缓存", LX + 3.65, P2y + 0.44, 0.8, 0.3, { bold: true, color: C.navy, align: "center", valign: "middle" });
// return signal (dashed amber): pipe -> pool
L(LX + 2.6, P2y + 0.54, LX + 2.6, P2y + 0.295, C.amber, 1.25, { dash: "dash" });
L(LX + 2.6, P2y + 0.295, LX + 1.47, P2y + 0.295, C.amber, 1.25, { dash: "dash", arrow: true });
T("链路忙 → 捎带信号，暂停借用", LX + 2.68, P2y + 0.22, 1.85, 0.15, { bold: true, color: C.amberDark, valign: "middle" });

// ---------------------------------------------------------------- right column
const RX = 5.1, RW = 4.55;
header("③ 收益：任务完成时间缩短（越长越好）", RX, 0.95, RW);
const cats = ["全部 22 场景（几何平均）", "均匀访问", "热点访问", "写密集", "近端缓存读"];
const chartData = [
  { name: "现有方案 srcfc", labels: cats, values: [-1.2, -2.3, 0.1, -6.5, 0.7] },
  { name: "上一版 pcb", labels: cats, values: [8.7, 0.5, 17.7, -6.5, 2.5] },
  { name: "新算法 dfw", labels: cats, values: [13.4, 9.0, 18.4, 16.3, 15.5] },
];
s.addChart(pres.charts.BAR, chartData, {
  x: RX, y: 1.2, w: RW, h: 1.8, barDir: "bar", barGrouping: "clustered", barGapWidthPct: 35,
  chartColors: ["B8C0CC", "6B7280", C.teal],
  catAxisOrientation: "maxMin", catAxisLabelPos: "low", catAxisLabelFontFace: FONT, catAxisLabelFontSize: 8, catAxisLabelColor: C.ink,
  valAxisMinVal: -10, valAxisMaxVal: 25, valAxisMajorUnit: 5, valAxisLabelFontFace: FONT, valAxisLabelFontSize: 8, valAxisLabelColor: C.gray,
  valAxisLabelFormatCode: "0\"%\"", valAxisLabelPos: "low",
  valGridLine: { color: "E5E9EF", size: 0.5 }, catGridLine: { style: "none" },
  catAxisLineShow: true, valAxisLineShow: false,
  showLegend: true, legendPos: "t", legendFontFace: FONT, legendFontSize: 8.5, legendColor: C.ink,
  showValue: false, dataLabelFontFace: FONT, dataLabelFontSize: 8, dataLabelColor: C.teal, dataLabelFormatCode: "+0.0;-0.0", dataLabelPosition: "outEnd",
});
T([N("最差场景："), B("dfw 慢 0.6%", { color: C.teal }), N(" · pcb 慢 7.5% · srcfc 慢 8.8%")], RX, 3.01, RW, 0.17, { align: "center", valign: "middle" });

// ---- Pareto scatter
header("④ 性能–面积取舍（Pareto 最优前沿）", RX, 3.25, RW, "纵轴：提速 %，越高越好");
const PX0 = RX + 0.35, PX1 = 9.6, PY0 = 3.55, PY1 = 4.5;
const XMIN = 0.85, XMAX = 2.75, YMIN = -3, YMAX = 19;
const px = (x) => PX0 + (x - XMIN) / (XMAX - XMIN) * (PX1 - PX0);
const py = (y) => PY0 + (YMAX - y) / (YMAX - YMIN) * (PY1 - PY0);
R(PX0, PY0, PX1 - PX0, PY1 - PY0, C.white, C.line, { lw: 0.75 });
[1.0, 1.5, 2.0, 2.5].forEach((v) => {
  L(px(v), PY0, px(v), PY1, "EDF0F4", 0.5);
  T(v.toFixed(1), px(v) - 0.2, PY1 + 0.01, 0.4, 0.13, { fontSize: 8, color: C.gray, align: "center" });
});
[5, 10, 15].forEach((v) => L(PX0, py(v), PX1, py(v), "EDF0F4", 0.5));
[0, 5, 10, 15].forEach((v) => T(String(v), PX0 - 0.3, py(v) - 0.07, 0.26, 0.14, { fontSize: 8, color: C.gray, align: "right", valign: "middle" }));
L(PX0, py(0), PX1, py(0), C.gray, 0.75, { dash: "dash" });
T("硬件代价（状态位相对面积，越靠右越大）→", PX0, PY1 + 0.14, PX1 - PX0, 0.13, { fontSize: 8, color: C.gray, align: "center" });

const Q = { off: [1.0, 0], srcfc: [1.06, -1.2], pcb: [1.29, 8.7], lite: [1.94, 13.4], dfw: [2.56, 13.4] };
const FL = 2;
L(px(Q.off[0]), py(Q.off[1]), px(Q.pcb[0]), py(Q.pcb[1]), C.teal, FL);
L(px(Q.pcb[0]), py(Q.pcb[1]), px(Q.lite[0]), py(Q.lite[1]), C.teal, FL);
L(px(Q.lite[0]), py(Q.lite[1]), px(Q.dfw[0]), py(Q.dfw[1]), C.teal, 1, { dash: "dash" });
dot(px(Q.off[0]), py(Q.off[1]), 0.045, C.gray, C.gray);
dot(px(Q.srcfc[0]), py(Q.srcfc[1]), 0.045, C.white, C.gray, { lw: 1.25 });
dot(px(Q.pcb[0]), py(Q.pcb[1]), 0.055, C.gray, C.gray);
dot(px(Q.lite[0]), py(Q.lite[1]), 0.065, C.white, C.teal, { lw: 1.5, dash: "dash" });
dot(px(Q.dfw[0]), py(Q.dfw[1]), 0.09, C.teal, C.teal);
const lbl = (t, x, y, w, al, o = {}) => T(t, x, y, w, 0.14, Object.assign({ align: al, valign: "middle" }, o));
lbl("不控制", px(Q.off[0]) - 0.55, py(Q.off[1]) - 0.17, 0.6, "right");
lbl("srcfc 反而变慢", px(Q.srcfc[0]) + 0.08, py(Q.srcfc[1]) + 0.0, 1.0, "left");
lbl("pcb 上一版 +8.7%", px(Q.pcb[0]) + 0.08, py(Q.pcb[1]) + 0.02, 1.2, "left");
lbl("精简版（待硬件确认）", px(Q.lite[0]) - 0.9, py(Q.lite[1]) - 0.22, 1.8, "center", { bold: true, color: C.teal });
lbl("dfw +13.4%", PX1 - 0.95, py(Q.dfw[1]) - 0.22, 0.95, "right", { bold: true, color: C.teal });
T("每一档硬件代价下，没有更快的方案：算法在前沿上", 7.85, py(9), PX1 - 7.85, 0.34, { bold: true, color: C.teal });

// ---------------------------------------------------------------- bottom band: research method
const BY = 4.82;
header("⑤ 研究方法", 0.35, BY, 1.2);
const steps = [
  ["开环找崩塌点", "扫 40 个负载点找崩塌；理论下限定位 5 类瓶颈"],
  ["设计与否证", "30+ 候选方案实测，保留有效、淘汰无效"],
  ["严格验证", "多随机种子配对 + 未参与调参的种子复核"],
  ["可落地", "关闭新功能时与原模型结果逐位一致，硬件已确认 5 项"],
];
const SX0 = 1.65, SW = 2.1, SSTEP = (9.65 - SW - SX0) / 3;
steps.forEach((st, i) => {
  const x = SX0 + i * SSTEP;
  s.addShape(pres.shapes.CHEVRON, { x, y: BY, w: SW, h: 0.26, fill: { color: C.tealLight }, line: { color: C.teal, width: 0.75 } });
  T(st[0], x + 0.15, BY, SW - 0.3, 0.26, { bold: true, color: C.teal, align: "center", valign: "middle" });
  T(st[1], x + 0.1, BY + 0.29, SSTEP - 0.1, 0.3, { color: C.ink });
});

// ---------------------------------------------------------------- footer
T("周期级仿真结果，尚无 RTL；面积按新增寄存器位估算。详见 srcfc_dfw_design.md", 0.35, 5.43, 9.3, 0.13, { fontSize: 8, color: C.gray, valign: "middle" });

// ---------------------------------------------------------------- speaker notes
s.addNotes([
  "【开环研究】开环就是不管网络能吃下多少，都按固定速率注入请求（无流控）。我们在 120 核模型上扫了 40 个负载点：均匀读的吞吐在占理论容量 75% 处达到峰值，之后不是持平而是崩塌，超载后只剩约 42% 到 48%；热点读峰值 85%，之后跌到 38% 到 54%；均匀写饱和在约 71% 到 72%，没有崩塌。结论：读请求发得越多，完成得越少，所以必须在源端做闭环节流，把注入量控制在峰值附近并按拥塞动态调节。右侧的闭环方案对比使用 60 核、22 个场景的模型。",
  "【方案】不加控制时，大家同时发请求，链路前面排起长队，反而更慢；实测离理论最快还差 1.3 倍，热点场景差 1.7 倍。dfw 方案的核心机制有三点：按数据量记账（64 字节和 512 字节用同一把尺子，旧方法按个数计，小请求时反而慢 66% 到 154%）；每个核有一小份私有额度，另有公共额度池可借，链路把拥塞程度捎带写在返回的数据里，链路一忙就暂停借用，不需要额外信号线；读、写、近端缓存读分开跟踪，写也受保护，近端命中由缓存自己打标记。",
  "【收益】22 个场景几何平均缩短任务完成时间 13.4%，热点最高约 40%；最差场景只慢 0.6%，上一版 pcb 慢 7.5%，现有方案 srcfc 慢 8.8%。",
  "【Pareto】横轴是硬件代价（新增状态位相对面积），纵轴是提速。不控制为原点；srcfc 反而变慢；pcb 面积 1.29、提速 8.7%；dfw 面积 2.56、提速 13.4%。精简版用事务号分段，省掉每笔读 1 bit 的状态，面积从 2.56 降到 1.94，性能不变，待硬件确认。每一档代价下都没有更快的方案，说明算法在最优前沿上。",
  "【证据边界】周期级仿真，尚无 RTL；面积按新增寄存器位估算；个别热点写场景有 0.2% 到 0.6% 的小幅退步，已确认可接受。",
].join("\n\n"));

// ---------------------------------------------------------------- write + patch chart so only the dfw series carries data labels
async function patchChart(file) {
  const zip = await JSZip.loadAsync(fs.readFileSync(file));
  const name = Object.keys(zip.files).find((n) => /^ppt\/charts\/chart\d+\.xml$/.test(n));
  let xml = await zip.file(name).async("string");
  const sers = xml.split("<c:ser>");
  const dl = (show) => `<c:dLbls><c:numFmt formatCode="+0.0;-0.0" sourceLinked="0"/><c:spPr><a:noFill/><a:ln><a:noFill/></a:ln></c:spPr>` +
    `<c:txPr><a:bodyPr/><a:lstStyle/><a:p><a:pPr><a:defRPr sz="800" b="1"><a:solidFill><a:srgbClr val="${C.teal}"/></a:solidFill><a:latin typeface="${FONT}"/><a:ea typeface="${FONT}"/></a:defRPr></a:pPr><a:endParaRPr lang="en-US"/></a:p></c:txPr>` +
    `<c:dLblPos val="outEnd"/><c:showLegendKey val="0"/><c:showVal val="${show}"/><c:showCatName val="0"/><c:showSerName val="0"/><c:showPercent val="0"/><c:showBubbleSize val="0"/></c:dLbls>`;
  for (let i = 1; i < sers.length; i++) {
    sers[i] = sers[i].replace(/<c:dLbls>[\s\S]*?<\/c:dLbls>/, "");
    if (i === sers.length - 1) sers[i] = sers[i].replace(/<c:cat>/, dl(1) + "<c:cat>");
  }
  xml = sers.join("<c:ser>");
  zip.file(name, xml);
  fs.writeFileSync(file, await zip.generateAsync({ type: "nodebuffer", compression: "DEFLATE" }));
}
pres.writeFile({ fileName: OUT }).then(() => patchChart(OUT)).then(() => console.log("wrote " + OUT));
