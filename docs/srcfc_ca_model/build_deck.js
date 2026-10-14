// Builds docs/srcfc_ca_model/源端流控_CA_model_研究.pptx (21 slides).
// Inputs: data.json (old seed-0 study), dstwin_raw.json (make_dstwin_data.py), scope_raw.json,
// etag_scope_raw.json, subrr_raw.json, figs/*.png.  Set DSTWIN_RAW=<file> to render with another dstwin_raw.json.
const fs = require("fs");
const path = require("path");
const pptxgen = require("pptxgenjs");

const HERE = __dirname;
const FIGS = path.join(HERE, "figs");
const readJson = (p) => JSON.parse(fs.readFileSync(p, "utf8"));
const DATA = readJson(path.join(HERE, "data.json"));
const RAW = readJson(process.env.DSTWIN_RAW || path.join(HERE, "dstwin_raw.json"));
const SCOPE = readJson(path.join(HERE, "scope_raw.json"));
const ETAG_SCOPE = readJson(path.join(HERE, "etag_scope_raw.json"));
const SUBRR = readJson(path.join(HERE, "subrr_raw.json"));
const OUT_FILE = process.env.DECK_OUT || path.join(HERE, "源端流控_CA_model_研究.pptx");

const FONT = "Noto Sans CJK SC";
const C = {
  navy: "1B2A41", teal: "0F7C82", amber: "E09F3E", red: "C8553D", purple: "8E44AD",
  gray: "6B7280", ink: "1F2937", bg: "F5F7FA", line: "D5DCE4", white: "FFFFFF",
  tealLight: "E3F2F2", amberLight: "FBF0DF", redLight: "F8E5E1", navyLight: "E8EEF5",
  purpleLight: "F1E6F6",
};

// ------------------------------------------------------------ page numbers (computed, never hard-coded)
const ORDER = ["cover", "summary", "hw", "bound", "curves", "mech", "little", "cands", "cmp4", "cmpcoll", "select",
  "dstwin", "uarch", "param", "limits", "concl", "appA", "appB", "appC"];
const PG = {};
ORDER.forEach((k, i) => { PG[k] = i + 1; });

// ------------------------------------------------------------ formatting helpers
const MINUS = "−";
function pp(v, d = 1) { // v in percent; null -> dash
  if (v === null || v === undefined || !Number.isFinite(v)) return "—";
  if (Math.abs(v) < 0.5 * Math.pow(10, -d)) return "0";
  return (v > 0 ? "+" : MINUS) + Math.abs(v).toFixed(d) + "%";
}
function pct(v) { return pp(v * 100, 1); }       // fraction -> percent text
function pct2(v) { return pp(v * 100, 2); }
function pctAbs(v) { return Math.abs(v * 100).toFixed(1) + "%"; }
function num(v, d = 0) { return v === null || v === undefined || !Number.isFinite(v) ? "—" : v.toFixed(d); }
function x2(v) { return v === null || v === undefined || !Number.isFinite(v) ? "—" : v.toFixed(2) + "×"; }
function rel(scene, scheme) { return DATA.makespan[scene][scheme] / DATA.makespan[scene].off - 1; }

const OP_LABEL = { uniform_read: "均匀读", uniform_write: "均匀写", hotspot_read: "hotspot 读", hotspot_write: "hotspot 写" };
const SCENE_LABEL = Object.assign({
  broadcast: "broadcast", gather: "gather", reduce: "reduce", allgather: "allgather",
  allreduce: "allreduce", alltoall: "alltoall", broadcast_c32: "broadcast×32",
  gather_c32: "gather×32", reduce_c32: "reduce×32", allgather_c4: "allgather×4",
  allreduce_c32: "allreduce×32",
}, OP_LABEL);
function sceneLabel(k) { return SCENE_LABEL[k] || k || "—"; }
const OPS = RAW.ops;
const COLL = RAW.collective_scenes;
const OLD = ["itag_age", "itag_deficit", "etag_fc"];

// ------------------------------------------------------------ dstwin_raw accessors
const S4 = (op, sch) => RAW.four_ops[op].schemes[sch];
const BOUND = (op) => RAW.four_ops[op].bound_ns;
const CS = (sc, sch) => RAW.collectives.scenes[sc].schemes[sch];
const CSUM = (sch, ref) => ((RAW.collectives.summary[sch] || {})["vs_" + ref]) || { n_scenes: 0 };
const AREA = RAW.area;
const COLL_DONE = RAW.collectives.complete;
const MISSING = () => (COLL_DONE ? "—" : "运行中");
function nRange(sch, ref) {
  const ns = OPS.map((op) => S4(op, sch)["vs_" + ref].n);
  const lo = Math.min(...ns), hi = Math.max(...ns);
  return lo === hi ? String(lo) : `${lo}–${hi}`;
}
function cellPct(p, o = {}) {
  if (!p || !p.n) return { text: MISSING(), options: { color: C.gray, align: "center" } };
  const v = p.mean_pct;
  const col = v < -1 ? C.teal : v > 1 ? C.red : C.ink;
  const t = pp(v, o.d || 1) + (o.n ? ` (${p.n})` : "");
  return { text: t, options: { color: col, bold: Math.abs(v) >= 1, align: "center" } };
}

// 15-scene stats for the old single-sample study
function schemeStats(scheme) {
  const scenes = DATA.scenes.filter((sc) => DATA.makespan[sc] && DATA.makespan[sc][scheme] != null);
  const ratios = scenes.map((sc) => DATA.makespan[sc][scheme] / DATA.makespan[sc].off);
  let win = 0, tie = 0, loss = 0, best = Infinity, worst = -Infinity;
  ratios.forEach((r) => {
    const d = r - 1;
    if (d < -0.0005) win += 1; else if (d > 0.0005) loss += 1; else tie += 1;
    best = Math.min(best, d); worst = Math.max(worst, d);
  });
  const geo = Math.exp(ratios.reduce((s, r) => s + Math.log(r), 0) / ratios.length) - 1;
  return { win, tie, loss, best, worst, geo, n: scenes.length };
}
function uarchGeo(scheme) {
  const scs = Object.keys(DATA.uarch);
  const r = scs.map((sc) => DATA.uarch[sc][`${scheme}_ua`] / DATA.makespan[sc].off);
  if (r.some((v) => !Number.isFinite(v))) return null;
  return Math.exp(r.reduce((s, v) => s + Math.log(v), 0) / r.length) - 1;
}
function frontCount(scheme) { return DATA.scenes.filter((sc) => (DATA.front[sc] || []).includes(scheme)).length; }

// ------------------------------------------------------------ derived numbers used in several places
const HOT_R = S4("hotspot_read", "dstwin");
const UNI_R = S4("uniform_read", "dstwin");
const OFF_RATIO = (op) => S4(op, "off").mean / BOUND(op);       // off mean vs lower bound
const DW_RATIO = (op) => S4(op, "dstwin").mean / BOUND(op);
const SRC_AREA_PROXY = AREA.srcfc.proxy, SRC_AREA_REF = AREA.srcfc.refined;
const DW_W = 12;
const NEED_U = (5761 * 195.3 / 512) / 120, NEED_H = (1444.5 * 116.4 / 512) / 120;   // must match fig_bdp in make_figs.py
const OUT_XU = (512 / NEED_U).toFixed(0), OUT_XH = (512 / NEED_H).toFixed(0);
const DW_BITS_W = Math.ceil(Math.log2(DW_W + 1));                // w = bit_length(W)
const DW_BITS_CORE = (8 + 2 + 8) * DW_BITS_W;                    // 8 counters + 2 window regs + 8 comparators
const DW_BITS = DW_BITS_CORE * 120;
const DW_AREA_CHECK = 1 + DW_BITS / 1e5;
if (Math.abs(DW_AREA_CHECK - AREA.dstwin.proxy) > 5e-5) throw new Error(`dstwin area mismatch ${DW_AREA_CHECK} vs ${AREA.dstwin.proxy}`);
const HOLD_BITS = 240 * 8;                                       // conservative per-port hold register
if (Math.abs(1 + (DW_BITS + HOLD_BITS) / 1e5 - AREA.dstwin.conservative) > 5e-5) throw new Error("dstwin conservative area mismatch");
const fmtA = (v, d = 3) => (v === null || v === undefined ? "—" : v.toFixed(d));

const SCHEMES = ["off", "srcfc", "itag_age", "itag_deficit", "etag_fc", "dstwin"];
const OTHERS = ["srcfc", "itag_age", "itag_deficit", "etag_fc"];     // schemes other than off and dstwin
// makespan means of a scheme and of off over their common seeds (paired), for "× lower bound"
function commonMeans(op, sch) {
  const a = S4(op, sch).seeds, o = S4(op, "off").seeds;
  const com = Object.keys(a).filter((k) => k in o);
  if (!com.length) return null;
  const m = (d) => com.reduce((s, k) => s + d[k], 0) / com.length;
  return { n: com.length, cfg: m(a), off: m(o) };
}
function boundX(op, sch) {
  if (sch === "off") return OFF_RATIO(op);
  const c = commonMeans(op, sch);
  return c ? c.cfg / BOUND(op) : null;
}
const nTag = (n, full = 3) => (n < full ? `（n=${n}）` : "");
// dstwin collective results vs off (3 jitter seeds, paired); scenes without data are "运行中"
const D_VS_OFF = (sc) => CS(sc, "dstwin").vs_off;
const collWith = () => COLL.filter((sc) => D_VS_OFF(sc).n);
const collPending = () => COLL.filter((sc) => !D_VS_OFF(sc).n);
function collList(pred) {
  return collWith().filter((sc) => pred(D_VS_OFF(sc).mean_pct))
    .sort((a, b) => D_VS_OFF(a).mean_pct - D_VS_OFF(b).mean_pct)
    .map((sc) => `${sceneLabel(sc)} ${pp(D_VS_OFF(sc).mean_pct)}${nTag(D_VS_OFF(sc).n)}`).join("、") || "无";
}
const isFast = (v) => v < -0.05, isSlow = (v) => v > 0.05, isSame = (v) => Math.abs(v) <= 0.05;
const pendTxt = () => (collPending().length ? `；${collPending().map(sceneLabel).join("、")} 运行中` : "");
const dSlowest = () => collWith().sort((a, b) => D_VS_OFF(b).mean_pct - D_VS_OFF(a).mean_pct);
const slowTop = (k) => dSlowest().slice(0, k).map((sc) => `${sceneLabel(sc)} ${pp(D_VS_OFF(sc).mean_pct, 0)}${nTag(D_VS_OFF(sc).n)}`).join("、");
const nLosers = () => collWith().filter((sc) => isSlow(D_VS_OFF(sc).mean_pct)).length;
const nWinners = () => collWith().filter((sc) => isFast(D_VS_OFF(sc).mean_pct)).length;
const hotRange = () => {   // other schemes' hotspot-read change vs off (paired)
  const v = OTHERS.map((k) => S4("hotspot_read", k).vs_off).filter((p) => p.n);
  const xs = OTHERS.map((k) => boundX("hotspot_read", k)).filter((x) => x !== null);
  return { lo: Math.min(...v.map((p) => p.mean_pct)), hi: Math.max(...v.map((p) => p.mean_pct)), n: Math.min(...v.map((p) => p.n)), xmin: Math.min(...xs) };
};
const etagHot = () => S4("hotspot_read", "etag_fc").vs_off;
const RRR = RAW.collectives.root_read_rate.configs;   // gather_c32 read phase: off / rec (W=12) / w16
const rrOk = () => RRR.off && RRR.rec && RRR.w16;

// ============================================================================================
// TEXT SLOTS — interpretive sentences (final wording); every number is computed from dstwin_raw.json.
// ============================================================================================
const TXT_Q2 = (() => {
  const h = hotRange(), e = etagHot();
  return `6 个方案多种子配对：hotspot 读相对 off，dstwin ${pp(HOT_R.vs_off.mean_pct)}（n=${HOT_R.vs_off.n}，下限的 ${DW_RATIO("hotspot_read").toFixed(2)}×），其余 4 个方案在 ${pp(h.lo)}~${pp(h.hi)}（n=${h.n}），距下限 ≥ ${(Math.floor(h.xmin * 10) / 10).toFixed(1)}×；etag_fc 单样本 ${pp(e.best_pct)} 是种子 0 的偶然，${e.n} 个种子配对为 ${pp(e.mean_pct)}。`;
})();
const TXT_Q3 = (() => {
  const slow = nLosers() ? `在 ${nLosers()} 个集合通信场景变慢（${slowTop(2)}）` : "集合通信暂无变慢场景";
  return `选 dstwin：hotspot 读 ${pp(HOT_R.vs_srcfc.mean_pct)}（相对 srcfc）、均匀读 ${pp(UNI_R.vs_srcfc.mean_pct)}、写不变；但${slow}，需先加拥塞门控再默认开启（第 ${PG.limits} 页）。`;
})();
const TXT_SUMMARY_BANNER = (() => {
  const h = hotRange();
  return `总体判断：读方向需要按目的链路区分的源端流控。6 个方案中只有 dstwin 把 hotspot 读压到下限附近（${DW_RATIO("hotspot_read").toFixed(2)}×，面积 ${fmtA(AREA.dstwin.proxy)}），其余方案多种子复核后均 ≥ ${(Math.floor(h.xmin * 10) / 10).toFixed(1)}×；但 dstwin 会限住单核对不拥塞链路的连续读，在 ${nLosers()} 个集合通信场景变慢（最差 ${slowTop(1)}），需先加拥塞门控再默认开启。`;
})();
const TXT_CMP4 = (() => {
  const h = hotRange();
  const u = OTHERS.map((k) => S4("uniform_read", k).vs_off), uw = OTHERS.map((k) => S4("uniform_write", k).vs_off), hw = OTHERS.map((k) => S4("hotspot_write", k).vs_off);
  const rg = (a) => `${pp(Math.min(...a.map((p) => p.mean_pct)))}~${pp(Math.max(...a.map((p) => p.mean_pct)))}`;
  const hs = OTHERS.map((k) => `${k} ${pp(S4("hotspot_read", k).vs_srcfc.mean_pct)}`).filter((_, i) => OTHERS[i] !== "srcfc").join("、");
  return `hotspot 读：dstwin ${pp(HOT_R.vs_off.mean_pct)}（相对 srcfc ${pp(HOT_R.vs_srcfc.mean_pct)}，n=${HOT_R.vs_off.n}），其余 4 个方案相对 off ${pp(h.lo)}~${pp(h.hi)}（相对 srcfc：${hs}，n=${h.n}）。均匀读：dstwin ${pp(UNI_R.vs_off.mean_pct)}（n=${UNI_R.vs_off.n}），其余 ${rg(u)}（n=${Math.min(...u.map((p) => p.n))}）；均匀写其余 ${rg(uw)}，hotspot 写 ${rg(hw)}，dstwin 写窗口为 0 = off。均匀负载单种子有 ±10% 混沌波动，n ≤ 4 的差异应谨慎对待。`;
})();
const TXT_COLL_TAKEAWAY = (() => {
  const s = CSUM("srcfc", "off");
  const o3 = ["itag_age", "itag_deficit", "etag_fc"].map((k) => { const d = CSUM(k, "off"); return d.n_scenes ? `${k} 最差 ${pp(d.worst_pct)}（${sceneLabel(d.worst_scene)}）` : `${k} 运行中`; }).join("，");
  const dd = CSUM("dstwin", "off");
  return `dstwin（3 个抖动种子配对）变快：${collList(isFast)}；持平：${collList(isSame)}；变慢：${collList(isSlow)}${pendTxt()}。srcfc（n=3）：变快 ${s.wins || 0} / 变慢 ${s.losses || 0}，最差 ${pp(s.worst_pct)}（${sceneLabel(s.worst_scene)}）。itag_age、itag_deficit、etag_fc 在集合通信上只有单样本（n=1）：${o3}。${dd.n_scenes ? `dstwin 几何平均 ${pp(dd.geomean_pct, 1)}，最差 ${pp(dd.worst_pct)}（${sceneLabel(dd.worst_scene)}）。` : ""}`;
})();
const TXT_SELECT = (() => {
  const h = hotRange();
  return `选择 dstwin：它是 6 个方案中唯一满足三条设计要求（AIC 发 REQ 处、按目的链路区分、有界）且把 hotspot 读压到下限 ${DW_RATIO("hotspot_read").toFixed(2)}× 的方案（其余 ≥ ${(Math.floor(h.xmin * 10) / 10).toFixed(1)}×），面积 ${fmtA(AREA.dstwin.proxy)}（保守 ${fmtA(AREA.dstwin.conservative)}）< 1.3。代价：在 ${nLosers()} 个集合通信场景变慢（最差 ${slowTop(1)}），原因与适用范围见第 ${PG.limits} 页。`;
})();
const TXT_COLL_CAUSE = (() => {
  const r = RRR;
  const nums = rrOk()
    ? `gather×32 读阶段（种子 0）：off ${num(r.off.rate_B_per_ns)} B/ns → W=12 ${num(r.rec.rate_B_per_ns)} B/ns，反推 RTT = 12 × 512 / ${num(r.rec.rate_B_per_ns)} ≈ ${num(r.rec.implied_rtt_ns)} ns，即空载往返，链路并不拥塞；W=16 ${num(r.w16.rate_B_per_ns)} B/ns（RTT ≈ ${num(r.w16.implied_rtt_ns)} ns）`
    : "root_read_rate 数据缺失";
  const w16 = (() => { const a = CS("gather_c32", "off").seeds["0"], b = RAW.collectives.scenes.gather_c32.sensitivity.w16.makespan; return b && a ? `；W=16 仍 ${pp((b / a - 1) * 100, 0)}（种子 0）` : ""; })();
  return { mech: `集合通信按计划顺序发射（两个端口共用一个计划，按端口阻塞不起作用）。每核在一条链路上的在途量被限为 W，总在途被限为 8W = ${8 * DW_W} 笔（硬件 512）。一个核的请求流里连续落在同一链路上的请求数超过 W 时（gather×32：每个 HA 32 块连续、6 个 HA 同分区，同一链路连续 ${32 * 6} 笔），该核在这条链路上的吞吐被限为 W × 512 B / RTT，与链路是否拥塞无关。`, nums: nums + w16 };
})();
const TXT_FINAL = (() => {
  return `dstwin 方向正确：hotspot 读从下限的 ${OFF_RATIO("hotspot_read").toFixed(2)}×（off）降到 ${DW_RATIO("hotspot_read").toFixed(2)}×，均匀读 ${pp(UNI_R.vs_srcfc.mean_pct)}（相对 srcfc，n=${UNI_R.vs_srcfc.n}），写不变，面积 ${fmtA(AREA.dstwin.proxy)}；但会把单核对不拥塞链路的连续读限为 W×512 B/RTT，${nLosers()} 个集合通信场景变慢（最差 ${slowTop(1)}）${pendTxt()}。需先加拥塞门控再默认开启。`;
})();

// ------------------------------------------------------------ pptx plumbing
const pres = new pptxgen();
pres.layout = "LAYOUT_16x9";
pres.author = "bufferless-ring-noc";
pres.title = "12 top + 2 bottom 源端流控研究：瓶颈、6 个方案的比较与最优方案 dstwin";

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
function base(key, section, title, source) {
  const s = pres.addSlide();
  pageNo += 1;
  if (PG[key] !== pageNo) throw new Error(`slide '${key}' built as page ${pageNo}, expected ${PG[key]}`);
  s.background = { color: C.bg };
  if (section) {
    const pw = 0.3 + textWidth(section, 9);
    s.addShape(pres.shapes.ROUNDED_RECTANGLE, {
      x: 0.45, y: 0.22, w: pw, h: 0.26, fill: { color: C.teal }, line: { color: C.teal }, rectRadius: 0.06,
    });
    s.addText(section, {
      x: 0.45, y: 0.22, w: pw, h: 0.26, margin: 0,
      fontFace: FONT, fontSize: 9, color: C.white, bold: true, align: "center", valign: "middle",
    });
  }
  s.addText(title, {
    x: 0.45, y: 0.5, w: 9.1, h: 0.55, margin: 0,
    fontFace: FONT, fontSize: 21, bold: true, color: C.navy, valign: "middle", fit: "shrink",
  });
  s.addText(String(pageNo), {
    x: 9.1, y: 5.28, w: 0.45, h: 0.22, margin: 0, fontFace: FONT, fontSize: 8, color: C.gray, align: "right",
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
    x, y, w, h, margin: 0, fontFace: FONT, fontSize: 11, color: C.ink, valign: "top", paraSpaceAfter: 3,
  }, o));
}
function bullets(slide, items, x, y, w, h, o = {}) {
  const runs = [];
  items.forEach((it, i) => {
    const last = i === items.length - 1;
    if (typeof it === "string") {
      const parts = it.split("\n");
      parts.forEach((p, k) => {
        const end = last && k === parts.length - 1;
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
    x, y, w, h, margin: 0, fontFace: FONT, fontSize: 11, color: C.ink, valign: "top", paraSpaceAfter: 5,
  }, o));
}
function card(slide, x, y, w, h, color, title, body, o = {}) {
  slide.addShape(pres.shapes.RECTANGLE, { x, y, w, h, fill: { color: o.fill || C.white }, line: { color: C.line, width: 0.75 } });
  slide.addShape(pres.shapes.RECTANGLE, { x, y, w: 0.07, h, fill: { color }, line: { color } });
  let top = y + 0.1;
  if (title) {
    text(slide, title, x + 0.2, top, w - 0.3, 0.3, { fontSize: o.titleSize || 12, bold: true, color });
    top += o.titleGap || 0.36;
  }
  if (Array.isArray(body)) {
    bullets(slide, body, x + 0.2, top, w - 0.32, h - (top - y) - 0.1, {
      fontSize: o.size || 10.5, paraSpaceAfter: o.para != null ? o.para : 5,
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
function banner(slide, t, y, h, o = {}) {
  slide.addShape(pres.shapes.RECTANGLE, { x: 0.45, y, w: 9.1, h, fill: { color: o.fill || C.navy }, line: { color: o.fill || C.navy } });
  text(slide, t, 0.62, y, 8.76, h, { fontSize: o.size || 10.5, color: C.white, valign: "middle" });
}
function table(slide, rows, x, y, w, colW, o = {}) {
  const head = rows[0].map((c) => ({
    text: c, options: { bold: true, color: C.white, fill: { color: o.headColor || C.navy }, align: "center" },
  }));
  const body = rows.slice(1).map((r, i) => r.map((c) => {
    const stripe = { fill: { color: i % 2 ? "EEF2F6" : C.white } };
    if (typeof c === "object" && c !== null) return { text: c.text, options: Object.assign({}, stripe, c.options) };
    return { text: String(c), options: stripe };
  }));
  slide.addTable([head, ...body], {
    x, y, w, colW, fontFace: FONT, fontSize: o.size || 9.5, color: C.ink,
    border: { type: "solid", pt: 0.5, color: C.line }, valign: "middle",
    rowH: o.rowH || 0.26, margin: o.margin != null ? o.margin : 0.04,
  });
}
const ctr = (t, o = {}) => ({ text: String(t), options: Object.assign({ align: "center" }, o) });

// ---------------------------------------------------------------- 1 cover
{
  const s = pres.addSlide();
  pageNo += 1;
  s.background = { color: C.navy };
  s.addShape(pres.shapes.RECTANGLE, { x: 0, y: 0, w: 0.22, h: 5.625, fill: { color: C.teal }, line: { color: C.teal } });
  text(s, "研究材料 · 2026-10-13", 0.8, 0.9, 8, 0.3, { fontSize: 12, color: "9FB3C8" });
  text(s, "12 top + 2 bottom 硬件条件下的\n源端流控 CA model 研究", 0.8, 1.35, 8.6, 1.5,
    { fontSize: 32, bold: true, color: C.white, valign: "top" });
  text(s, "瓶颈与上限分析 · 6 个方案的统一比较与选择 · 最优方案 dstwin（按目的 3DIO 链路的在途窗口）",
    0.8, 3.05, 8.8, 0.4, { fontSize: 13, color: "CADCFC" });
  const tags = [["周期级仿真", C.teal], ["12 top + 2 bottom", C.amber], ["bufferless 多环 NoC", "5B7FA6"]];
  let tx = 0.8;
  tags.forEach(([t, col]) => {
    const w = 0.3 + t.length * 0.15;
    s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: tx, y: 3.75, w, h: 0.34, fill: { color: col }, line: { color: col }, rectRadius: 0.08 });
    text(s, t, tx, 3.75, w, 0.34, { fontSize: 10.5, bold: true, color: C.white, align: "center", valign: "middle" });
    tx += w + 0.15;
  });
  text(s, "数据来源：tests/soc_sim 仿真结果（out/noc_load_curve_hw、noc_pareto4、noc_collective11、noc_collective_collapse、noc_uarch_top3、noc_itag_scope、noc_robust*、noc_dstwin*、noc_coll_dw*、noc_oldsch_robust）",
    0.8, 4.75, 8.7, 0.55, { fontSize: 9, color: "9FB3C8" });
}

// ---------------------------------------------------------------- 2 summary
{
  const s = base("summary", "概要", "三个问题与结论");
  const cw = 2.93, cy = 1.15, ch = 3.3;
  const cx = (i) => 0.45 + i * 3.085;
  const frame = (i, col, title) => {
    const x = cx(i);
    s.addShape(pres.shapes.RECTANGLE, { x, y: cy, w: cw, h: ch, fill: { color: C.white }, line: { color: C.line, width: 0.75 } });
    s.addShape(pres.shapes.RECTANGLE, { x, y: cy, w: 0.07, h: ch, fill: { color: col }, line: { color: col } });
    text(s, title, x + 0.2, cy + 0.1, cw - 0.3, 0.3, { fontSize: 12.5, bold: true, color: col });
  };
  // Q1
  frame(0, C.red, "Q1 需要源端流控吗？");
  stat(s, cx(0) + 0.2, cy + 0.38, cw - 0.3, x2(OFF_RATIO("hotspot_read")), `hotspot 读 off 的 makespan 相对理论下限（n=${S4("hotspot_read", "off").n}）`, C.red);
  bullets(s, [
    ["读：需要。", `下限 ${num(BOUND("hotspot_read"))} ns，off 实测 ${num(S4("hotspot_read", "off").mean)} ns，崩塌。`],
    ["写：不需要。", `hotspot 写 off 距下限仅 ${pp((OFF_RATIO("hotspot_write") - 1) * 100)}；均匀写瓶颈在环上搬运写数据。`],
    ["依据：", `硬件 outstanding 512 是饱和所需的 ${OUT_XU}×（均匀）、${OUT_XH}×（hotspot）。`],
  ], cx(0) + 0.2, cy + 1.42, cw - 0.32, ch - 1.5, { fontSize: 10.3, paraSpaceAfter: 6 });
  // Q2: all schemes in one table
  frame(1, C.purple, "Q2 6 个方案比较结果？");
  const sch = ["srcfc", "itag_age", "itag_deficit", "etag_fc", "dstwin"];
  const q2 = [["相对 off", "srcfc", "age", "def", "etag", "dstwin"]];
  OPS.forEach((op) => q2.push([OP_LABEL[op].replace("hotspot ", "hot "), ...sch.map((k) => cellPct(S4(op, k).vs_off))]));
  q2.push([ctr("n", { color: C.gray }), ...sch.map((k) => ctr(nRange(k, "off"), { color: C.gray }))]);
  table(s, q2, cx(1) + 0.15, cy + 0.42, 2.7, [0.5, 0.43, 0.42, 0.42, 0.43, 0.5], { size: 7.4, rowH: 0.22, margin: 0.01 });
  text(s, "配对均值（正值更慢）；age = itag_age，def = itag_deficit，etag = etag_fc；n 为公共种子数。",
    cx(1) + 0.2, cy + 1.78, cw - 0.32, 0.35, { fontSize: 7.8, color: C.gray });
  text(s, TXT_Q2, cx(1) + 0.2, cy + 2.17, cw - 0.32, 1.1, { fontSize: 8.8 });
  // Q3
  frame(2, C.teal, "Q3 选哪个方案？");
  stat(s, cx(2) + 0.2, cy + 0.38, cw - 0.3, pp(HOT_R.vs_srcfc.mean_pct), `dstwin：hotspot 读相对 srcfc（n=${HOT_R.vs_srcfc.n}）；下限的 ${DW_RATIO("hotspot_read").toFixed(2)}×`, C.teal);
  bullets(s, [
    ["配置：", `读窗口 ${DW_W}、按端口阻塞、写不控、不叠加 srcfc。`],
    ["均匀读 / 写：", `${pp(UNI_R.vs_srcfc.mean_pct)}（n=${UNI_R.vs_srcfc.n}）；写与 off 一致（均匀写 ${pp(S4("uniform_write", "dstwin").vs_srcfc.mean_pct)}，hotspot 写 ${pp(S4("hotspot_write", "dstwin").vs_srcfc.mean_pct)}）。`],
    ["代价：", TXT_Q3.replace(/^选 dstwin：/, "")],
    ["面积：", `${fmtA(AREA.dstwin.proxy)}（srcfc ${fmtA(SRC_AREA_PROXY)}）。`],
  ], cx(2) + 0.2, cy + 1.42, cw - 0.32, ch - 1.5, { fontSize: 8.8, paraSpaceAfter: 3 });
  banner(s, TXT_SUMMARY_BANNER, 4.55, 0.6, { size: 9.2 });
}

// ---------------------------------------------------------------- 3 hardware + method
{
  const s = base("hw", "背景", "硬件条件与评估方法", "来源：docs/topology.md、noc_setup.md、hardware_setup.md、flowcontrol_setup.md；docs/bottom_manyring.csv、bottom_daw.cfg");
  img(s, "topology.png", 0.45, 1.08, 5.1, 2.5, "left");
  text(s, "T1–T13 为 top die 编号（沿用 topology.md）：bottom 0 挂 T1–T6，bottom 7 挂 T8–T13。本研究流量不从 COC 发出。",
    0.45, 3.6, 5.2, 0.32, { fontSize: 8.3, color: C.gray });
  table(s, [
    ["项目", "取值"],
    ["Top die ×12", "10 core×2 端口 = 20 AIC；2 H 环×21 CS；2.5 GHz"],
    ["Bottom die ×2", "28 环（12 H+16 V）；96 HA/die；1.8 GHz"],
    ["HA", "134 B/ns，tracker 512"],
    ["3DIO Mux", "96 条；每方向 32 B/拍 @2.5 GHz，80 B/ns"],
    ["AIC outstanding", "读 512 / 写 256（每 core）"],
    ["事务", "512 B = 8 beat × 64 B"],
    ["子通道", "Req 1 · Rsp 2 · Snp 1 · Dat 2"],
  ], 5.8, 1.08, 3.75, [1.05, 2.7], { size: 8.3, rowH: 0.34 });
  const m = [
    [C.teal, "闭环 makespan", "4 种基本操作（均匀 / hotspot × 读 / 写，每 core 对 96 个 HA 各 4 笔）+ 11 个集合通信"],
    [C.navy, "开环负载曲线", "每拍以概率 P 注入，P = 1/512…1 共 10 点；取 20%–90% 时间窗"],
    [C.purple, "多种子配对比较", "均匀：order_seed；hotspot：inject_seed；集合通信：start_jitter_seed（每个 core 在每个集合通信阶段开始时随机延迟 0–15 拍）；配对均值 = Σcfg/Σref − 1"],
    [C.amber, "面积代理", "1 + 新增状态位 / 10⁵，只计新增寄存器；上限 1.3；不是综合面积"],
  ];
  m.forEach(([col, t, b], i) => card(s, 0.45 + i * 2.31, 4.0, 2.2, 1.12, col, t, b, { size: 8.4, titleSize: 11, titleGap: 0.28 }));
}

// ---------------------------------------------------------------- 4 bound
{
  const s = base("bound", "① 问题与上限", "容量上限与理论下限：瓶颈在 3DIO Mux 链路",
    "hotspot 份额：P(热)=0.5+0.5×6/96=17/32；分区 8 与分区 0 共用链路再加 1/32。下限 = 23,592,960 B ÷ 有效吞吐上限；多种子均值来自 out/noc_pareto4 与 out/noc_robust*");
  img(s, "funnel.png", 0.45, 1.1, 4.9, 3.45, "left");
  card(s, 5.5, 1.1, 4.05, 1.62, C.navy, "上限推导", [
    ["均匀：", `Mux 96 × 80 = 7680 B/ns → 下限 ${num(BOUND("uniform_read"))} ns；HA 读数据 25728 B/ns 是 Mux 的 3.35 倍`],
    ["hotspot：", `分区 0、8 共用 1 条链路，承载 18/32 流量：12 × 80 ÷ (18/32) = 1707 B/ns → 下限 ${num(BOUND("hotspot_read"))} ns`],
    ["实测线性区：", "均匀到 5767、hotspot 到 1445 B/ns，下一点即崩"],
  ], { size: 8.8, para: 2, titleGap: 0.28 });
  text(s, "off 的 makespan 相对下限（均值，ns；n = 种子数）", 5.5, 2.8, 4.05, 0.2, { fontSize: 9, bold: true, color: C.navy });
  table(s, [
    ["操作", "n", "off 均值", "下限", "off / 下限"],
    ...OPS.map((op) => [OP_LABEL[op], ctr(S4(op, "off").n), ctr(num(S4(op, "off").mean)), ctr(num(BOUND(op))),
      ctr(x2(OFF_RATIO(op)), { bold: true, color: OFF_RATIO(op) > 1.2 ? C.red : C.teal })]),
  ], 5.5, 3.03, 4.05, [1.05, 0.4, 0.9, 0.8, 0.9], { size: 9, rowH: 0.27 });
  text(s, "均匀场景存在约 ±10% 的混沌波动，故用多种子均值。", 5.5, 4.4, 4.05, 0.2, { fontSize: 8, color: C.gray });
  banner(s, `收益空间集中在 hotspot 读（off 为下限的 ${x2(OFF_RATIO("hotspot_read"))}）；hotspot 写已在下限的 ${pp((OFF_RATIO("hotspot_write") - 1) * 100)} 以内，均匀读 / 写距下限 ${pp((OFF_RATIO("uniform_read") - 1) * 100)} / ${pp((OFF_RATIO("uniform_write") - 1) * 100)}，不在崩塌区；均匀写的瓶颈在环上搬运写数据（3DIO 利用率约 63%），源端流控改变不了。`, 4.65, 0.47, { size: 9.5 });
}

// ---------------------------------------------------------------- 5 open-loop curves
{
  const s = base("curves", "① 问题与上限", "开环负载曲线：读崩塌，写平台",
    "开环、流控关闭、outstanding 为硬件值；out/noc_load_curve_hw（40 个点）");
  img(s, "curve_goodput.png", 0.45, 1.08, 6.3, 1.77, "left");
  img(s, "curve_latency.png", 0.45, 2.92, 6.3, 1.56, "left");
  const facts = [
    [C.navy, "均匀读", "峰值 5761 → 3039 B/ns（−47%）"],
    [C.red, "hotspot 读", "1444 → 556–825（−43%~−62%），不回升"],
    [C.navy, "均匀写", "5531 后平台 5480–5503，只有时延上升"],
    [C.red, "hotspot 写", "1444 后平台 1163–1373"],
  ];
  facts.forEach(([col, a, b], i) => {
    const y = 1.08 + i * 0.85;
    s.addShape(pres.shapes.RECTANGLE, { x: 6.95, y, w: 2.6, h: 0.77, fill: { color: C.white }, line: { color: C.line } });
    s.addShape(pres.shapes.RECTANGLE, { x: 6.95, y, w: 0.07, h: 0.77, fill: { color: col }, line: { color: col } });
    text(s, a, 7.12, y + 0.06, 2.35, 0.24, { fontSize: 10.5, bold: true, color: col });
    text(s, b, 7.12, y + 0.32, 2.35, 0.42, { fontSize: 9 });
  });
  text(s, [
    { text: "口径：", options: { bold: true, color: C.navy } },
    { text: "goodput = 20%–90% 窗口内完成事务字节数 ÷ 窗口时长（读以 8 个 DAT beat 全回到 AIC、写以完成 RSP 计完成）；注入率含被 outstanding 或 credit 拒绝的请求，goodput 低于注入率的部分即网络未消化的流量。时延 = REQ 进入 CHI 端口到完成，只统计已完成事务；线性区 89–116 ns，饱和后读 5.0–7.8 µs、hotspot 写 5.3–7.5 µs、均匀写 2.8 µs。" },
  ], 0.45, 4.55, 9.1, 0.6, { fontSize: 8.5, color: C.gray });
}

// ---------------------------------------------------------------- 6 mechanism
{
  const s = base("mech", "① 问题与上限", "机理：读的多余流量困在 bufferless 环上",
    "均匀读 P=1 与膝点对比，ring_occ.csv / debug_hold.txt 快照；hotspot 读 P=1：bottom Dat 7.5、bottom Req 103、top Req 455 次");
  const chain = [
    ["① AIC 发 REQ", "outstanding 512/core\n远超所需", C.navy],
    ["② HA 放大 ×8", "1 REQ → 8 DAT beat\n25.7 > 7.68 TB/s", C.amber],
    ["③ Dat 环绕圈", "3DIO 出向满，弹出失败\n平均 1.5 → 21 次", C.red],
    ["④ HA 反压 Req", "DAT 发不出\ntracker 130 → 7756", C.red],
    ["⑤ Req 环绕圈", "平均失败 153 / 378\nAIC Req NI 全满", C.red],
  ];
  chain.forEach(([a, b, col], i) => {
    const x = 0.45 + i * 1.86;
    box(s, x, 1.12, 1.62, 0.42, a, col, C.white, { size: 10.5, border: col });
    s.addShape(pres.shapes.RECTANGLE, { x, y: 1.54, w: 1.62, h: 0.66, fill: { color: C.white }, line: { color: col } });
    text(s, b, x + 0.06, 1.58, 1.5, 0.58, { fontSize: 9, align: "center", valign: "middle" });
    if (i < chain.length - 1) arrow(s, x + 1.63, 1.33, x + 1.85, 1.33, C.gray);
  });
  s.addShape(pres.shapes.LINE, { x: 8.715, y: 2.21, w: 0, h: 0.26, line: { color: C.red, width: 1.5, dashType: "dash" } });
  s.addShape(pres.shapes.LINE, { x: 1.26, y: 2.47, w: 7.455, h: 0, line: { color: C.red, width: 1.5, dashType: "dash" } });
  arrow(s, 1.26, 2.47, 1.26, 2.22, C.red, { dash: "dash" });
  text(s, "反压传回 AIC 时环上已积满绕圈 flit；源端只有 outstanding 上限，不会主动降速", 1.45, 2.52, 7.2, 0.25, { fontSize: 9.5, color: C.red });
  text(s, "结果（均匀读，膝点 → P=1）：Mux 消息率 101.0 → 64.6 /ns（−36%）；goodput 5761 → 3039 B/ns（−47%）；平均时延 195 → 5009 ns；HA 收 REQ 最少/最多 2332/2356 → 1142/1581。",
    0.45, 2.82, 9.1, 0.4, { fontSize: 9, color: C.ink });
  table(s, [
    ["", "读（崩塌）", "写（平台）"],
    ["数据产生点", "bottom die 的 HA（离源远）", "top die 的 AIC（就是源）"],
    ["多余流量存放处", "bufferless 环上绕圈", "AIC Dat NI 入口（环外，2472 flit）"],
    ["跨通道耦合", "Dat 堵 → HA 停收 REQ → Req 环绕圈", "HA 消化快于 Mux，bottom Dat 无弹出失败"],
    ["结果", "goodput 崩塌且不回升；出口被绕圈 flit 饿住", "goodput 平台（出口稳定 ≈107 消息/ns），时延是源端排队"],
  ], 0.45, 3.28, 9.1, [1.5, 3.8, 3.8], { size: 9.2, rowH: 0.3 });
  card(s, 0.45, 4.78, 9.1, 0.4, C.amber, null,
    "hotspot 写的例外：开环 P=1 时 Req 环已绕圈（top 566、bottom 36 次），平台 1163–1373 < 1707；但闭环 hotspot 写已达 1670 B/ns = 上限 98%，写方向无吞吐空间。",
    { size: 8.8 });
}

// ---------------------------------------------------------------- 7 Little
{
  const s = base("little", "① 问题与上限", "Little 定律：硬件 outstanding 远高于饱和所需 → 设计要求",
    "所需在途量 = 饱和点 goodput × 平均时延 / 512 B，再除以 120 个 core");
  const needU = NEED_U, needH = NEED_H;
  img(s, "bdp.png", 0.45, 1.1, 3.4, 2.85, "left");
  card(s, 4.0, 1.1, 5.55, 1.45, C.teal, "计算", [
    `均匀：5761 B/ns × 195 ns / 512 = 2194 笔 → ${needU.toFixed(1)} 笔/core；hotspot：1444 × 116 / 512 = 328 笔 → ${needH.toFixed(1)} 笔/core`,
    `硬件允许 512 笔/core → 超出 ${OUT_XU}× / ${OUT_XH}×`,
    "outstanding 只限制在途数量、不限制注入速率；在网络饱和前它根本触发不到，过了饱和点也没有别的机制限制注入。",
  ], { size: 9, para: 2, titleGap: 0.28 });
  card(s, 4.0, 2.65, 5.55, 1.3, C.red, "对源端流控的三条要求", [
    ["作用在 AIC 发 REQ 处：", "多余流量必须在入网前被挡住（第 " + PG.mech + " 页）。"],
    ["按目的地区分：", "hotspot 的瓶颈是特定链路；全局降速会压住冷流量，两种流量合适窗口相差约 7×。"],
    ["有界且不依赖全局降速：", "窗口计数直接限制在途数量。"],
  ], { size: 9, para: 2, titleGap: 0.28 });
  banner(s, `结论①：读方向需要源端流控，且应当有界、感知目的地、作用在 AIC 发 REQ 处。这三条作为比较各方案的标准（第 ${PG.cands}–${PG.select} 页）。`, 4.15, 0.65, { size: 10.5 });
}

// ---------------------------------------------------------------- 8 candidates
{
  const s = base("cands", "② 方案比较与选择", "6 个候选方案：作用位置、原理与面积",
    "面积代理 = 1 + 新增状态位 / 10⁵（只计新增寄存器，上限 1.3）；srcfc 按 120 个 AIC × 46 位、i-tag 按 42 个站点计，i-tag / e-tag 实际写进所有设备端口，按部署计数大得多。方案来源：tests/soc_sim/collapse_batch.py、docs/cc_dstwin/report.md");
  const a = AREA;
  const row = (name, where, what, proxy, extra, rec) => [
    { text: name, options: { bold: true, color: rec ? C.teal : C.ink } }, where, what, ctr(proxy), ctr(extra)];
  table(s, [
    ["方案", "作用位置", "原理（一句话）", "面积代理", "细化 / 按部署"],
    row("off", "—", "不加源端流控（硬件基线）", "1.000", "1.000"),
    row("srcfc", "top 环 NI + AIC", "每核全局速率：注入失败等级沿环反向通告，限速 112/128；AIC 写令牌桶", fmtA(a.srcfc.proxy), `细化 ${fmtA(a.srcfc.refined)}`),
    row("itag_age", "环注入口（CS）", "i-tag 触发阈值 ×4（256 拍），每 CS 在途 tag 上限 1 → 2", fmtA(a.itag_age.proxy), `全 ${fmtA(a.itag_age.all)} / top ${fmtA(a.itag_age.top)}`),
    row("itag_deficit", "环注入口（CS）", "i-tag 阈值随上一窗口注入成功率缩放，每 CS 1 个 tag", fmtA(a.itag_deficit.proxy), `全 ${fmtA(a.itag_deficit.all, 2)} / top ${fmtA(a.itag_deficit.top, 2)}`),
    row("etag_fc", "环弹出口（NI）", "e-tag 预约弹出槽 ≤ 2，按压力分级并入环级流控", fmtA(a.etag_fc.proxy), `全 ${fmtA(a.etag_fc.all, 2)} / top ${fmtA(a.etag_fc.top, 2)}`),
    row("dstwin", "AIC 发 REQ 处（每核）", "每核按目的 3DIO 链路计在途请求数，达到窗口 W 即阻塞该端口", fmtA(a.dstwin.proxy), `保守 ${fmtA(a.dstwin.conservative)}`, true),
  ], 0.45, 1.08, 9.1, [1.15, 1.6, 4.05, 0.85, 1.45], { size: 8.8, rowH: 0.4 });
  card(s, 0.45, 4.1, 4.45, 1.02, C.navy, "比较标准（第 " + PG.little + " 页）", [
    "作用在 AIC 发 REQ 处；按目的链路区分；有界，不依赖全局降速",
    "面积代理 < 1.3（i-tag、e-tag 另按部署计数）",
  ], { size: 8.8, para: 2, titleGap: 0.28 });
  card(s, 5.1, 4.1, 4.45, 1.02, C.gray, "未进入比较的方案", [
    `deficit、aimd/hat/ecn、tagwin、dbid：单样本筛选中面积过大或进前沿不足 2 次（附录 B，第 ${PG.appB} 页）`,
  ], { size: 8.8, para: 2, titleGap: 0.28 });
}

// ---------------------------------------------------------------- 9 comparison 1: four operations
{
  const s = base("cmp4", "② 方案比较与选择", "比较 1：四种基本操作（全部方案，多种子）",
    "配对均值 = Σcfg/Σoff − 1（公共种子）；× 下限 = 公共种子上 makespan 均值 / 理论下限（均匀 3072 ns，hotspot 13821 ns）。均匀：order_seed；hotspot：inject_seed；dstwin 写窗口为 0，写场景 = off");
  const lab = { off: "off", srcfc: "srcfc", itag_age: "itag_age", itag_deficit: "itag_deficit", etag_fc: "etag_fc", dstwin: "dstwin" };
  const grey = { color: C.gray, fontSize: 7.5 };
  const cell = (op, k) => {
    if (k === "off") {
      const d = S4(op, "off");
      return { text: [{ text: `0（基线，n=${d.n}）`, options: { breakLine: true, color: C.ink } }, { text: `${x2(OFF_RATIO(op))} 下限`, options: grey }], options: { align: "center" } };
    }
    const p = S4(op, k).vs_off;
    if (!p.n) return ctr(MISSING(), { color: C.gray });
    const col = p.mean_pct < -1 ? C.teal : p.mean_pct > 1 ? C.red : C.ink;
    return { text: [{ text: `${pp(p.mean_pct)}（n=${p.n}）`, options: { breakLine: true, color: col, bold: Math.abs(p.mean_pct) >= 1 } }, { text: `${x2(boundX(op, k))} 下限`, options: grey }], options: { align: "center" } };
  };
  const rows = [["方案（相对 off）", ...OPS.map((o) => OP_LABEL[o])]];
  SCHEMES.forEach((k) => rows.push([{ text: lab[k], options: { bold: k === "dstwin", color: k === "dstwin" ? C.teal : C.ink } }, ...OPS.map((op) => cell(op, k))]));
  table(s, rows, 0.45, 1.08, 9.1, [1.5, 1.9, 1.9, 1.9, 1.9], { size: 8.8, rowH: 0.42 });
  banner(s, TXT_CMP4, 4.2, 0.92, { size: 9 });
}

// ---------------------------------------------------------------- 10 comparison 2: collectives
{
  const s = base("cmpcoll", "② 方案比较与选择", "比较 2：集合通信（11 个场景 × 6 个方案，标 n）",
    "相对 off 的配对均值；括号内 n：off / srcfc / dstwin 为 start_jitter_seed 种子数（每个 core 在每个集合通信阶段开始时随机延迟 0–15 拍），itag_age / itag_deficit / etag_fc 只有 1 个样本；makespan = 全部阶段 max(last_done) − min(first_issue)");
  const rows = [["场景", "off ns（n）", "srcfc", "itag_age", "itag_deficit", "etag_fc", "dstwin"]];
  COLL.forEach((sc) => {
    const o = CS(sc, "off");
    rows.push([sceneLabel(sc), ctr(o.n ? `${num(o.mean)}（${o.n}）` : MISSING(), { color: o.n ? C.ink : C.gray }),
      ...["srcfc", "itag_age", "itag_deficit", "etag_fc", "dstwin"].map((k) => cellPct(CS(sc, k).vs_off, { n: true }))]);
  });
  const sm = (k) => { const d = CSUM(k, "off"); return d.n_scenes ? ctr(`${pp(d.geomean_pct, 1)} / ${pp(d.worst_pct)}`, { bold: true, color: d.worst_pct > 5 ? C.red : C.ink }) : ctr(MISSING(), { color: C.gray }); };
  rows.push([{ text: "几何平均 / 最差", options: { bold: true } }, ctr(""), sm("srcfc"), sm("itag_age"), sm("itag_deficit"), sm("etag_fc"), sm("dstwin")]);
  table(s, rows, 0.45, 1.05, 9.1, [1.2, 1.15, 1.2, 1.2, 1.4, 1.2, 1.75], { size: 7.8, rowH: 0.225, margin: 0.015 });
  banner(s, TXT_COLL_TAKEAWAY, 4.38, 0.76, { size: 8.4 });
}

// ---------------------------------------------------------------- 11 comparison + selection
{
  const s = base("select", "② 方案比较与选择", "综合对比与选择：面积 × 读 × 集合通信",
    "四种操作与集合通信均为相对 off 的配对均值，括号内 n 为公共种子数（集合通信中 itag_age / itag_deficit / etag_fc 为单样本 n=1）；面积代理与按部署口径分列，上限 1.3");
  const depl = (k) => {
    const a = AREA[k];
    if (k === "off") return "1.000";
    if (k === "srcfc") return `${fmtA(a.refined)}（细化）`;
    if (k === "dstwin") return `${fmtA(a.conservative)}（保守）`;
    return `全 ${fmtA(a.all, 2)} / top ${fmtA(a.top, 2)}`;
  };
  const op = (o, k) => {
    if (k === "off") return ctr("0（基线）", { color: C.gray });
    const c = cellPct(S4(o, k).vs_off, { n: true });
    return c;
  };
  const wr = (k) => {
    if (k === "off") return ctr("0（基线）", { color: C.gray });
    const a = S4("uniform_write", k).vs_off, b = S4("hotspot_write", k).vs_off;
    return ctr(`${pp(a.mean_pct)}(${a.n}) / ${pp(b.mean_pct)}(${b.n})`, { color: C.ink });
  };
  const rows = [["方案", "面积代理", "面积按部署", "hotspot 读（× 下限）", "均匀读", "写：均匀 / hotspot", "集合通信 最差", "几何平均"]];
  SCHEMES.forEach((k) => {
    const rec = k === "dstwin";
    const bs = { bold: rec, color: rec ? C.teal : C.ink };
    const hr = k === "off" ? ctr(`0（${x2(OFF_RATIO("hotspot_read"))}）`, { color: C.gray }) : (() => { const c = cellPct(S4("hotspot_read", k).vs_off, { n: true }); c.text = `${c.text}（${x2(boundX("hotspot_read", k))}）`; return c; })();
    const cs = k === "off" ? null : CSUM(k, "off");
    const cw = k === "off" ? ctr("0（基线）", { color: C.gray }) : cs.n_scenes ? ctr(`${pp(cs.worst_pct)} ${sceneLabel(cs.worst_scene)}（n=${cs.min_n}${cs.max_n !== cs.min_n ? "–" + cs.max_n : ""}）`, { color: cs.worst_pct > 5 ? C.red : C.ink, bold: cs.worst_pct > 5 }) : ctr(MISSING(), { color: C.gray });
    const cg = k === "off" ? ctr("0（基线）", { color: C.gray }) : cs.n_scenes ? ctr(`${pp(cs.geomean_pct, 1)}（${cs.n_scenes}/11）`) : ctr(MISSING(), { color: C.gray });
    rows.push([{ text: k, options: bs }, ctr(fmtA(AREA[k].proxy), bs), ctr(depl(k), bs), hr, op("uniform_read", k), wr(k), cw, cg]);
  });
  table(s, rows, 0.45, 1.05, 9.1, [0.9, 0.6, 1.1, 1.5, 0.9, 1.25, 1.85, 1.0], { size: 7.6, rowH: 0.34, margin: 0.02 });
  card(s, 0.45, 3.75, 4.45, 0.75, C.teal, null, [
    `依据：三条要求中只有 dstwin 全部满足；hotspot 读 ${x2(DW_RATIO("hotspot_read"))} 下限，其余 ≥ ${(Math.floor(hotRange().xmin * 10) / 10).toFixed(1)}×；面积 ${fmtA(AREA.dstwin.proxy)} < 1.3`,
  ], { size: 8.6, para: 1 });
  card(s, 5.1, 3.75, 4.45, 0.75, C.red, null, [
    `代价：集合通信 ${nWinners()} 个场景变快、${nLosers()} 个变慢${pendTxt()}；详见第 ${PG.limits} 页`,
  ], { size: 8.6, para: 1 });
  banner(s, TXT_SELECT, 4.58, 0.54, { size: 8.8 });
}

// ---------------------------------------------------------------- 13 dstwin principle
{
  const s = base("dstwin", "③ 最优方案 dstwin", "dstwin 原理（最优方案）：按目的 3DIO 链路的在途窗口",
    "docs/cc_dstwin/report.md §3（Soc::program_traffic 构建静态链路表；chi_interface::ha_3dio_route）。链路由分区 p 与 p+8 共享，请求与响应同走一条链路");
  const y0 = 1.15, bh = 0.9;
  const col = [0.45, 2.35, 4.25, 6.15];
  box(s, col[0], y0, 1.55, bh, "core 的偶 / 奇\nAIC 端口\n各取队头 REQ 目标", C.white, C.navy, { size: 9.5, border: C.navy, bw: 1.5 });
  box(s, col[1], y0, 1.55, bh, "目标 HA → 静态表\n查 3DIO 链路号 0–7\n（地址→分区→链路）", C.white, C.navy, { size: 9.3, border: C.navy, bw: 1.5 });
  box(s, col[2], y0, 1.55, bh, "8 个在途计数器\nlink_inflight[0..7]\n偶 / 奇端口共用", C.tealLight, C.teal, { size: 9.3, border: C.teal, bw: 1.5 });
  box(s, col[3], y0, 1.55, bh, `比较器\nlink_inflight[link]\n≥ 窗口 W ？`, C.amberLight, C.amber, { size: 9.3, border: C.amber, bw: 1.5 });
  for (let i = 0; i < 3; i++) arrow(s, col[i] + 1.56, y0 + bh / 2, col[i + 1] - 0.01, y0 + bh / 2, C.gray);
  box(s, 8.3, y0, 1.25, 0.42, "否：发出 REQ\ninflight +1", C.tealLight, C.teal, { size: 8.8, border: C.teal });
  box(s, 8.3, y0 + 0.48, 1.25, 0.42, "是：保持队头\n该端口阻塞", C.redLight, C.red, { size: 8.8, border: C.red });
  arrow(s, col[3] + 1.56, y0 + 0.3, 8.29, y0 + 0.21, C.teal);
  arrow(s, col[3] + 1.56, y0 + 0.6, 8.29, y0 + 0.69, C.red);
  // return path
  const ry = 2.4;
  box(s, 6.15, ry, 3.4, 0.5, "返回路径：读最后一个 DAT beat\n/ 写的 RSP 回到 core", "EEF2F6", C.gray, { size: 9.3, bold: false, border: C.gray });
  s.addShape(pres.shapes.LINE, { x: 5.025, y: ry + 0.25, w: 1.12, h: 0, line: { color: C.teal, width: 1.5, dashType: "dash" } });
  arrow(s, 5.025, ry + 0.25, 5.025, y0 + bh + 0.01, C.teal, { dash: "dash" });
  text(s, "inflight[link] −1", 3.45, ry + 0.12, 1.5, 0.22, { fontSize: 9, color: C.teal, align: "right" });
  const maxB = 10 * DW_W * 512;
  card(s, 0.45, 3.1, 4.5, 2.02, C.teal, "为什么有效", [
    `每核每链路在途有上限 W；一条热链路由一个 top die 的 10 个核共享，在途读数据 ≤ 10 × W × 512 B：W=${DW_W} 时 ${maxB.toLocaleString("en-US")} B，在 80 B/ns 下约 ${Math.round(maxB / 80)} ns 可排空`,
    "热链路对应的 DAT 无法在 bottom 环上大量堆积，偏转与重试随之消失",
    `热链路只限制自己；其他链路各有独立计数器，不受影响。计数器只看在途量、不区分链路是否拥塞，单核对空闲链路的连续读也会被限速（第 ${PG.limits} 页）`,
  ], { size: 9.8, para: 4, titleGap: 0.28 });
  card(s, 5.05, 3.1, 4.5, 2.02, C.red, "与 srcfc 的区别", [
    ["srcfc：", "每核一个全局令牌桶，限制总注入速率，不区分目的链路；压得住热链路就压住冷流量"],
    ["dstwin：", "每核 × 每链路一个在途计数，限制的是在途数量（有界），直接对应 Little 定律的设计要求（第 " + PG.little + " 页）"],
    ["阻塞范围：", "只阻塞被挡住的那个端口，另一端口继续发射；集合通信按计划顺序发射、两个端口共用一个计划，按端口阻塞只对四种基本操作生效"],
  ], { size: 9.8, para: 4, titleGap: 0.28 });
}

// ---------------------------------------------------------------- 14 microarchitecture, algorithm, area
{
  const s = base("uarch", "③ 最优方案 dstwin", "dstwin 微架构、算法与面积",
    "docs/cc_dstwin/report.md §3.2–3.4、§7、§8；面积公式 makespan_report.pareto4_components（面积代理 = 1 + 状态位 / 10⁵）");
  const steps = [
    "按 port_rr 选可发射端口（端口信用可用、配额未用完）",
    "取该端口队头目标；若有被保持的队头则原样取出，不重做 hotspot 抽样、不推进游标",
    "取操作对应窗口 W；W > 0 且 inflight[link] ≥ W → 保存队头，该端口本周期不发（按端口），改试另一端口",
    "否则发出请求；链路层原因未送出同样保存队头重试",
    "发出成功且 W > 0：inflight[link] +1",
    "释放：读事务在最后一个 DAT beat 到达、写事务在收到 RSP 时 −1",
  ];
  steps.forEach((t, i) => {
    const y = 1.08 + i * 0.5;
    s.addShape(pres.shapes.OVAL, { x: 0.45, y: y + 0.06, w: 0.3, h: 0.3, fill: { color: i === 2 ? C.amber : C.navy }, line: { color: i === 2 ? C.amber : C.navy } });
    text(s, String(i + 1), 0.45, y + 0.06, 0.3, 0.3, { fontSize: 10, bold: true, color: C.white, align: "center", valign: "middle" });
    s.addShape(pres.shapes.RECTANGLE, { x: 0.83, y, w: 4.35, h: 0.43, fill: { color: C.white }, line: { color: C.line } });
    text(s, t, 0.9, y, 4.22, 0.43, { fontSize: 8.4, valign: "middle" });
  });
  card(s, 5.3, 1.08, 4.25, 1.12, C.amber, "按端口阻塞 vs 整核阻塞", [
    "整核：一个端口被挡，本核停发，另一端口也发不出 → 顺序遍历下产生掉队核",
    "按端口：只阻塞被挡端口；不增加状态位，只改选端口逻辑（每周期 2 位组合掩码）；仅对四种基本操作生效，集合通信按计划顺序发射（第 " + PG.limits + " 页）",
  ], { size: 8.3, para: 2, titleGap: 0.27 });
  card(s, 5.3, 2.27, 4.25, 0.78, C.teal, "无死锁", "计数器只门控新发射；读的释放取决于 DAT 回到源核，写取决于 RSP，只依赖已发出事务的前进（bufferless 环偏转保证投递），无新资源等待环。", { size: 8.3, titleGap: 0.27 });
  table(s, [
    ["状态位（W=12，w=4）", "位 / core", "总计"],
    [`8 个在途计数器 × ${DW_BITS_W}`, ctr(8 * DW_BITS_W), ""],
    [`2 个窗口寄存器 × ${DW_BITS_W}（读 / 写）`, ctr(2 * DW_BITS_W), ""],
    [`8 个比较器 × ${DW_BITS_W}`, ctr(8 * DW_BITS_W), ""],
    [{ text: "合计 → 面积代理", options: { bold: true } }, ctr(DW_BITS_CORE, { bold: true }), ctr(`${DW_BITS} 位 → ${fmtA(AREA.dstwin.proxy, 4)}`, { bold: true, color: C.teal })],
    ["保守：+每端口保持队头 8 位 × 240", ctr("—"), ctr(`+${HOLD_BITS} 位 → ${fmtA(AREA.dstwin.conservative, 4)}`)],
    ["W=16（w=5）", ctr(18 * 5), ctr(`${18 * 5 * 120} 位 → ${fmtA(AREA.dstwin.w16, 4)}`)],
  ], 5.3, 3.15, 4.25, [2.05, 0.65, 1.55], { size: 8, rowH: 0.24, margin: 0.025 });
  text(s, `对照：srcfc ${120 * 46} 位 → ${fmtA(SRC_AREA_PROXY, 4)}（代理）。保持队头寄存器不在公式内：真实 AIC 中被挡请求本就停在发射级输出寄存器，我们认为可复用（推断，未对照 RTL）。`,
    0.45, 4.68, 4.73, 0.45, { fontSize: 8, color: C.gray });
  s.addShape(pres.shapes.RECTANGLE, { x: 0.45, y: 4.14, w: 4.73, h: 0.5, fill: { color: C.teal }, line: { color: C.teal } });
  text(s, "默认关闭（读写窗口均为 0 时不进入 dstwin 分支）；关闭时与改动前的构建 9 个输出文件逐字节一致（4 用例，2 top die，30000 拍）。", 0.55, 4.14, 4.55, 0.5, { fontSize: 8.4, color: C.white, valign: "middle" });
}

// ---------------------------------------------------------------- 15 parameter choice
{
  const s = base("param", "③ 最优方案 dstwin", "参数选择：窗口大小与阻塞方式",
    "docs/cc_dstwin/data.json（robust：种子 0 + out/noc_robust*；均匀：order_seed，hotspot：inject_seed）。配对均值 = Σcfg/Σsrcfc − 1，括号内 n 为公共种子数");
  img(s, "dstwin_w_sweep.png", 0.45, 1.05, 9.1, 2.1, "center");
  const rb = RAW.cc.robust;
  const R = (op, k) => (rb[op] && rb[op][k]) || null;
  const rowOf = (label, k, rec) => {
    const u = R("uniform_read", k), h = R("hotspot_read", k);
    const fmt = (r, f) => (r && r.paired_n ? f(r) : "—");
    const o = rec ? { bold: true, color: C.teal } : {};
    return [{ text: label, options: o },
      ctr(fmt(u, (r) => r.paired_n), o), ctr(fmt(u, (r) => pp(r.mean_vs_srcfc_pct)), o), ctr(fmt(u, (r) => pp(r.worst_vs_srcfc_pct)), o),
      ctr(fmt(h, (r) => r.paired_n), o), ctr(fmt(h, (r) => pp(r.mean_vs_srcfc_pct)), o), ctr(fmt(h, (r) => pp(r.worst_vs_srcfc_pct)), o)];
  };
  table(s, [
    ["读窗口配置（相对 srcfc）", "均匀读 n", "均值", "最差", "hotspot n", "均值", "最差"],
    rowOf("off（无窗口）", "off"),
    rowOf("整核 W=10", "off_dw10"),
    rowOf("整核 W=12", "off_dw12"),
    rowOf("按端口 W=8", "off_dwp8"),
    rowOf("按端口 W=12（选定）", "off_dwp12", true),
    rowOf("按端口 W=16", "off_dwp16"),
  ], 0.45, 3.22, 5.5, [1.75, 0.65, 0.65, 0.65, 0.65, 0.6, 0.55], { size: 8, rowH: 0.24, margin: 0.02 });
  card(s, 6.1, 3.22, 3.45, 1.9, C.amber, "掉队核与结论", [
    "种子 0 不能选窗口：整核 W=10 种子 0 为 −8.6%，4 种子均值 +3.8%（最差 +20.8%）",
    "整核阻塞让另一端口也停，顺序遍历下少数核长时间只用 1–2 条链路：在途 ≈18 笔 × 512 B ÷ 170 ns ≈ 54 B/ns（Little）",
    ["结论：", `读 W=${DW_W}、按端口；W=16 为更稳的备选（面积 ${fmtA(AREA.dstwin.w16)}）；写窗口无可靠收益，取 0`],
  ], { size: 7.9, para: 2, titleGap: 0.27 });
  text(s, "窗口 ≤ 4 产生队头阻塞（顺序遍历下同分区 6 个 HA 连续）。均值 / 最差为相对 srcfc 的配对均值与单种子最差；n 为公共种子数。表与图只覆盖四种基本操作；集合通信按计划顺序发射，W 的影响见第 " + PG.limits + " 页。",
    0.45, 4.92, 5.5, 0.3, { fontSize: 7.8, color: C.gray });
}

// ---------------------------------------------------------------- 15 applicability and limits
{
  const s = base("limits", "③ 最优方案 dstwin", "dstwin 适用范围与局限：集合通信回退的数据与原因",
    "集合通信：out/noc_coll_dw（种子 0，W=8/12/16）、noc_coll_dw_j（抖动种子 1、2）；根核读速率 = phase_summary.csv 中 gather_c32 phase 1 的 bytes / makespan_ns，RTT = W × 512 B / 速率");
  // left: W sensitivity on the scenes with the largest change (seed 0, single sample)
  const seed0 = (sc, k) => (CS(sc, k).seeds || {})["0"];
  const vs0 = (sc, ms) => (ms && seed0(sc, "off") ? pp((ms / seed0(sc, "off") - 1) * 100, 0) : MISSING());
  const sc6 = ["gather", "allreduce", "gather_c32", "allgather_c4", "allgather", "alltoall"];
  text(s, "dstwin 相对 off（种子 0，单样本）：窗口 W 的影响", 0.45, 1.04, 4.5, 0.2, { fontSize: 9, bold: true, color: C.navy });
  table(s, [
    ["场景", "W=8", "W=12", "W=16", "W=12（3 种子）"],
    ...sc6.map((sc) => {
      const sens = RAW.collectives.scenes[sc].sensitivity;
      const p = D_VS_OFF(sc);
      return [sceneLabel(sc), ctr(vs0(sc, sens.w8.makespan)), ctr(vs0(sc, seed0(sc, "dstwin"))), ctr(vs0(sc, sens.w16.makespan)),
        p.n ? ctr(`${pp(p.mean_pct)}（n=${p.n}）`, { bold: true, color: p.mean_pct > 1 ? C.red : p.mean_pct < -1 ? C.teal : C.ink }) : ctr(MISSING(), { color: C.gray })];
    }),
  ], 0.45, 1.26, 4.5, [1.0, 0.65, 0.65, 0.65, 1.55], { size: 8.2, rowH: 0.26, margin: 0.02 });
  card(s, 0.45, 3.45, 4.5, 1.67, C.teal, "适用范围", [
    ["变快 / 持平：", `${collList((v) => isFast(v) || isSame(v))}；四种基本操作中读方向见第 ${PG.cmp4} 页（写窗口为 0，写不受影响）`],
    ["变慢：", `${collList(isSlow)}${pendTxt()}`],
    ["共同点：", "变慢的场景是单根读，或同一链路上连续请求数超过窗口的场景"],
  ], { size: 8.4, para: 3, titleGap: 0.28 });
  // right: root read rate + mechanism
  text(s, "gather×32 读阶段（种子 0）：单根核读 3840 × 512 B", 5.1, 1.04, 4.45, 0.2, { fontSize: 9, bold: true, color: C.navy });
  const rr = (k, label) => {
    const c = RRR[k];
    return c ? [label, ctr(c.window === null ? "—" : c.window), ctr(num(c.rate_B_per_ns)), ctr(c.implied_rtt_ns === null ? "—" : num(c.implied_rtt_ns))] : [label, ctr(MISSING()), ctr(MISSING()), ctr(MISSING())];
  };
  table(s, [["配置", "窗口 W", "读速率 B/ns", "反推 RTT ns"], rr("off", "off"), rr("rec", "dstwin W=12"), rr("w16", "dstwin W=16")],
    5.1, 1.26, 4.45, [1.45, 0.8, 1.1, 1.1], { size: 8.4, rowH: 0.26, margin: 0.02 });
  card(s, 5.1, 2.45, 4.45, 2.67, C.red, "原因", [
    TXT_COLL_CAUSE.mech,
    TXT_COLL_CAUSE.nums,
    rrOk() ? `RTT ≈ ${num(RRR.rec.implied_rtt_ns)} ns 是空载往返时延：窗口在链路并不拥塞时也在限速；加大 W 只能缓解。` : "窗口在链路并不拥塞时也在限速；加大 W 只能缓解。",
  ], { size: 8.4, para: 3, titleGap: 0.28 });
}

// ---------------------------------------------------------------- 16 conclusions
{
  const s = base("concl", "总结", "结论与下一步");
  const h = hotRange();
  const items = [
    [C.red, "1 · 需要源端流控（读）", x2(OFF_RATIO("hotspot_read")), `hotspot 读 off / 下限（n=${S4("hotspot_read", "off").n}）`,
      `越过饱和点后读 goodput 崩塌近一半；硬件 outstanding 是饱和所需的 ${OUT_XU}–${OUT_XH}×。写方向不需要：hotspot 写距下限 ${pp((OFF_RATIO("hotspot_write") - 1) * 100)}。`],
    [C.purple, "2 · 其余方案收益有限", `${pp(h.lo)}~${pp(h.hi)}`, `srcfc、i-tag、etag_fc 的 hotspot 读相对 off（n=${h.n}）`,
      `多种子复核后其余 4 个方案 hotspot 读距下限 ≥ ${(Math.floor(h.xmin * 10) / 10).toFixed(1)}×；均匀类场景（n=3–4）差异在混沌波动量级；srcfc 在集合通信上 ${(() => { const d = CSUM("srcfc", "off"); return d.n_scenes ? `最差 ${pp(d.worst_pct)}（${sceneLabel(d.worst_scene)}）` : "运行中"; })()}。`],
    [C.teal, "3 · dstwin 方向正确", pp(HOT_R.vs_srcfc.mean_pct), `hotspot 读相对 srcfc（n=${HOT_R.vs_srcfc.n}，${DW_RATIO("hotspot_read").toFixed(2)}× 下限）；均匀读 ${pp(UNI_R.vs_srcfc.mean_pct)}（n=${UNI_R.vs_srcfc.n}）`,
      `写不变，面积 ${fmtA(AREA.dstwin.proxy)}；但会把单核对不拥塞链路的连续读限为 W×512 B/RTT，${nLosers()} 个集合通信场景变慢（最差 ${slowTop(1)}）。`],
  ];
  items.forEach(([col, t, v, lab, b], i) => {
    const x = 0.45 + (i % 2) * 4.6, y = 1.08 + Math.floor(i / 2) * 1.62;
    const w = 4.5, ch = 1.52;
    s.addShape(pres.shapes.RECTANGLE, { x, y, w, h: ch, fill: { color: C.white }, line: { color: C.line, width: 0.75 } });
    s.addShape(pres.shapes.RECTANGLE, { x, y, w: 0.07, h: ch, fill: { color: col }, line: { color: col } });
    text(s, t, x + 0.2, y + 0.07, w - 0.3, 0.28, { fontSize: 12, bold: true, color: col });
    text(s, v, x + 0.2, y + 0.4, 1.6, 0.45, { fontSize: 18, bold: true, color: col, valign: "middle", fit: "shrink" });
    text(s, lab, x + 0.2, y + 0.86, 1.6, 0.6, { fontSize: 7.8, color: C.gray });
    text(s, b, x + 1.9, y + 0.4, w - 2.05, ch - 0.45, { fontSize: 9.2 });
  });
  card(s, 5.05, 2.7, 4.5, 1.58, C.amber, "4 · 下一步（均未验证）", [
    ["(a) 拥塞门控（未验证）：", "只在链路往返时延高于阈值时启用窗口，例如每核一个探针测 RTT、每链路 1 位拥塞标记；估计约 40 位/核，面积约 +0.05"],
    ["(b) 越过队头（未验证）：", "允许发往其他链路的请求越过被窗口挡住的队头，每端口需多个暂存项"],
    ["之后：", "在 15 个场景上重做多种子验证"],
  ], { size: 8.4, para: 2, titleGap: 0.28 });
  banner(s, TXT_FINAL, 4.38, 0.76, { size: 9 });
}

// ---------------------------------------------------------------- 20 appendix A: subchannel
{
  const s = base("appA", "附录 A", "子通道结构与 0/1 轮询验证",
    "src/TRing.cpp:50、TNetwork.cpp:41；验证：out/noc_subrr（同一批方案在 Rsp/Dat 子通道 0 与 0/1 轮询下的对比，均为单样本）");
  const chans = [["Req", 1, C.navy], ["Rsp", 2, C.gray], ["Snp", 1, C.gray], ["Dat", 2, C.teal]];
  let y = 1.3;
  text(s, "一个物理环 = 6 张独立子网", 0.45, 1.05, 4, 0.22, { fontSize: 10, bold: true, color: C.navy });
  chans.forEach(([n, k, col]) => {
    for (let i = 0; i < k; i++) {
      box(s, 0.45, y, 1.1, 0.3, `${n} sub${i}`, C.white, col, { size: 9, border: col });
      ["NI", "FC 表", "令牌桶", "FC flit"].forEach((c, j) => box(s, 1.62 + j * 0.62, y, 0.57, 0.3, c, col === C.teal ? C.tealLight : "EEF2F6", col, { size: 7.5, bold: false, border: C.line }));
      y += 0.35;
    }
  });
  text(s, "每个子网有自己的 CS、NI、流控表、令牌桶和 FC flit 环；参数来自同一文件。3DIO Mux 每通道 1 个 FIFO，子通道在此合流。", 0.45, y + 0.02, 4.1, 0.45, { fontSize: 8.5, color: C.gray });
  card(s, 0.45, 3.85, 4.1, 1.27, C.navy, "暂时只用子通道 0", [
    "harness 暂时固定 sub = 0 发 Rsp / Dat；子通道 1 在仿真中但无流量",
    "硬件的子通道选择规则尚未提供；dstwin 的全部结果也是在子通道 0 下得到",
  ], { size: 8.6, para: 2, titleGap: 0.28 });
  const cv = SUBRR.curves;
  text(s, "负载曲线 goodput（B/ns）：峰值与 P=1", 4.75, 1.05, 4.8, 0.2, { fontSize: 9, bold: true, color: C.navy });
  table(s, [
    ["流量", "峰值·子通道 0", "峰值·轮询", "P=1·子通道 0", "P=1·轮询"],
    ...cv.map((r) => [r.label, ctr(num(r.sub0_peak)), ctr(num(r.rr_peak)), ctr(num(r.sub0_p1)), ctr(num(r.rr_p1))]),
  ], 4.75, 1.27, 4.8, [0.95, 1.05, 0.9, 1.05, 0.85], { size: 8, rowH: 0.24, margin: 0.02 });
  text(s, "闭环 makespan：off（ns）与 etag_fc 相对 off（单样本）", 4.75, 2.6, 4.8, 0.2, { fontSize: 9, bold: true, color: C.navy });
  table(s, [
    ["场景", "off·子通道 0", "off·轮询", "etag_fc·子通道 0", "etag_fc·轮询"],
    ...SUBRR.summary_rows.map((r) => [r.scene_label, ctr(num(r.off_sub0)), ctr(num(r.off_rr)), ctr(r.etag_sub0), ctr(r.etag_rr)]),
  ], 4.75, 2.82, 4.8, [0.95, 1.05, 0.9, 1.05, 0.85], { size: 8, rowH: 0.24, margin: 0.02 });
  const u = cv.find((r) => r.key === "uniform_read"), h = cv.find((r) => r.key === "hotspot_read");
  const rr = SUBRR.order;
  text(s, `结论：轮询下读仍崩塌（P=1 相对峰值：均匀读 ${pct(u.rr_p1 / u.rr_peak - 1)}、hotspot 读 ${pct(h.rr_p1 / h.rr_peak - 1)}），写仍不崩塌；但各方案幅度与排序会变（srcfc 在 alltoall 由 ${pct(rr.alltoall.rel_sub0.srcfc)} 变为 ${pct(rr.alltoall.rel_rr.srcfc)}），单样本 Pareto 细节需按真实子通道规则重跑。`,
    4.75, 4.68, 4.8, 0.5, { fontSize: 8.3 });
}

// ---------------------------------------------------------------- 18 appendix B: scheme details + single-sample screening
{
  const s = base("appB", "附录 B", "其他方案的机制与单样本筛选",
    "src/TCsHighWay.cpp wantItag/wantItagUarch；docs/flowcontrol_setup.md §2；src/TReserveState.cpp；out/noc_pareto4、noc_itag_scope、noc_etag_scope。效果为单样本（种子 0）；多种子比较见第 " + PG.cmp4 + "、" + PG.cmpcoll + " 页");
  const sa = SCOPE.area;
  const ev = (k, names) => names.map((n) => `${sceneLabel(n)} ${pct(rel(n, k))}`).join("，");
  const er = ETAG_SCOPE.rows.find((r) => r.scene === "hotspot_read");
  const e = etagHot();
  card(s, 0.45, 1.05, 2.95, 2.62, C.navy, "i-tag 类", [
    "基线：注入失败等待 > 128 拍 → 给经过的满槽打 i-tag，槽保持预约，绕回后注入；每 CS 1 个在途 tag",
    ["itag_age：", `阈值 ×4、在途上限 2；+2 位/highway；面积 全 ${fmtA(sa.itag_age.all)} / top ${fmtA(sa.itag_age.top)}`],
    ["itag_deficit：", `thr_eff = 128×succ/(succ+fail)，64 拍窗口；30 位/highway；面积 全 ${fmtA(sa.itag_deficit.all, 2)} / top ${fmtA(sa.itag_deficit.top)}`],
    `单样本：itag_age ${ev("itag_age", ["hotspot_read", "uniform_write"])}；itag_deficit ${ev("itag_deficit", ["hotspot_read", "alltoall"])}`,
  ], { size: 8.6, para: 3, titleGap: 0.27 });
  card(s, 3.55, 1.05, 2.95, 2.62, C.red, "srcfc", [
    "NI 统计注入失败（16 拍窗口）→ 映射 FC 等级 → FC flit 反向传播最多 3 跳 → 上游 NI 限速 112/128",
    "AIC 写令牌桶：rate 224/256，桶深 16；每 core 9+12+5 位",
    `面积代理 ${fmtA(AREA.srcfc.proxy, 4)}，细化 ${fmtA(AREA.srcfc.refined, 4)}`,
    `每核全局速率，不区分目的链路；单样本：${ev("srcfc", ["uniform_read", "hotspot_read", "allgather_c4", "alltoall"])}`,
  ], { size: 8.6, para: 3, titleGap: 0.27 });
  card(s, 6.65, 1.05, 2.9, 2.62, C.amber, "etag_fc", [
    "弹出失败 → 打 e-tag → NI 在绕回前预留输出位置（≤ 2 个）；e-tag 频度与停顿拍数并入 FC 等级，top 环限速 112/128",
    `面积 代理 ${fmtA(AREA.etag_fc.proxy, 2)}；全部署 ${fmtA(AREA.etag_fc.all, 2)} / 仅 top ${fmtA(AREA.etag_fc.top)}`,
    `部署范围实验（单种子）：hotspot 读 全部署 ${pct(er.all / er.off - 1)}、仅 top ${pct(er.top / er.off - 1)}、仅 bottom ${pct(er.bottom / er.off - 1)}；多种子下 ${e.n} 个种子配对相对 off 只有 ${pp(e.mean_pct)}，该结论不可靠`,
  ], { size: 8.6, para: 3, titleGap: 0.27 });
  const rows = [["单样本筛选（15 个场景，相对 off）", "快 / 平 / 慢", "最好", "最差", "几何平均"]];
  ["srcfc", "itag_age", "itag_deficit", "etag_fc"].forEach((k) => {
    const st = schemeStats(k);
    rows.push([k, ctr(`${st.win} / ${st.tie} / ${st.loss}`), ctr(pct(st.best)), ctr(pct(st.worst)), ctr(pct2(st.geo))]);
  });
  table(s, rows, 0.45, 3.82, 5.6, [2.2, 1.0, 0.8, 0.8, 0.8], { size: 8, rowH: 0.26, margin: 0.02 });
  card(s, 6.2, 3.82, 3.35, 1.3, C.purple, "筛选规则与结论", [
    `15 个场景各 1 个样本；进前沿 ≥ 2 次且面积代理 < 1.3 入选：itag_deficit ${frontCount("itag_deficit")}、itag_age ${frontCount("itag_age")}、srcfc ${frontCount("srcfc")} 次；etag_fc ${frontCount("etag_fc")} 次、dbid 面积 ${fmtA(DATA.area.dbid, 2)}`,
    "单样本热图的收益在多种子复核中大多消失",
  ], { size: 8.6, para: 3, titleGap: 0.27 });
}

// ---------------------------------------------------------------- 19 appendix C
{
  const s = base("appC", "附录 C", "数据来源、假设与局限");
  card(s, 0.45, 1.08, 4.45, 3.3, C.navy, "数据与脚本", [
    "负载曲线：out/noc_load_curve_hw（40 点）；筛选：out/noc_pareto4、noc_collective11、noc_collective_collapse",
    "细化版：out/noc_uarch_top3；部署范围：out/noc_itag_scope、noc_etag_scope；子通道：out/noc_subrr",
    "dstwin 扫描与多种子：out/noc_dstwin*、noc_robust*；报告 docs/cc_dstwin/report.md",
    "itag_age / itag_deficit / etag_fc 的多种子：out/noc_oldsch_robust；集合通信：out/noc_coll_dw、noc_coll_dw_j",
    "数据汇总：docs/srcfc_ca_model/make_dstwin_data.py → dstwin_raw.json；图：make_figs.py、make_dstwin_figs.py；本文件：build_deck.js",
  ], { size: 9.5, para: 5 });
  card(s, 5.1, 1.08, 4.45, 3.3, C.red, "假设与局限", [
    "均匀负载有约 ±10% 的混沌波动（均匀读 srcfc 10 种子 4225–5244 ns）：单种子差异小于该量级不可信；筛选阶段（附录 B，第 " + PG.appB + " 页）每场景单样本",
    "hotspot 读只有 3 个种子；集合通信 3 个抖动种子，itag_age / itag_deficit / etag_fc 的集合通信为单样本",
    "集合通信计划按序发射；×32 / ×4 场景让同一 HA 的块连续，是压力形态，真实地址交织粒度会改变连续长度",
    "模型按顺序遍历 96 个 HA，同一分区的 6 个 HA 连续，使窗口对队头阻塞敏感；真实 AIC 地址交织不同，最优 W 需重调",
    "每核每链路计数要求核知道地址 → 链路的静态表；面积代理不是综合面积，保持队头寄存器能否复用为推断",
    "SoC 框架为重构，非量产导出；HBM 延迟取 0；仅用 Rsp/Dat 子通道 0（第 " + PG.appA + " 页）；开环扫点为 2× 间隔",
  ], { size: 8.4, para: 3 });
  banner(s, "统一口径：负值表示 makespan 更短；四种操作顺序为均匀读、均匀写、hotspot 读、hotspot 写；n 为种子数，n=1 为单样本；多种子比较为公共种子上的配对均值 Σcfg/Σref − 1；相对 off 或相对 srcfc 见各表表头。", 4.5, 0.62, { size: 10 });
}

if (pageNo !== ORDER.length) throw new Error(`built ${pageNo} slides, expected ${ORDER.length}`);
pres.writeFile({ fileName: OUT_FILE }).then(() => console.log("wrote " + OUT_FILE + " (" + pageNo + " slides)"));
