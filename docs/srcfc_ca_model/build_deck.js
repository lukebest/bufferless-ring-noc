// Builds docs/srcfc_ca_model/源端流控_CA_model_研究.pptx from figs/ and data.json.
const fs = require("fs");
const path = require("path");
const pptxgen = require("pptxgenjs");

const HERE = __dirname;
const FIGS = path.join(HERE, "figs");
const DATA = JSON.parse(fs.readFileSync(path.join(HERE, "data.json"), "utf8"));
const SCOPE_PATH = path.join(HERE, "scope_raw.json");
const SCOPE = fs.existsSync(SCOPE_PATH) ? JSON.parse(fs.readFileSync(SCOPE_PATH, "utf8")) : null;

function readOptional(name) {
  const p = path.join(HERE, name);
  if (!fs.existsSync(p)) return { ok: false, data: null };
  try {
    const data = JSON.parse(fs.readFileSync(p, "utf8"));
    if (!data || typeof data !== "object" || data.complete !== true) return { ok: false, data };
    return { ok: true, data };
  } catch (e) {
    return { ok: false, data: null };
  }
}
const SUBRR = readOptional("subrr_raw.json");
const ETAG_SCOPE = readOptional("etag_scope_raw.json");
const ETAG_SCOPE_SLIDE = ETAG_SCOPE.ok && Array.isArray(ETAG_SCOPE.data.rows) && ETAG_SCOPE.data.rows.some((r) => r && r.label);
// Slides 1–24 keep their numbers (old slide 13 is replaced in place). etag_fc starts at 25.
const P = { cap: 5, little: 10, subrr: 13, ageUarch: 20, defUarch: 22, etag: 25 };
P.area = ETAG_SCOPE_SLIDE ? 27 : 26;
P.itagScope = P.area + 1;

const FONT = "Noto Sans CJK SC";
const C = {
  navy: "1B2A41", teal: "0F7C82", amber: "E09F3E", red: "C8553D", purple: "8E44AD",
  gray: "6B7280", ink: "1F2937", bg: "F5F7FA", line: "D5DCE4", white: "FFFFFF",
  tealLight: "E3F2F2", amberLight: "FBF0DF", redLight: "F8E5E1", navyLight: "E8EEF5",
  purpleLight: "F1E6F6",
};

const pres = new pptxgen();
pres.layout = "LAYOUT_16x9";
pres.author = "bufferless-ring-noc";
pres.title = "12 top + 2 bottom 源端流控 CA model 研究";

let pageNo = 0;

function pngSize(file) {
  const b = fs.readFileSync(file);
  return { w: b.readUInt32BE(16), h: b.readUInt32BE(20) };
}

function img(slide, name, x, y, w, h, align = "center", valign = "top") {
  const file = path.join(FIGS, name);
  const s = pngSize(file);
  const r = s.w / s.h;
  let iw = w, ih = w / r;
  if (ih > h) { ih = h; iw = h * r; }
  let ix = x;
  if (align === "center") ix = x + (w - iw) / 2;
  if (align === "right") ix = x + w - iw;
  const iy = valign === "middle" ? y + (h - ih) / 2 : y;
  slide.addImage({ path: file, x: ix, y: iy, w: iw, h: ih });
  return { x: ix, y: iy, w: iw, h: ih };
}

function textWidth(str, pt) {
  let w = 0;
  for (const ch of str) w += /[\u2E80-\uFFFF]/.test(ch) ? pt : pt * 0.58;
  return w / 72;
}

function base(section, title, source) {
  const s = pres.addSlide();
  pageNo += 1;
  s.background = { color: C.bg };
  if (section) {
    const pw = 0.3 + textWidth(section, 9);
    s.addShape(pres.shapes.ROUNDED_RECTANGLE, {
      x: 0.45, y: 0.22, w: pw, h: 0.26,
      fill: { color: C.teal }, line: { color: C.teal }, rectRadius: 0.06,
    });
    s.addText(section, {
      x: 0.45, y: 0.22, w: pw, h: 0.26, margin: 0,
      fontFace: FONT, fontSize: 9, color: C.white, bold: true, align: "center", valign: "middle",
    });
  }
  s.addText(title, {
    x: 0.45, y: 0.5, w: 9.1, h: 0.55, margin: 0,
    fontFace: FONT, fontSize: 21, bold: true, color: C.navy, valign: "middle",
  });
  s.addText(String(pageNo), {
    x: 9.1, y: 5.28, w: 0.45, h: 0.22, margin: 0,
    fontFace: FONT, fontSize: 8, color: C.gray, align: "right",
  });
  if (source) {
    const lines = String(source).split("\n").length;
    s.addText(source, {
      x: 0.45, y: lines > 1 ? 5.16 : 5.28, w: 8.5, h: lines > 1 ? 0.4 : 0.22, margin: 0,
      fontFace: FONT, fontSize: 7.5, color: C.gray, valign: "top",
    });
  }
  return s;
}

function text(slide, t, x, y, w, h, o = {}) {
  slide.addText(t, Object.assign({
    x, y, w, h, margin: 0, fontFace: FONT, fontSize: 11, color: C.ink, valign: "top",
    paraSpaceAfter: 3,
  }, o));
}

function bullets(slide, items, x, y, w, h, o = {}) {
  const runs = [];
  items.forEach((it, i) => {
    const last = i === items.length - 1;
    // A "\n" inside a bullet is a line break, not a new bullet.
    if (typeof it === "string") {
      it.split("\n").forEach((p, k) => {
        const end = last && k === it.split("\n").length - 1;
        const opts = { breakLine: !end };
        if (k === 0) opts.bullet = { indent: 12 };
        runs.push({ text: p, options: opts });
      });
    } else {
      const parts = String(it[1]).split("\n");
      runs.push({ text: it[0], options: { bullet: { indent: 12 }, bold: true, color: o.leadColor || C.navy } });
      parts.forEach((p, k) => {
        const end = last && k === parts.length - 1;
        runs.push({ text: p, options: { breakLine: !end } });
      });
    }
  });
  slide.addText(runs, Object.assign({
    x, y, w, h, margin: 0, fontFace: FONT, fontSize: 11, color: C.ink, valign: "top",
    paraSpaceAfter: 5,
  }, o));
}

function card(slide, x, y, w, h, color, title, body, o = {}) {
  slide.addShape(pres.shapes.RECTANGLE, {
    x, y, w, h, fill: { color: o.fill || C.white }, line: { color: C.line, width: 0.75 },
  });
  slide.addShape(pres.shapes.RECTANGLE, { x, y, w: 0.07, h, fill: { color }, line: { color } });
  let top = y + 0.1;
  if (title) {
    text(slide, title, x + 0.2, top, w - 0.3, 0.3, { fontSize: o.titleSize || 12, bold: true, color });
    top += o.titleGap || 0.36;
  }
  if (Array.isArray(body)) {
    bullets(slide, body, x + 0.2, top, w - 0.32, h - (top - y) - 0.1, {
      fontSize: o.size || 10.5,
      paraSpaceAfter: o.para != null ? o.para : 5,
    });
  } else if (body) {
    text(slide, body, x + 0.2, top, w - 0.32, h - (top - y) - 0.08, { fontSize: o.size || 10.5 });
  }
}

function stat(slide, x, y, w, value, label, color, size = 28) {
  text(slide, value, x, y, w, 0.55, { fontSize: size, bold: true, color, valign: "bottom", fit: "shrink" });
  text(slide, label, x, y + 0.58, w, 0.45, { fontSize: 9, color: C.gray });
}

function box(slide, x, y, w, h, t, fill, color, o = {}) {
  slide.addShape(o.round ? pres.shapes.ROUNDED_RECTANGLE : pres.shapes.RECTANGLE, Object.assign({
    x, y, w, h, fill: { color: fill }, line: { color: o.border || color, width: o.bw || 1 },
  }, o.round ? { rectRadius: 0.08 } : {}));
  slide.addText(t, {
    x: x + 0.05, y, w: w - 0.1, h, margin: 0, fontFace: FONT, fontSize: o.size || 10,
    color, bold: o.bold !== false, align: "center", valign: "middle",
  });
}

function arrow(slide, x1, y1, x2, y2, color = C.gray, o = {}) {
  slide.addShape(pres.shapes.LINE, {
    x: Math.min(x1, x2), y: Math.min(y1, y2), w: Math.abs(x2 - x1), h: Math.abs(y2 - y1),
    flipH: x2 < x1, flipV: y2 < y1,
    line: { color, width: o.width || 1.5, endArrowType: "triangle", dashType: o.dash || "solid" },
  });
}

function table(slide, rows, x, y, w, colW, o = {}) {
  const head = rows[0].map((c) => ({
    text: c, options: { bold: true, color: C.white, fill: { color: o.headColor || C.navy }, align: "center" },
  }));
  const body = rows.slice(1).map((r, i) => r.map((c) => {
    if (typeof c === "object" && c !== null) return c;
    return { text: String(c), options: { fill: { color: i % 2 ? "EEF2F6" : C.white } } };
  }));
  slide.addTable([head, ...body], {
    x, y, w, colW, fontFace: FONT, fontSize: o.size || 9.5, color: C.ink,
    border: { type: "solid", pt: 0.5, color: C.line }, valign: "middle",
    rowH: o.rowH || 0.26, margin: o.margin != null ? o.margin : 0.04,
  });
}

function pct(v) {
  if (Math.abs(v) < 0.0005) return "0";
  return (v > 0 ? "+" : "−") + Math.abs(v * 100).toFixed(1) + "%";
}
function rel(scene, scheme) {
  return DATA.makespan[scene][scheme] / DATA.makespan[scene].off - 1;
}
function pct2(v) {
  if (Math.abs(v) < 0.00005) return "0";
  return (v > 0 ? "+" : "−") + Math.abs(v * 100).toFixed(2) + "%";
}
function pctAbs(v) {
  return Math.abs(v * 100).toFixed(1) + "%";
}
const SCENE_LABEL = {
  uniform_read: "均匀读", uniform_write: "均匀写", hotspot_read: "hotspot 读", hotspot_write: "hotspot 写",
  broadcast: "broadcast", gather: "gather", reduce: "reduce", allgather: "allgather",
  allreduce: "allreduce", alltoall: "alltoall", broadcast_c32: "broadcast×32",
  gather_c32: "gather×32", reduce_c32: "reduce×32", allgather_c4: "allgather×4",
  allreduce_c32: "allreduce×32",
};
function sceneLabel(k) { return SCENE_LABEL[k] || k || "—"; }
function schemeStats(scheme) {
  const scenes = DATA.scenes.filter((sc) => DATA.makespan[sc] && DATA.makespan[sc][scheme] != null && DATA.makespan[sc].off);
  const ratios = scenes.map((sc) => DATA.makespan[sc][scheme] / DATA.makespan[sc].off);
  let win = 0, tie = 0, loss = 0, best = Infinity, worst = -Infinity, bestSc = "", worstSc = "";
  ratios.forEach((r, i) => {
    const d = r - 1;
    if (d < -0.0005) win += 1;
    else if (d > 0.0005) loss += 1;
    else tie += 1;
    if (d < best) { best = d; bestSc = scenes[i]; }
    if (d > worst) { worst = d; worstSc = scenes[i]; }
  });
  const geo = Math.exp(ratios.reduce((s, r) => s + Math.log(r), 0) / ratios.length) - 1;
  return { win, tie, loss, best, worst, bestSc, worstSc, geo, n: scenes.length };
}
function showVal(v) {
  if (v === null || v === undefined || v === "") return "—";
  if (typeof v === "string" && !Number.isFinite(Number(v))) return v;
  const n = Number(v);
  if (!Number.isFinite(n)) return "—";
  return Math.abs(n) >= 100 ? n.toFixed(0) : n.toFixed(1);
}
function frontCount(scheme) {
  return DATA.scenes.filter((sc) => (DATA.front[sc] || []).includes(scheme)).length;
}
const ETAG = schemeStats("etag_fc");
const ETAG_AREA = DATA.area.etag_fc.toFixed(2);

// ---------------------------------------------------------------- 1 cover
{
  const s = pres.addSlide();
  pageNo += 1;
  s.background = { color: C.navy };
  s.addShape(pres.shapes.RECTANGLE, { x: 0, y: 0, w: 0.22, h: 5.625, fill: { color: C.teal }, line: { color: C.teal } });
  text(s, "研究材料 · 2026-09-28", 0.8, 0.9, 8, 0.3, { fontSize: 12, color: "9FB3C8" });
  text(s, "12 top + 2 bottom 硬件条件下的\n源端流控 CA model 研究", 0.8, 1.35, 8.6, 1.5,
    { fontSize: 32, bold: true, color: C.white, valign: "top" });
  text(s, "负载曲线理论分析 · 15 场景 makespan–面积 Pareto · 入选方案原理与微架构",
    0.8, 3.05, 8.6, 0.4, { fontSize: 13, color: "CADCFC" });
  const tags = [["周期级仿真", C.teal], ["12 top + 2 bottom", C.amber], ["bufferless 多环 NoC", "5B7FA6"]];
  let tx = 0.8;
  tags.forEach(([t, col]) => {
    const w = 0.3 + t.length * 0.15;
    s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: tx, y: 3.75, w, h: 0.34, fill: { color: col }, line: { color: col }, rectRadius: 0.08 });
    text(s, t, tx, 3.75, w, 0.34, { fontSize: 10.5, bold: true, color: C.white, align: "center", valign: "middle" });
    tx += w + 0.15;
  });
  text(s, "数据来源：tests/soc_sim 仿真结果（out/noc_load_curve_hw、noc_pareto4、noc_collective11、noc_collective_collapse、noc_uarch_top3、noc_itag_scope）",
    0.8, 4.85, 8.6, 0.4, { fontSize: 9, color: "9FB3C8" });
}

// ---------------------------------------------------------------- 2 conclusions
{
  const s = base("概要", "三个问题与结论");
  const qs = [
    [C.red, "Q1 需要源端流控吗？", "−47%", "均匀读越过饱和点后的 goodput", [
      ["读：需要。", "hotspot 读掉 43–62%，\n且不回升。"],
      ["写：不必为吞吐做。", "只出现平台，\n流控只改善时延。"],
      ["依据：", "硬件 outstanding 是饱和所需的 28×（均匀）、187×（hotspot）。"],
    ]],
    [C.purple, "Q2 Pareto 结果？", "5 · 3 · 2", "itag_deficit · itag_age · srcfc 进入前沿次数", [
      ["收益：", "最好 −5.3%，三者都有 +5%~+30% 的回退场景。"],
      ["平均：", "15 场景几何平均均略慢于 off。"],
      ["面积：", `按实际部署计数，\nitag_deficit 超出 1.3；srcfc 1.086。\nitag_age 仅 top 1.052（第 ${P.area}–${P.itagScope} 页）。`],
    ]],
    [C.teal, "Q3 有没有不劣化的方案？", pct(rel("hotspot_read", "etag_fc")), "etag_fc 在 hotspot 读", [
      `15 个场景最差 ${pct(ETAG.worst)}，\n几何平均 ${pct2(ETAG.geo)}`,
      "机制：e-tag 预约弹出槽 1 → 2，\n频度并入环级流控",
      `只部署在 top 即保住收益，\n按部署计面积 1.125（第 26 页）`,
    ]],
  ];
  qs.forEach(([col, t, v, lab, b], i) => {
    const x = 0.45 + i * 3.07, y = 1.2, w = 2.93, h = 3.2;
    s.addShape(pres.shapes.RECTANGLE, { x, y, w, h, fill: { color: C.white }, line: { color: C.line, width: 0.75 } });
    s.addShape(pres.shapes.RECTANGLE, { x, y, w: 0.07, h, fill: { color: col }, line: { color: col } });
    text(s, t, x + 0.2, y + 0.12, w - 0.3, 0.3, { fontSize: 12.5, bold: true, color: col });
    stat(s, x + 0.2, y + 0.4, w - 0.3, v, lab, col);
    bullets(s, b, x + 0.2, y + 1.4, w - 0.32, h - 1.45, { fontSize: 10.3 });
  });
  s.addShape(pres.shapes.RECTANGLE, { x: 0.45, y: 4.52, w: 9.1, h: 0.65, fill: { color: C.navy }, line: { color: C.navy } });
  text(s, "总体判断：读方向需要动态、感知目的地、作用在 AIC 发 REQ 处的源端流控。入选方案收益只有几个百分点且依赖场景；etag_fc 是唯一在 15 个场景都几乎不劣化、hotspot 读又快 11.8% 的方案。",
    0.65, 4.52, 8.7, 0.65, { fontSize: 10.5, color: C.white, valign: "middle" });
}

// ---------------------------------------------------------------- 3 hardware
{
  const s = base("背景", "硬件条件：12 top die + 2 bottom die", "来源：docs/topology.md、noc_setup.md、hardware_setup.md、flowcontrol_setup.md；docs/bottom_manyring.csv、bottom_daw.cfg");
  img(s, "topology.png", 0.45, 1.2, 5.55, 3.2);
  text(s, "T1–T13 为 top die 编号（沿用 topology.md）：bottom 0 挂 T1–T6，bottom 7 挂 T8–T13。COC 为计算簇端口，本研究流量不从 COC 发出。",
    0.45, 4.35, 5.55, 0.5, { fontSize: 9.5, color: C.gray });
  table(s, [
    ["项目", "取值"],
    ["Top die ×12", "10 core×2 端口 = 20 AIC；2 H 环×21 CS；2.5 GHz"],
    ["Bottom die ×2", "28 环（12 H+16 V）；96 HA/die；1.8 GHz"],
    ["HA", "134 B/ns，tracker 512"],
    ["3DIO Mux", "96 条；每方向 32 B/拍 @2.5 GHz"],
    ["AIC outstanding", "读 512 / 写 256（每 core）"],
    ["事务", "512 B = 8 beat × 64 B"],
    ["子通道", "Req 1 · Rsp 2 · Snp 1 · Dat 2"],
    ["环级源端流控", "已实现，flowCtrl_En = false"],
  ], 6.35, 1.2, 3.25, [1.05, 2.2], { size: 8.5, rowH: 0.4 });
}

// ---------------------------------------------------------------- 4 method
{
  const s = base("背景", "CA model 与实验方法");
  const y = 1.3;
  const steps = [
    ["AIC 流量发生器", "开环 Bernoulli\n或闭环定额", C.teal],
    ["Top 环\nReq / Dat", "bufferless\n槽位仲裁", C.navy],
    ["3DIO Mux", "每通道 FIFO\n32 B/拍", C.amber],
    ["Bottom 环\nH / V", "V→H 换环\nRBRG", C.navy],
    ["HA", "134 B/ns\n512 tracker", C.red],
  ];
  steps.forEach(([a, b, col], i) => {
    const x = 0.45 + i * 1.86;
    box(s, x, y, 1.5, 0.62, a, C.white, col, { size: 10.5, border: col, bw: 1.5 });
    text(s, b, x, y + 0.68, 1.5, 0.5, { fontSize: 9, color: C.gray, align: "center" });
    if (i < steps.length - 1) arrow(s, x + 1.52, y + 0.31, x + 1.84, y + 0.31, C.gray);
  });
  text(s, "仿真步长 0.2 ns；各时钟域在自己的沿上工作；CHI 通道一拍可见。SoC 框架为重构，非量产导出。", 0.45, 2.55, 9.1, 0.3,
    { fontSize: 9.5, color: C.gray });
  card(s, 0.45, 2.95, 2.95, 2.2, C.teal, "开环负载曲线", [
    "每拍以概率 P 注入，P = 1/512 … 1，共 10 点",
    "200k 拍，取 20%–90% 时间窗",
    "均匀：96 个 HA 轮转",
    "hotspot：50% 请求打到分区 0 的 6 个 HA",
  ], { size: 10.5 });
  card(s, 3.525, 2.95, 2.95, 2.2, C.navy, "闭环 makespan", [
    "均匀 / hotspot 读写：每 core 对 96 个 HA 各 4 笔，共 23.6 MB",
    "6 种集合通信，每格 512 B",
    "加大数据量集合通信 5 种",
  ], { size: 10.5 });
  card(s, 6.6, 2.95, 2.95, 2.2, C.purple, "面积代理", [
    "面积 = 1 + 新增状态位 / 10⁵",
    "只计新增寄存器，不含已有硬件",
    "面积 ≥ 2.7 的方案已预先剔除",
    `精确位宽见第 ${P.ageUarch}、${P.defUarch}、${P.area} 页`,
  ], { size: 10.5 });
}

// ---------------------------------------------------------------- 5 capacity
{
  const s = base("① 是否需要源端流控", "容量上限推导：瓶颈在 3DIO Mux 链路", "hotspot 份额：P(热)=0.5+0.5×6/96=17/32；分区 8 与分区 0 共用链路再加 1/32");
  img(s, "funnel.png", 0.45, 1.2, 5.15, 3.95);
  card(s, 5.75, 1.2, 3.8, 1.25, C.navy, "均匀流量", [
    "Mux：96 × 80 B/ns = 7680 B/ns，读写各一份",
    "HA 产生读数据 25728 B/ns，是 Mux 的 3.35 倍",
  ], { size: 9.8 });
  card(s, 5.75, 2.55, 3.8, 1.5, C.red, "hotspot 流量", [
    "按 daw 表，每颗 top 的分区 0、8 共用 1 条链路",
    "该链路承载 18/32 流量：12 × 80 ÷ (18/32) = 1707",
    "热 HA 上限 12 × 134 ÷ (17/32) = 3027，不先饱和",
  ], { size: 9.8 });
  card(s, 5.75, 4.15, 3.8, 1.0, C.teal, "实测（单位 B/ns）", [
    "均匀：线性区到 5767，下一点 11528 已崩",
    "hotspot：线性区到 1445，下一点 2886 已崩",
  ], { size: 9.8 });
}

// ---------------------------------------------------------------- 6 goodput curves
{
  const s = base("① 是否需要源端流控", "goodput–注入率：读崩塌，写平台", "开环、流控关闭、outstanding 为硬件值；out/noc_load_curve_hw（40 个点）");
  card(s, 0.45, 1.04, 9.1, 1.32, C.navy, "定义",
    "goodput：在仿真 20%–90% 时间窗内，已完成事务的字节数 ÷ 窗口时长（B/ns）。\n读以 8 个 DAT beat 全部回到 AIC 计完成，写以收到完成 RSP 计完成。\n注入率（offered）：同一窗口内 AIC 产生的请求字节数 ÷ 时长，包含因 outstanding 满或没有 credit 而被拒绝的请求。\ngoodput 低于注入率的部分就是网络没有消化的流量。",
    { size: 10.5, titleGap: 0.24 });
  img(s, "curve_goodput.png", 0.45, 2.44, 9.1, 1.86);
  const facts = [
    [C.navy, "均匀读", "峰值 5761 → 3039（−47%）"],
    [C.red, "hotspot 读", "1444 → 556–825（−43%~−62%）"],
    [C.navy, "均匀写", "5531 后平台 5480–5503"],
    [C.red, "hotspot 写", "1444 后平台 1163–1373"],
  ];
  facts.forEach(([col, a, b], i) => {
    const x = 0.45 + i * 2.3;
    s.addShape(pres.shapes.RECTANGLE, { x, y: 4.4, w: 2.15, h: 0.68, fill: { color: C.white }, line: { color: C.line } });
    s.addShape(pres.shapes.RECTANGLE, { x, y: 4.4, w: 0.07, h: 0.68, fill: { color: col }, line: { color: col } });
    text(s, a, x + 0.16, 4.46, 1.9, 0.24, { fontSize: 10.5, bold: true, color: col });
    text(s, b, x + 0.16, 4.72, 1.9, 0.28, { fontSize: 9.5 });
  });
}

// ---------------------------------------------------------------- 7 latency curves
{
  const s = base("① 是否需要源端流控", "时延–注入率：越过饱和点即跳到微秒级", "开环、流控关闭；out/noc_load_curve_hw。时延只统计已完成事务");
  img(s, "curve_latency.png", 0.45, 1.05, 9.1, 1.92);
  card(s, 0.45, 3.05, 4.55, 2.05, C.navy, "时延口径", [
    "从 REQ 被 AIC 的 CHI 端口接收（进入 NoC）到事务完成：\n读 = 最后一个 DAT beat 回到 AIC，写 = 收到完成 RSP。",
    "包含：NoC 往返传输、环上绕圈、Mux 排队、HA 排队与处理；\n写还包含 DAT 在源端 AIC 等待注入的时间。",
    "不包含：REQ 进网前的等待。\n开环下 outstanding 满，或没有 Req credit，请求直接被拒绝，\n只计入注入率，不计时延。",
    "含义：单笔事务的端到端完成时延（网络 + HA），反映拥塞深度，\n不是纯网络传输时延。",
  ], { size: 9, para: 2, titleGap: 0.28 });
  card(s, 5.15, 3.05, 4.4, 2.05, C.teal, "与 makespan 的关系", [
    "makespan 是固定工作量的完成时间，约等于总字节 ÷ 实际 goodput，再加尾部时延。",
    "所以 makespan 主要由 goodput 决定；开环曲线上的时延只有参考意义。",
    `它的用处：说明越过饱和点后单笔事务要等微秒级；线性区的时延用来按 Little 定律估算所需在途量（第 ${P.little} 页）。`,
    "线性区 89–116 ns；饱和后读 5.0–7.8 µs、hotspot 写 5.3–7.5 µs、均匀写 2.8 µs。",
  ], { size: 9, para: 2, titleGap: 0.28 });
}

// ---------------------------------------------------------------- 8 read collapse mechanism
{
  const s = base("① 是否需要源端流控", "读崩塌机理：多余流量只能存在 bufferless 环上", "均匀读 P=1 与膝点对比，ring_occ.csv / debug_hold.txt 快照；hotspot 读 P=1：bottom Dat 7.5、bottom Req 103、top Req 455 次");
  const chain = [
    ["① AIC 发 REQ", "outstanding 512/core\n远超所需", C.navy],
    ["② HA 放大 ×8", "1 REQ → 8 DAT beat\n25.7 > 7.68 TB/s", C.amber],
    ["③ Dat 环绕圈", "3DIO 出向满，弹出失败\n平均 1.5 → 21 次", C.red],
    ["④ HA 反压 Req", "DAT 发不出\ntracker 130 → 7756", C.red],
    ["⑤ Req 环绕圈", "平均失败 153 / 378\nAIC Req NI 全满", C.red],
  ];
  chain.forEach(([a, b, col], i) => {
    const x = 0.45 + i * 1.86;
    box(s, x, 1.3, 1.62, 0.5, a, col, C.white, { size: 10.5, border: col });
    s.addShape(pres.shapes.RECTANGLE, { x, y: 1.8, w: 1.62, h: 0.85, fill: { color: C.white }, line: { color: col } });
    text(s, b, x + 0.06, 1.86, 1.5, 0.75, { fontSize: 9, align: "center", valign: "middle" });
    if (i < chain.length - 1) arrow(s, x + 1.63, 1.55, x + 1.85, 1.55, C.gray);
  });
  // feedback loop
  s.addShape(pres.shapes.LINE, { x: 8.715, y: 2.66, w: 0, h: 0.35, line: { color: C.red, width: 1.5, dashType: "dash" } });
  s.addShape(pres.shapes.LINE, { x: 1.26, y: 3.01, w: 7.455, h: 0, line: { color: C.red, width: 1.5, dashType: "dash" } });
  arrow(s, 1.26, 3.01, 1.26, 2.67, C.red, { dash: "dash" });
  text(s, "反压传回 AIC 时环上已积满绕圈 flit；源端只有 outstanding 上限，不会主动降速", 1.45, 3.06, 7.2, 0.3, { fontSize: 9.5, color: C.red });
  card(s, 0.45, 3.5, 4.45, 1.65, C.navy, "结果（均匀读，膝点 → P=1）", [
    "Mux 消息率 101.0 → 64.6 /ns（−36%）",
    "goodput 5761 → 3039 B/ns（−47%）",
    "平均时延 195 → 5009 ns",
    "HA 收 REQ 最少/最多：2332/2356 → 1142/1581",
  ], { size: 10 });
  card(s, 5.1, 3.5, 4.45, 1.65, C.teal, "对流控的含义", [
    "拥塞在远端（bottom Dat），源头在 AIC 发 REQ",
    "要让多余流量停在环外，必须在 REQ 入网前限流",
    "srcfc 限速 0.875 flit/拍，饱和只需 0.019（差 47×）",
  ], { size: 10 });
}

// ---------------------------------------------------------------- 9 write plateau
{
  const s = base("① 是否需要源端流控", "写为何不崩塌：多余数据停在环外");
  const colW = 4.45;
  [[0.45, C.red, "读", [
    ["数据产生点：", "bottom die 的 HA（离源远）"],
    ["多余流量存放：", "bufferless 环上绕圈"],
    ["跨通道耦合：", "Dat 堵 → HA 停收 REQ → Req 环绕圈"],
    ["出口利用率：", "被绕圈 flit 饿住，下降"],
    ["结果：", "goodput 崩塌，不回升"],
  ]], [5.1, C.teal, "写", [
    ["数据产生点：", "top die 的 AIC（就是源）"],
    ["多余流量存放：", "AIC Dat NI 入口（环外，2472 flit）"],
    ["跨通道耦合：", "HA 消化快于 Mux，bottom Dat 无弹出失败"],
    ["出口利用率：", "稳定在 ≈ 107 消息/ns"],
    ["结果：", "goodput 平台，时延是源端排队"],
  ]]].forEach(([x, col, t, b]) => card(s, x, 1.2, colW, 2.2, col, t, b, { size: 11, titleSize: 14 }));
  card(s, 0.45, 3.55, 9.1, 1.6, C.amber, "hotspot 写的例外", [
    "开环 P=1：bottom Dat 仍无弹出失败，但 Req 环已绕圈（top 566 次、bottom 36 次），平台 1163–1373 低于 1707 上限",
    "闭环（有定额）hotspot 写达到 1670 B/ns = 上限的 98%：写方向流控在吞吐上几乎没有空间",
    "结论：写方向不需要为吞吐做源端流控；需要时只作为时延 / 公平手段",
  ], { size: 10.5 });
}

// ---------------------------------------------------------------- 10 little's law
{
  const s = base("① 是否需要源端流控", "Little 定律：硬件 outstanding 上限远高于饱和所需", "所需在途量 = 饱和点 goodput × 平均时延 / 512 B，再除以 120 个 core");
  img(s, "bdp.png", 0.45, 1.12, 4.5, 2.42);
  card(s, 5.1, 1.12, 4.45, 2.42, C.navy, "outstanding 是什么", [
    "outstanding 是每个 core 同时未完成事务数的上限\n（读 512 / 写 256），硬件用它防止事务表溢出。",
    "它限制在途数量，不限制注入速率：\n只要在途 < 512，core 每拍都可以发新请求。",
    "要让网络停在饱和点，在途量应不超过 18 笔/core（均匀），\n或约 3 笔/core（hotspot）。\n512 远大于此，在网络饱和前这个上限根本触发不到，\n所以超出饱和点的注入没有任何机制来挡。",
  ], { size: 9.5, para: 2, titleGap: 0.28 });
  card(s, 0.45, 3.66, 4.5, 1.42, C.teal, "计算", [
    "均匀：5761 × 195 / 512 = 2194 笔 → 18.3 笔/core",
    "hotspot：1444 × 116 / 512 = 328 笔 → 2.7 笔/core",
    "硬件允许 512 笔/core → 超出 28× / 187×",
  ], { size: 10, para: 2, titleGap: 0.28 });
  card(s, 5.1, 3.66, 4.45, 1.42, C.red, "推论", [
    ["需要源端流控：", "上限远高于饱和所需，饱和前触发不到，过了饱和点也没有别的机制限制注入。"],
    ["需要动态：", "两种流量的合适窗口相差约 7×，固定速率或固定窗口不能同时适配。"],
    ["需要感知目的地：", "hotspot 的瓶颈是特定链路 / HA；全局降速会同时压住冷流量。"],
  ], { size: 9.5, para: 1, titleGap: 0.26 });
}

// ---------------------------------------------------------------- 11 operating points
{
  const s = base("① 是否需要源端流控", "闭环场景的工作点：收益空间有多大", `吞吐 = 23.6 MB / off 的 makespan；上限取第 ${P.cap} 页推导值`);
  s.addShape(pres.shapes.RECTANGLE, {
    x: 0.45, y: 1.1, w: 9.1, h: 0.62, fill: { color: C.navyLight }, line: { color: C.line },
  });
  text(s, "闭环场景：每个 core 有固定工作量（对 96 个 HA 各发 4 笔，共 384 笔），在途达到 outstanding 上限后必须等有事务完成才能再发，发完即停；makespan 是全部完成所需时间。开环则按固定概率持续注入，与是否完成无关。",
    0.58, 1.14, 8.84, 0.54, { fontSize: 10, valign: "middle" });
  img(s, "operating.png", 0.45, 1.84, 5.45, 2.48, "left");
  card(s, 6.05, 1.84, 3.5, 2.48, C.teal, "解读", [
    ["hotspot 读 51%：", "唯一处在崩塌区的闭环场景，理论上最多约 2× 空间。"],
    ["hotspot 写 98%：", "已贴上限，\n任何方案都没有空间（实测无方案优于 off）。"],
    ["均匀读 / 写 64–70%：", "在饱和点附近，空间有限。"],
  ], { size: 10, para: 3 });
  s.addShape(pres.shapes.RECTANGLE, { x: 0.45, y: 4.46, w: 9.1, h: 0.66, fill: { color: C.navy }, line: { color: C.navy } });
  text(s, "结论①：读方向需要源端流控，且应当是动态、感知目的地、作用在 AIC 发 REQ 处；写方向无吞吐收益。闭环负载大多不在深度崩塌区，这决定了下文各方案的收益只有几个百分点。",
    0.62, 4.46, 8.76, 0.66, { fontSize: 10.5, color: C.white, valign: "middle" });
}

// ---------------------------------------------------------------- 12 subchannel structure
{
  const s = base("② 子通道", "CA model 里的子通道结构与使用状态", "src/TRing.cpp:50（每通道每子通道一个 TNetwork）；TNetwork.cpp:41（每个子网读同一份 Network_parameter*.csv_<通道>）");
  // one CS column with channel stacks
  const chans = [["Req", 1, C.navy], ["Rsp", 2, C.gray], ["Snp", 1, C.gray], ["Dat", 2, C.teal]];
  let y = 1.45;
  text(s, "一个物理环 = 6 张独立子网", 0.45, 1.15, 4, 0.25, { fontSize: 10, bold: true, color: C.navy });
  chans.forEach(([n, k, col]) => {
    for (let i = 0; i < k; i++) {
      box(s, 0.45, y, 1.3, 0.38, `${n} sub${i}`, C.white, col, { size: 10, border: col });
      const cells = ["NI", "FC 表", "令牌桶", "FC flit"];
      cells.forEach((c, j) => box(s, 1.85 + j * 0.78, y, 0.7, 0.38, c, col === C.teal ? C.tealLight : "EEF2F6", col, { size: 8.5, bold: false, border: C.line }));
      y += 0.44;
    }
  });
  text(s, "每个子网有自己的 CS、NI、流控表、令牌桶和 FC flit 传播环；参数来自同一个文件，只能相同。", 0.45, y + 0.05, 4.6, 0.5, { fontSize: 9.5, color: C.gray });
  // right: data path and finding
  box(s, 5.4, 1.3, 1.6, 0.5, "AIC / HA 设备", C.white, C.navy, { size: 10 });
  arrow(s, 7.0, 1.55, 7.5, 1.55, C.gray);
  box(s, 7.5, 1.3, 2.05, 0.5, "CHI 端口：每子通道一份 credit", C.white, C.navy, { size: 9 });
  arrow(s, 8.5, 1.8, 8.5, 2.15, C.gray);
  box(s, 7.5, 2.15, 2.05, 0.5, "环：子通道各走各的子网", C.white, C.teal, { size: 9 });
  arrow(s, 7.5, 2.4, 7.0, 2.4, C.gray);
  box(s, 5.4, 2.15, 1.6, 0.5, "3DIO Mux：每通道 1 个 FIFO，子通道在此合流", C.amberLight, C.amber, { size: 8.5 });
  card(s, 5.4, 2.85, 4.15, 2.22, C.navy, "暂时只用了子通道 0", [
    "harness 设备暂时固定用 sub = 0 发送 Rsp / Dat；\n子通道 1 的子网在仿真中，但没有流量",
    "NoC 只透传子通道号，选哪个由发送设备决定；\n硬件的选择规则尚未提供",
    "0 / 1 轮询对结论的影响见下一页",
  ], { size: 10.5, para: 3 });
}

// ---------------------------------------------------------------- 13 subchannel round-robin
{
  const s = base("② 子通道", "若 0 / 1 子通道轮询，结论会变吗？");
  const rr = SUBRR.ok ? SUBRR.data : null;
  const curves = rr && Array.isArray(rr.curves) ? rr.curves.filter((r) => r && (r.label || r.label === 0)) : [];
  const msRows = rr && Array.isArray(rr.makespan) ? rr.makespan.filter((r) => r && (r.scene_label || r.scheme)) : [];
  const sumRows = rr && Array.isArray(rr.summary_rows) ? rr.summary_rows.filter((r) => r && r.scene_label) : [];
  const useSummary = sumRows.length > 0 && (msRows.length > 6 || msRows.length === 0);
  const conclusion = rr && typeof rr.conclusion === "string" ? rr.conclusion.trim() : "";
  if (!rr) {
    card(s, 0.45, 1.15, 4.55, 1.15, C.teal, "会变的", "环上 Rsp / Dat 槽位容量 ×2，\n每个子网的绕圈和弹出失败会减少。", { size: 12 });
    card(s, 0.45, 2.42, 4.55, 1.55, C.navy, "不会变的", "3DIO Mux 链路按通道共用（均匀上限 7680、hotspot 1707 B/ns 不变）；HA 134 B/ns 与 tracker；3DIO 出向缓冲；AIC outstanding；Req 只有 1 个子通道。", { size: 11.5 });
    card(s, 0.45, 4.09, 4.55, 1.02, C.amber, "推断", "瓶颈与崩塌机理不变，结论应只在数值上变化。", { size: 12 });
    s.addShape(pres.shapes.RECTANGLE, {
      x: 5.15, y: 1.15, w: 4.4, h: 3.96, fill: { color: C.white }, line: { color: C.line, width: 1.25, dashType: "dash" },
    });
    text(s, "验证仿真进行中", 5.35, 2.7, 4.0, 0.55, { fontSize: 20, bold: true, color: C.navy, align: "center" });
  } else {
    const bannerH = conclusion ? 0.58 : 0;
    const bot = conclusion ? 4.38 : 5.05;
    card(s, 0.45, 1.12, 3.7, 1.05, C.teal, "会变的", "环上 Rsp / Dat 槽位容量 ×2，\n每个子网的绕圈和弹出失败会减少。", { size: 11, titleGap: 0.26 });
    card(s, 0.45, 2.25, 3.7, 1.28, C.navy, "不会变的", "3DIO Mux 按通道共用（均匀 7680、hotspot 1707 B/ns）；HA 与 tracker、3DIO 出向缓冲、AIC outstanding；Req 只有 1 个子通道。", { size: 10, titleGap: 0.26, para: 2 });
    card(s, 0.45, 3.61, 3.7, bot - 3.61, C.amber, "推断 → 实测", "崩塌机理与 etag_fc 不劣化不变；\n但方案幅度与排序不只是缩放。", { size: 10.5, titleGap: 0.26 });
    let second = msRows;
    let secondKind = "makespan";
    if (useSummary) { second = sumRows; secondKind = "summary"; }
    const fitRows = (cN, sN) => {
      const blocks = (cN ? 1 : 0) + (sN ? 1 : 0);
      const rows = (cN ? cN + 1 : 0) + (sN ? sN + 1 : 0);
      const used = blocks * 0.2 + Math.max(0, blocks - 1) * 0.08;
      return rows ? (bot - 1.12 - used) / rows : 0.32;
    };
    let cShow = curves.slice();
    let sShow = second.slice();
    let guard = 0;
    while (fitRows(cShow.length, sShow.length) < 0.22 && (cShow.length + sShow.length) > 0 && guard < 40) {
      guard += 1;
      if (sShow.length >= cShow.length && sShow.length) sShow = sShow.slice(0, -1);
      else if (cShow.length) cShow = cShow.slice(0, -1);
      else sShow = sShow.slice(0, -1);
    }
    if (!useSummary && msRows.length > 6 && sumRows.length && sShow.length < msRows.length) {
      secondKind = "summary";
      sShow = sumRows.slice();
      while (fitRows(cShow.length, sShow.length) < 0.22 && sShow.length) sShow = sShow.slice(0, -1);
    }
    const rowH = Math.min(0.32, Math.max(0.22, fitRows(cShow.length, sShow.length) || 0.22));
    const tSize = 8.5;
    let y = 1.12;
    const rx = 4.3, rw = 5.25;
    if (cShow.length) {
      text(s, "负载曲线 goodput（B/ns）", rx, y, rw, 0.2, { fontSize: 10, bold: true, color: C.navy });
      y += 0.2;
      table(s, [
        ["流量", "峰值·子通道 0", "峰值·轮询", "P=1·子通道 0", "P=1·轮询"],
        ...cShow.map((r) => [String(r.label), showVal(r.sub0_peak), showVal(r.rr_peak), showVal(r.sub0_p1), showVal(r.rr_p1)]),
      ], rx, y, rw, [0.85, 1.15, 1.0, 1.2, 1.05], { size: tSize, rowH });
      y += rowH * (cShow.length + 1) + 0.08;
    }
    if (sShow.length && secondKind === "makespan") {
      text(s, "makespan（ns）", rx, y, rw, 0.2, { fontSize: 10, bold: true, color: C.navy });
      y += 0.2;
      table(s, [
        ["场景", "方案", "子通道 0 (ns)", "轮询 (ns)"],
        ...sShow.map((r) => [r.scene_label || "—", r.scheme || "—", showVal(r.sub0), showVal(r.rr)]),
      ], rx, y, rw, [1.35, 1.15, 1.4, 1.35], { size: tSize, rowH });
    } else if (sShow.length) {
      text(s, "闭环 makespan：off（ns）与 etag_fc 相对 off", rx, y, rw, 0.2, { fontSize: 10, bold: true, color: C.navy });
      y += 0.2;
      table(s, [
        ["场景", "off·子通道 0", "off·轮询", "etag_fc·子通道 0", "etag_fc·轮询"],
        ...sShow.map((r) => [r.scene_label || "—", showVal(r.off_sub0), showVal(r.off_rr), showVal(r.etag_sub0), showVal(r.etag_rr)]),
      ], rx, y, rw, [0.95, 1.0, 0.9, 1.3, 1.1], { size: tSize, rowH });
    }
    if (!cShow.length && !sShow.length) {
      text(s, "结果文件没有可显示的行。", rx, 1.4, rw, 0.4, { fontSize: 14, color: C.navy });
    }
    if (conclusion) {
      s.addShape(pres.shapes.RECTANGLE, { x: 0.45, y: 4.48, w: 9.1, h: 0.58, fill: { color: C.navy }, line: { color: C.navy } });
      text(s, conclusion, 0.62, 4.48, 8.76, 0.58, { fontSize: 10, color: C.white, valign: "middle" });
    }
  }
}

// ---------------------------------------------------------------- 14 scheme set
{
  const s = base("③ Pareto", "候选方案与面积代理", "tests/soc_sim/collapse_batch.py SCHEMES；面积由 makespan_report.pareto4_components 计算");
  const a = DATA.area;
  table(s, [
    ["方案", "机制（作用点）", "面积"],
    ["off", "硬件基线，不加额外流控", a.off.toFixed(3)],
    ["itag_age", "i-tag 阈值 ×4（256 拍），每 CS 最多 2 个在途 tag（环注入口）", a.itag_age.toFixed(3)],
    ["srcfc", "top Req/Dat 环级源端流控打开（112/128）+ AIC 写令牌桶（源端）", a.srcfc.toFixed(3)],
    ["itag_deficit", "i-tag 阈值随上一窗口注入成功率缩放（环注入口）", a.itag_deficit.toFixed(3)],
    ["etag_fc", "e-tag 预约弹出槽 ≤ 2，按压力分级（环弹出口）", a.etag_fc.toFixed(3)],
    ["deficit", "按注入份额累积赤字，高于均值暂停（源端）", a.deficit.toFixed(3)],
    ["aimd / hat / ecn", "失败率或压力 EWMA 驱动 AIMD 速率（源端）", a.aimd_t20.toFixed(3)],
    ["tagwin", "e-tag 压力驱动 AIMD（源端）", a.tagwin.toFixed(3)],
    ["dbid", "HA 端写授权表 8 项（目的端）", a.dbid.toFixed(3)],
  ], 0.45, 1.2, 6.2, [1.25, 4.2, 0.75], { size: 9, rowH: 0.36 });
  card(s, 6.85, 1.2, 2.7, 3.95, C.purple, "面积代理的口径", [
    "面积 = 1 + 新增状态位 / 10⁵",
    "srcfc：120 个 AIC × 46 位",
    "i-tag：按 42 个站点计",
    "已剔除面积 ≥ 2.7 的方案",
    "入选门限：面积 < 1.3",
    `i-tag 实际写进了所有设备端口，按部署计数会大很多（第 ${P.area} 页）`,
  ], { size: 10 });
}

// ---------------------------------------------------------------- 15 pareto base
{
  const s = base("③ Pareto", "10 个基础场景的 makespan–面积 Pareto", "菱形为前沿点；纵轴为相对 off 的 makespan 变化；黄色虚线为面积 1.3；out/noc_pareto4 与 out/noc_collective11");
  img(s, "pareto_base.png", 0.45, 1.08, 9.1, 3.6, "center");
  text(s, "未画出的 5 个场景：broadcast / gather / reduce / allreduce 受延迟主导，除 dbid 外所有方案与 off 相同；hotspot 写已贴上限，没有方案快于 off。",
    0.45, 4.75, 9.1, 0.45, { fontSize: 10 });
}

// ---------------------------------------------------------------- 16 pareto big
{
  const s = base("③ Pareto", "5 个加大数据量集合通信的 Pareto", "每格重复 32 次（allgather 4 次），同一格固定打到原 HA；out/noc_collective_collapse，55/55 完成");
  img(s, "pareto_big.png", 0.45, 1.1, 9.1, 2.25);
  card(s, 0.45, 3.5, 4.45, 1.65, C.purple, "itag_deficit 4 次入前沿", [
    "gather / reduce ×32 −1.1%；allreduce ×32 −0.6%；broadcast ×32 −0.1%",
    "读阶段受单根 core 或单个 HA 限制，off 仅 179–223 B/ns",
    "收益来自注入公平，而不是限速",
  ], { size: 10 });
  card(s, 5.1, 3.5, 4.45, 1.65, C.amber, "srcfc 1 次入前沿", [
    "allgather ×4：−5.2%（读阶段 4765 → 5036 B/ns）",
    "120 个 rank 同时读、96 个 HA 同时回数据",
    "是唯一接近均匀饱和点的加大场景",
  ], { size: 10 });
}

// ---------------------------------------------------------------- 17 selection
{
  const s = base("③ Pareto", "入选规则与结果：itag_deficit、itag_age、srcfc", "off 面积最小，15 个场景都在前沿上，不参与入选");
  img(s, "front_count.png", 0.45, 1.15, 5.95, 3.2, "left");
  card(s, 6.55, 1.15, 3.0, 3.15, C.teal, "入选规则", [
    "15 个场景：基础 10 个，加大 5 个",
    "进入前沿至少 2 次",
    "面积代理 < 1.3",
    ["入选：", "itag_deficit 5、itag_age 3、srcfc 2"],
    ["排除：", "dbid 面积 2.54；etag_fc 仅 1 次"],
  ], { size: 10 });
  s.addShape(pres.shapes.RECTANGLE, { x: 0.45, y: 4.45, w: 9.1, h: 0.7, fill: { color: C.navy }, line: { color: C.navy } });
  text(s, "结论③：没有方案在多数场景上前沿。入选三者的前沿场景几乎不重叠：srcfc 在均匀读和 allgather×4，itag_age 在 hotspot 读和 allgather / alltoall，itag_deficit 在 hotspot 读和单根类集合通信。",
    0.65, 4.5, 8.7, 0.6, { fontSize: 10, color: C.white, valign: "middle" });
}

// ---------------------------------------------------------------- 18 baseline i-tag
{
  const s = base("④ 入选方案", "基础：i-tag 注入防饿死机制", "src/TCsHighWay.cpp sendFlitToWay（打 tag）:1094、tryLocalToWay（用 tag 注入）:904、isSlotReservedFlit:1151");
  img(s, "itag_timeline.png", 0.45, 1.15, 5.55, 3.25, "left");
  card(s, 6.15, 1.15, 3.4, 3.25, C.navy, "基线（fixed）步骤", [
    "本地 flit 注入失败，等待超过 2 × itagThreshold = 128 拍",
    "给经过的满槽打 i-tag，记录 CS / 端口 / 方向",
    "槽内 flit 在目的地弹出后，槽保持预约：别人不能注入，也不能再打 tag",
    "槽绕回本 CS，注入等待的 flit；首次经过不可取消，第二次未用则取消",
    "每 CS 最多 1 个在途 tag",
  ], { size: 9.3 });
  s.addShape(pres.shapes.RECTANGLE, { x: 0.45, y: 4.5, w: 9.1, h: 0.65, fill: { color: C.white }, line: { color: C.line } });
  text(s, [
    { text: "取舍：", options: { bold: true, color: C.red } },
    { text: "预约的空槽要绕行半圈到一圈，这段带宽被浪费。tag 打得太早浪费带宽，太晚则饿死。itag_age 和 itag_deficit 都只改「何时打、同时打几个」。" },
  ], 0.6, 4.55, 8.8, 0.55, { fontSize: 10, valign: "middle" });
}

// ---------------------------------------------------------------- 19 itag_age principle
{
  const s = base("④ 入选方案 · itag_age", "itag_age：原理与算法步骤", "src/TCsHighWay.cpp wantItag（policy 1）:1013；配置 itagPolicy=1、itagMaxTags=2、itagAgeBoost=4、itagThreshold=64");
  card(s, 0.45, 1.1, 3.55, 1.18, C.teal, "原理", [
    "推迟触发：等 256 拍才打 tag，基线为 128",
    "放宽并发：每 CS 最多 2 个在途 tag（基线 1）",
    "轻度拥塞少浪费空槽，重度饥饿时预约能力加倍",
  ], { size: 10, para: 2, titleGap: 0.26 });
  const fx = 4.2, fw = 5.35;
  const steps = [
    ["1", "本 CS 候选 flit 注入失败", C.navy],
    ["2", "age = now − checked_time（16 位饱和）", C.navy],
    ["3", "live < 2 且 age ≥ 256 ？ 否 → 下一拍重试", C.amber],
    ["4", "经过的槽有效且未被预约 → 打 i-tag；live += 1", C.teal],
    ["5", "tag 槽绕回：注入成功或第二次未用取消 → live −= 1", C.teal],
  ];
  steps.forEach(([n, t, col], i) => {
    const y = 1.1 + i * 0.52;
    s.addShape(pres.shapes.OVAL, { x: fx, y: y + 0.05, w: 0.34, h: 0.34, fill: { color: col }, line: { color: col } });
    text(s, n, fx, y + 0.05, 0.34, 0.34, { fontSize: 11, bold: true, color: C.white, align: "center", valign: "middle" });
    s.addShape(pres.shapes.RECTANGLE, { x: fx + 0.44, y, w: fw - 0.44, h: 0.44, fill: { color: C.white }, line: { color: col } });
    text(s, t, fx + 0.54, y, fw - 0.62, 0.44, { fontSize: 10, valign: "middle" });
    if (i < steps.length - 1) arrow(s, fx + 0.17, y + 0.4, fx + 0.17, y + 0.56, C.gray, { width: 1 });
  });
  const age = ["hotspot_read", "allgather", "alltoall"].map((k) => `${sceneLabel(k)} ${pct(rel(k, "itag_age"))}`).join("，");
  card(s, 0.45, 2.36, 3.55, 1.28, C.purple, "作用点与效果", [
    "部署在带设备端口的 CS highway，无跨 CS 信号",
    `变快：${age}`,
    `变慢：均匀读 ${pct(rel("uniform_read", "itag_age"))}，均匀写 ${pct(rel("uniform_write", "itag_age"))}，allgather×4 ${pct(rel("allgather_c4", "itag_age"))}`,
  ], { size: 9.5, para: 2, titleGap: 0.26 });
  s.addShape(pres.shapes.RECTANGLE, {
    x: 0.45, y: 3.72, w: 9.1, h: 1.36, fill: { color: C.white }, line: { color: C.line, width: 0.75 },
  });
  s.addShape(pres.shapes.RECTANGLE, { x: 0.45, y: 3.72, w: 0.07, h: 1.36, fill: { color: C.navy }, line: { color: C.navy } });
  text(s, [
    { text: "checked_time：", options: { bold: true, color: C.navy } },
    { text: "flit 写入 NI 输入缓冲时记下的时间戳，移到注入队首（input head）时再刷新一次。\n（TNetworkInterfaceBase.cpp:160、227）。age = now − checked_time，约等于它在队首等待注入的拍数。\n阈值由端口 TOML 的 itagThreshold = 64 决定，itag_age 用 64 × 4 = 256。\n", options: { breakLine: true } },
    { text: "live：", options: { bold: true, color: C.navy } },
    { text: "本 CS（该子网的 highway）已发出、尚未用掉的 i-tag 个数。打 tag 时 +1；\ntag 槽绕回被本 CS 用来注入，或第二次经过仍未用而被取消时 −1。itag_age 要求 live < 2 才能再打，基线相当于 live < 1。" },
  ], 0.66, 3.78, 8.75, 1.24, { fontSize: 9.5, paraSpaceAfter: 2 });
}

// ---------------------------------------------------------------- 20 itag_age uarch
{
  const s = base("④ 入选方案 · itag_age", "itag_age：微架构与位宽", "细化实现 TCsHighWay::wantItagUarch:957（itagUarch=true）；docs/uarch_top3.md");
  // datapath blocks
  const dy = 0.2;
  box(s, 0.45, 1.3 + dy, 1.8, 0.55, "now（环拍计数，已有）", "EEF2F6", C.gray, { size: 9, bold: false, border: C.line });
  box(s, 0.45, 2.05 + dy, 1.8, 0.55, "flit.checked_time（已有）", "EEF2F6", C.gray, { size: 9, bold: false, border: C.line });
  box(s, 2.55, 1.65 + dy, 1.5, 0.6, "年龄相减（已有）", "EEF2F6", C.gray, { size: 9, bold: false, border: C.line });
  arrow(s, 2.25, 1.57 + dy, 2.55, 1.85 + dy, C.gray, { width: 1 });
  arrow(s, 2.25, 2.33 + dy, 2.55, 2.05 + dy, C.gray, { width: 1 });
  box(s, 4.35, 1.65 + dy, 1.4, 0.6, "≥ 比较器（已有）", "EEF2F6", C.gray, { size: 9, bold: false, border: C.line });
  arrow(s, 4.05, 1.95 + dy, 4.35, 1.95 + dy, C.gray, { width: 1 });
  box(s, 4.35, 1.2, 1.4, 0.38, "阈值 thr<<2（改）", C.amberLight, C.amber, { size: 9 });
  arrow(s, 5.05, 1.58, 5.05, 1.65 + dy, C.gray, { width: 1 });
  box(s, 4.35, 2.55 + dy, 1.4, 0.6, "在途 tag 计数（新）\nlive < 2", C.tealLight, C.teal, { size: 9 });
  box(s, 6.1, 1.9 + dy, 0.8, 0.6, "AND\n（新）", C.tealLight, C.teal, { size: 9.5 });
  arrow(s, 5.75, 1.95 + dy, 6.1, 2.1 + dy, C.gray, { width: 1 });
  arrow(s, 5.75, 2.85 + dy, 6.1, 2.35 + dy, C.gray, { width: 1 });
  box(s, 7.2, 1.9 + dy, 2.35, 0.6, "槽标记 sender_tagged\n+ tagger CS/端口/方向（已有）", "EEF2F6", C.gray, { size: 8.5, bold: false, border: C.line });
  arrow(s, 6.9, 2.2 + dy, 7.2, 2.2 + dy, C.gray, { width: 1 });
  arrow(s, 8.35, 2.5 + dy, 8.35, 2.8 + dy, C.gray, { width: 1 });
  box(s, 7.2, 2.8 + dy, 2.35, 0.45, "槽绕回 / 取消 → live −1（新）", C.tealLight, C.teal, { size: 9 });
  arrow(s, 7.2, 3.08 + dy, 5.75, 3.08 + dy, C.teal, { width: 1 });
  text(s, "灰色为基线 i-tag 已有的硬件；琥珀色为修改；青色为新增。判断在 work_phase 同拍完成，无跨 CS 信号。", 0.45, 3.52, 9.1, 0.25, { fontSize: 9, color: C.gray });
  table(s, [
    ["寄存器 / 逻辑", "细化版位宽", "相对基线增量", "说明"],
    ["年龄", "16", "0", "基线已比较 checked_time + 128；只改阈值移位"],
    ["在途 tag 计数", "8", "1–2", "细化版用 8 位；上限为 2 时 2 位足够（基线是 1 位 haveItag）"],
    ["阈值", "配置", "0", "thr × 4 为固定移位"],
    ["每 highway 合计", "24", "2", "细化版 16 位年龄从未饱和，10 场景 makespan 与理想化完全一致"],
  ], 0.45, 3.82, 9.1, [1.7, 1.1, 1.3, 5.0], { size: 9, rowH: 0.26 });
}

// ---------------------------------------------------------------- 21 itag_deficit principle
{
  const s = base("④ 入选方案 · itag_deficit", "itag_deficit：原理与算法步骤", "src/TCsHighWay.cpp wantItag（policy 2）:1016；配置 itagPolicy=2、itagWindow=64、itagMaxTags=1、itagThrMin=1");
  img(s, "thr_eff.png", 0.4, 1.08, 4.55, 2.62, "left");
  const fx = 5.05, fw = 4.5;
  const steps = [
    ["1", "每拍累加本 CS 注入成功 succ、失败 fail", C.navy],
    ["2", "每 64 拍锁存 succ / fail（8 位饱和）并清零", C.navy],
    ["3", "thr_eff = 128 × succ / (succ + fail)，夹到 [1, 128]", C.purple],
    ["4", "live < 1 且等待 ≥ thr_eff → 给经过的满槽打 i-tag", C.teal],
  ];
  steps.forEach(([n, t, col], i) => {
    const y = 1.12 + i * 0.64;
    s.addShape(pres.shapes.OVAL, { x: fx, y: y + 0.06, w: 0.34, h: 0.34, fill: { color: col }, line: { color: col } });
    text(s, n, fx, y + 0.06, 0.34, 0.34, { fontSize: 11, bold: true, color: C.white, align: "center", valign: "middle" });
    s.addShape(pres.shapes.RECTANGLE, { x: fx + 0.44, y, w: fw - 0.44, h: 0.5, fill: { color: C.white }, line: { color: col } });
    text(s, t, fx + 0.54, y, fw - 0.58, 0.5, { fontSize: 10, valign: "middle" });
    if (i < steps.length - 1) arrow(s, fx + 0.17, y + 0.42, fx + 0.17, y + 0.7, C.gray, { width: 1 });
  });
  card(s, 0.45, 3.78, 4.5, 1.32, C.purple, "例", "上一窗口 64 拍内本 CS 注入成功 16 次、失败 48 次，\n成功率 25%，thr_eff = 128 × 25% = 32 拍。\n队首 flit 等 32 拍就能打 tag，比基线早 96 拍。\n没有失败时成功率 100%，退化为基线 128 拍。\n每 CS 最多 1 个在途 tag。", { size: 9.5, titleGap: 0.22 });
  card(s, 5.1, 3.78, 4.45, 1.32, C.teal, "效果（相对 off）", [
    `变快：hotspot 读 ${pct(rel("hotspot_read", "itag_deficit"))}，gather/reduce×32 ${pct(rel("gather_c32", "itag_deficit"))}，allreduce×32 ${pct(rel("allreduce_c32", "itag_deficit"))}`,
    `变慢：均匀写 ${pct(rel("uniform_write", "itag_deficit"))}，alltoall ${pct(rel("alltoall", "itag_deficit"))}，allgather×4 ${pct(rel("allgather_c4", "itag_deficit"))}`,
  ], { size: 9.2 });
}

// ---------------------------------------------------------------- 22 itag_deficit uarch
{
  const s = base("④ 入选方案 · itag_deficit", "itag_deficit：微架构与位宽", "细化实现 TCsHighWay::wantItagUarch:973（块窗口、8 位饱和、整数除法）");
  box(s, 0.45, 1.25, 1.6, 0.5, "注入成功脉冲", "EEF2F6", C.gray, { size: 9, bold: false, border: C.line });
  box(s, 0.45, 1.95, 1.6, 0.5, "注入失败脉冲", "EEF2F6", C.gray, { size: 9, bold: false, border: C.line });
  box(s, 2.35, 1.25, 1.35, 0.5, "succ 8 位饱和", C.purpleLight, C.purple, { size: 9 });
  box(s, 2.35, 1.95, 1.35, 0.5, "fail 8 位饱和", C.purpleLight, C.purple, { size: 9 });
  arrow(s, 2.05, 1.5, 2.35, 1.5, C.gray, { width: 1 });
  arrow(s, 2.05, 2.2, 2.35, 2.2, C.gray, { width: 1 });
  box(s, 2.35, 2.65, 1.35, 0.45, "窗口计时 6 位", C.purpleLight, C.purple, { size: 9 });
  box(s, 4.0, 1.5, 1.6, 0.75, "窗口边界锁存\n串行除法（≤ 8 拍）", C.purpleLight, C.purple, { size: 9 });
  arrow(s, 3.7, 1.5, 4.0, 1.7, C.gray, { width: 1 });
  arrow(s, 3.7, 2.2, 4.0, 2.05, C.gray, { width: 1 });
  arrow(s, 3.7, 2.87, 4.8, 2.25, C.gray, { width: 1, dash: "dash" });
  box(s, 5.9, 1.55, 1.3, 0.65, "thr_eff 寄存器\n8 位，夹 [1,128]", C.purpleLight, C.purple, { size: 9 });
  arrow(s, 5.6, 1.87, 5.9, 1.87, C.gray, { width: 1 });
  box(s, 7.5, 1.55, 0.95, 0.65, "≥ 比较\nAND live<1", C.tealLight, C.teal, { size: 9 });
  arrow(s, 7.2, 1.87, 7.5, 1.87, C.gray, { width: 1 });
  box(s, 8.7, 1.55, 0.85, 0.65, "打 tag", "EEF2F6", C.gray, { size: 9.5, border: C.line });
  arrow(s, 8.45, 1.87, 8.7, 1.87, C.gray, { width: 1 });
  box(s, 5.9, 2.5, 1.3, 0.5, "等待拍数（已有）", "EEF2F6", C.gray, { size: 9, bold: false, border: C.line });
  arrow(s, 7.2, 2.75, 7.97, 2.2, C.gray, { width: 1 });
  text(s, "除法只在窗口边界做一次，串行除法器在 64 拍窗口内完成，不在仲裁关键路径上。", 0.45, 3.2, 9.1, 0.3, { fontSize: 9, color: C.gray });
  table(s, [
    ["寄存器 / 逻辑", "细化版", "紧凑实现", "说明"],
    ["succ / fail 计数", "8 + 8", "8 + 8", "块窗口，超过 255 饱和"],
    ["窗口计时", "（共用）", "6", "64 拍"],
    ["thr_eff", "16", "8", "取值 ≤ 128"],
    ["每 highway 合计", "32", "30", "细化版：hotspot 读再快至 −11.9%，alltoall 回退至 +16.2%"],
  ], 0.45, 3.55, 9.1, [1.7, 1.1, 1.1, 5.2], { size: 9, rowH: 0.3 });
}

// ---------------------------------------------------------------- 23 srcfc reference
{
  const s = base("④ 入选方案 · srcfc（兼对照）", "srcfc：环级源端流控 + AIC 写令牌桶", "docs/flowcontrol_setup.md §2（workFc / genSendFlowCtrl / updateTokenBucket）；tests/soc_sim/gen_config.py EXP_FC；CongestionCtrl.h");
  const chain = [
    ["NI 统计注入失败", "窗口 16 拍", C.navy],
    ["映射 FC 等级", "阈值 8/16/…/56", C.navy],
    ["FC flit 反向传播", "最多 3 跳", C.amber],
    ["上游 NI 限速", "FC 和 > 1 → 112/128", C.red],
    ["令牌 < 1 禁注入", "桶上限 2", C.red],
  ];
  chain.forEach(([a, b, col], i) => {
    const x = 0.45 + i * 1.86;
    box(s, x, 1.25, 1.62, 0.5, a, col, C.white, { size: 9.5, border: col });
    text(s, b, x, 1.8, 1.62, 0.3, { fontSize: 9, color: C.gray, align: "center" });
    if (i < chain.length - 1) arrow(s, x + 1.63, 1.5, x + 1.85, 1.5, C.gray);
  });
  table(s, [
    ["参数", "文档（关闭）", "srcfc 实验值"],
    ["flowCtrl_En", "false", "true"],
    ["作用环", "top Req", "top Req + Dat"],
    ["Static_Rate", "72", "112"],
    ["Credit", "4", "2"],
    ["Window / Timeout", "64 / 128", "16 / 64"],
    ["SpreadCnt", "8", "3"],
    ["Static_CS", "偶数 CS", "全部 21 CS"],
  ], 0.45, 2.25, 4.4, [1.6, 1.4, 1.4], { size: 9, rowH: 0.3 });
  card(s, 5.05, 2.25, 4.5, 1.35, C.amber, "AIC 写令牌桶（细化版）", [
    "rate 224/256（Q0.8），12 位累加器，桶深 16",
    "每 core 9 + 12 + 5 位；读方向只靠环级流控",
    "bottom die 无流控：挡不住 HA 的 ×8 放大",
  ], { size: 9.3 });
  card(s, 5.05, 3.7, 4.5, 1.45, C.navy, "效果（相对 off）", [
    `变快：均匀读 ${pct(rel("uniform_read", "srcfc"))}，hotspot 读 ${pct(rel("hotspot_read", "srcfc"))}，allgather×4 ${pct(rel("allgather_c4", "srcfc"))}`,
    `变慢：均匀写 ${pct(rel("uniform_write", "srcfc"))}，alltoall ${pct(rel("alltoall", "srcfc"))}`,
    "限速 0.875 flit/拍比饱和所需高 47×，只在注入失败后触发",
  ], { size: 9.3 });
}

// ---------------------------------------------------------------- 24 benefit comparison
{
  const s = base("④ 效果对比", "有益效果：与 off、srcfc 逐场景对比", "负值表示 makespan 更短；竖线左侧为 10 个基础场景，右侧为 5 个加大数据量集合通信");
  img(s, "gain_heatmap.png", 0.45, 1.04, 9.1, 1.95);
  table(s, [
    ["方案", "变快 / 持平 / 变慢", "最好", "最差", "15 场景几何平均", "细化版 10 场景几何平均"],
    ["srcfc", "3 / 8 / 4", "−5.2%", "+29.7%", "+1.67%", "+3.01%"],
    ["itag_age", "3 / 5 / 7", "−4.4%", "+13.1%", "+1.34%", "+0.72%"],
    ["itag_deficit", "6 / 4 / 5", "−5.3%", "+11.6%", "+1.04%", "+0.45%"],
    ["etag_fc", `${ETAG.win} / ${ETAG.tie} / ${ETAG.loss}`, pct(ETAG.best), pct(ETAG.worst), pct2(ETAG.geo), "—"],
  ], 0.45, 3.05, 9.1, [1.35, 1.85, 1.05, 1.0, 1.9, 1.95], { size: 9.5, rowH: 0.26 });
  card(s, 0.45, 4.42, 9.1, 0.7, C.teal, "有没有不劣化、又有较大收益的方案？",
    `有：etag_fc。15 个场景最差只慢 ${pctAbs(ETAG.worst)}，hotspot 读快 ${pctAbs(rel("hotspot_read", "etag_fc"))}；只部署在 top 即保住收益，按部署计面积 1.125。只进前沿 ${frontCount("etag_fc")} 次，是因为其余场景略慢于 off（第 25–26 页）。`,
    { size: 10, titleGap: 0.24, titleSize: 12 });
}

// ---------------------------------------------------------------- etag_fc principle
{
  const s = base("④ 不劣化方案 · etag_fc", "etag_fc：e-tag 预约弹出 + 并入环级流控",
    "src/TReserveState.cpp（tryToTag / grantReserveSlot）；TNetworkInterfaceBase.cpp:913（e-tag 频度并入 FC 等级）\n配置 etagFcEn=true、etagMaxReserveSlots=2、etagFcLevel=1、2、4、8、etagFcWindow=64");
  const steps = [
    ["1", "flit 到达目的 CS 弹出失败 → 给该输入方向打 e-tag", C.navy],
    ["2", "NI 在它绕回前 10 拍内预留输出缓冲位置，最多 2 个（基线 1 个），下一圈保证弹出", C.teal],
    ["3", "每 64 拍统计本 NI 发出的 e-tag 数，与输出停顿拍数取大，按 1 / 2 / 4 / 8 映射为等级 0–4", C.amber],
    ["4", "该等级与注入失败等级取大后沿环反向通告，上游 NI 按 112/128 限速（只有 top 环打开了环级流控）", C.red],
  ];
  steps.forEach(([n, t, col], i) => {
    const col2 = i % 2;
    const row = Math.floor(i / 2);
    const x = 0.45 + col2 * 4.6;
    const y = 1.1 + row * 0.78;
    s.addShape(pres.shapes.OVAL, { x, y: y + 0.14, w: 0.36, h: 0.36, fill: { color: col }, line: { color: col } });
    text(s, n, x, y + 0.14, 0.36, 0.36, { fontSize: 12, bold: true, color: C.white, align: "center", valign: "middle" });
    s.addShape(pres.shapes.RECTANGLE, { x: x + 0.46, y, w: 4.0, h: 0.68, fill: { color: C.white }, line: { color: col } });
    text(s, t, x + 0.56, y + 0.04, 3.82, 0.6, { fontSize: 11, valign: "middle" });
  });
  card(s, 0.45, 2.74, 4.5, 0.95, C.teal, "为什么不劣化", "预约只在弹出失败后才发生，轻载时不动作；\n限速只在拥塞等级和 > 1 时触发。", { size: 11, titleGap: 0.26 });
  card(s, 5.1, 2.74, 4.45, 0.95, C.amber, "收益来源（实测）", "只开 top 时 hotspot 读仍快 11.8%，只开 bottom 仅快 3.8%：\n收益来自 top Dat 环上 e-tag 驱动的环级限速。", { size: 10.5, titleGap: 0.26 });
  card(s, 0.45, 3.79, 9.1, 0.95, C.navy, "面积", "面积代理 1.19：按 216 个 NI × 88 位计。按实际部署计：e-tag 流控状态在 11112 个 NI 上（top Dat 环 1248、bottom 全部环 9864），每 NI 约 10 位（8 位窗口计数 + 2 位等级），全部署 2.11，仅 top 1.125；只部署在 top 已保住全部收益（下一页）。", { size: 11, titleGap: 0.26 });
  if (!ETAG_SCOPE_SLIDE) {
    text(s, "部署范围验证仿真进行中", 0.45, 4.82, 9.1, 0.28, { fontSize: 12, bold: true, color: C.navy });
  }
}

if (ETAG_SCOPE_SLIDE) {
  const s = base("④ 不劣化方案 · etag_fc", "etag_fc：部署在 top、bottom 或全部", "out/noc_etag_scope；makespan 单位 ns，括号内为相对 off");
  const rows = (ETAG_SCOPE.data.rows || []).filter((r) => r && r.label);
  const head = ["场景", "off", "全部署", "仅 top", "仅 bottom"];
  const body = rows.map((r) => {
    const fmt = (v) => {
      if (v === null || v === undefined || v === "") return "—";
      const n = Number(v);
      if (!Number.isFinite(n)) return "—";
      const off = Number(r.off);
      const base = n.toFixed(1);
      if (!Number.isFinite(off) || off === 0) return base;
      return `${base}（${pct(n / off - 1)}）`;
    };
    const offN = Number(r.off);
    const offTxt = Number.isFinite(offN) ? offN.toFixed(1) : "—";
    return [r.label, offTxt, fmt(r.all), fmt(r.top), fmt(r.bottom)];
  });
  const conclusion = typeof ETAG_SCOPE.data.conclusion === "string" ? ETAG_SCOPE.data.conclusion.trim() : "";
  const top = 1.12;
  const bannerH = conclusion ? 0.58 : 0;
  const tableBottom = 5.06 - bannerH - (conclusion ? 0.08 : 0);
  const rowH = Math.min(0.3, (tableBottom - top) / Math.max(body.length + 1, 1));
  const tSize = rowH >= 0.26 ? 10 : 8.5;
  table(s, [head, ...body], 0.45, top, 9.1, [1.5, 1.9, 1.95, 1.9, 1.85], {
    size: tSize, rowH, margin: rowH < 0.24 ? 0.02 : 0.03,
  });
  if (conclusion) {
    const by = top + rowH * (body.length + 1) + 0.06;
    s.addShape(pres.shapes.RECTANGLE, { x: 0.45, y: by, w: 9.1, h: bannerH, fill: { color: C.navy }, line: { color: C.navy } });
    text(s, conclusion, 0.58, by, 8.84, bannerH, { fontSize: 11, color: C.white, valign: "middle" });
  }
}

// ---------------------------------------------------------------- 25 area cost
{
  const s = base("④ 面积代价", "面积代价：计数口径决定结论", "全部署 = 7800 个带 i-tag 端口的 highway（每颗 top 36 CS、每颗 bottom 434 CS，各 6 张子网）");
  img(s, "area.png", 0.45, 1.15, 5.55, 2.8, "left");
  const sa = SCOPE ? SCOPE.area : null;
  table(s, [
    ["方案", "代理", "细化", "全部署", "仅 top"],
    ["off", "1.000", "1.000", "1.000", "1.000"],
    ["srcfc", DATA.area.srcfc.toFixed(3), "1.086", "1.086", "1.086"],
    ["itag_age", DATA.area.itag_age.toFixed(3), "1.010", "1.156", sa ? sa.itag_age.top.toFixed(3) : "—"],
    ["itag_deficit", DATA.area.itag_deficit.toFixed(3), "1.013", "3.340", sa ? sa.itag_deficit.top.toFixed(3) : "—"],
  ], 6.15, 1.15, 3.4, [1.0, 0.6, 0.6, 0.6, 0.6], { size: 8.5, rowH: 0.3 });
  card(s, 6.15, 2.8, 3.4, 1.25, C.purple, "口径差异", "代理把 srcfc 按 120 个 AIC 计，却把 i-tag 按一颗 top die 的 42 个站点计；实际配置把 i-tag 写进了两种 die 上所有设备端口。", { size: 9 });
  card(s, 0.45, 4.12, 9.1, 1.08, C.red, "对入选的影响", [
    "itag_age 每 highway 2 位：全部署 1.156、仅 top 1.052，都 < 1.3；itag_deficit 每 highway 30 位：全部署 3.34、仅 top 1.778，都超出",
    "srcfc 的环级流控硬件本来就有（文档 §2，只是关闭），只计 AIC 写令牌桶",
  ], { size: 9, titleGap: 0.32 });
}

// ---------------------------------------------------------------- 26 scope experiment
{
  const s = base("④ 面积代价", "部署范围实验：i-tag 只开在 top 或只开在 bottom", "out/noc_itag_scope；makespan 单位 ns，括号内为相对 off");
  if (SCOPE && SCOPE.complete) {
    const rows = [["方案", "场景", "off", "全部署", "仅 top", "仅 bottom"]];
    SCOPE.rows.forEach((r) => {
      const best = Math.min(r.all, r.top, r.bottom);
      const f = (v) => {
        const t = `${v.toFixed(1)}（${pct(v / r.off - 1)}）`;
        return v === best && v < r.off ? { text: t, options: { bold: true, color: C.teal } } : t;
      };
      rows.push([r.scheme, r.label, r.off.toFixed(1), f(r.all), f(r.top), f(r.bottom)]);
    });
    table(s, rows, 0.45, 1.15, 9.1, [1.2, 1.5, 0.9, 1.85, 1.85, 1.8], { size: 8.8, rowH: 0.29 });
    const a = SCOPE.area;
    const y = 1.15 + rows.length * 0.29 + 0.15;
    card(s, 0.45, y, 4.47, 5.15 - y, C.teal, "itag_age：部署在 top 即可", [
      "只开 top 保住全部 3 个场景的收益，hotspot 读、alltoall 比全部署更好",
      "只开 bottom 时 alltoall 变慢 4.0%",
      `面积：2 位 × ${SCOPE.hw.top} = ${2 * SCOPE.hw.top} 位 → ${a.itag_age.top.toFixed(3)}，低于 srcfc 的 1.086`,
    ], { size: 9 });
    card(s, 5.08, y, 4.47, 5.15 - y, C.purple, "itag_deficit：任何单侧都超 1.3", [
      "hotspot 读需两侧都开（仅 top −2.3%，仅 bottom +2.5%）",
      "加大集合通信只开 bottom 即等于全部署，只开 top 更好",
      `面积：仅 top ${a.itag_deficit.top.toFixed(3)}，仅 bottom ${a.itag_deficit.bottom.toFixed(3)}；需压到 ≤ 11 位/highway 才进 1.3（未验证）`,
    ], { size: 9 });
  } else {
    text(s, "部署范围实验尚未完成。", 0.45, 1.3, 9, 0.4, { fontSize: 12 });
  }
}

// ---------------------------------------------------------------- 27 conclusions
{
  const s = base("总结", "结论与下一步");
  const items = [
    [C.red, "1 · 需要源端流控（读方向）", "28–187×", "硬件 outstanding / 饱和所需在途量",
      "越过饱和点后读 goodput 崩塌近一半。固定速率的 srcfc 只拿到 −1.8%~−5.2%，离 hotspot 读约 2× 的空间很远。"],
    [C.teal, "2 · 不劣化方案：etag_fc", pct(rel("hotspot_read", "etag_fc")), "hotspot 读；其余场景最差 " + pct(ETAG.worst),
      `15 个场景均劣化 < 5%。只部署在 top 即保住全部收益，按实际部署计面积 1.125 < 1.3（第 26 页）。`],
    [C.purple, "3 · 入选方案都是场景依赖", "+5%~+30%", "入选方案的最差回退",
      "三者前沿场景几乎不重叠，不宜单独默认开启。按部署计数 itag_deficit 超出 1.3；itag_age 只需部署在 top（1.052）。"],
    [C.amber, "4 · 下一步 CA model", "≈18 / ≈3", "均匀 / hotspot 热分区的窗口（笔/core）",
      "以 AIC 发 REQ 为控制点，按 HA 分区或 3DIO 链路设窗口，用 3DIO 出向占用做反馈；按硬件规则补建子通道选择；面积按实际部署计数。"],
  ];
  items.forEach(([col, t, v, lab, b], i) => {
    const x = 0.45 + (i % 2) * 4.6, y = 1.15 + Math.floor(i / 2) * 2.03;
    const w = 4.5, h = 1.9;
    s.addShape(pres.shapes.RECTANGLE, { x, y, w, h, fill: { color: C.white }, line: { color: C.line, width: 0.75 } });
    s.addShape(pres.shapes.RECTANGLE, { x, y, w: 0.07, h, fill: { color: col }, line: { color: col } });
    text(s, t, x + 0.2, y + 0.1, w - 0.3, 0.3, { fontSize: 12.5, bold: true, color: col });
    stat(s, x + 0.2, y + 0.45, 1.75, v, lab, col, 21);
    text(s, b, x + 2.05, y + 0.5, w - 2.3, h - 0.6, { fontSize: 10 });
  });
}

// ---------------------------------------------------------------- 28 appendix
{
  const s = base("附录", "数据来源、假设与局限");
  card(s, 0.45, 1.15, 4.45, 3.95, C.navy, "数据与脚本", [
    "负载曲线：out/noc_load_curve_hw，共 40 点",
    "基础 Pareto：out/noc_pareto4、out/noc_collective11",
    "加大集合通信：out/noc_collective_collapse",
    "细化版：out/noc_uarch_top3；docs/uarch_top3.md",
    "部署范围：out/noc_itag_scope",
    "子通道轮询：out/noc_subrr",
    "e-tag 部署范围：out/noc_etag_scope",
    "图表：docs/srcfc_ca_model/make_figs.py",
    "本文件：docs/srcfc_ca_model/build_deck.js",
  ], { size: 10.5 });
  card(s, 5.1, 1.15, 4.45, 3.95, C.red, "假设与局限", [
    "SoC 框架为重构，非量产导出；HBM 访问延迟取 0",
    "bottom 环链路延迟为推断（文档未给）",
    `仿真暂时只用 Rsp/Dat 子通道 0（轮询验证见第 ${P.subrr} 页）`,
    "环上诊断为仿真结束时快照，不是时间平均",
    "面积代理是状态位计数，不是综合面积",
    "开环扫点为 2× 间隔，真实饱和点在相邻两点之间",
    "部署范围实验只覆盖入选方案进过前沿的场景",
  ], { size: 10.5 });
}

const out = path.join(HERE, "源端流控_CA_model_研究.pptx");
pres.writeFile({ fileName: out }).then(() => console.log("wrote " + out));
