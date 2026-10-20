// Builds docs/srcfc_ca_model/源端流控_CA_model_研究.pptx (v4c: final content pass, 8-scene / 11-candidate comparison, selected scheme srcfc_w12; 10 x 5.625 in; body >= 10 pt, tables >= 8.5 pt, details in appendices / speaker notes).
// Scope (v4): uniform read / write, hotspot read / write and incast-graded hotspot patterns only; collective communication and la16 (lookahead) are out of scope.
// Inputs: v4.json (6 top die + bottom 0, make_v4.py; the final deck requires the complete matrix: missing cells abort the build),
// 12-die v3 data (cross-check / background only): data_v3.json, robust_v3.json, load_curve_v3.json, mech_v3.json, scope_v3.json, etag_scope_v3.json, figs/*.png (make_figs.py).
// Run: cd docs/srcfc_ca_model && python3 make_v4.py && node build_deck.js   (needs the pptxgenjs module, resolved from the node path)
const fs = require("fs");
const path = require("path");
const pptxgen = require("pptxgenjs");

const HERE = __dirname;
const FIGS = path.join(HERE, "figs");
const readJson = (p) => JSON.parse(fs.readFileSync(p, "utf8"));
const DV3 = readJson(path.join(HERE, "data_v3.json"));    // re-simulated seed-0 table (corrected configuration)
const LC = readJson(path.join(HERE, "load_curve_v3.json"));            // open-loop load curve, 40 points (pass 2a)
const RB = readJson(path.join(HERE, "robust_v3.json"));                 // 12-die multi-seed four ops (cross-check only)
const V4 = readJson(path.join(HERE, "v4.json"));                        // 6 top die + bottom 0, 8 scenes x 11 candidates (make_v4.py; may be partial)
const MECH = readJson(path.join(HERE, "mech_v3.json")).runs;           // collapse-mechanism counters (make_mech_v3.py)
if (!LC.complete) throw new Error("load_curve_v3.json is incomplete: " + LC.missing);
const OUT_FILE = process.env.DECK_OUT || path.join(HERE, "源端流控_CA_model_研究.pptx");

const FONT = "Noto Sans CJK SC";
const C = {
  navy: "1B2A41", teal: "0F7C82", amber: "E09F3E", red: "C8553D", purple: "8E44AD",
  gray: "6B7280", ink: "1F2937", bg: "F5F7FA", line: "D5DCE4", white: "FFFFFF",
  tealLight: "E3F2F2", amberLight: "FBF0DF", redLight: "F8E5E1", navyLight: "E8EEF5",
  purpleLight: "F1E6F6",
};

// ------------------------------------------------------------ page numbers (computed, never hard-coded)
const ORDER = ["cover", "summary", "hw", "method", "bound", "curves", "mech", "scenes", "cands", "cmp", "select", "chMech", "chUarch", "chRes", "chW", "chX", "fewImp", "adMech", "adUarch", "adRes",
  "pswMech", "pswUarch", "pswRes",
  "limits", "limits2", "concl",
  "app12", "appA1", "appA2", "appB1", "appB2", "appC1", "appC2", "appD"];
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

const OP_LABEL = { uniform_read: "均匀读", uniform_write: "均匀写", hotspot_read: "hotspot 读", hotspot_write: "hotspot 写" };
const SCENE_LABEL = Object.assign({}, OP_LABEL);
function sceneLabel(k) { return SCENE_LABEL[k] || k || "—"; }

// ------------------------------------------------------------ derived numbers used in several places
// open-loop curve helpers (load_curve_v3.json: curves[pattern][op] = [[offered, goodput, latency], ...] over P = 2^-9..1)
const TOTAL_BYTES = 120 * 96 * 4 * 512;                          // closed-loop workload, 23,592,960 B
const CAP = (op) => TOTAL_BYTES / DV3.bound_ns[op];              // capacity bound B/ns: uniform 7680, hotspot 1707
const curveOf = (op) => { const [pat, rw] = op.split("_"); return LC.curves[pat][rw]; };
function peakOf(op) {                                            // highest-goodput sampled point and the P = 1 point
  const c = curveOf(op); let i = 0;
  c.forEach((p, k) => { if (p[1] > c[i][1]) i = k; });
  return { i, p: LC.probs[i], offered: c[i][0], goodput: c[i][1], lat: c[i][2], last: c[c.length - 1], c };
}
const closedRate = (op) => TOTAL_BYTES / DV3.makespan[op].off;   // closed-loop off throughput = total bytes / makespan
const f0 = (v) => Math.round(v).toLocaleString("en-US");
const fmtNum1 = (v) => v.toLocaleString("en-US", { minimumFractionDigits: 0, maximumFractionDigits: 1 });
const pc0 = (v) => Math.round(v * 100) + "%";
const pStr = (p) => (p >= 1 ? "1" : "1/" + Math.round(1 / p));
const PK = { ur: peakOf("uniform_read"), uw: peakOf("uniform_write"), hr: peakOf("hotspot_read"), hw: peakOf("hotspot_write") };
const OFFER_P1 = 120 * 512 * 1.5;                                // open-loop injection at P = 1 (core x B x GHz) = 92,160 B/ns; checked against load_curve_v3.json below
const OFFER_RATIO = (() => {                                     // measured offered_rate / (92,160 x P) over all 4 x 10 curve points
  let lo = Infinity, hi = -Infinity;
  Object.values(LC.curves).forEach((byRw) => Object.values(byRw).forEach((c) => c.forEach((p, i) => { const r = p[0] / (OFFER_P1 * LC.probs[i]); lo = Math.min(lo, r); hi = Math.max(hi, r); })));
  if (Math.abs(LC.curves.uniform.read[LC.probs.length - 1][0] - OFFER_P1) > 1e-6) throw new Error("P=1 offered_rate != 120 x 512 x 1.5");
  return { lo, hi };
})();
const HOLD_BITS = 240 * 8;                                       // conservative per-port hold register
const fmtA = (v, d = 3) => (v === null || v === undefined ? "—" : v.toFixed(d));

// ------------------------------------------------------------ pptx plumbing
const pres = new pptxgen();
pres.layout = "LAYOUT_16x9";
pres.author = "bufferless-ring-noc";
pres.title = "源端流控 CA model 研究：瓶颈、8 个场景下 11 个候选的统一比较与选择";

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
// image at its natural size (px / 200 dpi = inches, so figure fonts keep their design size); shrinks only if it would not fit
const IMG_SCALE = {};
function imgN(slide, name, x, y, maxW, maxH) {
  const file = path.join(FIGS, name), sz = pngSize(file);
  let w = sz.w / 200, h = sz.h / 200;
  const k = Math.min(1, maxW / w, maxH / h);
  w *= k; h *= k;
  slide.addImage({ path: file, x, y, w, h });
  IMG_SCALE[name] = k;
  return { x, y, w, h, k };
}
function textWidth(str, pt) {
  let w = 0;
  for (const ch of str) w += /[\u2E80-\uFFFF]/.test(ch) ? pt : pt * 0.58;
  return w / 72;
}
function base(key, section, title, source, ev) {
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
    x: 0.45, y: 0.5, w: 9.1, h: 0.5, margin: 0,
    fontFace: FONT, fontSize: 19, bold: true, color: C.navy, valign: "middle", fit: "shrink",
  });
  s.addText(String(pageNo), {
    x: 9.1, y: 5.3, w: 0.45, h: 0.22, margin: 0, fontFace: FONT, fontSize: 8, color: C.gray, align: "right",
  });
  if (ev) {   // one-line evidence boundary, pointing at the page where the details live
    s.addText([{ text: "证据边界：", options: { bold: true } }, { text: ev }], {
      x: 0.45, y: 4.93, w: 9.1, h: 0.24, margin: 0, fontFace: FONT, fontSize: 9, color: "9A6A1F", valign: "middle",
    });
  }
  if (source) {
    const lines = String(source).split("\n").reduce((a, l) => a + Math.max(1, Math.ceil(textWidth(l, 8) / 8.4)), 0);
    if (lines > 2) console.warn(`WARN slide ${pageNo}: source line needs ${lines} lines`);
    s.addText(source, {
      x: 0.45, y: lines > 1 ? 5.2 : 5.3, w: 8.55, h: lines > 1 ? 0.34 : 0.22, margin: 0,
      fontFace: FONT, fontSize: 8, color: C.gray, valign: "top",
    });
  }
  return s;
}
const notes = (s, ...parts) => s.addNotes(parts.filter(Boolean).join("\n"));
function text(slide, t, x, y, w, h, o = {}) {
  slide.addText(t, Object.assign({
    x, y, w, h, margin: 0, fontFace: FONT, fontSize: 10, color: C.ink, valign: "top", paraSpaceAfter: 3,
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
    x, y, w, h, margin: 0, fontFace: FONT, fontSize: 10, color: C.ink, valign: "top", paraSpaceAfter: 5,
  }, o));
}
function card(slide, x, y, w, h, color, title, body, o = {}) {
  slide.addShape(pres.shapes.RECTANGLE, { x, y, w, h, fill: { color: o.fill || C.white }, line: { color: C.line, width: 0.75 } });
  slide.addShape(pres.shapes.RECTANGLE, { x, y, w: 0.07, h, fill: { color }, line: { color } });
  let top = y + 0.1;
  if (title) {
    text(slide, title, x + 0.2, top, w - 0.3, 0.3, { fontSize: o.titleSize || 11, bold: true, color });
    top += o.titleGap || 0.36;
  }
  if (Array.isArray(body)) {
    bullets(slide, body, x + 0.2, top, w - 0.32, h - (top - y) - 0.1, {
      fontSize: o.size || 10, paraSpaceAfter: o.para != null ? o.para : 4,
    });
  } else if (body) {
    text(slide, body, x + 0.2, top, w - 0.32, h - (top - y) - 0.08, { fontSize: o.size || 10 });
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
  text(slide, t, 0.62, y, 8.76, h, { fontSize: o.size || 10, color: C.white, valign: "middle" });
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
    x, y, w, colW, fontFace: FONT, fontSize: o.size || 9, color: C.ink,
    border: { type: "solid", pt: 0.5, color: C.line }, valign: "middle",
    rowH: o.rowH || 0.26, margin: o.margin != null ? o.margin : 0.04,
  });
}
const ctr = (t, o = {}) => ({ text: String(t), options: Object.assign({ align: "center" }, o) });

// ============================================================================================
// Helpers for the 12-die background / cross-check data (robust_v3.json RB, data_v3.json DV3) and the v4 data (V4, 6 top die).
// No result number on the slides is typed in: everything is read from the JSON files or computed from explicit formulas.
// ============================================================================================
const SCOPE = readJson(path.join(HERE, "scope_v3.json"));                // partial-deployment area (itag)
const ETAG_SCOPE = readJson(path.join(HERE, "etag_scope_v3.json"));     // e-tag partial deployment
const FOUR = ["uniform_read", "uniform_write", "hotspot_read", "hotspot_write"];
const R3 = (op, cfg) => RB.four_ops[op].schemes[cfg];
const A3 = DV3.area_detail;
const bitLen = (w) => w.toString(2).length;
const dwArea = (W) => { const bits = (8 + 2 + 8) * bitLen(W) * 120; return { bits, proxy: 1 + bits / 1e5, cons: 1 + (bits + HOLD_BITS) / 1e5 }; };
if (!RB.completeness.complete) throw new Error("robust_v3 incomplete");
if (Math.abs(dwArea(12).proxy - A3.rec.proxy) > 5e-5 || Math.abs(dwArea(16).proxy - A3.rec.w16) > 5e-5 ||
  Math.abs(dwArea(12).cons - A3.rec.conservative) > 5e-5) throw new Error("dstwin W-formula area mismatch with data_v3.area_detail");

// 12-die display name -> robust_v3 config (multi-seed) / data_v3 scheme (single seed 0)
const ROB = { srcfc: "srcfc", etag_fc: "etag_fc", itag_age: "itag_age", itag_deficit: "itag_deficit", dstwin12: "rec" };
const D3S = { deficit: "deficit", aimd: "aimd_t20", hat: "hat_t50", ecn: "ecn_t25", tagwin: "tagwin", dbid: "dbid" };
function fourCell(name, op) {
  if (name === "off" || name === "offp1") { const b = R3(op, name); return { kind: "base", n: b.n, mean: b.mean }; }
  if (name in ROB) {
    const p = R3(op, ROB[name]).vs_off;
    if (!p || !p.n) return { kind: "none" };
    const ps = Object.values(p.per_seed_pct);
    return { kind: "multi", pct: p.mean_pct, n: p.n, worst: p.worst_pct, best: p.best_pct, ref: p.ref, same: ps.every((v) => v < 0) || ps.every((v) => v > 0) };
  }
  if (name in D3S) return { kind: "single", pct: (DV3.makespan[op][D3S[name]] / DV3.makespan[op].off - 1) * 100, n: 1, ref: "off" };
  throw new Error("unknown scheme " + name);
}
const UR_RANGE = Object.keys(RB.four_ops.uniform_read.schemes).map((k) => R3("uniform_read", k)).filter((b) => b.n >= 5).map((b) => (b.max - b.min) / b.mean * 100);
const BOUND4 = (op) => RB.four_ops[op].bound_ns;
const nsFmt = (v) => v.toLocaleString("en-US", { minimumFractionDigits: 0, maximumFractionDigits: 1 });
const sameSign = (xs) => xs.length > 0 && (xs.every((v) => v < 0) || xs.every((v) => v > 0));
// a vs_off block of robust_v3 -> { n, pct, worst, best, same }
const blockOf = (p) => {
  if (!p || !p.n) return { n: 0 };
  const per = p.per_seed_pct ? Object.values(p.per_seed_pct) : [];
  return { n: p.n, pct: p.mean_pct, worst: p.worst_pct, best: p.best_pct, same: sameSign(per), conf: !!p.confounded };
};

// run-to-run reproducibility of the 12-die uniform_read (read straight from the run directories under out/)
const OUTDIR = path.join(HERE, "..", "..", "out");
const runInfo = (d, sub) => { try { const j = readJson(path.join(OUTDIR, d, sub, "C", "summary.json")); return { ticks: j.ticks, ns: j.g_soc_time }; } catch (e) { return null; } };
const REPRO = {
  ctl: runInfo("noc_ctl_e6bf_v3", "uniform_read_off_s1"), ctl8: runInfo("noc_ctl_8db8_v3", "uniform_read_off_s1"),
  rob: runInfo("noc_robust_v3", "uniform_read_off_s1"), scr: runInfo("la_screen_v3", "uniform_read_off_s1"),
  ctlP1s1: runInfo("noc_ctl_e6bf_v3", "uniform_read_offp1_s1"), ctlOff4: runInfo("noc_ctl_e6bf_v3", "uniform_read_off_s4"), ctlP1s4: runInfo("noc_ctl_e6bf_v3", "uniform_read_offp1_s4"),
};
const REPRO_OK = ["ctl", "ctl8", "rob", "scr"].every((k) => REPRO[k]);
const REPRO_TICKS = REPRO_OK ? [REPRO.ctl, REPRO.rob, REPRO.scr].map((x) => x.ticks) : [];
const REPRO_NS = REPRO_OK ? [REPRO.ctl, REPRO.rob, REPRO.scr].map((x) => x.ns) : [];
const REPRO_SPREAD = REPRO_OK ? (Math.max(...REPRO_NS) - Math.min(...REPRO_NS)) / Math.min(...REPRO_NS) * 100 : NaN;
const REPRO_TXT = REPRO_OK
  ? `12 die 的 off 均匀读 order 种子 1 在不同批次得 ${REPRO_TICKS.map((v) => f0(v)).join(" / ")} tick（${REPRO_NS.map((v) => f0(v)).join(" / ")} ns；极差 ${REPRO_SPREAD.toFixed(0)}%，约 ±${(REPRO_SPREAD / 2).toFixed(0)}%；依次来自 out/noc_ctl_e6bf_v3 与 noc_ctl_8db8_v3（二者相同）、noc_robust_v3、la_screen_v3）`
  : "12 die 的 off 均匀读 order 种子 1 在不同批次的 tick 数不同（运行目录缺失，数字未能读取）";
const REPRO_P1 = REPRO.ctlP1s1 && REPRO.ctlOff4 && REPRO.ctlP1s4
  ? `同一批（noc_ctl_e6bf_v3）里 off 与 offp1 在种子 1、4 逐位相同（${f0(REPRO.ctl.ticks)} / ${f0(REPRO.ctlP1s1.ticks)}，${f0(REPRO.ctlOff4.ticks)} / ${f0(REPRO.ctlP1s4.ticks)} tick），而 noc_robust_v3 里 off 与 offp1 的种子 1 为 ${nsFmt(R3("uniform_read", "off").seeds["1"])} 与 ${nsFmt(R3("uniform_read", "offp1").seeds["1"])} ns`
  : "";

// the older microarchitecture variants of the top-3 schemes (data_v3 'uarch'), restricted to the four basic operations: ua vs plain, ua vs off
function uarchStat(sch) {
  const rows = FOUR.filter((sc) => DV3.uarch[sc] && DV3.uarch[sc][`${sch}_ua`] != null);
  const eq = rows.filter((sc) => Math.abs(DV3.uarch[sc][`${sch}_ua`] - DV3.makespan[sc][sch]) < 1e-6).length;
  const geo = (f) => (Math.exp(rows.reduce((s, sc) => s + Math.log(f(sc)), 0) / rows.length) - 1) * 100;
  return { n: rows.length, eq, vsOff: geo((sc) => DV3.uarch[sc][`${sch}_ua`] / DV3.makespan[sc].off), vsPlain: geo((sc) => DV3.uarch[sc][`${sch}_ua`] / DV3.makespan[sc][sch]) };
}
const UA_TOP3 = DV3.uarch_schemes.map((k) => k.replace(/_ua$/, ""));
const UA_NEXP = FOUR.length * UA_TOP3.length;
const UA_DONE = FOUR.reduce((a, sc) => a + UA_TOP3.filter((k) => DV3.uarch[sc] && DV3.uarch[sc][`${k}_ua`] != null).length, 0);
// facts of inert_schemes.md that are checked against the data at build time (restricted to the four basic operations)
const SEED0 = DV3.makespan;
const INERT = {
  tagwinEqOff: FOUR.filter((sc) => SEED0[sc].tagwin === SEED0[sc].off).length,
  dbidEqOff: ["uniform_read", "hotspot_read"].filter((sc) => SEED0[sc].dbid === SEED0[sc].off).length,
  fourHrEqSrcfc: ["deficit", "aimd_t20", "hat_t50", "ecn_t25"].every((k) => SEED0.hotspot_read[k] === SEED0.hotspot_read.srcfc),
  fourUrEqEachOther: ["deficit", "aimd_t20", "hat_t50", "ecn_t25"].every((k) => SEED0.uniform_read[k] === SEED0.uniform_read.deficit),
};
if (!INERT.fourHrEqSrcfc || INERT.tagwinEqOff !== FOUR.length || INERT.dbidEqOff !== 2) throw new Error("inert-scheme facts of inert_schemes.md no longer match data_v3.json: " + JSON.stringify(INERT));
const rngOf = (op, from) => { const g = curveOf(op).slice(from).map((p) => p[1]); return [Math.min(...g), Math.max(...g)]; };

// ============================================================================================
// v4 (6 top die + bottom 0): scenes, bounds from explicit formulas, candidates, area proxy, partial-data handling
// ============================================================================================
const SYS6 = { top: 6, bottom: 1, cores: 60, txns: 60 * 96 * 4 };
const Q6 = SYS6.txns * 512;                                       // bytes of one bottom die's closed-loop workload: 11,796,480
if (Q6 !== V4.system.total_bytes || SYS6.txns !== V4.system.txns) throw new Error("v4.json system size != 60 core x 96 HA x 4 x 512 B");
const LINK_BPN = 32 * 2.5, HA_BPN = 134;                          // Mux link 80 B/ns per direction; HA 134 B/ns
const K_L = Q6 / (SYS6.top * LINK_BPN);                           // 24,576 ns: bytes of one top die's share / 80 B/ns
const K_HA = Q6 / HA_BPN;                                         // 88,034 ns
const FLOOR_L = Q6 / (SYS6.top * 8 * LINK_BPN);                   // 3,072 ns uniform (8 links per top die)
if (Math.abs(K_L - 24576) > 0.5 || Math.abs(K_HA - 88034) > 1 || Math.abs(FLOOR_L - 3072) > 0.5) throw new Error("incast constants changed");
function incast(f, N) {                                           // v4_feasibility.md section 3
  const s = f + (1 - f) / 8, P = (N ? f / N : 0) + (1 - f) / 96;
  const tL = K_L * s, tHA = K_HA * P, bound = Math.max(FLOOR_L, tL, tHA);
  return { f, N, s, P, tL, tHA, bound, stage: bound === tHA && tHA > tL && tHA > FLOOR_L ? "HA" : "Mux" };
}
const SCENES = [   // id, op, hot fraction, hot HAs N, expected bound (ns) per v4_plan.md
  ["UR", "uniform_read", 0, 0, 3072], ["UW", "uniform_write", 0, 0, 3072],
  ["HR1", "hotspot_read", 0.25, 6, 8448], ["HR2", "hotspot_read", 0.5, 6, 13824], ["HR3", "hotspot_read", 0.5, 2, 22467],
  ["HW1", "hotspot_write", 0.25, 6, 8448], ["HW2", "hotspot_write", 0.5, 6, 13824], ["HW3", "hotspot_write", 0.5, 2, 22467],
].map(([id, op, f, N, want]) => {
  const r = Object.assign({ id, op }, incast(f, N));
  if (Math.abs(r.bound - want) > 1) throw new Error(`scene ${id}: computed bound ${r.bound} != ${want}`);
  const j = V4.scenes[id];
  if (!j || Math.abs(j.bound_ns - want) > 1 || (j.binding_stage.startsWith("HA") !== (r.stage === "HA"))) throw new Error(`v4.json scene ${id} disagrees with the formulas`);
  return r;
});
const SCENE_BY_ID = {}; SCENES.forEach((r) => { SCENE_BY_ID[r.id] = r; });
if (V4.scene_order.join() !== SCENES.map((r) => r.id).join()) throw new Error("v4.json scene order changed");
const SC_NAME = { UR: "均匀读", UW: "均匀写", HR1: "hotspot 读 · 轻度 incast", HR2: "hotspot 读 · 当前", HR3: "hotspot 读 · 重度 incast",
  HW1: "hotspot 写 · 轻度 incast", HW2: "hotspot 写 · 当前", HW3: "hotspot 写 · 重度 incast" };
const SC_SHORT = { UR: "均匀读", UW: "均匀写", HR1: "HR1 轻", HR2: "HR2 当前", HR3: "HR3 重", HW1: "HW1 轻", HW2: "HW2 当前", HW3: "HW3 重" };

// candidates (v4_plan.md): change level vs srcfc, mechanism one-liner, area proxy (v4.json, else the formula of v4_feasibility.md section 5)
const SRC_BITS = 120 * (24 + 16 + 6);                              // srcfc: 120 members x (24 token + 16 credit + 6 weighted logic) = 5,520 bits
const srcW = (W) => 1 + (SRC_BITS + dwArea(W).bits) / 1e5;
const AREA_FORMULA = {
  off: 1, srcfc: 1 + SRC_BITS / 1e5, srcfc_rA: 1 + SRC_BITS / 1e5, srcfc_rB: 1 + SRC_BITS / 1e5,
  srcfc_w8: srcW(8), srcfc_w12: srcW(12), srcfc_w16: srcW(16), dstwin12: dwArea(12).proxy,
  etag_fc: DV3.area.etag_fc, itag_age: DV3.area.itag_age, itag_deficit: DV3.area.itag_deficit,
};
const AREA_WANT = { srcfc: 1.0552, srcfc_rA: 1.0552, srcfc_rB: 1.0552, srcfc_w8: 1.1416, srcfc_w12: 1.1416, srcfc_w16: 1.1632, dstwin12: 1.0864 };
const CANDS = V4.scheme_order.slice();
if (CANDS.length !== 11) throw new Error("v4.json scheme_order changed: " + CANDS);
const AREA = {};
CANDS.forEach((k) => {
  const f = AREA_FORMULA[k], j = V4.schemes[k] && V4.schemes[k].area;
  if (f === undefined) throw new Error("no area formula for " + k);
  if (j != null && Math.abs(j - f) > 5e-5) throw new Error(`area of ${k}: v4.json ${j} != formula ${f}`);
  if (k in AREA_WANT && Math.abs(f - AREA_WANT[k]) > 5e-5) throw new Error(`area of ${k}: formula ${f} != ${AREA_WANT[k]}`);
  AREA[k] = j != null ? j : f;
});
if (Math.abs(AREA.srcfc - DV3.area.srcfc) > 5e-5) throw new Error("srcfc area != data_v3");
const LVL = { off: "ref0", srcfc: "ref", srcfc_rA: "L0", srcfc_rB: "L0", srcfc_w8: "L1", srcfc_w12: "L1", srcfc_w16: "L1", dstwin12: "L2", etag_fc: "L2", itag_age: "L2", itag_deficit: "L2" };
CANDS.forEach((k) => { const j = V4.schemes[k].change_level; if (LVL[k] === "ref0" ? j != null : (j || "") !== LVL[k]) throw new Error(`change level of ${k}: v4.json ${j} != ${LVL[k]}`); });
const LVL_TXT = { L0: "L0 只改参数", L1: "L1 在 srcfc 上加每链路读计数器", L2: "L2 换机制" };
const FCRATE = (k) => V4.schemes[k].flowctrl_rate_128;

// per-cell access, tolerant to partial data
function v4cell(sc, k) {
  const c = (V4.cells[sc] || {})[k];
  const exp = (c && c.expected_seeds) || [];
  const n = c ? c.n || 0 : 0;
  const vo = c && c.vs_off && c.vs_off.n ? c.vs_off : null;
  const vs = c && c.vs_srcfc && c.vs_srcfc.n ? c.vs_srcfc : null;
  return { n, N: exp.length, complete: !!(c && c.complete) && n === exp.length && n > 0, mean: c && n ? c.mean : null, overBound: c && n ? c.mean_over_bound : null,
    vo, vs, per: vo ? Object.values(vo.per_seed_pct) : [] };
}
const MISSING_CELLS = [];
V4.scene_order.forEach((sc) => CANDS.forEach((k) => { const c = v4cell(sc, k); if (!c.complete) MISSING_CELLS.push({ sc, k, n: c.n, N: c.N }); }));
const V4_RUNS = V4.completeness;
// HR1-HR3 geometric-mean change vs off over the scenes that already have data (null when none)
function hrGeo(k) {
  const sc3 = ["HR1", "HR2", "HR3"].map((sc) => ({ sc, c: v4cell(sc, k) }));
  const have = sc3.filter((x) => (k === "off" ? true : x.c.vo));
  if (!have.length) return null;
  const r = have.map((x) => (k === "off" ? 1 : 1 + x.c.vo.mean_pct / 100));
  return { pct: (Math.exp(r.reduce((s, v) => s + Math.log(v), 0) / r.length) - 1) * 100, nScenes: have.length, full: have.length === 3 && have.every((x) => x.c.complete) };
}

// ============================================================================================
// Final selection (v4_plan.md rule, evaluated here on the complete v4.json; every number on the slides derives from V4)
// ============================================================================================
if (MISSING_CELLS.length) throw new Error("v4.json is incomplete (" + MISSING_CELLS.length + " cells); the final deck needs the full matrix");
const HR3S = ["HR1", "HR2", "HR3"], WSCENES = ["HW1", "HW2", "HW3"];
const GEO = {}; CANDS.forEach((k) => { GEO[k] = hrGeo(k).pct; });
const NONOFF = CANDS.filter((k) => k !== "off");
const BEST_K = NONOFF.slice().sort((a, b) => GEO[a] - GEO[b])[0];
const WITHIN_PP = 1.0;                                            // "within noise of the best": HR1-HR3 geometric mean within 1 pp (seed-to-seed spread of one scene's gain is >= 6 pp)
const NEAR = NONOFF.filter((k) => GEO[k] - GEO[BEST_K] <= WITHIN_PP);
const FAR = NONOFF.filter((k) => !NEAR.includes(k));
const GAP_NEXT = Math.min(...FAR.map((k) => GEO[k])) - GEO[BEST_K];   // gap between the near-best group and the next candidate (pp)
const maxVsSrc = (k) => Math.max(...V4.scene_order.map((sc) => { const c = v4cell(sc, k); return c.vs ? c.vs.mean_pct : 0; }));
const worstScVsSrc = (k) => V4.scene_order.reduce((a, sc) => { const c = v4cell(sc, k); const v = c.vs ? c.vs.mean_pct : 0; return v > a.v ? { sc, v } : a; }, { sc: "", v: -Infinity });
const PASS = NEAR.filter((k) => maxVsSrc(k) < 5);
const LV_RANK = { L0: 0, L1: 1, L2: 2 };
const MIN_LV = Math.min(...PASS.map((k) => LV_RANK[LVL[k]]));
const AFTER_LV = PASS.filter((k) => LV_RANK[LVL[k]] === MIN_LV);
const MIN_AREA = Math.min(...AFTER_LV.map((k) => AREA[k]));
const AFTER_AREA = AFTER_LV.filter((k) => AREA[k] - MIN_AREA < 5e-5);
const urWorst = (k) => v4cell("UR", k).vo.worst_pct;
const SEL = AFTER_AREA.slice().sort((a, b) => (v4cell("UR", a).vo.mean_pct - v4cell("UR", b).vo.mean_pct) || (urWorst(a) - urWorst(b)))[0];
const ALT = "dstwin12";
const winW = (k) => Number(k.match(/\d+/)[0]);
if (SEL !== "srcfc_w12" || BEST_K !== "srcfc_w16" || NEAR.slice().sort().join() !== ["dstwin12", "srcfc_w12", "srcfc_w16", "srcfc_w8"].join() || AFTER_AREA.slice().sort().join() !== "srcfc_w12,srcfc_w8")
  throw new Error("selection rule gives " + SEL + " / near " + NEAR + " / level " + AFTER_LV + " / area " + AFTER_AREA + ", expected srcfc_w12");
const WK = ["srcfc_w8", "srcfc_w12", "srcfc_w16"];
const WIN_DEF = `窗口类 = 在 AIC 发读请求处，给每个核、每条 3DIO Mux 链路设“在途读请求数上限 W”（窗口）的方案：${WK.join(" / ")}（srcfc + 窗口，W=${WK.map(winW).join("/")}）和 ${ALT}（只有窗口，W=${winW(ALT)}，不带 srcfc）。`;
const VC = (sc, k) => v4cell(sc, k);
const SELV = {}; V4.scene_order.forEach((sc) => { SELV[sc] = VC(sc, SEL); });
const seedsEq = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const HR_IDENT = HR3S.every((sc) => seedsEq(V4.cells[sc][SEL].seeds, V4.cells[sc][ALT].seeds));          // read results of srcfc_w12 == dstwin12 bit for bit
const W_IDENT_SRC = WSCENES.concat(["UW"]).every((sc) => seedsEq(V4.cells[sc][SEL].seeds, V4.cells[sc].srcfc.seeds));   // window configs == srcfc on write scenes
const DW_IDENT_OFF = WSCENES.concat(["UW"]).every((sc) => seedsEq(V4.cells[sc][ALT].seeds, V4.cells[sc].off.seeds));   // dstwin12 == off on write scenes
if (!HR_IDENT || !W_IDENT_SRC || !DW_IDENT_OFF) throw new Error(`consistency checks failed: hr ${HR_IDENT}, win==srcfc on writes ${W_IDENT_SRC}, dstwin12==off on writes ${DW_IDENT_OFF}`);
const WCFG_LIST = ["srcfc_w8", "srcfc_w12", "srcfc_w16", "dstwin12"];
const WIN_RATIO = (() => { const r = []; HR3S.forEach((sc) => WCFG_LIST.forEach((k) => r.push(VC(sc, k).overBound))); return { lo: Math.min(...r), hi: Math.max(...r) }; })();
const selRange = (sc) => `${pp(SELV[sc].vo.best_pct, 0)}…${pp(SELV[sc].vo.worst_pct, 0)}`;     // per-seed range of the gain vs off (best … worst)
const CC = V4.crosscheck_12die.scenes;                                                          // 12-die cross-check (robust_v3), kept separate from the 6-die tables

// ============================================================================================
// v5 data: few-core impact of srcfc_w12 and the adaptive window (v5.json, make_v5.py)
// ============================================================================================
const V5 = readJson(path.join(HERE, "v5.json"));
if (V5.completeness.few_done !== V5.completeness.few_expected || V5.completeness.issues.length) throw new Error("v5.json few-core matrix incomplete");
const AD = "srcfc_aw2";
const RTT0 = V5.unloaded_rtt_ns;
const FEW_IDS = ["F1", "F2", "F3", "F4", "F5", "F2w"];
const FEW_NAME = { F1: "F1 单核 均匀读", F2: "F2 单核 → 1 个 HA", F3: "F3 同 die 4 核 → 1 HA", F4: "F4 4 die 各 1 核 → 1 HA", F5: "F5 同 die 10 核 均匀读", F2w: "F2w 单核写 → 1 个 HA" };
const FV = (sc, k) => V5.few[sc][k];
const FVO = (sc, k) => FV(sc, k).vs_off;
const V5E = (sc, k) => V5.eight[sc][k];
const fewCell = (sc, k, o = {}) => {
  const v = FVO(sc, k);
  const same = Math.abs(v.mean_pct - v.worst_pct) < 0.05;
  return ctr(same ? pp(v.mean_pct) : `${pp(v.mean_pct)}（${pp(v.worst_pct)}）`, o);
};
const AD_BITS = (() => {   // per-core state of the adaptive window (bit widths are inferred, no RTL)
  const wb = bitLen(64), tsRtt = bitLen(Math.round(400 / 0.2)), tsCut = bitLen(500);
  const perLink = wb /* W_L */ + wb /* in-flight */ + 1 + 8 /* probe valid + id */ + tsRtt /* probe t0 */ + tsCut + 1 /* last cut + valid */;
  const cmpIn = 8 * wb, shared = tsRtt + tsCut + 3 * wb, look = 2 * 16 * bitLen(95);
  const per = 8 * perLink + cmpIn + shared + look + 46;
  return { wb, tsRtt, tsCut, perLink, links: 8 * perLink, cmpIn, shared, look, src: 46, per, total: per * 120, proxy: 1 + per * 120 / 1e5 };
})();
const ADV = (() => {   // acceptance checks (thresholds fixed for this study; the build aborts if the adaptive scheme stops meeting them)
  const lossFew = Math.max(...["F1", "F2", "F3", "F4", "F2w"].map((sc) => FVO(sc, AD).worst_pct));
  const hr = ["HR1", "HR2", "HR3"].map((sc) => ({ sc, ad: V5E(sc, AD).vs_off.mean_pct, w12: SELV[sc].vo.mean_pct }));
  const hrGap = Math.max(...hr.map((r) => r.ad - r.w12));
  const worstSrc = Math.max(...Object.keys(V5.eight).map((sc) => V5E(sc, AD).vs_srcfc.mean_pct));
  const wIdent = ["UW", "HW1", "HW2", "HW3"].every((sc) => Math.abs(V5E(sc, AD).vs_srcfc.mean_pct) < 1e-9 && Math.abs(V5E(sc, AD).vs_srcfc.worst_pct) < 1e-9);
  return { lossFew, hr, hrGap, worstSrc, wIdent };
})();
if (!(ADV.lossFew <= 2 && ADV.hrGap <= 2 && ADV.worstSrc <= 5 && ADV.wIdent)) throw new Error("adaptive scheme no longer meets the acceptance criteria: " + JSON.stringify(ADV));
const PS = "srcfc_psw";
const PSC = V5.alw_conf[PS];
const ALWS = readJson(path.join(HERE, "alw_screen.json"));
const PS_BITS = (() => {   // per-core state of the private + shared window (widths inferred, no RTL)
  // halve and self-limit are off, so those flags are not instantiated. Hysteresis 2 fits in 1 bit
  // (previous epoch was over). The pool counter is exact while P is fixed. The epoch timer is
  // counted on every core here; proxy_shared moves that one counter off the core.
  if (!PSC || PSC.sig !== "psw") throw new Error("missing srcfc_psw config");
  if (PSC.halve !== 0 || PSC.selfc !== 0 || PSC.hyst !== 2 || PSC.kshift !== 0)
    throw new Error("PS_BITS assumes halve=0, selfc=0, hyst=2, kshift=0: " + JSON.stringify(PSC));
  const ib = bitLen(PSC.priv + PSC.pool);                              // in-flight; a link above P must borrow, so it never exceeds P+S
  const cb = bitLen(Math.ceil((PSC.priv + PSC.pool) / PSC.k));         // c saturates at 7: c >= ceil((P+S)/k) already fails inflight > k*c
  const over = 1, cong = 1;
  const perLink = ib + cb + over + cong;
  const links = 8 * perLink;
  const regs = bitLen(PSC.priv) + bitLen(PSC.pool);
  const cmpPriv = 8 * ib;
  const poolCnt = bitLen(PSC.pool);                                    // +1 when issuing on a link already at >= P, −1 when that read returns
  const poolCmp = bitLen(PSC.pool);
  const pool = poolCnt + poolCmp;
  const little = ib;                                                   // k = 4 is a 2-bit shift; one comparator, walked link by link
  const epoch = bitLen(Math.round(PSC.epoch_ns / 0.2));
  const look = 2 * PSC.lookahead * bitLen(95);
  const src = 46;
  const per = links + regs + cmpPriv + pool + little + epoch + look + src;
  const perShared = per - epoch;
  const total = per * 120, totalShared = perShared * 120;
  const proxy = 1 + total / 1e5, proxy_shared = 1 + totalShared / 1e5;
  const want = { ib: 5, cb: 3, perLink: 10, links: 80, regs: 8, cmpPriv: 40, pool: 8, little: 5, epoch: 10, look: 56, src: 46, per: 253, total: 30360, proxy: 1.3036, perShared: 243, totalShared: 29160, proxy_shared: 1.2916 };
  const got = { ib, cb, perLink, links, regs, cmpPriv, pool, little, epoch, look, src, per, total, proxy, perShared, totalShared, proxy_shared };
  Object.keys(want).forEach((k) => { if (Math.abs(got[k] - want[k]) > 1e-9) throw new Error(`PS_BITS.${k} = ${got[k]}, expected ${want[k]}`); });
  return Object.assign(got, { over, cong, poolCnt, poolCmp });
})();
const PSV = (() => {   // acceptance checks (same thresholds as ADV; the build aborts if psw stops meeting them)
  const fewSc = ["F1", "F2", "F3", "F4", "F2w"];
  const lossFew = Math.max(...fewSc.map((sc) => FVO(sc, PS).worst_pct));
  const hr = ["HR1", "HR2", "HR3"].map((sc) => {
    const ps = V5E(sc, PS).vs_off.mean_pct, w12 = SELV[sc].vo.mean_pct;
    return { sc, ps, w12, gap: Math.abs(ps - w12) };
  });
  const hrGap = Math.max(...hr.map((r) => r.gap));
  const ids8 = Object.keys(V5.eight);
  const worstSrc = Math.max(...ids8.map((sc) => V5E(sc, PS).vs_srcfc.mean_pct));
  const wIdent = ["UW", "HW1", "HW2", "HW3"].every((sc) => V5E(sc, PS).vs_srcfc.mean_pct === 0 && V5E(sc, PS).vs_srcfc.worst_pct === 0);
  return { lossFew, hr, hrGap, worstSrc, wIdent };
})();
if (!(PSV.lossFew <= 2 && PSV.hrGap <= 2 && PSV.worstSrc <= 5 && PSV.wIdent)) throw new Error("psw no longer meets the acceptance criteria: " + JSON.stringify(PSV));
const BDP_W = Math.ceil(LINK_BPN * RTT0 / 512);   // window needed to fill one 80 B/ns link with 512 B reads

// ---------------------------------------------------------------- 1 cover
{
  const s = pres.addSlide();
  pageNo += 1;
  s.background = { color: C.navy };
  s.addShape(pres.shapes.RECTANGLE, { x: 0, y: 0, w: 0.22, h: 5.625, fill: { color: C.teal }, line: { color: C.teal } });
  text(s, "研究材料 · 2026-10-16", 0.8, 0.9, 8, 0.3, { fontSize: 12, color: "9FB3C8" });
  text(s, "12 top + 2 bottom 硬件条件下的\n源端流控 CA model 研究", 0.8, 1.35, 8.6, 1.5,
    { fontSize: 32, bold: true, color: C.white, valign: "top" });
  text(s, "瓶颈与上限分析 · 8 个场景下 11 个候选的统一比较 · 按性能、面积、改动量选择",
    0.8, 3.05, 8.8, 0.4, { fontSize: 13, color: "CADCFC" });
  const tags = [["周期级仿真", C.teal], ["仿真 1 bottom + 6 top", C.amber], ["bufferless 多环 NoC", "5B7FA6"]];
  let tx = 0.8;
  tags.forEach(([t, col]) => {
    const w = 0.3 + t.length * 0.15;
    s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: tx, y: 3.75, w, h: 0.34, fill: { color: col }, line: { color: col }, rectRadius: 0.08 });
    text(s, t, tx, 3.75, w, 0.34, { fontSize: 10.5, bold: true, color: C.white, align: "center", valign: "middle" });
    tx += w + 0.15;
  });
  text(s, "数据来源：tests/soc_sim 仿真结果（6 top die：out/noc_v4_6die_v4；12 die 背景与核对：out/noc_load_curve_hw_v3、noc_pareto4_v3、noc_uarch_top3_v3、noc_robust_v3 等）",
    0.8, 4.75, 8.7, 0.55, { fontSize: 9, color: "9FB3C8" });
}

// ---------------------------------------------------------------- 2 summary (executive summary)
{
  const s = base("summary", "概要", "概要：读被 Mux 链路卡住并崩塌；srcfc + 读窗口 W=12 把 hotspot 读压到下限",
    "数字来源：data_v3 / load_curve_v3 / mech_v3 / robust_v3（12 die 背景）与 v4.json（6 top die）的 JSON（见第 " + PG.appB1 + " 页）",
    `6 top die 每格 n=2–3 个种子（HR2 的 off、srcfc 为 6）；窗口只改善 hotspot 读；硬件取值未确认、面积为代理（第 ${PG.limits}、${PG.limits2} 页）`);
  const bnd = SCENES.map((r) => r.bound).filter((v, i, a) => a.indexOf(v) === i).map((v) => f0(v)).join(" / ");
  const oth = ["srcfc", "etag_fc", "itag_age", "itag_deficit", "dstwin12"].map((k) => `${k} ${pp(blockOf(R3("hotspot_read", ROB[k]).vs_off).pct)}`).join("、");
  const hrTxt = HR3S.map((sc) => pp(SELV[sc].vo.mean_pct)).join(" / ");
  const rows = [
    [C.navy, "① 瓶颈", `第 ${PG.hw}、${PG.bound} 页`, "80 B/ns", "3DIO Mux 链路，读路径最窄",
      `容量上限 ${f0(CAP("uniform_read"))} / ${f0(CAP("hotspot_read"))} B/ns，理论下限 ${f0(DV3.bound_ns.uniform_read)} / ${f0(DV3.bound_ns.hotspot_read)} ns（均匀 / hotspot 读，12 die 口径）；部分硬件取值未经硬件侧确认（审计见第 ${PG.appC1} 页）`],
    [C.red, "② 读会崩塌", `第 ${PG.curves}、${PG.mech} 页`, `${MECH.ur_p16.mux_msg_per_ns.toFixed(1)} → ${MECH.ur_p1.mux_msg_per_ns.toFixed(1)}`, "Mux 消息率 /ns，峰值 → 满注入",
      `开环看网络能消化多少、闭环比较方案；均匀读开环峰值 ${f0(PK.ur.goodput)} B/ns 之后崩塌，写不崩塌。超过上限后 flit 在环上绕圈、Req 进不了环（credit 为 0 的 AIC 端口 ${MECH.ur_p16.aic_ports_req_credit0} → ${MECH.ur_p1.aic_ports_req_credit0} / ${MECH.ur_p1.aic_ports_sending}）；这些计数同时出现，不能排先后`],
    [C.purple, "③ 场景与候选", `第 ${PG.scenes}、${PG.cands}、${PG.cmp} 页`, `${SCENES.length} × ${CANDS.length}`, "场景 × 候选（1 bottom + 6 top）",
      `均匀读写、hotspot 读写，加三级 incast（下限 ${bnd} ns）；候选 = srcfc 及其参数 / 读窗口变体 + dstwin12 + 3 个环级机制。结果：只有读窗口类把 hotspot 读压到下限 ${WIN_RATIO.lo.toFixed(2)}–${WIN_RATIO.hi.toFixed(2)} 倍，其余方案无稳定收益`],
    [C.teal, "④ 选择结果", `第 ${PG.select}–${PG.chX} 页`, pp(SELV.HR2.vo.mean_pct), "HR2：srcfc + 读窗口 W=12 对 off",
      `选 ${SEL}（面积 ${fmtA(AREA[SEL], 4)}，srcfc ${fmtA(AREA.srcfc, 4)}）：HR1 / HR2 / HR3 对 off ${hrTxt}。增益全部来自窗口：srcfc 单独无稳定读收益（HR2 ${pp(VC("HR2", "srcfc").vo.mean_pct)}，n=${VC("HR2", "srcfc").n}）；${ALT} 读增益相同、面积 ${fmtA(AREA[ALT], 4)}，但替换 srcfc`],
  ];
  const y0 = 1.06, rh = 0.74, st = 0.77;
  rows.forEach(([col, head, pg, val, lab, body], i) => {
    const y = y0 + i * st;
    s.addShape(pres.shapes.RECTANGLE, { x: 0.45, y, w: 9.1, h: rh, fill: { color: C.white }, line: { color: C.line, width: 0.75 } });
    s.addShape(pres.shapes.RECTANGLE, { x: 0.45, y, w: 0.07, h: rh, fill: { color: col }, line: { color: col } });
    text(s, head, 0.62, y + 0.08, 1.6, 0.24, { fontSize: 10.5, bold: true, color: col });
    text(s, pg, 0.62, y + 0.34, 1.6, 0.22, { fontSize: 9, color: C.gray });
    text(s, val, 2.25, y + 0.03, 1.5, 0.3, { fontSize: 16, bold: true, color: col, valign: "middle", fit: "shrink" });
    text(s, lab, 2.25, y + 0.34, 1.5, 0.3, { fontSize: 9, color: C.gray });
    text(s, body, 3.8, y + 0.02, 5.65, rh - 0.04, { fontSize: 10, valign: "middle" });
  });
  banner(s, `结论：选 ${SEL}（第 ${PG.chMech} 页）；它使单核读单个 HA 慢 ${Math.abs(FVO("F2", SEL).mean_pct).toFixed(0)}%；新方案 ${PS}（私有+共享窗口）少核无损、保住 hotspot 读收益与 F5 保护，面积代理 ${fmtA(PS_BITS.proxy, 2)}（第 ${PG.fewImp}–${PG.pswRes} 页）`, 4.20, 0.52, { size: 10 });
  notes(s, "【备注：本页被移出的细节】",
    `12 die（robust_v3，背景 / 核对）hotspot 读对 off 的 n=3 结果：${oth}（dstwin12 对 offp1）。6 top die 的结果见第 ${PG.cmp} 页。`,
    `开环：均匀读峰值是上限的 ${pc0(PK.ur.goodput / CAP("uniform_read"))}；hotspot 读峰值 ${f0(PK.hr.goodput)} B/ns。`,
    `Req 入环 credit 为 0 的 AIC 端口 ${MECH.ur_p1.aic_ports_req_credit0}/${MECH.ur_p1.aic_ports_sending}；bottom Dat flit ${f0(MECH.ur_p16.ring.bot_Dat.flits)} → ${f0(MECH.ur_p1.ring.bot_Dat.flits)}。`,
    `选择：HR1 / HR2 / HR3 对 off ${hrTxt}（n=${HR3S.map((sc) => SELV[sc].vo.n).join(" / ")}），到下限 ${HR3S.map((sc) => x2(SELV[sc].overBound)).join(" / ")}；写场景与 srcfc 逐位相同（写窗口 = 0）；均匀读 ${pp(SELV.UR.vo.mean_pct)}（噪声内）。`,
    `v4.json 完成度（生成时）：${V4_RUNS.ok_runs}/${V4_RUNS.expected_runs} 个运行，${V4_RUNS.ok_cells}/${V4_RUNS.expected_cells} 个格完整。`);
}

// ---------------------------------------------------------------- 3 hardware conditions
{
  const s = base("hw", "背景", "硬件条件：仿真采用的核心参数",
    "来源：docs/ 下 topology、noc_setup、hardware_setup、flowcontrol_setup，bottom_manyring.csv、bottom_daw.cfg 等；\n配置由 gen_config.py 生成，推断与冲突记录在各运行的 config/assumptions.json",
    `部分取值（core 数、HA 时钟、top 3DIO 等）未经硬件侧确认，影响绝对 makespan，不影响 80 B/ns 的瓶颈推导；完整审计表见第 ${PG.appC1}、${PG.appC2} 页`);
  const L = (t, o = {}) => ({ text: t, options: Object.assign({ align: "left", fontSize: 11.5 }, o) });
  table(s, [
    ["项目", "仿真取值"],
    [L("Top die ×12", { bold: true }), L("2 H 环 × 21 CS，2.5 GHz；10 core × 2 端口 = 20 AIC 端口")],
    [L("Bottom die ×2", { bold: true }), L("28 环，1.8 GHz；flit 128 B；96 HA；48 条 3DIO 链路")],
    [L("3DIO Mux", { bold: true }), L("共 96 条；每方向 32 B × 2.5 GHz = 80 B/ns")],
    [L("HA 与事务", { bold: true }), L("HA 134 B/ns，tracker 512；outstanding 读 512 / 写 256；HBM 延迟 0（仿真假设）")],
    [L("流控参数", { bold: true }), L("srcfc 限速 112/128、窗口 16、传播 3 跳（硬件文档 72/128、64、8，默认关闭）；是实验配置，不是硬件值")],
  ], 0.45, 1.15, 9.1, [1.8, 7.3], { size: 11.5, rowH: [0.38, 0.62, 0.62, 0.62, 0.62, 0.78], margin: 0.08 });
  notes(s, "【备注：本页被移出的细节】",
    "完整参数审计（每项的取值 / 来源 / 标记）见附录 C1；拓扑图与统计口径见附录 C2。",
    "来源与标记：Top die = top_ring_cfg（真实）+ 10 core 的划分（推断）；Bottom die = bottom_manyring.csv、noc_setup.md（真实）；3DIO Mux 链路数（真实）、宽 32 B（推断，topology.md）；HA 134 / 512 的解读（推断）、HBM 延迟 0（假设）；流控参数 = gen_config.py 的实验配置，不是硬件值。",
    "待硬件确认的差异（结果依赖这些取值）：core 数——仿真 10 core × 2 端口 = 20 AIC 端口，topology.md、hardware_setup.md 写 24 core、无端口表；HA——每 bottom die 96 个，bottom_daw.cfg 的 DAW 只列 94 个，时钟仿真 1.8 GHz、文档写 2.2 GHz；top 3DIO——真实 top manyring 里没有 3DIO 设备，仿真合成，AIC 时钟文档有 4 个值、取 1.5 GHz；Mux——每通道 1 个 FIFO、子通道在此合流，是仿真设计，不是文档值。",
    "Top die：每环链路延迟 1–3 拍（每环合计 42）；flit 64 B；16 COC 端口；本研究流量不从 COC 发出。",
    "Bottom die：环链路延迟用真实逐链路表（Dat/Rsp、Req/Snp 各一套）；Network_parameter0..27.csv。",
    "3DIO Mux：每颗 top 8 条；宽 32 B 来自 topology.md 的 “typically 32B”；链路数来自 bottom_daw.cfg。",
    "HA：hardware_setup.md 的 134 GB/s、p_req_mem_size 512 按每 HA、tracker 数解读；134 B/ns 文档只在 MPAM 上限处写“每分区”。",
    "AIC：文档每 AIC 给 4 个值（128/64），取 ConcurrentNum 512/256；事务 512 B = top 8×64 B = bottom 4×128 B；子通道 Req 1·Rsp 2·Snp 1·Dat 2，只用子通道 0。",
    "AIC 时钟文档有 1.5 / 1.6 / 1.65 / 2.0 GHz，取 1.5；令牌桶 rate 224/256、桶深 16 为推断；面积上限 1.3 是本研究的判据，不是硬件值。");
}

// ---------------------------------------------------------------- 4 evaluation method: closed loop and open loop
{
  const s = base("method", "背景", "评估方法：闭环比较方案，开环找瓶颈与崩塌",
    "工作量（12 die）= 120 core × 96 HA × 4 笔 × 512 B = 23,592,960 B；6 top die = 60 core，11,796,480 B；outstanding 读 512 / 写 256（第 " + PG.hw + " 页）；开环的「拍」为 AIC 时钟（1.5 GHz）",
    `场景、多种子口径、面积代理的定义见第 ${PG.appB2} 页；6 top die 的场景见第 ${PG.scenes} 页`);
  const cw = 4.5, cy = 1.08, ch = 2.95;
  const loopCard = (x, col, title, sub, boxes, feedback, items) => {
    s.addShape(pres.shapes.RECTANGLE, { x, y: cy, w: cw, h: ch, fill: { color: C.white }, line: { color: C.line, width: 0.75 } });
    s.addShape(pres.shapes.RECTANGLE, { x, y: cy, w: 0.07, h: ch, fill: { color: col }, line: { color: col } });
    text(s, title, x + 0.2, cy + 0.07, cw - 0.3, 0.26, { fontSize: 12, bold: true, color: col });
    text(s, sub, x + 0.2, cy + 0.34, cw - 0.3, 0.2, { fontSize: 9, color: C.gray });
    const bw = 1.3, bx = [x + 0.2, x + 1.6, x + 3.0], by = cy + 0.62, bhh = 0.5;
    boxes.forEach((t, i) => box(s, bx[i], by, bw, bhh, t, i === 1 ? C.navyLight : C.white, i === 1 ? C.navy : col, { size: 9, border: i === 1 ? C.navy : col }));
    arrow(s, bx[0] + bw + 0.01, by + bhh / 2, bx[1] - 0.01, by + bhh / 2, C.gray);
    arrow(s, bx[1] + bw + 0.01, by + bhh / 2, bx[2] - 0.01, by + bhh / 2, C.gray);
    const fy = by + bhh + 0.2;
    if (feedback) {
      s.addShape(pres.shapes.LINE, { x: bx[2] + bw / 2, y: by + bhh, w: 0, h: 0.2, line: { color: col, width: 1.5, dashType: "dash" } });
      s.addShape(pres.shapes.LINE, { x: bx[0] + bw / 2, y: fy, w: bx[2] - bx[0], h: 0, line: { color: col, width: 1.5, dashType: "dash" } });
      arrow(s, bx[0] + bw / 2, fy, bx[0] + bw / 2, by + bhh + 0.01, col, { dash: "dash" });
      text(s, "完成回传：有名额才发下一笔", bx[0] + bw / 2 + 0.12, fy + 0.03, 3.3, 0.2, { fontSize: 9, bold: true, color: col });
    } else {
      s.addShape(pres.shapes.LINE, { x: bx[2] + bw / 2, y: by + bhh, w: 0, h: 0.2, line: { color: C.gray, width: 1.2, dashType: "dash" } });
      s.addShape(pres.shapes.LINE, { x: bx[0] + bw / 2, y: fy, w: bx[2] - bx[0], h: 0, line: { color: C.gray, width: 1.2, dashType: "dash" } });
      text(s, "×", bx[1] + bw / 2 - 0.12, fy - 0.15, 0.24, 0.3, { fontSize: 16, bold: true, color: C.red, align: "center", valign: "middle", fill: { color: C.white } });
      text(s, "没有反馈：照 P 注入，不管网络消化了多少", bx[0] + bw / 2 + 0.12, fy + 0.1, 3.4, 0.2, { fontSize: 9, bold: true, color: C.red });
    }
    bullets(s, items, x + 0.2, fy + 0.4, cw - 0.32, ch - (fy + 0.4 - cy) - 0.05, { fontSize: 10, paraSpaceAfter: 3 });
  };
  loopCard(0.45, C.teal, "闭环：固定工作量，看完成时间", "类比：搬完一堆货要多久",
    ["发送端\n每核一批事务", "网络\n（环 + 3DIO Mux）", "完成\n数据回到 core"], true, [
      ["怎么发：", "每核向 96 个 HA 各发 4 笔；12 die 共 120 核 23,592,960 B，6 top die 共 60 核 11,796,480 B"],
      ["为什么叫闭环：", "在途数到 outstanding 上限就等完成再发，完成信息回到发送端，形成反馈"],
      ["测什么：", "makespan = 首笔发出到末笔完成的时间（ns），越短越好"],
    ]);
  loopCard(5.05, C.navy, "开环：固定注入率，看网络能消化多少", "类比：每秒来多少车，路能通过多少车",
    ["发生器\n每拍概率 P 发一笔", "网络\n（环 + 3DIO Mux）", "完成\n只统计完成字节"], false, [
      ["怎么发：", "每核每个 AIC 时钟以概率 P 发一笔，P = 1/512 … 1 共 10 点"],
      ["为什么叫开环：", "发多少只由 P 决定，与网络消化多少无关，没有反馈"],
      ["测什么：", "注入率 → 吞吐 goodput（B/ns）和时延；看饱和点与饱和后是否崩塌"],
    ]);
  banner(s, `用法：方案比较一律用闭环（第 ${PG.cmp} 页起），因为真实芯片跑算子就是闭环；开环只用来找瓶颈和崩塌机理（第 ${PG.curves}、${PG.mech} 页），不用来比方案。`, 4.15, 0.62, { size: 10.5 });
  notes(s, "【备注：本页被移出的细节】",
    `场景：4 种基本操作（均匀 / hotspot × 读 / 写）；hotspot 再分三级 incast（第 ${PG.scenes} 页）。仿真系统 = 1 bottom + 6 top（12 die 系统的 bottom 0 半边）。`,
    "多种子配对比较：种子 = 均匀 order_seed、hotspot inject_seed；配对均值 = Σcfg/Σref − 1，负值更快。",
    "面积代理：1 + 新增状态位 / 10⁵，只计新增寄存器，不是综合面积；上限 1.3 是本研究的筛选判据，不是硬件值。",
    "开环细节：被 outstanding / credit 挡住的请求也算进注入率；goodput 取 20%–90% 时间窗。");
}

// ---------------------------------------------------------------- 5 bound
{
  const opsB = ["uniform_read", "uniform_write", "hotspot_read", "hotspot_write"];
  const offB = (op) => DV3.makespan[op].off, lowB = (op) => DV3.bound_ns[op];
  const ratioB = (op) => offB(op) / lowB(op);
  const fmtNs = (v) => v.toLocaleString("en-US", { minimumFractionDigits: 0, maximumFractionDigits: 1 });
  const s = base("bound", "① 问题与上限", "瓶颈是 3DIO Mux 链路：每方向 80 B/ns，读路径最窄",
    "下限 = 23,592,960 B ÷ 容量上限；闭环 off = data_v3.json 种子 0 的 makespan（单样本）\n单链路实测 = out/cfg_cap、cfg_cap2；开环 P=1 的 92,160 B/ns 是发生器上限，不是硬件带宽",
    `闭环 off 是种子 0 单样本；容量上限是理论值，实测达不到（开环峰值见第 ${PG.curves} 页）`);
  text(s, "一条 3DIO 链路读路径各级的每方向最大吞吐（B/ns，条长按比例）", 0.45, 1.06, 4.9, 0.24, { fontSize: 10, bold: true, color: C.navy });
  const stages = [
    ["HA 读出数据", "12 个 HA × 134", 12 * 134, "1,608", false],
    ["bottom 环站点", "128 B × 1.8 GHz", 128 * 1.8, "230", false],
    ["3DIO Mux 链路", "32 B × 2.5 GHz", 32 * 2.5, "80", true],
    ["top 环站点", "64 B × 2.5 GHz", 64 * 2.5, "160", false],
    ["AIC 接收端口", "20 端口 × 96 ÷ 8 链路", 20 * 64 * 1.5 / 8, "240", false],
  ];
  const rx0 = 0.45, ry0 = 1.38, rh = 0.55, rgap = 0.04, barX = 2.95, barScale = 1.3 / (12 * 134);
  s.addShape(pres.shapes.LINE, { x: rx0 + 0.13, y: ry0 + rh / 2, w: 0, h: 4 * (rh + rgap), line: { color: C.gray, width: 1, endArrowType: "triangle" } });
  stages.forEach(([name, basis, v, label, hot], i) => {
    const y = ry0 + i * (rh + rgap);
    if (hot) s.addShape(pres.shapes.RECTANGLE, { x: rx0 + 0.3, y: y - 0.01, w: 4.7, h: rh + 0.02, fill: { color: C.redLight }, line: { color: C.red, width: 1 } });
    s.addShape(pres.shapes.OVAL, { x: rx0 + 0.01, y: y + rh / 2 - 0.12, w: 0.24, h: 0.24, fill: { color: hot ? C.red : C.navy }, line: { color: C.white, width: 1 } });
    text(s, String(i + 1), rx0 + 0.01, y + rh / 2 - 0.12, 0.24, 0.24, { fontSize: 9, bold: true, color: C.white, align: "center", valign: "middle" });
    text(s, name, rx0 + 0.36, y + 0.03, 2.3, 0.24, { fontSize: 10, bold: true, color: hot ? C.red : C.ink });
    text(s, basis, rx0 + 0.36, y + 0.29, 2.3, 0.22, { fontSize: 9, color: C.gray });
    const bw = Math.max(0.05, v * barScale);
    s.addShape(pres.shapes.RECTANGLE, { x: barX, y: y + 0.15, w: bw, h: 0.26, fill: { color: hot ? C.red : "9FB3C8" }, line: { color: hot ? C.red : "9FB3C8" } });
    text(s, label + (hot ? "　最窄" : ""), barX + bw + 0.07, y + 0.15, 1.15, 0.26, { fontSize: hot ? 11 : 10, bold: true, color: hot ? C.red : C.ink, valign: "middle" });
  });
  text(s, "读数据流向：HA → bottom 环 → 3DIO Mux → top 环 → AIC。仿真验证：只让 1 条链路承载流量时实测 79.3（读）/ 79.7（写）B/ns ≈ 80。",
    0.45, 4.36, 4.9, 0.5, { fontSize: 9, color: C.gray });
  card(s, 5.55, 1.06, 4.0, 1.78, C.navy, "怎么读这两个量", [
    ["容量上限（B/ns）：", "最窄一级的最大吞吐，系统不可能超过它（上界）"],
    ["理论下限（ns）：", "总字节 ÷ 容量上限，闭环 makespan 不可能更低（下界）"],
    ["数值：", "均匀读 96 × 80 = 7,680 B/ns；hotspot 读 12 × 80 ÷ (18/32) = 1,707 B/ns"],
  ], { size: 10, para: 2, titleGap: 0.27, titleSize: 10.5 });
  table(s, [
    ["操作", "上限\nB/ns", "下限\nns", "闭环 off\nns", "off ÷\n下限"],
    ...opsB.map((op) => [OP_LABEL[op], ctr(f0(CAP(op))), ctr(fmtNs(Math.round(lowB(op)))), ctr(fmtNs(offB(op))),
      ctr(x2(ratioB(op)), { bold: true, color: ratioB(op) >= 1.8 ? C.red : ratioB(op) < 1.1 ? C.teal : C.ink })]),
  ], 5.55, 2.94, 4.0, [1.0, 0.7, 0.7, 0.85, 0.75], { size: 9, rowH: [0.36, 0.24, 0.24, 0.24, 0.24], margin: 0.02 });
  text(s, `hotspot 读 off 是下限的 ${x2(ratioB("hotspot_read"))}，离下限最远，是源端流控要争取的空间；hotspot 写只有 ${x2(ratioB("hotspot_write"))}，已到顶。`,
    5.55, 4.32, 4.0, 0.55, { fontSize: 10, bold: true, color: C.navy });
  notes(s, "【备注：本页被移出的细节】",
    "hotspot 读容量上限推导：每颗 top 有 18/32 的流量挤在同一条链路（热点分区 17/32 = 0.5 + 0.5 × 6/96，分区 8 共用这条链路再加 1/32），12 × 80 ÷ (18/32) = 1,707 B/ns；热点 HA 自身上限 2 × 6 × 134 ÷ (17/32) ≈ 3,027 B/ns 更宽，先满的是链路。",
    "各级依据：HA 12 个 × 134 B/ns（分区 p、p+8 共用）；bottom 环每拍 1 个 flit，128 B × 1.8 GHz；top 环 64 B × 2.5 GHz；AIC 每端口 64 B × 1.5 GHz = 96，每颗 top 20 端口共 1,920 ÷ 8 链路。单个 HA 压满时 1 μs 窗口峰值 134.1 B/ns。",
    `差距的含义：均匀读 P=1 时 Mux 消息率由 ${MECH.ur_p16.mux_msg_per_ns.toFixed(1)} 降到 ${MECH.ur_p1.mux_msg_per_ns.toFixed(1)} /ns，goodput 只剩上限的 ${pc0(PK.ur.last[1] / CAP("uniform_read"))}：损失来自环上拥塞而非链路带宽（第 ${PG.mech} 页）；前几 µs 的 1 µs 窗口曾达 ${f0(Math.max(...MECH.ur_p1.series.map((x) => x.goodput)))}（上限的 ${pc0(Math.max(...MECH.ur_p1.series.map((x) => x.goodput)) / CAP("uniform_read"))}），上限可达。均匀写平台约 ${pc0(PK.uw.goodput / CAP("uniform_write"))}，卡在哪一级本页无法判断。`);
}

// ---------------------------------------------------------------- 6 open-loop curves
{
  const s = base("curves", "① 问题与上限", "开环曲线：读超过峰值后崩塌，写进入平台",
    "开环、流控关闭、outstanding 为硬件值（读 512 / 写 256）；out/noc_load_curve_hw_v3 的 40 个点 → load_curve_v3.json；\n闭环 off = data_v3.json 种子 0（折算 = 总字节 ÷ makespan）。★ = 采样峰值，◇ = 闭环 off 折算",
    `P 点相差 2×，真实峰值可能略高；闭环 off 是单样本，均匀读运行间不可复现（第 ${PG.limits} 页）`);
  img(s, "curve_goodput.png", 0.45, 1.06, 5.5, 3.15, "left");
  const rng = (op, from) => { const g = curveOf(op).slice(from).map((p) => p[1]); return [Math.min(...g), Math.max(...g)]; };
  const dropPct = (op, from) => { const [lo, hi] = rng(op, from), pk = peakOf(op).goodput; return `${pp((lo / pk - 1) * 100, 0)}~${pp((hi / pk - 1) * 100, 0)}`; };
  const iP = (op, p) => LC.probs.findIndex((x) => Math.abs(x - p) < 1e-12);
  const KEY = { uniform_read: "ur", uniform_write: "uw", hotspot_read: "hr", hotspot_write: "hw" };
  const pkOf = (op) => PK[KEY[op]];
  const ur = rng("uniform_read", iP("uniform_read", 0.125)), hr = rng("hotspot_read", iP("hotspot_read", 0.03125));
  const uw = rng("uniform_write", iP("uniform_write", 0.0625)), hw = rng("hotspot_write", iP("hotspot_write", 0.03125));
  const clRel = (op) => {
    const r = closedRate(op), pk = peakOf(op);
    if (op === "uniform_read") return `峰值的 ${pc0(r / pk.goodput)}`;
    if (op === "uniform_write") { const [lo, hi] = rng(op, iP(op, 0.0625)); return `平台的 ${pc0(r / hi)}–${pc0(r / lo)}`; }
    if (op === "hotspot_read") {
      const [lo, hi] = rng(op, iP(op, 0.03125));
      if (r < lo || r > hi) throw new Error("hotspot read closed-loop rate is outside the open-loop collapse range");
      return "在崩塌区内";
    }
    return `开环峰值的 ${pc0(r / pk.goodput)}`;
  };
  const facts = [
    [C.navy, "均匀读：崩塌", `峰值 ${f0(pkOf("uniform_read").goodput)}（上限的 ${pc0(pkOf("uniform_read").goodput / CAP("uniform_read"))}）`, `P ≥ 1/8 降到 ${f0(ur[0])}–${f0(ur[1])}`, "uniform_read"],
    [C.red, "hotspot 读：崩塌", `峰值 ${f0(pkOf("hotspot_read").goodput)}（上限的 ${pc0(pkOf("hotspot_read").goodput / CAP("hotspot_read"))}）`, `P ≥ 1/32 降到 ${f0(hr[0])}–${f0(hr[1])}`, "hotspot_read"],
    [C.navy, "均匀写：平台，不崩塌", `P ≥ 1/16 稳定在 ${f0(uw[0])}–${f0(uw[1])}`, `（上限的 ${pc0(uw[0] / CAP("uniform_write"))}–${pc0(uw[1] / CAP("uniform_write"))}）`, "uniform_write"],
    [C.red, "hotspot 写：小幅回落", `峰值 ${f0(pkOf("hotspot_write").goodput)}（上限的 ${pc0(pkOf("hotspot_write").goodput / CAP("hotspot_write"))}）`, `P ≥ 1/32 为 ${f0(hw[0])}–${f0(hw[1])}`, "hotspot_write"],
  ];
  facts.forEach(([col, a, b1, b2, op], i) => {
    const y = 1.06 + i * 0.93, h = 0.87;
    s.addShape(pres.shapes.RECTANGLE, { x: 6.1, y, w: 3.45, h, fill: { color: C.white }, line: { color: C.line } });
    s.addShape(pres.shapes.RECTANGLE, { x: 6.1, y, w: 0.07, h, fill: { color: col }, line: { color: col } });
    text(s, a, 6.27, y + 0.04, 3.2, 0.22, { fontSize: 10.5, bold: true, color: col });
    text(s, `${b1}；${b2}`, 6.27, y + 0.27, 3.2, 0.36, { fontSize: 10 });
    text(s, `闭环 off 折算 ${f0(closedRate(op))}：${clRel(op)}`, 6.27, y + 0.63, 3.2, 0.22, { fontSize: 9, color: C.gray });
  });
  notes(s, "【备注：本页被移出的细节】",
    `崩塌幅度（相对峰值）：均匀读 P≥1/8 ${dropPct("uniform_read", iP("uniform_read", 0.125))}；hotspot 读 P≥1/32 ${dropPct("hotspot_read", iP("hotspot_read", 0.03125))}；hotspot 写 P≥1/32 ${dropPct("hotspot_write", iP("hotspot_write", 0.03125))}。`,
    `峰值点：均匀读 P=${pStr(PK.ur.p)}、hotspot 读 P=${pStr(PK.hr.p)}、均匀写 P=${pStr(PK.uw.p)}、hotspot 写 P=${pStr(PK.hw.p)}。`,
    `开环 = 每个 core 每个 AIC 拍（1.5 GHz）以概率 P 发起一笔（含被 outstanding / credit 挡住的），不管网络是否消化；goodput = 20%–90% 窗口内完成字节 ÷ 窗口时长。核对：TrafficGen.h 的 issue() 对每个 core 每拍调用一次 bernoulli(inject_prob)，每拍最多发 1 笔；issue() 随 aic_edge（1.5 GHz）运行；实测 offered_rate ÷ (${f0(OFFER_P1)} × P) 在 ${OFFER_RATIO.lo.toFixed(3)}–${OFFER_RATIO.hi.toFixed(3)} 之间（P=1/512：${curveOf("uniform_read")[0][0].toFixed(1)} vs ${(OFFER_P1 / 512).toFixed(0)}，小 P 的采样波动）。`,
    "平均时延曲线（curve_latency.png）不在页面上：P ≤ 1/64 时延 " + (() => { const u = [].concat(...["uniform_read", "uniform_write", "hotspot_read", "hotspot_write"].map((op) => curveOf(op).slice(0, iP(op, 0.015625) + 1).map((p) => p[2]))); return `${Math.min(...u).toFixed(1)}–${Math.max(...u).toFixed(0)} ns`; })() + "，饱和后上升。",
    `闭环对照：${["uniform_read", "uniform_write", "hotspot_read", "hotspot_write"].map((op) => `${OP_LABEL[op]} makespan ${fmtNum1(DV3.makespan[op].off)} ns（${x2(DV3.makespan[op].off / DV3.bound_ns[op])} 下限）`).join("；")}。`);
  text(s, [
    { text: "P = 开环注入概率：", options: { bold: true, color: C.navy } },
    { text: `每个 1.5 GHz 拍，每个 core 以概率 P 发起一笔新的 512 B 请求；注入率 = 120 core × 512 B × 1.5 GHz × P = ${f0(OFFER_P1)} × P B/ns（P=1 是发生器上限，不是硬件带宽；P=1/16 ≈ ${f0(OFFER_P1 / 16)} < 均匀上限 ${f0(CAP("uniform_read"))}，P=1/8 ≈ ${f0(OFFER_P1 / 8)} > 上限）。` },
  ], 0.45, 4.28, 5.5, 0.6, { fontSize: 10, color: C.ink, paraSpaceAfter: 0 });
}

// ---------------------------------------------------------------- 7 mechanism
{
  const s = base("mech", "① 问题与上限", "机理：flit 在环上绕圈、Req 进不了环，读 goodput 崩塌",
    "out/noc_load_curve_hw_v3 均匀读 P=1/16（峰值点）与 P=1 对比；mech_v3.json（make_mech_v3.py 汇总）\n环 / NI / tracker 为 tick 200000 的终态快照；Mux 消息率 = 96 条链路 delivered 合计 ÷ 40,000 ns",
    `②–⑤ 是同时出现的计数，不区分先后，不是因果证明；明细见第 ${PG.appD} 页`);
  const R1 = MECH.ur_p16, R2 = MECH.ur_p1, W2 = MECH.uw_p1;
  const rg = (r, k) => r.ring[k];
  const burst = Math.max(...R2.series.map((x) => x.goodput));
  const mn = (v, d = 1) => v.toFixed(d);
  img(s, "mech_time.png", 0.45, 1.06, 4.45, 2.9, "left");
  const chain = [
    ["① 突发超过上限", `P=1 前几 µs goodput 达 ${f0(burst)}（上限的 ${pc0(burst / CAP("uniform_read"))}），在途触到 ${f0(R2.live_max)} = 120 × 512`, C.navy],
    ["② Dat 在 bottom 环绕圈", `环上 Dat flit ${f0(rg(R1, "bot_Dat").flits)} → ${f0(rg(R2, "bot_Dat").flits)}；平均弹出失败 ${mn(rg(R1, "bot_Dat").eject_fail_per_flit)} → ${mn(rg(R2, "bot_Dat").eject_fail_per_flit)} 次`, C.red],
    ["③ AIC 的 Req 进不了环", `credit 为 0 的 AIC 端口 ${R1.aic_ports_req_credit0} → ${R2.aic_ports_req_credit0} / ${R2.aic_ports_sending}；被接受的请求 ${pc0(R1.accept_frac)} → ${(R2.accept_frac * 100).toFixed(1)}%`, C.red],
    ["④ Mux 反而闲下来", `Mux 消息率 ${mn(R1.mux_msg_per_ns)} → ${mn(R2.mux_msg_per_ns)} /ns；goodput ${f0(R1.goodput)} → ${f0(R2.goodput)}`, C.red],
  ];
  chain.forEach(([a, b, col], i) => {
    const y = 1.06 + i * 0.73, h = 0.68;
    s.addShape(pres.shapes.RECTANGLE, { x: 5.1, y, w: 4.45, h, fill: { color: C.white }, line: { color: C.line } });
    s.addShape(pres.shapes.RECTANGLE, { x: 5.1, y, w: 0.07, h, fill: { color: col }, line: { color: col } });
    text(s, a, 5.27, y + 0.03, 4.2, 0.22, { fontSize: 10.5, bold: true, color: col });
    text(s, b, 5.27, y + 0.25, 4.2, h - 0.27, { fontSize: 10, paraSpaceAfter: 0 });
  });
  s.addShape(pres.shapes.RECTANGLE, { x: 0.45, y: 4.0, w: 9.1, h: 0.37, fill: { color: C.navyLight }, line: { color: C.line, width: 0.5 } });
  text(s, [
    { text: "P = 开环注入概率：", options: { bold: true, color: C.navy } },
    { text: `每个 1.5 GHz 拍，每个 core 以概率 P 发起一笔新的 512 B 请求；注入率 = 120 core × 512 B × 1.5 GHz × P = ${f0(OFFER_P1)} × P B/ns。P=1/16 ≈ ${f0(OFFER_P1 / 16)} B/ns < 均匀上限 ${f0(CAP("uniform_read"))}；P=1 的 ${f0(OFFER_P1)} B/ns 是发生器注入上限，不是硬件带宽。` },
  ], 0.55, 4.0, 8.9, 0.37, { fontSize: 9.5, valign: "middle", paraSpaceAfter: 0 });
  banner(s, `对照：写 P=1 不崩塌——goodput ${f0(W2.goodput)}（上限的 ${pc0(W2.goodput / CAP("uniform_read"))}），多余流量停在 top Dat NI 入口（环外 ${f0(W2.ni_in_flits.top_Dat_in)} flit），环上不绕圈。`, 4.4, 0.45, { size: 10 });
  const H1 = MECH.hr_p1, H0 = MECH.hr_p64, HW = MECH.hw_p1;
  notes(s, "【备注：本页被移出的细节；读 / 写对照表与 hotspot 数据见附录 D】",
    `为什么 goodput 下降：注入 ${f0(curveOf("uniform_read")[LC.probs.findIndex((x) => x === 0.125)][0])}（P=1/8）起已超过 Mux 上限 ${f0(CAP("uniform_read"))}，而 P=1/16（注入 ${f0(curveOf("uniform_read")[LC.probs.findIndex((x) => x === 0.0625)][0])}）不崩，起崩点在两者之间。突发期 Mux 跑满，Dat flit 弹出失败后留在 bufferless 环上继续绕圈、占住槽位，Req flit 同样绕圈，AIC 的 Req 进不了环；有效数据的出入口被绕圈 flit 挤占，Mux 的实际消息率下降。开环注入率始终高于网络能消化的量，没有降速机制，40 µs 内不回升。`,
    `Req 也在两层环绕圈：bottom Req ${f0(rg(R1, "bot_Req").flits)} → ${f0(rg(R2, "bot_Req").flits)}（失败 ${f0(rg(R1, "bot_Req").eject_fail_per_flit)} → ${f0(rg(R2, "bot_Req").eject_fail_per_flit)}）；top Req ${f0(rg(R1, "top_Req").flits)} → ${f0(rg(R2, "top_Req").flits)}（${f0(rg(R1, "top_Req").eject_fail_per_flit)} → ${f0(rg(R2, "top_Req").eject_fail_per_flit)}）。单链路 Mux 消息率 ${mn(R1.mux_link_min, 2)}–${mn(R1.mux_link_max, 2)} → ${mn(R2.mux_link_min, 2)}–${mn(R2.mux_link_max, 2)} /ns；Mux 消息率变化 ${pp((R2.mux_msg_per_ns / R1.mux_msg_per_ns - 1) * 100, 0)}。`,
    `hotspot：读 P=1 时 goodput ${f0(H1.goodput)}（峰值 ${f0(H0.goodput)} 的 ${pc0(H1.goodput / H0.goodput)}），Req credit 为 0 的 AIC 端口 ${H1.aic_ports_req_credit0}/${H1.aic_ports_sending}，top Req 弹出失败 ${f0(rg(H1, "top_Req").eject_fail_per_flit)} 次，同样的机理；写 P=1 top Req 环也在绕圈（${f0(rg(HW, "top_Req").eject_fail_per_flit)} 次），但 goodput ${f0(HW.goodput)}，闭环折算 ${f0(closedRate("hotspot_write"))} B/ns = 上限的 ${pc0(closedRate("hotspot_write") / CAP("hotspot_write"))}（第 ${PG.bound} 页）。`);
}

// ---------------------------------------------------------------- 8 scenes (6 top die: 4 basic operations + incast levels)
{
  const s = base("scenes", "② 方案比较与选择", "场景：4 种基本操作 + 三级 incast，下限由 Mux 链路或 HA 决定",
    "公式：v4_feasibility.md §3；v4.json scenes；工作量 = 60 core × 96 HA × 4 笔 × 512 B = 11,796,480 B（一个 bottom die 的份额）",
    `incast 三级（f、N）是本研究设定的 hotspot 组合，不是真实负载；HA 134 B/ns 为文档推断值（第 ${PG.hw} 页）`);
  const L = (t, o = {}) => ({ text: t, options: Object.assign({ align: "left" }, o) });
  const hot = (r) => r.stage === "HA";
  const rows = [["场景", "说明", "热点比例 f", "热点 HA 数 N", "最忙链路\n份额 s", "最忙链路耗时\nT_L (ns)", "最忙 HA 耗时\nT_HA (ns)", "下限\n(ns)", "瓶颈所在级"]];
  SCENES.forEach((r) => {
    const uni = r.f === 0;
    rows.push([L(r.id, { bold: true, color: C.navy }), L(SC_NAME[r.id]), ctr(uni ? "—" : r.f), ctr(uni ? "—" : r.N), ctr(r.s.toFixed(4)),
      ctr(f0(r.tL), { bold: !hot(r) }), ctr(f0(r.tHA), { bold: hot(r) }), ctr(f0(r.bound), { bold: true, color: hot(r) ? C.red : C.navy }),
      L(hot(r) ? "HA" : "Mux 链路", { color: hot(r) ? C.red : C.ink, bold: hot(r) })]);
  });
  table(s, rows, 0.45, 1.00, 9.1, [0.48, 1.78, 0.74, 0.88, 0.92, 1.12, 1.16, 0.72, 1.3], { size: 9, rowH: [0.36].concat(Array(8).fill(0.19)), margin: 0.015 });
  const hr2 = SCENE_BY_ID.HR2, hr3 = SCENE_BY_ID.HR3;
  card(s, 0.45, 2.93, 9.1, 1.95, C.navy, "这些列是什么", [
    ["f、N：", `f = hotspot 读写中发往热点 HA 的比例。N = 一个 bottom die 的热点 HA 个数，它们落在每个 top die 的同一条 Mux 链路后。`],
    ["s：", `一个 top die 的字节里，走它 8 条 Mux 链路中最忙一条的比例 = f + (1−f)/8。热点全走这一条，其余均分到 8 条。`],
    ["T_L：", `最忙链路搬完这份字节的时间 =（一个 top die 的总字节 ÷ ${LINK_BPN} B/ns）× s = K_L × s。K_L = ${f0(K_L)} ns。`],
    ["T_HA：", `最忙 HA 的时间 =（一个 bottom die 的总字节 ÷ ${HA_BPN} B/ns）× P = K_HA × P。P = f/N + (1−f)/96，是最忙 HA 分到的请求份额。K_HA = ${f0(K_HA)} ns。`],
    ["下限：", `max(${f0(FLOOR_L)} ns, T_L, T_HA)。${f0(FLOOR_L)} ns = 8 条链路均匀分担。瓶颈所在级 = 三者里最大、从而定下限的那一级（Mux 链路或 HA）。`],
    ["例 HR2：", `f=${hr2.f}，N=${hr2.N}：s=${hr2.s.toFixed(4)} → T_L=${f0(hr2.tL)} ns；P=${hr2.P.toFixed(4)} → T_HA=${f0(hr2.tHA)} ns → 下限 ${f0(hr2.bound)} ns，瓶颈在 Mux 链路。HR3（N=${hr3.N}）T_HA=${f0(hr3.tHA)} > T_L=${f0(hr3.tL)}，瓶颈在 HA。`],
    ["系统：", "1 bottom + 6 top（12 die 里 bottom 0 的半边）。每个 bottom 的负载相同，所以 ns 下限不变。"],
  ], { size: 10, para: 0, titleGap: 0.20, titleSize: 12 });
  notes(s, "【备注：本页被移出的细节】",
    `列的含义：f = hotspot 请求里发往热点 HA 的比例；N = 一个 bottom die 上的热点 HA 个数，这些 HA 落在每个 top die 的同一条 Mux 链路后面，所以最忙链路的份额与 N 无关。s = f + (1−f)/8，是一个 top die 的字节里经过它 8 条 Mux 链路中最忙一条的比例。T_L = K_L × s，K_L = 一个 top die 的总字节 ÷ ${LINK_BPN} B/ns = ${f0(K_L)} ns。T_HA = K_HA × P，P = f/N + (1−f)/96（N=0 时热点项为 0），K_HA = 一个 bottom die 的总字节 ÷ ${HA_BPN} B/ns = ${f0(K_HA)} ns（精确值 ${fmtNum1(K_HA)}）。下限 = max(${f0(FLOOR_L)} ns, T_L, T_HA)；${f0(FLOOR_L)} ns 是 8 条链路均匀分担。瓶颈所在级 = 三者中最大的那一级。`,
    `代入 HR2（f=${hr2.f}，N=${hr2.N}）：s=${hr2.s.toFixed(4)}，T_L=${f0(hr2.tL)} ns，P=${hr2.P.toFixed(4)}，T_HA=${f0(hr2.tHA)} ns，下限 ${f0(hr2.bound)} ns，瓶颈在 Mux 链路。HR3（N=${hr3.N}）：T_HA=${f0(hr3.tHA)} ns > T_L=${f0(hr3.tL)} ns，瓶颈在 HA，窗口类方案无法低于该下限。`,
    `常数：K_L = ${f0(Q6)} B ÷ (${SYS6.top} top × ${LINK_BPN} B/ns)；K_HA = ${f0(Q6)} B ÷ ${HA_BPN} B/ns；${f0(FLOOR_L)} = ${f0(Q6)} B ÷ (${SYS6.top} top × 8 链路 × ${LINK_BPN} B/ns)。均由 build_deck.js 按公式计算，并断言等于 3,072 / 8,448 / 13,824 / 22,467（±1 ns），且与 v4.json 的 scenes 一致。`,
    "热点 HA 取热点分区（partition 0）的前 N 个 HA；该分区的 6 个 HA 共用一条 3DIO 链路，故 T_L 与 N 无关；分区 0 与 8 共用同一条链路，所以均匀份额 1/8 之上叠加 hotspot 份额。",
    `轻度 incast f=0.25、N=6；当前 hotspot f=0.5、N=6；重度 incast f=0.5、N=2（此时 HA 先饱和：T_HA = ${f0(SCENE_BY_ID.HR3.tHA)} ns > T_L = ${f0(SCENE_BY_ID.HR3.tL)} ns，窗口类方案无法低于该下限，只检验“不添乱”）。`,
    `第 ${PG.bound} 页（12 die 口径）的 hotspot 读下限 ${f0(DV3.bound_ns.hotspot_read)} ns 用取整后的 1,707 B/ns 计算；本页公式值 ${f0(SCENE_BY_ID.HR2.bound)} ns 是同一量的精确值。`,
    `系统：6 top die 时 Mux 链路 48 条（3,840 B/ns）、HA 96 个、core 60 个；12 die 为 96 条 / 192 个 / 120 个，每个 bottom 的负载与下限相同。两个半边（bottom 0 + top 1–6，bottom 7 + top 8–13）互不交互，每核随机数 / 访问顺序只取决于核编号，所以 6 top die 是 12 die 的 bottom 0 半边：12 die 的 makespan = 两半边之最大值，6 top die ≤ 12 die（v4_feasibility.md §2：20 格中 13 格逐位相同，其余 −0.1% … −19%）。`,
    "速度与复现：同并发下 6 top die 比 12 die 快 2.3–3.2×（HR 2.4–3.0×，UR 2.8×，HW 3.1×）；UR off 种子 1 在并发 2 与 10 下得到同一 makespan（逐位相同）。6 top die 与 12 die 的绝对数不混在同一张表里，比值只在同一 die 数内比较。",
    "写场景的读窗口候选（srcfc_w8/12/16、dstwin12）按构造不起作用（写窗口为 0），仍列入矩阵作对照。");
}

// ---------------------------------------------------------------- 9 candidates (all in one table)
{
  const s = base("cands", "② 方案比较与选择", `候选方案：${CANDS.length} 个，以 srcfc 为参照，改动量分 L0 / L1 / L2 三级`,
    "面积代理 = 1 + 新增状态位 / 10⁵（v4.json，来自 data_v3.json 与窗口公式 make_data_v3.dw_area；srcfc 120 × (24 + 16 + 6) = 5,520 位）；方案定义：collapse_batch.py、CongestionCtrl.h",
    `面积是新增寄存器的代理，不是综合面积；srcfc 的速率 / 窗口参数是实验配置，不是硬件值（第 ${PG.hw} 页）`);
  const L = (t, o = {}) => ({ text: t, options: Object.assign({ align: "left" }, o) });
  const LV = { ref0: ["—（基线）", C.gray], ref: ["—（参照）", C.gray], L0: [LVL_TXT.L0, C.teal], L1: [LVL_TXT.L1, "9A6A1F"], L2: [LVL_TXT.L2, C.red] };
  const MECH_TXT = {
    off: "不加源端流控",
    srcfc: `top 环 NI + AIC：每核全局限速 ${FCRATE("srcfc")}/128，失败等级沿环反向通告`,
    srcfc_rA: `同 srcfc，ring 限速 ${FCRATE("srcfc_rA")}/128（节流更强）`,
    srcfc_rB: `同 srcfc，ring 限速 ${FCRATE("srcfc_rB")}/128（节流更弱）`,
    srcfc_w8: "srcfc + AIC 发 REQ 处每核每链路读在途窗口 W=8",
    srcfc_w12: "同上，W=12",
    srcfc_w16: "同上，W=16",
    dstwin12: "off 基础上的同一读窗口 W=12（不带 srcfc）",
    etag_fc: "环弹出口：e-tag 预约弹出槽 ≤ 2，按压力分级并入环级流控",
    itag_age: "环注入口：i-tag 触发阈值 ×4（256 拍），在途 tag 上限 1 → 2",
    itag_deficit: "环注入口：i-tag 阈值随上一窗口注入成功率缩放",
  };
  const rows = [["候选", "机制（一句话）", "相对 srcfc 的改动", "面积代理", "对 srcfc"]];
  CANDS.forEach((k) => {
    const [lt, lc] = LV[LVL[k]];
    const d = AREA[k] - AREA.srcfc;
    rows.push([L(k, { bold: true, color: LVL[k] === "L0" ? C.teal : LVL[k] === "L1" ? "9A6A1F" : LVL[k] === "L2" ? C.red : C.ink }), L(MECH_TXT[k]), L(lt, { color: lc }),
      ctr(fmtA(AREA[k], 4), { bold: k === "srcfc" }), ctr(k === "srcfc" || k === "off" ? "—" : (Math.abs(d) < 5e-5 ? "0" : (d > 0 ? "+" : MINUS) + Math.abs(d).toFixed(4)), { color: d > 5e-5 ? C.ink : C.gray })]);
  });
  table(s, rows, 0.45, 1.06, 9.1, [1.0, 3.9, 2.35, 0.9, 0.95], { size: 9, rowH: [0.28].concat(Array(CANDS.length).fill(0.26)), margin: 0.025 });
  text(s, `未纳入新运行：deficit / aimd / hat / ecn / tagwin / dbid（速率未作用于读，读上与 srcfc 或 off 逐位相同，见第 ${PG.appA2} 页）。`,
    0.45, 4.5, 9.1, 0.3, { fontSize: 10, color: C.ink, valign: "middle" });
  notes(s, "【备注：本页被移出的细节】",
    "改动量定义（相对 srcfc）：L0 = 只改参数（srcfc_rA / rB：ring flowCtrl_Static_Rate 64 / 120，寄存器位宽不变，面积同 srcfc）；L1 = 在 srcfc 上加每核 8 个每链路读在途计数器 + 2 个窗口寄存器 + 8 个比较器（AIC 发 REQ 处比较）；L2 = 与 srcfc 不同的机制。",
    `限速参数含义：rate/128 是被通告拥塞的 NI 的注入率（令牌桶每拍补 rate/128；srcfc 默认 ${FCRATE("srcfc")}，rA ${FCRATE("srcfc_rA")}，rB ${FCRATE("srcfc_rB")}）；128 = 不限速，不取。窗口 / 信用 / 超时 / 传播跳数不变。写侧令牌律（224/256）需改 C++，不在本轮。`,
    `面积复算：srcfc ${SRC_BITS} 位 → ${fmtA(AREA.srcfc, 4)}；窗口位数 = 120 核 × (8 + 2 + 8) × bit_length(W)：W=8 / 12 为 ${dwArea(8).bits} 位（4 位）、W=16 为 ${dwArea(16).bits} 位（5 位）；srcfc_w8 / w12 ${fmtA(AREA.srcfc_w8, 4)}、srcfc_w16 ${fmtA(AREA.srcfc_w16, 4)}；dstwin12（无 srcfc）${fmtA(AREA.dstwin12, 4)}，增量相加（0.0552 + 0.0864）。etag_fc / itag_age / itag_deficit 取 data_v3.json 的 area。保守估计（每核再加 8 位保持队头）：srcfc_w12 ${fmtA(srcW(12) + HOLD_BITS / 1e5, 4)}。`,
    `其它细化面积：srcfc 细化 ${fmtA(A3.srcfc.refined)}；itag_age 全 ${fmtA(A3.itag_age.all)} / top ${fmtA(A3.itag_age.top)}；itag_deficit 全 ${fmtA(A3.itag_deficit.all, 2)} / top ${fmtA(A3.itag_deficit.top, 2)}；etag_fc 全 ${fmtA(A3.etag_fc.all, 2)} / top ${fmtA(A3.etag_fc.top, 2)}。`,
    "排除项：deficit / aimd / hat / ecn / tagwin / dbid 在读上无作用（inert_schemes.md），其 12 die 单样本数据见附录 A1 / A2；不在新运行中。",
    "写场景中读窗口类候选（srcfc_w*、dstwin12）按构造不起作用（写窗口 0）。",
    "比较标准：作用在 AIC 发 REQ 处、按目的链路区分、有界；面积代理上限 1.3 是本研究的判据，不是硬件值。");
}

// ---------------------------------------------------------------- 10 comparison: performance, 6 top die (skeleton: renders partial data)
{
  const s = base("cmp", "② 方案比较与选择", `性能：窗口类方案把 hotspot 读压到下限 ${WIN_RATIO.lo.toFixed(2)}–${WIN_RATIO.hi.toFixed(2)} 倍，其余方案无稳定收益`,
    `来源：v4.json（1 bottom + 6 top，${V4_RUNS.ok_runs}/${V4_RUNS.expected_runs} 个运行）；格 = 对 off 的配对均值（负 = 更快），括号 = 种子数 n`,
    `只在 6 top die 内比较比值，不与 12 die 绝对数混用；每格 n=2–3 个种子（HR2 的 off、srcfc 为 6），均匀读 / 均匀写差异在种子噪声内（第 ${PG.limits2} 页）`);
  text(s, WIN_DEF, 0.45, 1.00, 9.1, 0.40, { fontSize: 10, color: C.ink, valign: "middle" });
  const hdr = ["候选"].concat(SCENES.map((r) => `${r.id}\n${r.f === 0 ? SC_NAME[r.id] : `f=${r.f}，N=${r.N}`}\n下限 ${f0(r.bound)} ns`));
  const rows = [hdr];
  const offRow = [{ text: "off（ns）", options: { bold: true, align: "left" } }], offRel = [{ text: "off ÷ 下限", options: { bold: true, align: "left" } }];
  SCENES.forEach((r) => {
    const c = v4cell(r.id, "off");
    offRow.push(ctr(`${f0(c.mean)} (${c.n})`, { bold: true, color: C.ink }));
    offRel.push(ctr(x2(c.overBound), { color: c.overBound >= 1.8 ? C.red : C.ink }));
  });
  rows.push(offRow, offRel);
  rows.push([{ text: `${SEL} ÷ 下限`, options: { bold: true, align: "left", color: C.teal, fill: { color: C.tealLight } } }].concat(SCENES.map((r) => ctr(x2(v4cell(r.id, SEL).overBound), { color: C.teal, fill: { color: C.tealLight }, bold: true }))));
  CANDS.filter((k) => k !== "off").forEach((k) => {
    const hl = k === SEL ? { fill: { color: C.tealLight } } : {};
    const row = [{ text: k === SEL ? `${k} ★` : k, options: Object.assign({ bold: true, align: "left", color: LVL[k] === "L0" ? C.teal : LVL[k] === "L1" ? "9A6A1F" : LVL[k] === "L2" ? C.red : C.ink }, hl) }];
    SCENES.forEach((r) => {
      const c = v4cell(r.id, k);
      const big = Math.abs(c.vo.mean_pct) >= 5 && sameSign(c.per);
      row.push(ctr(`${pp(c.vo.mean_pct)} (${c.vo.n})`,
        Object.assign({ color: big ? (c.vo.mean_pct < 0 ? C.teal : C.red) : C.ink, bold: big }, hl)));
    });
    rows.push(row);
  });
  table(s, rows, 0.45, 1.42, 9.1, [1.1].concat(Array(SCENES.length).fill(1.0)), { size: 9, rowH: [0.46].concat(Array(rows.length - 1).fill(0.195)), margin: 0.01 });
  text(s, [
    { text: "红 / 青：|Δ| ≥ 5% 且逐种子同号；候选名颜色 = 改动级别（青 L0、黄 L1、红 L2，第 " + PG.cands + " 页）；★ = 选定（第 " + PG.select + " 页）。", options: { breakLine: true } },
    { text: `写场景：窗口类 = srcfc（写窗口 0），${ALT} = off；均匀读写各方案在噪声内；srcfc_rA / rB（调速率）无增益。` },
  ], 0.45, 4.50, 9.1, 0.38, { fontSize: 10, color: C.gray, valign: "top", paraSpaceAfter: 0 });
  const vsSrc = CANDS.filter((k) => k !== "off" && k !== "srcfc").map((k) => `${k}：` + SCENES.map((r) => { const c = v4cell(r.id, k); return `${r.id} ${c.vs ? pp(c.vs.mean_pct) + "(" + c.vs.n + ")" : "…"}`; }).join("，"));
  notes(s, "【备注：本页被移出的细节】",
    `配对种子：均匀 order_seed ${V4.scenes.UR.expected_seeds.join("、")}；hotspot 读 inject_seed ${V4.scenes.HR1.expected_seeds.join("、")}（HR2 的 off、srcfc 另加 ${V4.scenes.HR2.extra_seeds.off.join("、")}，因 6 top die 上 srcfc 对 off 的符号随种子变化）；hotspot 写 inject_seed ${V4.scenes.HW1.expected_seeds.join("、")}。`,
    `写场景中读窗口候选（srcfc_w*、dstwin12）按构造不起作用（写窗口 0）：矩阵里 srcfc_w* 与 srcfc、${ALT} 与 off 在 UW / HW1–HW3 上逐位相同（${W_IDENT_SRC && DW_IDENT_OFF ? "已核对" : "—"}），作一致性检查。`,
    `窗口类（srcfc_w8 / w12 / w16、${ALT}）对下限的倍数：HR1–HR3 共 ${WIN_RATIO.lo.toFixed(3)}–${WIN_RATIO.hi.toFixed(3)}；HR3 受 HA（134 B/ns）约束，窗口不可能低于其下限，只检验“不添乱”。HW3 的 srcfc 类方案 ÷ 下限 ${x2(VC("HW3", "srcfc").overBound)}（略低于 1，下限用名义 HA 带宽 134 B/ns，原因未单独查明）。`,
    `srcfc 本身：对 off HR1 ${pp(VC("HR1", "srcfc").vo.mean_pct)}、HR2 ${pp(VC("HR2", "srcfc").vo.mean_pct)}（n=${VC("HR2", "srcfc").n}，逐种子 ${Object.values(VC("HR2", "srcfc").vo.per_seed_pct).map((v) => pp(v, 0)).join(" / ")}）、HR3 ${pp(VC("HR3", "srcfc").vo.mean_pct)}，符号随种子变化，无稳定收益；UW ${pp(VC("UW", "srcfc").vo.mean_pct)}（n=${VC("UW", "srcfc").n}，最差种子 ${pp(VC("UW", "srcfc").vo.worst_pct)}）；HW3 ${pp(VC("HW3", "srcfc").vo.mean_pct)}（n=${VC("HW3", "srcfc").n}，逐种子 ${Object.values(VC("HW3", "srcfc").vo.per_seed_pct).map((v) => pp(v, 0)).join(" / ")}，调速率 rA / rB 为 ${pp(VC("HW3", "srcfc_rA").vo.mean_pct)} / ${pp(VC("HW3", "srcfc_rB").vo.mean_pct)}，同号、量级小）。调速率（ring 限速 ${FCRATE("srcfc_rA")} / ${FCRATE("srcfc_rB")}，默认 ${FCRATE("srcfc")}）：HR1 ${pp(VC("HR1", "srcfc_rA").vo.mean_pct)} / ${pp(VC("HR1", "srcfc_rB").vo.mean_pct)}，HR2 ${pp(VC("HR2", "srcfc_rA").vo.mean_pct)}（n=${VC("HR2", "srcfc_rA").n}）/ ${pp(VC("HR2", "srcfc_rB").vo.mean_pct)}（n=${VC("HR2", "srcfc_rB").n}），HR3 ${pp(VC("HR3", "srcfc_rA").vo.mean_pct)} / ${pp(VC("HR3", "srcfc_rB").vo.mean_pct)}，无增益。`,
    "对 srcfc 的配对均值（%，括号 = 配对种子数）：" + vsSrc.join("；"));
}

// ---------------------------------------------------------------- 11 selection: rule + area / performance chart (skeleton: draws the points that already have data)
{
  const s = base("select", "② 方案比较与选择", `按预设规则选出 ${SEL}：窗口类并列最优，它改动最小、面积最低`,
    "规则：v4_plan.md（看数据前确定）；点 = 候选，横轴 = 面积代理（第 " + PG.cands + " 页），纵轴 = HR1–HR3 对 off 的配对均值的几何平均（v4.json）",
    `「噪声内」取 HR1–HR3 几何均与最优差 ≤ ${WITHIN_PP} pp；每格 n=2–3 个种子，面积是代理（第 ${PG.limits2} 页）`);
  text(s, WIN_DEF, 0.45, 1.00, 9.1, 0.40, { fontSize: 10, color: C.ink, valign: "middle" });
  card(s, 0.45, 1.44, 3.85, 2.02, C.navy, "决策规则（看数据前确定）", [
    ["① 性能：", "对 off 配对；关键 = HR1–HR3 增益；任一场景比 srcfc 慢 ≥5% 即淘汰"],
    ["② 面积：", "代理 = 1 + 状态位 / 10⁵，看相对 srcfc 的增量"],
    ["③ 改动量：", "L0 改参数 < L1 在 srcfc 上加计数器 < L2 换机制"],
    ["取法：", "与最优者差距在噪声内且满足约束的候选中，取（改动级别，面积）最小者"],
  ], { size: 10, para: 1, titleGap: 0.24, titleSize: 11 });
  card(s, 0.45, 3.52, 3.85, 0.66, C.teal, null, [
    [`选定 ${SEL}：`, `L1，面积 ${fmtA(AREA[SEL], 4)}（+${(AREA[SEL] - AREA.srcfc).toFixed(4)}）；与 srcfc_w8 同级同面积，按均匀读稳健性取 W=12`],
  ], { size: 10, para: 0, fill: C.tealLight });
  card(s, 0.45, 4.24, 3.85, 0.64, C.amber, null, [
    [`备选 ${ALT}：`, `读增益相同，L2，面积 ${fmtA(AREA[ALT], 4)}，写 = off；但替换 srcfc`],
  ], { size: 10, para: 0 });
  // ---- native scatter: x = area proxy, y = HR1-3 geometric-mean % vs off, marker shape = change level
  const pts = CANDS.map((k) => ({ k, g: hrGeo(k), lvl: LVL[k], x: AREA[k] })).filter((p) => p.g);
  const none = CANDS.filter((k) => !pts.some((p) => p.k === k));
  const X0 = 0.99, X1 = 1.21, PL = 5.15, PR = 9.45, PT = 2.02, PB = 4.12;
  const ys = pts.map((p) => p.g.pct).concat([0]);
  const span = Math.max(...ys) - Math.min(...ys);
  const step = span > 40 ? 10 : 5;
  const Y0 = Math.floor((Math.min(...ys) - 3) / step) * step, Y1 = Math.ceil((Math.max(...ys) + 3) / step) * step;
  const px = (x) => PL + (x - X0) / (X1 - X0) * (PR - PL), py = (y) => PB - (y - Y0) / (Y1 - Y0) * (PB - PT);
  const hl = (x1, y1, x2, y2, col, w, dash) => s.addShape(pres.shapes.LINE, { x: Math.min(x1, x2), y: Math.min(y1, y2), w: Math.abs(x2 - x1), h: Math.abs(y2 - y1), line: { color: col, width: w, dashType: dash || "solid" } });
  for (let y = Y0; y <= Y1 + 1e-9; y += step) {
    hl(PL, py(y), PR, py(y), y === 0 ? C.gray : "E3E8EE", y === 0 ? 1 : 0.5, y === 0 ? "dash" : "solid");
    text(s, y === 0 ? "0" : (y > 0 ? "+" : MINUS) + Math.abs(y), PL - 0.5, py(y) - 0.09, 0.44, 0.18, { fontSize: 9, color: C.gray, align: "right", valign: "middle" });
  }
  for (let x = 1.0; x <= X1 + 1e-9; x += 0.05) {
    hl(px(x), PB, px(x), PB + 0.05, C.gray, 0.75);
    text(s, x.toFixed(2), px(x) - 0.25, PB + 0.06, 0.5, 0.18, { fontSize: 9, color: C.gray, align: "center", valign: "middle" });
  }
  hl(PL, PB, PR, PB, C.gray, 1); hl(PL, PT, PL, PB, C.gray, 1);
  text(s, "面积代理（1 + 状态位 / 10⁵）", PL, PB + 0.27, PR - PL, 0.2, { fontSize: 9.5, color: C.ink, align: "center" });
  text(s, "HR1–HR3 几何均，对 off（%，负 = 更快）", 4.55, 1.44, 5.0, 0.22, { fontSize: 10, bold: true, color: C.navy });
  // markers (shape = change level) and labels with simple vertical de-collision
  const SHAPE = { ref0: pres.shapes.OVAL, ref: pres.shapes.DIAMOND, L0: pres.shapes.OVAL, L1: pres.shapes.RECTANGLE, L2: pres.shapes.ISOSCELES_TRIANGLE };
  const COL = { ref0: C.gray, ref: C.navy, L0: C.teal, L1: "B7791F", L2: C.red };
  const sz = 0.17;
  const sorted = pts.slice();
  sorted.forEach((p) => { p.cx = px(p.x); p.cy = py(p.g.pct); });
  // hand-placed labels (dx, dy of the label's top-left corner from the marker centre, in inches; "r" = right-aligned ending at dx)
  const LBL = {
    off: [-0.08, 0.14], itag_age: [-0.35, -0.36], srcfc_rA: [-0.4, -0.4], srcfc: [-0.12, 0.05, "r"], srcfc_rB: [0.12, 0.2],
    itag_deficit: [0.15, -0.36], dstwin12: [-0.4, -0.36], srcfc_w8: [0.12, -0.38, "r", "srcfc_w8 / w12"], srcfc_w12: null,
    srcfc_w16: [-0.2, -0.5], etag_fc: [-0.15, -0.09, "r"],
  };
  sorted.forEach((p) => {
    const l = LBL[p.k]; if (!l) return;
    const t = (l[3] || p.k) + (p.g.nScenes < 3 ? ` (${p.g.nScenes}/3)` : ""), w = 0.2 + textWidth(t, 9);
    const x = l[2] === "r" ? p.cx + l[0] - w : p.cx + l[0];
    text(s, t, x, p.cy + l[1], w, 0.18, { fontSize: 9, color: COL[p.lvl], bold: p.k === "srcfc", valign: "middle", align: l[2] === "r" ? "right" : "left" });
  });
  sorted.forEach((p) => {
    s.addShape(SHAPE[p.lvl], { x: p.cx - sz / 2, y: p.cy - sz / 2, w: sz, h: sz, fill: { color: p.g.full || p.k === "off" ? COL[p.lvl] : C.white }, line: { color: COL[p.lvl], width: 1.5 } });
  });
  // legend
  const LG = [["ref0", "off"], ["ref", "srcfc（参照）"], ["L0", "L0 参数"], ["L1", "L1 加计数器"], ["L2", "L2 换机制"]];
  let lx = 4.55;
  LG.forEach(([lv, t]) => {
    s.addShape(SHAPE[lv], { x: lx, y: 1.70, w: 0.12, h: 0.12, fill: { color: COL[lv] }, line: { color: COL[lv], width: 1 } });
    const w = 0.2 + textWidth(t, 9);
    text(s, t, lx + 0.17, 1.67, w, 0.18, { fontSize: 9, color: C.ink, valign: "middle" });
    lx += 0.17 + w + 0.05;
  });
  const selPt = pts.find((p) => p.k === SEL);
  s.addShape(pres.shapes.OVAL, { x: selPt.cx - 0.17, y: selPt.cy - 0.17, w: 0.34, h: 0.34, fill: { color: C.white, transparency: 100 }, line: { color: C.teal, width: 2 } });
  text(s, `近最优组（与最优差 ≤ ${WITHIN_PP} pp）：${NEAR.join("、")}；其余候选与之差 ≥ ${GAP_NEXT.toFixed(0)} pp。圈 = 选定 ${SEL}。`, 4.4, 4.6, 5.15, 0.3, { fontSize: 9.5, color: C.gray, valign: "top" });
  notes(s, "【备注：本页被移出的细节】",
    "选择规则（v4_plan.md，看数据前确定）：1. 性能：每场景对 off 配对（同种子）；关键 = HR1–HR3 增益；约束 = 任一场景不比 srcfc 慢 5% 以上（超出噪声）。2. 面积：代理 1 + 位数 / 10⁵，报告相对 srcfc 的增量。3. 改动量：L0 < L1 < L2。取：在 HR1–HR3 上性能与最优者在噪声内、且满足约束的候选中，取（改动级别，面积）最小者。",
    "图：纵轴 = 对 off 的配对均值（每个 HR 场景一个值）取几何平均 exp(mean ln(1 + Δ)) − 1；矩阵完整（每格种子齐全）。",
    `规则逐步评估：最优 ${BEST_K}（${pp(GEO[BEST_K])}）；近最优组（差 ≤ ${WITHIN_PP} pp）= ${NEAR.join("、")}；约束（任一场景对 srcfc 慢 < 5%）：${PASS.join("、")} 全部通过，最大的对 srcfc 退化为 ${NEAR.map((k) => `${k} ${worstScVsSrc(k).sc} ${pp(worstScVsSrc(k).v)}`).join("、")}。最低改动级别 ${Object.keys(LV_RANK).find((k) => LV_RANK[k] === MIN_LV)}：${AFTER_LV.join("、")}（dstwin12 为 L2）；其中面积最低的并列：${AFTER_AREA.join("、")}（${fmtA(MIN_AREA, 4)}）；并列时取均匀读对 off 均值更低、最差种子更好者：${SEL}（UR ${pp(VC("UR", SEL).vo.mean_pct)}，最差 ${pp(urWorst(SEL))}）对 srcfc_w8（UR ${pp(VC("UR", "srcfc_w8").vo.mean_pct)}，最差 ${pp(urWorst("srcfc_w8"))}）。`,
    `其余候选与最优的差：${FAR.map((k) => `${k} ${pp(GEO[k] - GEO[BEST_K], 1).replace("%", " pp")}`).join("；")}。`,
    "面积横轴取自 v4.json（窗口候选 srcfc_w8 / w12 面积相同，位数相同）；srcfc、srcfc_rA、srcfc_rB 面积相同（只改参数）。",
    `HR1–HR3 几何均（当前数据）：${CANDS.map((k) => { const g = hrGeo(k); return `${k} ${g ? pp(g.pct) + (g.full ? "" : `（${g.nScenes}/3 场景，未完成）`) : "…"}`; }).join("；")}。`);
}

// ---------------------------------------------------------------- 12 chosen scheme: mechanism
{
  const s = base("chMech", "③ 所选方案", `原理与流程：${SEL} 在每个核、每条 Mux 链路上限在途读（W=${winW(SEL)}）`,
    "来源：TrafficGen.h issue / release_link（约 669、875、896 行）；soc.cpp bind_control（约 664 行）",
    `W 固定、写窗口为 0；位宽见第 ${PG.chUarch} 页，少核影响与自适应见第 ${PG.fewImp} 页`);
  const W = winW(SEL);
  card(s, 0.45, 1.02, 2.98, 1.05, C.red, "为什么要限在途",
    `Mux 链路 ${LINK_BPN} B/ns 最窄。不限在途时，热点链路上的读堆起来，flit 绕环，Req 进不去（第 ${PG.mech} 页）。`,
    { size: 10, titleGap: 0.24, titleSize: 12 });
  card(s, 3.53, 1.02, 2.98, 1.05, C.teal, "窗口做什么",
    `每个核、每条链路的在途读 ≤ W，使朝一条链路飞着的读接近这条链路排得走的量。`,
    { size: 10, titleGap: 0.24, titleSize: 12 });
  card(s, 6.61, 1.02, 2.94, 1.05, C.purple, "srcfc 贡献什么",
    `不改。读：反馈环未开，等于 top 环静态限速 ${FCRATE("srcfc")}/128。写：注入失败 → FC 等级，反向 ≤ 3 跳。`,
    { size: 10, titleGap: 0.24, titleSize: 12 });
  text(s, "发射路径：两个端口轮询；一个端口的队头堵住时，另一个端口可以继续", 0.45, 2.14, 9.1, 0.22, { fontSize: 12, bold: true, color: C.navy });
  box(s, 0.45, 2.40, 1.55, 0.56, "① 取该端口\n队头请求", C.navyLight, C.navy, { size: 11 });
  arrow(s, 2.00, 2.68, 2.16, 2.68, C.navy);
  box(s, 2.16, 2.40, 1.70, 0.56, "② 查 HA→链路\n得目的链路 L", C.navyLight, C.navy, { size: 11 });
  arrow(s, 3.86, 2.68, 4.02, 2.68, C.navy);
  box(s, 4.02, 2.40, 1.42, 0.56, "③ 在途计数\n< W ?", C.amberLight, "9A6A1F", { size: 11 });
  arrow(s, 5.44, 2.68, 5.60, 2.68, C.teal);
  box(s, 5.60, 2.40, 1.78, 0.56, "④ 是：Req credit\n与 srcfc 环限速", C.tealLight, C.teal, { size: 10 });
  arrow(s, 7.38, 2.68, 7.54, 2.68, C.teal);
  box(s, 7.54, 2.40, 1.56, 0.56, "⑤ 发 REQ\n计数 +1", C.tealLight, C.teal, { size: 11 });
  arrow(s, 4.73, 2.96, 4.73, 3.12, C.red);
  box(s, 3.70, 3.12, 1.70, 0.46, "否：本端口等待\n另一端口可继续", C.redLight, C.red, { size: 10 });
  text(s, "完成路径", 0.45, 3.64, 2.2, 0.22, { fontSize: 12, bold: true, color: C.navy });
  box(s, 0.45, 3.90, 2.55, 0.48, "⑥ 读数据最后一拍返回", C.navyLight, C.navy, { size: 11 });
  arrow(s, 3.00, 4.14, 3.18, 4.14, C.navy);
  box(s, 3.18, 3.90, 2.35, 0.48, "该链路计数 −1", C.tealLight, C.teal, { size: 11 });
  arrow(s, 5.53, 4.14, 5.70, 4.14, C.navy);
  box(s, 5.70, 3.90, 2.70, 0.48, "等待的队头下一拍可发", C.tealLight, C.teal, { size: 11 });
  banner(s, `写请求不进这条路径（写窗口 = 0），与不加窗口逐位相同。srcfc 的环限速 / 写侧 FC 不改。W=${W} 固定。`, 4.46, 0.40, { size: 11 });
  notes(s, "【备注：代码对应】",
    "发射（TrafficGen.h issue，约 669 行）：两个端口按 port_rr 轮询（约 709–744 行）。dst_win_port=1 时每个端口自己的队头（port_hol，约 687、715–731、771–807 行）；本方案 lookahead 为 0/1，不跳过队头。目的链路是 HaTarget.link（约 175–180 行），表在 soc.cpp program_traffic 约 561–573 行按 top die 静态生成：链路号 = dio_idx % 8。",
    `窗口判断：link_ok / link_window（约 270–278 行），读窗口 = dst_win_read = ${W}，写窗口 = dst_win_write = 0。计数已满则该端口队头入队等待，本拍改试另一端口（约 793–799 行）。通过后还要有 Req 通道 credit（约 733 行），再 admit / try_send_req（约 830 行）。发出成功后 link_inflight[L] += 1（约 873–875 行）。`,
    "完成：complete() 在读的最后一个 DAT beat（约 930–933 行）调用 release_link()（约 893–896 行）把计数减 1。没有单独的唤醒信号；下一拍 issue() 再看 link_ok。tick() 约 418–422 行先 issue 再 complete。",
    `写：dstwin_window(Write)=0 时整段窗口逻辑旁路（约 681–686 行），写与不加窗口逐位相同。srcfc：soc.cpp 约 664–667 行，congestion.enabled 只在写时打开。读的效果是 gen_config.py experiment_srcfc 的 flowCtrl_Static_Rate ${FCRATE("srcfc")}/128，反馈环不参与读。写的 FC 等级来自 NI 注入失败，flowCtrlSpreadCnt = 3，沿环反向递减。位宽与面积见第 ${PG.chUarch} 页。`);
}

// ---------------------------------------------------------------- chosen scheme: per-core microarchitecture
{
  const s = base("chUarch", "③ 所选方案", `微架构：每个核（AIC）的读窗口与 srcfc（W=${winW(SEL)}）`,
    "来源：TrafficGen.h；soc.cpp program_traffic（HA→链路）；makespan_report.py 面积（约 3233 行）",
    `面积代理 ${fmtA(AREA[SEL], 4)} = 1 + 位数 / 10⁵，不是综合面积；同拍 +1/−1 是推断，没有 RTL`);
  const W = winW(SEL), wb = bitLen(W);
  const nCore = dwArea(W).bits / ((8 + 2 + 8) * wb);
  if (!Number.isInteger(nCore)) throw new Error("core count from window formula");
  const perCnt = 8 * wb, perReg = 2 * wb, perCmp = 8 * wb, perWin = perCnt + perReg + perCmp;
  const tok = 24, cr = 16, wt = 6;
  if (nCore * (tok + cr + wt) !== SRC_BITS || perWin !== dwArea(W).bits / nCore) throw new Error("bit split");
  const haN = SYS6.txns / (SYS6.cores * 4);
  const linkBits = (8 - 1).toString(2).length;
  text(s, "一个核里的块", 0.45, 1.02, 4.9, 0.22, { fontSize: 12, bold: true, color: C.navy });
  box(s, 0.45, 1.28, 1.05, 0.50, "目的 HA", C.navyLight, C.navy, { size: 11 });
  arrow(s, 1.50, 1.53, 1.70, 1.53);
  box(s, 1.70, 1.24, 1.85, 0.58, `HA→链路表\n${haN} 项 × ${linkBits} bit\n本 top die 静态`, C.navyLight, C.navy, { size: 10 });
  arrow(s, 3.55, 1.53, 3.74, 1.53);
  box(s, 3.74, 1.28, 1.15, 0.50, "链路 L\n0–7", C.tealLight, C.teal, { size: 11 });
  box(s, 0.45, 2.02, 1.50, 0.56, `在途计数 ×8\n各 ${wb} bit`, C.tealLight, C.teal, { size: 11 });
  arrow(s, 1.95, 2.30, 2.12, 2.30);
  box(s, 2.12, 2.02, 1.40, 0.56, `比较器 ×8\n计数 < W`, C.amberLight, "9A6A1F", { size: 11 });
  arrow(s, 3.52, 2.30, 3.68, 2.30);
  box(s, 3.68, 2.00, 1.65, 0.60, `读窗 W=${W}\n写窗 = 0\n各 ${wb} bit`, C.amberLight, "9A6A1F", { size: 10 });
  text(s, "发出 REQ 时该链路计数 +1；读数据最后一拍返回时 −1。比较为假：该端口队头等待，另一端口可继续。", 0.45, 2.66, 4.9, 0.36, { fontSize: 10 });
  box(s, 0.45, 3.06, 2.30, 0.48, "端口 0 发射门\n队头阻塞", C.navyLight, C.navy, { size: 11 });
  box(s, 2.90, 3.06, 2.30, 0.48, "端口 1 发射门\n队头阻塞", C.navyLight, C.navy, { size: 11 });
  box(s, 0.45, 3.66, 4.75, 0.46, `srcfc：令牌 ${tok} bit + credit ${cr} bit + 权重 ${wt} bit`, C.purpleLight, C.purple, { size: 11 });
  text(s, "读不走反馈环，只用环上静态限速；写走 AIC 侧 FC。HA→链路表是静态映射，不计入下表的每核状态。", 0.45, 4.18, 4.9, 0.40, { fontSize: 10 });
  const cell = (t) => ({ text: String(t), options: { align: "left" } });
  table(s, [
    ["状态", "每核", `${nCore} 核`],
    [cell(`在途计数 ×8（${wb} bit）`), ctr(perCnt), ctr(f0(perCnt * nCore))],
    [cell("读/写窗口寄存器 ×2"), ctr(perReg), ctr(f0(perReg * nCore))],
    [cell("比较器 ×8（按位宽计）"), ctr(perCmp), ctr(f0(perCmp * nCore))],
    [cell("窗口小计"), ctr(perWin), ctr(f0(dwArea(W).bits))],
    [cell("srcfc 令牌+额度+权重"), ctr(tok + cr + wt), ctr(f0(SRC_BITS))],
    [cell("合计"), ctr(perWin + tok + cr + wt), ctr(f0(SRC_BITS + dwArea(W).bits))],
    [cell("面积代理"), ctr("—"), ctr(fmtA(AREA[SEL], 4))],
  ], 5.50, 1.24, 4.05, [2.20, 0.75, 1.10], { size: 10, rowH: 0.28, margin: 0.02 });
  text(s, `srcfc 单独是 ${fmtA(AREA.srcfc, 4)}。比较是发射级的 ${wb} bit 比较（推断）。同一拍可能既发请求又收回数据，计数要能 +1 / −1 / 0（推断）。`,
    5.50, 3.62, 4.05, 0.90, { fontSize: 10 });
  notes(s, "【备注：来源与推断】",
    `位宽：W=${W} 的 bit_length = ${wb}。每核窗口 = (8 + 2 + 8) × ${wb} = ${perWin} bit；${nCore} 核 = ${dwArea(W).bits} bit（dwArea）。srcfc 每核 ${tok}+${cr}+${wt} = ${tok + cr + wt} bit，${nCore} 核 = ${SRC_BITS} bit。合计 ${SRC_BITS + dwArea(W).bits} bit → 面积代理 ${fmtA(AREA[SEL], 4)}（1 + 位数/10⁵），srcfc 单独 ${fmtA(AREA.srcfc, 4)}。比较器按位宽计入，不是实测触发器数。`,
    `HA→链路：soc.cpp program_traffic 约 561–573 行，每个 top die 建一次。96 个 HA（kHaCount），链路号 = ha_3dio_route(分区, die).dio_idx % 8（TDaw.h++）。HaTarget.link 见 TrafficGen.h 约 175–180 行。${haN} 项 × ${linkBits} bit 是静态表，不在 makespan_report.py 的面积公式里。`,
    "面积公式：makespan_report.py pareto4_components 约 3233–3242 行。没有 RTL，面积只是代理。",
    `时序是推断：比较发生在 issue() 决定发不发的时候（TrafficGen.h 约 793 行，4 bit）。仿真 tick() 约 418–422 行先 issue 再 complete，所以模型里先 +1 后可能 −1，不是同一条赋值。硬件上两件事可以落在同一拍，计数器需要 +1/−1/0。`);
}

// ---------------------------------------------------------------- 13 chosen scheme: results on the 8 scenes
{
  const s = base("chRes", "③ 所选方案", `${SEL} 把 hotspot 读压到下限 ${WIN_RATIO.lo.toFixed(2)}–${WIN_RATIO.hi.toFixed(2)} 倍，写与 srcfc 逐位相同`,
    `来源：v4.json（6 top die，${V4_RUNS.ok_runs}/${V4_RUNS.expected_runs} 个运行）；对 off 为同种子配对均值，括号 = 种子数；范围 = 逐种子最好…最差`,
    `每格 n=2–3 个种子；均匀读写差异在种子噪声内（约 ±8%）；6 top die 数与 12 die 数不混用（第 ${PG.chX} 页）`);
  const rows = [["场景", "下限 ns", "off ns", "off ÷ 下限", `${SEL} ns`, `${SEL} ÷ 下限`, "对 off（n）", "逐种子范围", "对 srcfc"]];
  SCENES.forEach((r) => {
    const o = VC(r.id, "off"), c = VC(r.id, SEL);
    const isHR = r.op === "hotspot_read";
    const col = isHR ? C.teal : C.ink;
    rows.push([
      { text: SC_NAME[r.id], options: { bold: true, align: "left" } }, ctr(f0(r.bound)), ctr(f0(o.mean)),
      ctr(x2(o.overBound), { color: o.overBound >= 1.5 ? C.red : C.ink }), ctr(f0(c.mean), { bold: isHR, color: col }),
      ctr(x2(c.overBound), { bold: isHR, color: col }),
      ctr(`${pp(c.vo.mean_pct)} (${c.vo.n})`, { bold: isHR, color: col }), ctr(selRange(r.id)), ctr(pp(c.vs.mean_pct)),
    ]);
  });
  table(s, rows, 0.45, 1.06, 9.1, [1.75, 0.7, 0.8, 0.85, 0.85, 0.95, 1.05, 1.15, 1.0], { size: 9, rowH: 0.27, margin: 0.03 });
  banner(s, `读：HR1–HR3 对 off ${pp(SELV.HR1.vo.mean_pct, 0)} / ${pp(SELV.HR2.vo.mean_pct, 0)} / ${pp(SELV.HR3.vo.mean_pct, 0)}，逐种子同向（最差种子 ${pp(Math.max(...HR3S.map((sc) => SELV[sc].vo.worst_pct)), 0)}）；重度 incast 受 HA 限制，只能到下限，不能更低。`, 3.62, 0.42, { size: 10 });
  card(s, 0.45, 4.1, 4.5, 0.78, C.amber, null, [
    ["写：", `写窗口为 0，UW、HW1–HW3 与 srcfc 逐位相同（${W_IDENT_SRC ? "已核对" : "—"}）；srcfc 对 UW ${pp(VC("UW", "srcfc").vo.mean_pct)}（n=${VC("UW", "srcfc").n}，噪声量级）`],
  ], { size: 9.5, para: 0 });
  card(s, 5.05, 4.1, 4.5, 0.78, C.navy, null, [
    ["均匀读：", `对 off ${pp(SELV.UR.vo.mean_pct)}（最差种子 ${pp(SELV.UR.vo.worst_pct)}），在约 ±8% 噪声内，不能判定快慢`],
  ], { size: 9.5, para: 0 });
  notes(s, "【备注：本页被移出的细节】",
    `逐种子对 off 的变化：${V4.scene_order.map((sc) => `${sc} ${Object.entries(SELV[sc].vo.per_seed_pct).map(([k, v]) => `s${k} ${pp(v)}`).join(" / ")}`).join("；")}。`,
    `一致性检查：${SEL} 的读结果与 ${ALT} 逐位相同（${HR_IDENT ? "HR1–HR3 全部种子" : "—"}），说明窗口开启后 srcfc 对读无贡献；${ALT} 在 UW / HW 上与 off 逐位相同（${DW_IDENT_OFF ? "已核对" : "—"}）。`,
    `HW3 的 ÷ 下限 ${x2(SELV.HW3.overBound)}（略低于 1，下限用名义 HA 带宽 134 B/ns，原因未单独查明）。写场景下限 ${f0(SCENE_BY_ID.HW2.bound)} ns 处 off 已是 ${x2(VC("HW2", "off").overBound)} 倍，没有改进空间。`);
}

// ---------------------------------------------------------------- 14 chosen scheme: window size, area and size of change
{
  const s = base("chW", "③ 所选方案", `窗口取 W=12：与 W=8 同面积、均匀读更稳；W=16 多花面积无收益`,
    `来源：v4.json；面积代理 = 1 + 状态位 / 10⁵（data_v3.json area_detail 公式，第 ${PG.cands} 页）；均匀读 = 对 off 均值 / 最差种子（n=${VC("UR", SEL).vo.n}）`,
    `HR 的差在种子噪声内（W 间差 ≤ ${(Math.max(...HR3S.map((sc) => Math.max(...WK.map((k) => VC(sc, k).vo.mean_pct)) - Math.min(...WK.map((k) => VC(sc, k).vo.mean_pct)))) ).toFixed(1)} pp）；未做 W<8 的 6 top die 扫描（第 ${PG.limits2} 页）`);
  const hdr = ["配置", "级别", "面积", "对 srcfc 增量", "HR1", "HR2", "HR3", "均匀读 均值 / 最差种子", "对 srcfc 最大退化"];
  const rows = [hdr];
  WK.concat([ALT]).forEach((k) => {
    const sel = k === SEL, hl = sel ? { fill: { color: C.tealLight } } : {};
    const wst = worstScVsSrc(k);
    rows.push([
      { text: sel ? `${k} ★` : k, options: Object.assign({ bold: true, align: "left", color: sel ? C.teal : C.ink }, hl) },
      ctr(LVL[k], hl), ctr(fmtA(AREA[k], 4), hl), ctr(`${AREA[k] - AREA.srcfc >= 0 ? "+" : MINUS}${Math.abs(AREA[k] - AREA.srcfc).toFixed(4)}`, hl),
      ...HR3S.map((sc) => ctr(`${pp(VC(sc, k).vo.mean_pct)}`, hl)),
      ctr(`${pp(VC("UR", k).vo.mean_pct)} / ${pp(VC("UR", k).vo.worst_pct)}`, hl),
      ctr(`${wst.sc} ${pp(wst.v)}`, hl),
    ]);
  });
  table(s, rows, 0.45, 1.06, 9.1, [1.2, 0.55, 0.75, 1.05, 0.75, 0.75, 0.75, 1.9, 1.4], { size: 9.5, rowH: [0.34, 0.3, 0.3, 0.3, 0.3], margin: 0.03 });
  card(s, 0.45, 2.75, 4.45, 2.1, C.teal, "为什么是 W=12", [
    ["W=8 与 12：", `都是 4 位计数器，面积同为 ${fmtA(AREA.srcfc_w12, 4)}；均匀读 W=12 更稳（${pp(VC("UR", "srcfc_w12").vo.mean_pct)} / 最差 ${pp(VC("UR", "srcfc_w12").vo.worst_pct)}，W=8 为 ${pp(VC("UR", "srcfc_w8").vo.mean_pct)} / ${pp(VC("UR", "srcfc_w8").vo.worst_pct)}）`],
    ["W=16：", `需 5 位，面积 +${(AREA.srcfc_w16 - AREA.srcfc_w12).toFixed(4)}，hotspot 读无可分辨的增益`],
  ], { size: 10, para: 4, titleGap: 0.3, titleSize: 11 });
  card(s, 5.05, 2.75, 4.5, 2.1, C.amber, `备选 ${ALT}（不选的理由与适用）`, [
    ["性能：", `读与 ${SEL} 逐位相同，写 = off`],
    ["面积：", `${fmtA(AREA[ALT], 4)}，比 ${SEL} 低 ${(AREA[SEL] - AREA[ALT]).toFixed(4)}`],
    ["为什么没选：", "它替换 srcfc（L2），改动量大于在 srcfc 上加计数器（L1）；若不再需要 srcfc，它是更省面积的选择"],
  ], { size: 10, para: 3, titleGap: 0.3, titleSize: 11 });
  notes(s, "【备注：本页被移出的细节】",
    `面积位数：窗口逻辑 ${dwArea(8).bits} 位（W=8，4 位）、${dwArea(12).bits} 位（W=12，4 位）、${dwArea(16).bits} 位（W=16，5 位）；srcfc ${SRC_BITS} 位；面积上限 1.3 是本研究的筛选判据，不是硬件值；以上沿用 12 die 的 AIC=120 常数。`,
    `与 srcfc 比的最大退化（逐场景均值）：${WK.concat([ALT]).map((k) => `${k} ${worstScVsSrc(k).sc} ${pp(worstScVsSrc(k).v)}`).join("；")}；均在约 ±8% 噪声内或为 ${ALT} 的写（对 off 逐位相同、对 srcfc 为正差是 srcfc 自身的写代价）。`,
    "srcfc 速率重调（rate 64 / 120，默认 112）与窗口组合未单独跑；srcfc 一方对读无贡献（窗口开启后读结果与 dstwin12 逐位相同），故窗口大小的选择不依赖 srcfc 参数。");
}

// ---------------------------------------------------------------- 15 chosen scheme: 12-die cross-check
{
  const ccRow = (sc, label) => {
    const v = CC[sc].schemes, cell = (k) => v[k] && v[k].n ? v[k] : null;
    const o = cell("off"), sf = cell("srcfc"), d = cell("dstwin12");
    return [{ text: label, options: { bold: true, align: "left" } }, ctr(f0(CC[sc].bound_ns)),
      ctr(o ? `${f0(o.mean)} (${o.n})` : "—"), ctr(o ? x2(o.mean_over_bound) : "—"),
      ctr(sf ? pp(sf.vs_off_mean_pct) : "—"),
      ctr(d ? `${pp(d.vs_off_mean_pct)} (${d.n})` : "—", { bold: !!d && Math.abs(d.vs_off_mean_pct) > 5, color: d && d.vs_off_mean_pct < -5 ? C.teal : C.ink }),
      ctr(d ? x2(d.mean_over_bound) : "—")];
  };
  const s = base("chX", "③ 所选方案", `12 die 交叉核对：读窗口使 hotspot 读 ${pp(CC.HR.schemes.dstwin12.vs_off_mean_pct, 0)}，与 6 top die 同向同量级`,
    "来源：robust_v3.json（12 top + 2 bottom，v3 构建，n=3–6；v4.json crosscheck_12die）；与第 " + PG.chRes + " 页的 6 top die 表分开，不混用绝对数",
    `12 die 没有 srcfc + 窗口的运行；读窗口效果取自 off 基础上的 ${ALT}（6 top die 上与 ${SEL} 的读结果逐位相同）；均匀读噪声见第 ${PG.limits} 页`);
  table(s, [["场景（12 die）", "下限 ns", "off ns（n）", "off ÷ 下限", "srcfc 对 off", `${ALT} 对 off（n）`, `${ALT} ÷ 下限`],
    ccRow("UR", "均匀读"), ccRow("UW", "均匀写"), ccRow("HR", "hotspot 读 f=0.5, N=6"), ccRow("HW", "hotspot 写 f=0.5, N=6")],
  0.45, 1.06, 9.1, [2.1, 0.8, 1.35, 1.0, 1.2, 1.5, 1.15], { size: 9.5, rowH: 0.3, margin: 0.03 });
  card(s, 0.45, 2.75, 4.45, 2.05, C.teal, "核对结论", [
    ["同向：", `hotspot 读 12 die ${pp(CC.HR.schemes.dstwin12.vs_off_mean_pct, 1)}（n=${CC.HR.schemes.dstwin12.n}），6 top die HR2 ${pp(SELV.HR2.vo.mean_pct, 1)}；都到下限的 ${x2(CC.HR.schemes.dstwin12.mean_over_bound)} / ${x2(SELV.HR2.overBound)}`],
    ["srcfc：", `12 die hotspot 读 ${pp(CC.HR.schemes.srcfc.vs_off_mean_pct, 1)}，6 top die HR2 ${pp(VC("HR2", "srcfc").vo.mean_pct, 1)}；两边都没有稳定收益`],
  ], { size: 10, para: 4, titleGap: 0.3, titleSize: 11 });
  card(s, 5.05, 2.75, 4.5, 2.05, C.amber, "两套数不能混用", [
    ["6 top die = 12 die 的 bottom 0 一半：", "两半互不干扰，12 die 的 makespan 是两半的最大值，所以 6 top die ≤ 12 die，差 0–19%"],
    ["用途：", "6 top die 做方案比较（快 2.3–3.2 倍），12 die 只做方向核对"],
  ], { size: 10, para: 4, titleGap: 0.3, titleSize: 11 });
  notes(s, "【备注：本页被移出的细节】",
    "12 die 数据来自 robust_v3.json（v3 构建；均匀读 / 写 n=6，hotspot n=3）；12 die 的均匀读存在运行间波动，原因未查明（第 " + PG.limits + " 页）。",
    "6 top die = 1 bottom（bottom 0）+ 6 top：48 条链路、96 个 HA、60 个核、11,796,480 B；ns 级下限与 12 die 相同（每个 bottom 的负载一致）。6 top die 的 UR 重复运行逐位相同。",
    `12 die 的 ${ALT} 对 hotspot 写、均匀写没有运行（写窗口 0，等同 off）。`);
}

// ---------------------------------------------------------------- few-core impact of the selected scheme
{
  const w12Rate = 12 * 512 / RTT0;
  const s = base("fewImp", "④ 少核与自适应窗口", `少核影响：单核读单个 HA 时，${SEL} 慢 ${pctAbs(FVO("F2", SEL).mean_pct / 100)}（W=12 小于带宽时延积）`,
    "来源：v5.json（make_v5.py；out/noc_v5_few、noc_v5_scrw）；速率 = 字节 ÷ makespan；对 off 为同种子配对，括号 = 最差种子",
    `少核每格 n=2 个种子；HBM 延迟建模为 0，所以 ${RTT0.toFixed(1)} ns 是空载 RTT 的下界；静态 W 的筛选只有单种子（第 ${PG.adRes} 页）`);
  const verdict = (v) => (v > 2 ? "变慢" : v < -2 ? "变快" : "持平");
  const rows = [["场景（60 核中只有这些核发请求）", "off B/ns", "srcfc B/ns", `${SEL} B/ns`, `${SEL} 对 off（最差种子）`, "判断"]];
  FEW_IDS.forEach((sc) => {
    const v = FVO(sc, SEL).mean_pct;
    rows.push([{ text: FEW_NAME[sc], options: { bold: true, align: "left" } }, ctr(num(FV(sc, "off").gbps, 1)), ctr(num(FV(sc, "srcfc").gbps, 1)),
      ctr(num(FV(sc, SEL).gbps, 1)), fewCell(sc, SEL, { bold: v > 2, color: v > 2 ? C.red : v < -2 ? C.teal : C.ink }),
      ctr(verdict(v), { bold: v > 2, color: v > 2 ? C.red : v < -2 ? C.teal : C.ink })]);
  });
  table(s, rows, 0.45, 1.04, 9.1, [2.75, 0.9, 0.95, 1.1, 2.4, 1.0], { size: 9.5, rowH: 0.27, margin: 0.03 });
  const w24 = V5.screen.W24.scenes, w32 = V5.screen.W32.scenes;
  card(s, 0.45, 3.06, 4.45, 1.38, C.red, "为什么单核会变慢", [
    ["一条链路上的速率 ≤ W × 512 B ÷ RTT：", `空载 RTT ${RTT0.toFixed(1)} ns，W=12 → ${w12Rate.toFixed(0)} B/ns（实测 ${FV("F2", SEL).gbps.toFixed(1)}），链路 ${LINK_BPN} B/ns`],
    ["吃满一条链路至少要 W ≥ " + BDP_W + "：", "W=12 对单核读单个 HA 太小；多核时总在途够，不受影响"],
  ], { size: 9.5, para: 2, titleGap: 0.27, titleSize: 11 });
  card(s, 5.05, 3.06, 4.5, 1.38, C.amber, "静态 W 调不出两全", [
    ["W 取大：", `W=24 / 32 修好 F2（${pp(w24.F2.mean_pct)} / ${pp(w32.F2.mean_pct)}），但 F5 的保护消失（${pp(w24.F5.mean_pct)} / ${pp(w32.F5.mean_pct)}，W=12 为 ${pp(FVO("F5", SEL).mean_pct)}）`],
    ["W 取小：", "保护 10 核同时读，但单核读单个 HA 吃不满链路；W=16 的 F2 仍 " + pp(V5.screen.W16.scenes.F2.mean_pct)],
  ], { size: 9.5, para: 2, titleGap: 0.27, titleSize: 11 });
  banner(s, `结论：${SEL} 对少核有影响（F2 ${pp(FVO("F2", SEL).mean_pct, 0)}，F1 ${pp(FVO("F1", SEL).mean_pct, 0)}，最差 ${pp(FVO("F1", SEL).worst_pct, 0)}）；窗口要随链路是否排队而变（第 ${PG.adMech} 页）`, 4.50, 0.38, { size: 10 });
  notes(s, "【备注：本页被移出的细节】",
    `速率：F2 单核读 1 个 HA（hotspot_frac 1，f100n1），${FV("F2", "off").gbps.toFixed(1)} → ${FV("F2", SEL).gbps.toFixed(1)} B/ns（${SEL}），off 受限于链路 ${LINK_BPN} B/ns 与 HA 134 B/ns 中较小的链路（实测 ${FV("F2", "off").gbps.toFixed(1)}，含启动与尾部）。理论：W × 512 / RTT = 12 × 512 / ${RTT0.toFixed(1)} = ${w12Rate.toFixed(1)} B/ns；吃满 ${LINK_BPN} B/ns 需 W ≥ ${(LINK_BPN * RTT0 / 512).toFixed(1)}（取整 ${BDP_W}）。`,
    `空载 RTT ${RTT0.toFixed(3)} ns 由单核单读取实测（out/noc_v5_rtt，HBM 延迟建模为 0；真实 HBM 延迟会让 RTT 更大，所需 W 也更大，也就是 W=12 的少核损失会比这里更大）。`,
    `活跃核数由 --active-cores 选择（soc_main / run_soc.py；其余核配额为 0，已核对不开该参数时 summary 与原版逐字节相同）。F1 在两个种子上 ${SEL} 为 ${pp(FVO("F1", SEL).per_seed_pct["0"])} / ${pp(FVO("F1", SEL).per_seed_pct["1"])}：种子间差异来自端口队头阻塞（发射顺序）。`,
    `${V5.few_scenes.F3.desc}；${V5.few_scenes.F4.desc}；${V5.few_scenes.F5.desc}；F2w 写窗口为 0，与 srcfc 逐位相同。F3 / F4 / F5 已有多核同时在途，窗口按设计起保护作用（F4 ${pp(FVO("F4", SEL).mean_pct)}、F5 ${pp(FVO("F5", SEL).mean_pct)}）。`,
    `静态 W 筛选（单种子，v5.json screen）：W=16 F1 ${pp(V5.screen.W16.scenes.F1.mean_pct)} / F2 ${pp(V5.screen.W16.scenes.F2.mean_pct)} / F5 ${pp(V5.screen.W16.scenes.F5.mean_pct)}；W=24 ${pp(w24.F1.mean_pct)} / ${pp(w24.F2.mean_pct)} / ${pp(w24.F5.mean_pct)}；W=32 ${pp(w32.F1.mean_pct)} / ${pp(w32.F2.mean_pct)} / ${pp(w32.F5.mean_pct)}。`);
}

// ---------------------------------------------------------------- adaptive window: principle and flow
{
  const cfg = V5.alw_conf[AD];
  const s = base("adMech", "④ 少核与自适应窗口", `自适应窗口 ${AD}：每核每链路一个窗口 W_L，按探针读的 RTT 增减`,
    "来源：TrafficGen.h alw_read_done / issue（rtt 模式）与 dst_win_lookahead；配置 = collapse_batch.py 第 8 字段，见 v5.json alw_conf",
    `写窗口为 0、srcfc 不改；探针与前瞻的位宽见第 ${PG.adUarch} 页，结果见第 ${PG.adRes} 页；RTT 阈值等参数是筛选所得，没有 RTL`);
  card(s, 0.45, 1.02, 2.98, 1.0, C.red, "为什么要自适应",
    `静态 W 对单核太小、对 10 核又不能放大（第 ${PG.fewImp} 页）。让窗口看链路：没排队就放大，排队了才收小。`,
    { size: 10, titleGap: 0.24, titleSize: 12 });
  card(s, 3.53, 1.02, 2.98, 1.0, C.teal, "怎么知道排队",
    `每个（核，链路）同一时刻只放 1 笔“探针读”。探针 RTT > ${cfg.rtt_ns} ns（空载 ${RTT0.toFixed(0)} ns 的 ${(cfg.rtt_ns / RTT0).toFixed(1)} 倍）就当作排队。`,
    { size: 10, titleGap: 0.24, titleSize: 12 });
  card(s, 6.61, 1.02, 2.94, 1.0, C.purple, "怎么调",
    `排队：W ← W − W/${1 << cfg.md_shift}，两次砍窗至少隔 100 ns。不排队：W ← W + max(1, W/${1 << cfg.ai_shift})。W 限在 [4, ${cfg.wmax}]，初值 ${cfg.winit}。`,
    { size: 10, titleGap: 0.24, titleSize: 12 });
  text(s, "探针路径（每条链路各自一份，读数据返回时触发）", 0.45, 2.08, 9.1, 0.22, { fontSize: 12, bold: true, color: C.navy });
  box(s, 0.45, 2.34, 1.85, 0.56, "① 该链路无探针在途时，\n下一笔读标为探针", C.navyLight, C.navy, { size: 10 });
  arrow(s, 2.30, 2.62, 2.46, 2.62, C.navy);
  box(s, 2.46, 2.34, 1.70, 0.56, "② 探针数据返回\n量 RTT（起点−终点）", C.navyLight, C.navy, { size: 10 });
  arrow(s, 4.16, 2.62, 4.32, 2.62, C.navy);
  box(s, 4.32, 2.34, 1.30, 0.56, `③ RTT >\n${cfg.rtt_ns} ns ?`, C.amberLight, "9A6A1F", { size: 10.5 });
  arrow(s, 5.62, 2.62, 5.78, 2.62, C.red);
  box(s, 5.78, 2.34, 1.75, 0.56, "是，且距上次砍窗\n≥ 100 ns：砍窗", C.redLight, C.red, { size: 10 });
  arrow(s, 4.97, 2.90, 4.97, 3.02, C.teal);
  box(s, 4.12, 3.02, 1.70, 0.38, "否：加窗", C.tealLight, C.teal, { size: 10.5 });
  text(s, "发射路径（沿用第 " + PG.chMech + " 页，只把固定 W 换成 W_L）", 0.45, 3.10, 3.6, 0.40, { fontSize: 10.5, bold: true, color: C.navy });
  box(s, 0.45, 3.56, 1.75, 0.56, "④ 取队头读，\n查目的链路 L", C.navyLight, C.navy, { size: 10.5 });
  arrow(s, 2.20, 3.84, 2.36, 3.84, C.navy);
  box(s, 2.36, 3.56, 1.60, 0.56, "⑤ 在途计数\n< W_L ?", C.amberLight, "9A6A1F", { size: 10.5 });
  arrow(s, 3.96, 3.84, 4.12, 3.84, C.teal);
  box(s, 4.12, 3.56, 1.70, 0.56, "是：发 REQ\n计数 +1", C.tealLight, C.teal, { size: 10.5 });
  arrow(s, 3.16, 4.12, 3.16, 4.22, C.red);
  box(s, 0.45, 4.22, 5.37, 0.46, `否：在队头起前 ${cfg.lookahead} 项里找链路有空的先发（前瞻）；找不到才等`, C.redLight, C.red, { size: 10 });
  card(s, 6.0, 3.10, 3.55, 1.58, C.navy, "与固定窗口的差别", [
    ["窗口：", `固定 W=12 → 每链路 W_L（初值 ${cfg.winit}）`],
    ["前瞻：", `队头被堵时跳过它，避免一个堵住的链路拖住整个端口`],
    ["不变：", "写、srcfc、链路映射"],
  ], { size: 9.5, para: 2, titleGap: 0.27, titleSize: 11 });
  notes(s, "【备注：代码对应与参数】",
    `配置（collapse_batch.py 第 8 字段）：sig=rtt, rtt_ns=${cfg.rtt_ns}, md_shift=${cfg.md_shift}, ai_shift=${cfg.ai_shift}, winit=${cfg.winit}, wmax=${cfg.wmax}（wmin 默认 4）, lookahead=${cfg.lookahead}，cut_gap 默认 500 tick（0.2 ns）= 100 ns。`,
    "探针（alw_read_done，TrafficGen.h 约 491–540 行；发射侧约 870 行）：alw_probe_valid[L] 为 0 时，下一笔读记 alw_probe_id[L] / alw_probe_t0[L]；该读数据返回时，若不是探针直接返回；是探针则 RTT = 现在 − t0。",
    "RTT > rtt_ns 视为拥塞：若距上次砍窗 ≥ cut_gap（或还未砍过）则 W −= W >> md_shift（不小于 wmin）；否则丢弃这次拥塞样本。不拥塞：W += max(ai, W >> ai_shift)，不超过 wmax。",
    "探针每个 RTT 只取 1 个样本，且可能被自己核的排队抬高：这是单核均匀读（F1）残留损失的来源之一。前瞻（dst_win_lookahead=16，dst_win_port=1）减少了端口队头阻塞；初值 16 减少了启动时的爬升时间。",
    `前瞻：每个端口只扫描核内待发目标序列的前 16 项（序列与前瞻深度无关，同一随机种子生成），第一个链路有空位的先发。`);
}

// ---------------------------------------------------------------- adaptive window: microarchitecture
{
  const cfg = V5.alw_conf[AD], B = AD_BITS;
  const s = base("adUarch", "④ 少核与自适应窗口", `微架构：每个核 8 条链路各一套窗口状态 + 探针 + 前瞻（面积代理 ${fmtA(B.proxy, 2)}）`,
    "来源：TrafficGen.h Core（alw_w / alw_last_cut / alw_probe_*）；位宽按 W ≤ 64、阈值 400 ns ÷ 0.2 ns tick、cut_gap 500 tick 推断，没有 RTL",
    `面积代理 = 1 + 位数 / 10⁵，不是综合面积；${SEL} 为 ${fmtA(AREA[SEL], 4)}；${(B.proxy).toFixed(2)} 超过本研究的 1.3 判据（第 ${PG.adRes} 页）`);
  text(s, "一个核里的块（8 条链路各一套）", 0.45, 1.02, 4.9, 0.22, { fontSize: 12, bold: true, color: C.navy });
  box(s, 0.45, 1.28, 1.20, 0.50, "目的 HA →\n链路 L（静态表）", C.navyLight, C.navy, { size: 9.5 });
  arrow(s, 1.65, 1.53, 1.80, 1.53);
  box(s, 1.80, 1.28, 1.55, 0.50, `W_L ×8（${B.wb} bit）\n在途计数 ×8`, C.tealLight, C.teal, { size: 10 });
  arrow(s, 3.35, 1.53, 3.50, 1.53);
  box(s, 3.50, 1.28, 1.40, 0.50, `比较器 ×8\n计数 < W_L`, C.amberLight, "9A6A1F", { size: 10 });
  box(s, 0.45, 1.92, 2.10, 0.62, `探针 ×8\n有效 1 + 标识 8 + 起始 ${B.tsRtt} bit`, C.purpleLight, C.purple, { size: 9.5 });
  arrow(s, 2.55, 2.23, 2.70, 2.23, C.purple);
  box(s, 2.70, 1.92, 2.20, 0.62, `RTT 比较（${B.tsRtt} bit）\n砍窗间隔 ${B.tsCut} bit + 有效`, C.purpleLight, C.purple, { size: 9.5 });
  text(s, "探针返回：量 RTT → 加窗 / 砍窗，写回 W_L。发射：在途计数 < W_L 才发。", 0.45, 2.60, 4.45, 0.36, { fontSize: 10 });
  box(s, 0.45, 3.02, 4.45, 0.52, `前瞻队列：2 个端口 × ${cfg.lookahead} 项 × ${bitLen(95)} bit（HA 编号）\n每拍扫描各项目的链路是否有空位`, C.redLight, C.red, { size: 10 });
  box(s, 0.45, 3.64, 4.45, 0.40, `srcfc：令牌 + 额度 + 权重 ${B.src} bit / 核（不变）`, C.purpleLight, C.purple, { size: 10 });
  text(s, "时间戳可用全核共享的自由计数器（各链路只存起始值）；推断，没有 RTL。", 0.45, 4.10, 4.45, 0.40, { fontSize: 9.5, color: C.gray });
  const cell = (t) => ({ text: String(t), options: { align: "left" } });
  table(s, [
    ["状态（每核）", "bit", "120 核"],
    [cell(`每链路：W_L ${B.wb} + 在途 ${B.wb} + 探针 1+8 + 起始 ${B.tsRtt} + 砍窗 ${B.tsCut}+1`), ctr(B.perLink), ctr("—")],
    [cell("× 8 条链路"), ctr(B.links), ctr(f0(B.links * 120))],
    [cell(`在途 < W_L 比较器 ×8（${B.wb} bit）`), ctr(B.cmpIn), ctr(f0(B.cmpIn * 120))],
    [cell(`共享比较 / 加减 / 钳位`), ctr(B.shared), ctr(f0(B.shared * 120))],
    [cell("前瞻队列"), ctr(B.look), ctr(f0(B.look * 120))],
    [cell("srcfc（不变）"), ctr(B.src), ctr(f0(B.src * 120))],
    [{ text: "合计", options: { bold: true, align: "left" } }, ctr(B.per, { bold: true }), ctr(f0(B.total), { bold: true })],
    [cell("面积代理"), ctr("—"), ctr(fmtA(B.proxy, 3), { bold: true, color: C.red })],
  ], 5.05, 1.06, 4.5, [2.85, 0.55, 1.10], { size: 9, rowH: 0.27, margin: 0.025 });
  text(s, `对比：srcfc ${fmtA(AREA.srcfc, 4)}；${SEL} ${fmtA(AREA[SEL], 4)}；本研究判据 1.3。可压缩方向（均未仿真，性能影响未知）：共享时间戳、探针标识缩到几 bit、前瞻缩短。16 项扫描的比较逻辑未计入。`,
    5.05, 3.58, 4.5, 1.0, { fontSize: 10 });
  notes(s, "【备注：位宽来源】",
    `每链路 ${B.perLink} bit = W_L ${B.wb}（W ≤ ${cfg.wmax}）+ 在途计数 ${B.wb} + 探针有效 1 + 探针标识 8（推断：事务号低位）+ 探针起始时间 ${B.tsRtt}（${cfg.rtt_ns} ns ÷ 0.2 ns = ${Math.round(cfg.rtt_ns / 0.2)} tick）+ 上次砍窗时间 ${B.tsCut}（cut_gap 500 tick）+ 有效 1。`,
    `共享部分 ${B.shared} bit-等效 = RTT 比较 ${B.tsRtt} + 间隔比较 ${B.tsCut} + 加 / 减 / 钳位 3×${B.wb}；前瞻 = 2 × ${cfg.lookahead} × ${bitLen(95)}（96 个 HA 的编号）。合计 ${B.per} bit / 核 × 120 核 = ${f0(B.total)} bit → 面积代理 1 + ${f0(B.total)} / 10⁵ = ${B.proxy.toFixed(4)}。`,
    `与 ${SEL}（${fmtA(AREA[SEL], 4)}）相比，固定窗口的 18 × ${bitLen(12)} bit 被 W_L 取代（不再计入）。bit 数是代理，不是触发器 / 面积实测；比较器、选择器、前瞻扫描的组合逻辑只粗略按位宽计，没有综合。`,
    "硬件上探针返回和发射可能同拍，W_L 更新与比较需要仲裁（推断）。单个（核，链路）只有 1 笔探针，状态相互独立，可按链路并行。");
}

// ---------------------------------------------------------------- adaptive window: results
{
  const cfgs = [SEL, "srcfc_aw", AD];
  const s = base("adRes", "④ 少核与自适应窗口", `${AD}：少核无损，hotspot 读收益与 ${SEL} 相同，8 场景不劣化于 srcfc`,
    "来源：v5.json（out/noc_v5_few、noc_v5_aw、noc_v5_aw22；srcfc_aw2 目录名带两个 2）；8 场景与 v4 同种子配对；括号 = 最差种子",
    `少核 n=2、8 场景 n=2–3 个种子；参数由筛选选出，与少核数据有重叠（第 ${PG.limits2} 页）；改进方案见第 ${PG.pswMech} 页`);
  const hdr = ["少核场景（对 off）", ...cfgs];
  const fr = [hdr];
  FEW_IDS.forEach((sc) => fr.push([{ text: FEW_NAME[sc], options: { bold: true, align: "left" } }, ...cfgs.map((k) => {
    const v = FVO(sc, k);
    return fewCell(sc, k, { bold: k === AD, color: v.worst_pct > 2 ? C.red : C.ink });
  })]));
  table(s, fr, 0.45, 1.04, 5.0, [1.55, 1.15, 1.15, 1.15], { size: 9, rowH: 0.26, margin: 0.015 });
  const ids8 = ["UR", "UW", "HR1", "HR2", "HR3", "HW1", "HW2", "HW3"];
  const SHORT8 = { UR: "UR 均匀读", UW: "UW 均匀写", HR1: "HR1 hotspot 读", HR2: "HR2 hotspot 读", HR3: "HR3 hotspot 读", HW1: "HW1 hotspot 写", HW2: "HW2 hotspot 写", HW3: "HW3 hotspot 写" };
  const er = [["8 场景（对 off）", SEL, AD, "aw2 对 srcfc"]];
  ids8.forEach((sc) => {
    const w = SELV[sc].vo.mean_pct, a = V5E(sc, AD);
    const isHR = sc.startsWith("HR");
    er.push([{ text: SHORT8[sc], options: { bold: true, align: "left" } }, ctr(pp(w), { color: isHR ? C.teal : C.ink }),
      ctr(`${pp(a.vs_off.mean_pct)}`, { bold: isHR, color: isHR ? C.teal : C.ink }), ctr(pp(a.vs_srcfc.mean_pct))]);
  });
  table(s, er, 5.6, 1.04, 3.95, [1.45, 0.8, 0.8, 0.9], { size: 9, rowH: 0.26, margin: 0.02 });
  const g = ADV.hr;
  card(s, 0.45, 3.52, 2.95, 1.00, C.teal, "少核无损", [
    ["", `F1 / F2 / F3 / F2w 最差 ${pp(Math.max(...["F1", "F2", "F3", "F2w"].map((sc) => FVO(sc, AD).worst_pct)))}（判据 ≤ +2%）；F4 ${pp(FVO("F4", AD).mean_pct)}`],
  ], { size: 9.5, para: 0, titleGap: 0.27, titleSize: 11 });
  card(s, 3.50, 3.52, 2.95, 1.00, C.teal, "保住 hotspot 读收益", [
    ["", `HR1 / HR2 / HR3 对 off ${g.map((r) => pp(r.ad, 0)).join(" / ")}，与 ${SEL} ${g.map((r) => pp(r.w12, 0)).join(" / ")} 相差 ≤ ${ADV.hrGap.toFixed(1)} 点`],
  ], { size: 9.5, para: 0, titleGap: 0.27, titleSize: 11 });
  card(s, 6.55, 3.52, 3.0, 1.00, C.teal, "8 场景不劣化", [
    ["", `对 srcfc 最差均值 ${pp(ADV.worstSrc)}（UR，噪声约 ±8%）；写场景与 srcfc 逐位相同`],
  ], { size: 9.5, para: 0, titleGap: 0.27, titleSize: 11 });
  banner(s, `代价：F5（同 die 10 核均匀读）${SEL} 的 ${pp(FVO("F5", SEL).mean_pct, 0)} 保护只剩 ${pp(FVO("F5", AD).mean_pct, 0)}（最差 ${pp(FVO("F5", AD).worst_pct, 0)}）；面积代理 ${fmtA(AD_BITS.proxy, 2)}，${SEL} 为 ${fmtA(AREA[SEL], 2)}`, 4.56, 0.34, { size: 10 });
  notes(s, "【备注：本页被移出的细节】",
    `三者对比：srcfc_aw = ${V5.few_cfg_desc.srcfc_aw}；${AD} = ${V5.few_cfg_desc[AD]}。srcfc_aw 在 F1 的最差种子 ${pp(FVO("F1", "srcfc_aw").worst_pct)}（探针噪声 + 端口队头阻塞），所以加前瞻与初值 16 得到 ${AD}。`,
    `少核逐种子对 off：${FEW_IDS.map((sc) => `${sc} ${Object.entries(FVO(sc, AD).per_seed_pct).map(([k, v]) => `s${k} ${pp(v)}`).join(" / ")}`).join("；")}。`,
    `8 场景：${AD} 对 off ${ids8.map((sc) => `${sc} ${pp(V5E(sc, AD).vs_off.mean_pct)}`).join("，")}；对 ${SEL} ${ids8.map((sc) => `${sc} ${pp(V5E(sc, AD).vs_srcfc_w12.mean_pct)}`).join("，")}（最差种子 HR3 ${pp(V5E("HR3", AD).vs_srcfc_w12.worst_pct)}）。`,
    `F5（同 die 10 核）：${SEL} ${pp(FVO("F5", SEL).per_seed_pct["0"])} / ${pp(FVO("F5", SEL).per_seed_pct["1"])}，${AD} ${pp(FVO("F5", AD).per_seed_pct["0"])} / ${pp(FVO("F5", AD).per_seed_pct["1"])}；初值 16 与前瞻使窗口在 10 核读时放得更开，这一局部保护基本消失（没有进入 8 场景，因此不影响 HR 结论）。`,
    `验收判据（本次设定，看数据前确定）：少核（F1–F4、F2w）最差种子 ≤ +2%；HR1–HR3 对 off 的收益与 ${SEL} 相差 ≤ 2 个百分点；8 场景对 srcfc 的均值 ≤ +5%；写场景逐位相同。构建时自检，未通过会中止。`,
    `选择：${SEL} 仍是 v4 规则（性能 → 面积 → 改动量）选出的基线。是否改用 ${AD} 取决于是否需要少核 / 单核读带宽：${SEL} 面积代理 ${fmtA(AREA[SEL], 4)}，少核读单个 HA 慢 ${pp(FVO("F2", SEL).mean_pct, 0)}；${AD} 面积代理 ${fmtA(AD_BITS.proxy, 4)}（超出 1.3 判据，压缩方向未仿真），少核无损。`);
}

// ---------------------------------------------------------------- private + shared window: principle and flow
{
  const mux = ALWS.configs.muxk24.scenes;
  const rttThr = PSC.k * PSC.epoch_ns;
  const cap = PSC.priv + PSC.pool;
  const s = base("pswMech", "④ 少核与自适应窗口", `新方案 ${PS}：私有窗口 + 共享池，用本地计数判定 incast`,
    "来源：TrafficGen.h link_ok / psw_epoch_update（psw）；12 die Mux 标记见 alw_screen.json；配置见 v5.json alw_conf",
    `参数由 4 轮筛选选出（第 ${PG.pswRes} 页）；没有 RTL`);
  card(s, 0.45, 1.02, 2.98, 1.08, C.red, "为什么不是 Mux 队列深度",
    `muxk24：hotspot 读 ${pp(mux.hotspot_read.vs_off_pct)}，均匀读 ${pp(mux.uniform_read.vs_off_pct)}。队列是环上绕圈的 flit，Mux FIFO 约 5 项。RTT 探针有效，面积 ${fmtA(AD_BITS.proxy, 2)}（第 ${PG.adUarch} 页）。`,
    { size: 10, titleGap: 0.24, titleSize: 11 });
  card(s, 3.53, 1.02, 2.98, 1.08, C.teal, "用哪些本地信息",
    `每链路在途数；每链路每个 epoch 的完成数；端口待发队列（${PSC.lookahead} 项前瞻）。都在核内，无需网络回传。`,
    { size: 10, titleGap: 0.24, titleSize: 11 });
  card(s, 6.61, 1.02, 2.94, 1.08, C.purple, "怎么调",
    `独占 P=${PSC.priv}；超出只借共享池 S=${PSC.pool}（须健康）。上限 ${cap} ≥ 打满一条链路所需的 ${BDP_W}。拥塞后停借，回到 ${PSC.priv}。`,
    { size: 10, titleGap: 0.24, titleSize: 11 });
  text(s, `每个 epoch（${PSC.epoch_ns} ns），每条链路`, 0.45, 2.16, 9.1, 0.22, { fontSize: 12, bold: true, color: C.navy });
  box(s, 0.45, 2.40, 2.55, 0.52, "① 统计本 epoch\n完成数 c", C.navyLight, C.navy, { size: 10 });
  arrow(s, 3.00, 2.66, 3.16, 2.66, C.navy);
  box(s, 3.16, 2.40, 2.70, 0.52, `② 在途 > ${PSC.k}×c ?\n即 RTT > ${rttThr} ns`, C.amberLight, "9A6A1F", { size: 10 });
  arrow(s, 5.86, 2.66, 6.02, 2.66, C.navy);
  box(s, 6.02, 2.40, 3.53, 0.52, `③ 连续 ${PSC.hyst} 个 epoch 超标\n才标拥塞，然后 c 清零`, C.redLight, C.red, { size: 10 });
  text(s, "发射路径（读；写窗口仍为 0）", 0.45, 3.00, 5.1, 0.22, { fontSize: 12, bold: true, color: C.navy });
  box(s, 0.45, 3.24, 1.70, 0.50, "④ 队头读，\n查目的链路 L", C.navyLight, C.navy, { size: 10 });
  arrow(s, 2.15, 3.49, 2.31, 3.49, C.navy);
  box(s, 2.31, 3.24, 1.45, 0.50, "⑤ 在途 < P ?", C.amberLight, "9A6A1F", { size: 10.5 });
  arrow(s, 3.76, 3.49, 3.92, 3.49, C.teal);
  box(s, 3.92, 3.24, 1.55, 0.50, "是：发出\n在途 +1", C.tealLight, C.teal, { size: 10 });
  box(s, 0.45, 3.82, 5.02, 0.40, `否：池有余且 L 不拥塞 → 借 1 个并发再发；否则在前 ${PSC.lookahead} 项里找能发的`, C.redLight, C.red, { size: 10 });
  box(s, 0.45, 4.28, 5.02, 0.40, "返回（最后一拍）：在途 −1，c +1；若这笔是借来的，池 −1", C.purpleLight, C.purple, { size: 10 });
  card(s, 5.62, 3.00, 3.93, 1.68, C.navy, "参数", [
    ["窗口：", `P=${PSC.priv}，S=${PSC.pool}，最多 ${cap}`],
    ["判定：", `${PSC.epoch_ns} ns，k=${PSC.k}，RTT ${rttThr} ns`],
    ["迟滞 / 前瞻：", `${PSC.hyst} 个 epoch，前瞻 ${PSC.lookahead}`],
    ["不变：", "写窗口 0，srcfc 不改"],
  ], { size: 10, para: 3, titleGap: 0.28, titleSize: 12 });
  notes(s, "【备注：代码对应与参数】",
    `配置（collapse_batch.py 第 8 字段，第 6 字段为前瞻）：sig=psw+priv=${PSC.priv}+pool=${PSC.pool}+epoch_ns=${PSC.epoch_ns}+k=${PSC.k}+hyst=${PSC.hyst}，lookahead=${PSC.lookahead}。halve=${PSC.halve}，selfc=${PSC.selfc}，kshift=${PSC.kshift}。`,
    "准入（TrafficGen.h link_ok，alw_sig==3）：在途 < P，或者（池占用 < S 且该链路未拥塞）。池占用在仿真里由 psw_pool_used 现算：各链路 max(0, 在途−P) 之和；硬件用计数器等价（P 固定、不减半时，在已满 P 的链路上发出则 +1，该读返回则 −1）。",
    "epoch（psw_epoch_update，tick 末、发射前）：c 为本 epoch 内该链路读的最后一拍返回数（完成时 ++psw_c）。在途 > k×c 视为超标，等价于估计 RTT > k×epoch（Little 定律）。连续 hyst 个 epoch 超标才把拥塞置 1，否则清零；然后 c 清零。",
    `迟滞：启动的第一个 epoch 完成数很少，hyst=1 会把空载误判成拥塞。筛选里 hyst 1 的 F2（单核读单个 HA）为 ${pp(V5.screen.U4.scenes.F2.mean_pct)}（U4）/ ${pp(V5.screen.R4.scenes.F2.mean_pct)}（R4）。`,
    `不用“本核完成数够多就关掉窗口”（T1，selfc + hyst）：均匀读 ${pp(V5.screen.T1.scenes.UR.mean_pct)}。启动时每核都看到空网络，完成数低，这条规则会在该限流的时候放开，或在不该限的时候误关。`,
    `12 die 筛选 muxk24（alw_screen.json）：hotspot 读对 off ${pp(mux.hotspot_read.vs_off_pct)}，均匀读 ${pp(mux.uniform_read.vs_off_pct)}。Mux FIFO 约 5 项，bufferless 环上绕圈的 flit 不在 FIFO 里。`);
}

// ---------------------------------------------------------------- private + shared window: microarchitecture
{
  const B = PS_BITS;
  const s = base("pswUarch", "④ 少核与自适应窗口",
    `微架构：每链路 ${B.perLink} bit 状态 + 共享池计数 + ${PSC.lookahead} 项前瞻（面积代理 ${fmtA(B.proxy, 2)}）`,
    "来源：TrafficGen.h Core（link_inflight / psw_c / psw_over_run / psw_cong）与 dst_win_lookahead；位宽按准入上限与 epoch 推断，没有 RTL",
    "面积代理 = 1 + 位数 / 10⁵，不是综合面积；位宽是推断，没有 RTL");
  text(s, "一个核里的块（8 条链路各一套）", 0.42, 1.02, 4.55, 0.22, { fontSize: 12, bold: true, color: C.navy });
  box(s, 0.42, 1.28, 1.40, 0.50, "目的 HA →\n链路 L（静态表）", C.navyLight, C.navy, { size: 10 });
  arrow(s, 1.82, 1.53, 1.96, 1.53);
  box(s, 1.96, 1.28, 3.00, 0.50, `在途 ${B.ib}b｜完成 ${B.cb}b\n超标 ${B.over}b｜拥塞 ${B.cong}b    ×8`, C.tealLight, C.teal, { size: 10 });
  box(s, 0.42, 1.90, 2.20, 0.50, `比较器 ×8\n在途 < P（${B.ib} bit）`, C.amberLight, "9A6A1F", { size: 10 });
  box(s, 2.76, 1.90, 2.20, 0.50, `共享池计数 ${B.poolCnt}b\n再比池 < S`, C.tealLight, C.teal, { size: 10 });
  box(s, 0.42, 2.52, 4.54, 0.52, `epoch 计时 ${B.epoch}b（${PSC.epoch_ns} ns ÷ 0.2 ns，可全片一份）\nLittle 比较：在途 vs ${PSC.k}×c（移位，${B.little}b）`, C.purpleLight, C.purple, { size: 10 });
  box(s, 0.42, 3.16, 4.54, 0.46, `前瞻队列：2 端口 × ${PSC.lookahead} 项 × ${bitLen(95)}b（HA 编号）`, C.redLight, C.red, { size: 10 });
  box(s, 0.42, 3.72, 4.54, 0.40, `srcfc：令牌 + 额度 + 权重 ${B.src}b / 核（不变）`, C.purpleLight, C.purple, { size: 10 });
  text(s, `P / S 各 ${bitLen(PSC.priv)}b。挑选前瞻项的比较逻辑未计入（与 ${AD} 相同）。计时器改成全片一份时，每核少 ${B.epoch}b。`,
    0.42, 4.20, 4.54, 0.62, { fontSize: 10 });
  const cell = (t) => ({ text: String(t), options: { align: "left" } });
  table(s, [
    ["状态（每核）", "bit", "120 核"],
    [cell(`每链路：在途${B.ib}+完成${B.cb}+超标${B.over}+拥塞${B.cong}`), ctr(B.perLink), ctr("—")],
    [cell("× 8 条链路"), ctr(B.links), ctr(f0(B.links * 120))],
    [cell("P / S 寄存器"), ctr(B.regs), ctr(f0(B.regs * 120))],
    [cell(`在途 < P 的比较器 ×8`), ctr(B.cmpPriv), ctr(f0(B.cmpPriv * 120))],
    [cell(`池计数 ${B.poolCnt} + 池 < S ${B.poolCmp}`), ctr(B.pool), ctr(f0(B.pool * 120))],
    [cell(`Little 比较（在途 vs ${PSC.k}×c）`), ctr(B.little), ctr(f0(B.little * 120))],
    [cell(`epoch 计时（${Math.round(PSC.epoch_ns / 0.2)} tick）`), ctr(B.epoch), ctr(f0(B.epoch * 120))],
    [cell("前瞻队列"), ctr(B.look), ctr(f0(B.look * 120))],
    [cell("srcfc（不变）"), ctr(B.src), ctr(f0(B.src * 120))],
    [{ text: "合计", options: { bold: true, align: "left" } }, ctr(B.per, { bold: true }), ctr(f0(B.total), { bold: true })],
    [cell("面积代理"), ctr("—"), ctr(fmtA(B.proxy, 3), { bold: true, color: C.red })],
    [cell("计时器全片共享"), ctr(B.perShared), ctr(fmtA(B.proxy_shared, 4))],
  ], 5.08, 1.02, 4.48, [2.55, 0.68, 1.25], { size: 9, rowH: 0.21, margin: 0.016 });
  text(s, `对比：srcfc ${fmtA(AREA.srcfc, 4)}；${SEL} ${fmtA(AREA[SEL], 4)}；${AD} ${fmtA(AD_BITS.proxy, 2)}；判据 1.3。全片共享计时器时 ${fmtA(B.proxy_shared, 4)}。`,
    5.08, 4.22, 4.48, 0.58, { fontSize: 10 });
  notes(s, "【备注：位宽来源】",
    `每链路 ${B.perLink} bit = 在途 ${B.ib}（上限 P+S=${PSC.priv + PSC.pool}，超过 P 必须借池，所以到不了更大）+ 完成数 ${B.cb}（饱和）。k=${PSC.k} 时，c ≥ ceil((P+S)/k)=${Math.ceil((PSC.priv + PSC.pool) / PSC.k)} 已经使“在途 > k×c”为假，所以 c 饱和在 7（3 bit）与不饱和等价。超标行程 ${B.over} bit（迟滞 ${PSC.hyst}，记住上一 epoch 是否超标）+ 拥塞 ${B.cong} bit。`,
    `P / S 寄存器 ${B.regs} bit；在途 < P 比较器 8×${B.ib}=${B.cmpPriv}。池计数 ${B.poolCnt} bit：在已达 P 的链路上发出 +1，该读最后一拍返回 −1；halve=0 且 P 固定时，与“各链路 max(0, 在途−P) 之和”相等。再加池 < S 比较 ${B.poolCmp} bit。`,
    `Little 比较 ${B.little} bit：k=${PSC.k} 是左移 ${Math.round(Math.log2(PSC.k))} 位，宽度与在途计数相同；每个 epoch 结束按链路做一次，不是 8 套并行比较器。epoch 计时 ${B.epoch} bit = bit_length(${Math.round(PSC.epoch_ns / 0.2)})（${PSC.epoch_ns} ns ÷ 0.2 ns）。按每核计是保守的；全片一份则每核 ${B.perShared} bit，120 核 ${f0(B.totalShared)} bit，面积代理 ${B.proxy_shared.toFixed(4)}。`,
    `前瞻 = 2 × ${PSC.lookahead} × ${bitLen(95)} = ${B.look}（96 个 HA 的编号）。srcfc 每核 24+16+6=${B.src}。合计 ${B.per} × 120 = ${f0(B.total)} → 1 + ${f0(B.total)}/10⁵ = ${B.proxy.toFixed(4)}。挑选哪一项前瞻的组合逻辑未计入，与 ${AD} 的 16 项扫描同样不计。`);
}

// ---------------------------------------------------------------- private + shared window: results
{
  const slow = Math.abs(FVO("F2", SEL).mean_pct).toFixed(0);
  const ratio = (PS_BITS.proxy / AD_BITS.proxy * 100).toFixed(0);
  const s = base("pswRes", "④ 少核与自适应窗口",
    `${PS}：少核无损，HR 与 F5 接近 ${SEL}，面积约 ${AD} 的 ${ratio}%`,
    "来源：v5.json（out/noc_v5_few、noc_v5_aw、noc_v5_aw22、noc_v6_full；筛选见 noc_v6_scr*）；8 场景与 v4 同种子；括号 = 最差种子",
    "少核 n=2、8 场景 n=2–3 个种子；参数经 4 轮筛选（少核场景与筛选有重叠，8 场景为独立验证）；HBM 延迟 0");
  const cfgs = [SEL, AD, PS];
  const fr = [["少核场景（对 off）", ...cfgs]];
  FEW_IDS.forEach((sc) => fr.push([{ text: FEW_NAME[sc], options: { bold: true, align: "left" } }, ...cfgs.map((k) => {
    const v = FVO(sc, k);
    return fewCell(sc, k, { bold: k === PS, color: v.worst_pct > 2 ? C.red : C.ink });
  })]));
  table(s, fr, 0.40, 1.02, 4.55, [1.70, 0.95, 0.95, 0.95], { size: 9, rowH: 0.26, margin: 0.02 });
  const ids8 = ["UR", "UW", "HR1", "HR2", "HR3", "HW1", "HW2", "HW3"];
  const SHORT8 = { UR: "UR 均匀读", UW: "UW 均匀写", HR1: "HR1 hotspot 读", HR2: "HR2 hotspot 读", HR3: "HR3 hotspot 读", HW1: "HW1 hotspot 写", HW2: "HW2 hotspot 写", HW3: "HW3 hotspot 写" };
  const er = [["8 场景（对 off）", SEL, AD, PS, "对 srcfc"]];
  ids8.forEach((sc) => {
    const w = SELV[sc].vo.mean_pct, a = V5E(sc, AD), p = V5E(sc, PS);
    const isHR = sc.startsWith("HR");
    er.push([{ text: SHORT8[sc], options: { bold: true, align: "left" } },
      ctr(pp(w), { color: isHR ? C.teal : C.ink }),
      ctr(pp(a.vs_off.mean_pct), { color: isHR ? C.teal : C.ink }),
      ctr(pp(p.vs_off.mean_pct), { bold: true, color: isHR ? C.teal : C.ink }),
      ctr(pp(p.vs_srcfc.mean_pct))]);
  });
  table(s, er, 5.05, 1.02, 4.52, [1.22, 0.78, 0.82, 0.78, 0.92], { size: 9, rowH: 0.24, margin: 0.012 });
  const g = PSV.hr;
  card(s, 0.40, 3.28, 3.00, 0.92, C.teal, "少核无损",
    `F1–F4、F2w 最差 ${pp(PSV.lossFew)}（判据 ≤ +2%）；F4 ${pp(FVO("F4", PS).mean_pct)}`,
    { size: 10, titleGap: 0.26, titleSize: 12 });
  card(s, 3.50, 3.28, 3.00, 0.92, C.teal, "保住 hotspot 读",
    `HR1 / HR2 / HR3 对 off ${g.map((r) => pp(r.ps, 0)).join(" / ")}，与 ${SEL} 相差 ≤ ${PSV.hrGap.toFixed(1)} 点`,
    { size: 10, titleGap: 0.26, titleSize: 12 });
  card(s, 6.60, 3.28, 2.95, 0.92, C.teal, "8 场景不劣化",
    `对 srcfc 最差均值 ${pp(PSV.worstSrc)}；UW / HW1–HW3 逐位相同`,
    { size: 10, titleGap: 0.26, titleSize: 12 });
  banner(s, `${SEL}：面积 ${fmtA(AREA[SEL], 2)}，单核读单 HA 慢 ${slow}%｜${AD}：${fmtA(AD_BITS.proxy, 2)}，F5 保护消失\n${PS}：${fmtA(PS_BITS.proxy, 2)}，少核无损且保住 F5 保护（${pp(FVO("F5", PS).mean_pct, 0)}）`,
    4.28, 0.48, { size: 10 });
  const seedMax = (k, sc) => Math.max(...Object.values(V5.screen[k].scenes[sc].per_seed_pct));
  const earlyF1 = Math.max(seedMax("P3", "F1"), seedMax("P6", "F1"));
  notes(s, "【备注：本页被移出的细节】",
    `少核逐种子对 off（${PS}）：${FEW_IDS.map((sc) => `${sc} ${Object.entries(FVO(sc, PS).per_seed_pct).map(([k, v]) => `s${k} ${pp(v)}`).join(" / ")}`).join("；")}。`,
    `8 场景 ${PS} 对 off：${ids8.map((sc) => `${sc} ${pp(V5E(sc, PS).vs_off.mean_pct)}`).join("，")}。对 ${SEL}：${ids8.map((sc) => `${sc} ${pp(V5E(sc, PS).vs_srcfc_w12.mean_pct)}`).join("，")}。对 srcfc：${ids8.map((sc) => `${sc} ${pp(V5E(sc, PS).vs_srcfc.mean_pct)}`).join("，")}。`,
    `F5：${SEL} ${pp(FVO("F5", SEL).mean_pct)}（最差 ${pp(FVO("F5", SEL).worst_pct)}），${AD} ${pp(FVO("F5", AD).mean_pct)}（最差 ${pp(FVO("F5", AD).worst_pct)}），${PS} ${pp(FVO("F5", PS).mean_pct)}（${Object.entries(FVO("F5", PS).per_seed_pct).map(([k, v]) => `s${k} ${pp(v)}`).join(" / ")}）。`,
    `F4 受 HA 带宽限制，三者都快于 off：${SEL} ${pp(FVO("F4", SEL).mean_pct)}，${AD} ${pp(FVO("F4", AD).mean_pct)}，${PS} ${pp(FVO("F4", PS).mean_pct)}。`,
    `筛选（v5.json screen，少核与 HR2/UR 多为单种子或双种子，与少核验证有重叠）：P3 / P6（无前瞻）F1 最差种子 ${pp(earlyF1)}；R4（本核完成数够多就关窗）F2 ${pp(V5.screen.R4.scenes.F2.mean_pct)}；T1（关窗 + 迟滞）均匀读 ${pp(V5.screen.T1.scenes.UR.mean_pct)}；U3（无前瞻）F1 种子 0 ${pp(V5.screen.U3.scenes.F1.per_seed_pct["0"])}；U1 即 ${PS}；U2（前瞻 8）F1 ${pp(V5.screen.U2.scenes.F1.mean_pct)}、F5 ${pp(V5.screen.U2.scenes.F5.mean_pct)}、HR2 ${pp(V5.screen.U2.scenes.HR2.mean_pct)}，与 U1 的 ${pp(V5.screen.U1.scenes.F1.mean_pct)} / ${pp(V5.screen.U1.scenes.F5.mean_pct)} / ${pp(V5.screen.U1.scenes.HR2.mean_pct)} 接近，故前瞻取 ${PSC.lookahead} 以少占面积。`,
    `验收（与 ${AD} 同一组判据，构建时自检）：少核 F1–F4、F2w 最差种子 ≤ +2%（实测 ${pp(PSV.lossFew)}）；HR1–HR3 对 off 的均值与 ${SEL} 之差的绝对值 ≤ 2 点（实测 ${PSV.hrGap.toFixed(2)}）；8 场景对 srcfc 的均值 ≤ +5%（最差 ${pp(PSV.worstSrc)}）；写场景均值与最差种子都是 0。`,
    `${PS} 是推荐的自适应方案：少核无损，hotspot 读与 F5 保护都还在，面积低于 ${AD}。若不在乎少核读带宽，${SEL} 仍是更省面积的选择（${fmtA(AREA[SEL], 4)}）。`);
}

// ---------------------------------------------------------------- 19 limits (1): configuration, baselines, builds, reproducibility
{
  const L = (t, o = {}) => ({ text: t, options: Object.assign({ align: "left" }, o) });
  const row = (a, b, c, d, hot) => [L(a, { bold: true, color: hot ? C.red : C.navy }), L(b), L(c), L(d)];
  const s = base("limits", "⑤ 局限与结论", "局限（1）：硬件取值、基线方案、构建与可复现性",
    "来源：hw_audit.md 与附录 C、inert_schemes.md（代码与运行目录核查）、data_v3_final_notes.md、out/noc_ctl_*_v3 对照批、v4_feasibility.md",
    `完整证据（对账、tick 数、排除项）见第 ${PG.appB2} 页与本页备注；证据强度与适用范围见第 ${PG.limits2} 页`);
  table(s, [
    ["项目", "证据（一句话）", "对结论的影响", "状态"],
    row("未确认的硬件取值",
      "10 vs 24 core；HA 96 vs DAW 94；HA 时钟 1.8 vs 2.2 GHz；top 3DIO 为合成（真实 top manyring 无此设备）",
      "影响绝对 makespan；不影响 Mux 80 B/ns 的瓶颈推导", "待硬件确认（第 " + PG.appC1 + " 页）"),
    row("模型取值与假设",
      "令牌桶 224/256、面积位宽、上限 1.3 为模型值；srcfc 参数 112/128 为实验配置；HBM 延迟 0、只用子通道 0",
      "srcfc 类结果与面积排序依赖这些取值；窗口 W 等参数需在真实地址交织下重调", "已标注"),
    row("基线方案机制未生效",
      `aimd / hat / ecn / deficit 的速率未作用于读；tagwin ${INERT.tagwinEqOff}/${FOUR.length} 个基本操作与 off 逐位相同；dbid 读 = off`,
      "“无收益”只说明当前实现下机制未起作用，不能否定机制本身", "不在本轮修复；修复后重测"),
    row("均匀读运行间不可复现",
      `均匀读同一配置、同一种子在不同批次结果不同（${REPRO_OK ? REPRO_NS.map((v) => f0(v)).join(" / ") : "—"} ns，极差 ${REPRO_SPREAD.toFixed(0)}%），原因未查明；方案比较所用的仿真重复运行逐位相同`,
      "均匀读只按多种子均值作统计判断，不据单格判断 srcfc / 窗口方案的快慢", "原因待查", true),
  ], 0.45, 1.06, 9.1, [1.7, 3.9, 2.35, 1.15], { size: 10, rowH: [0.32, 0.82, 0.78, 0.82, 0.95], margin: 0.04 });
  notes(s, "【备注：本页被移出的完整证据】",
    "未确认的硬件取值：核数——仿真 10 core × 2 端口 = 20 AIC 端口 / top，文档写 24 core；HA 96 个，DAW 只列 94 个；HA 时钟仿真 1.8、hardware_setup.md 写 2.2 GHz；top 3DIO 为合成（真实 top manyring 无 3DIO 设备）。影响总工作量与绝对 makespan；Mux 80 B/ns 的容量上限与下限推导不依赖它们。",
    "未确认的模型取值与其他假设：令牌桶 224/256、桶深 16 为推断；面积位宽与上限 1.3 是模型值；srcfc 参数 112/128、窗口 16、传播 3 跳（文档 72/128、64、8，默认关闭）；按序遍历 96 HA、HBM 延迟 0、只用子通道 0、开环每对 HA 2 笔（闭环 4 笔）。srcfc 类结果与面积排序依赖这些取值。",
    `基线方案机制未生效：aimd / hat / ecn / deficit：读结果由 experiment_srcfc 静态速率决定，控制器速率未作用于读（srcfc 对读未启用，控制器没有接到读请求上；旧数据行为相同）。tagwin：e-tag 压力低于目标（采样步长 25），${INERT.tagwinEqOff}/${FOUR.length} 个基本操作与 off 逐位相同；admit_raw 成员索引隐患只影响第一颗。dbid：读上 FCFS = HA 回复顺序，与 off 逐位相同。作为基线不在本轮修复；修复后需重测；结果按测得值呈现。`,
    "构建代号：pareto4 = 9c6f06eb；robust / oldsch = 8db82e46；对照批 noc_ctl = e6bfb0cd / 8db82e46。跨构建只做轻度核对（srcfc 与 srcfcp1）。",
    (REPRO_OK
      ? `均匀读 off、order 种子 1 在不同批次得 ${REPRO_TICKS.map((v) => f0(v)).join(" / ")} tick（${REPRO_NS.map((v) => f0(v)).join(" / ")} ns；极差 ${REPRO_SPREAD.toFixed(0)}%，约 ±${(REPRO_SPREAD / 2).toFixed(0)}%；依次来自 out/noc_ctl_e6bf_v3 与 noc_ctl_8db8_v3（二者相同）、noc_robust_v3、la_screen_v3）`
      : "均匀读 off、order 种子 1 在不同批次的 tick 数不同（运行目录缺失，数字未能读取）")
    + "。" + REPRO_P1 + "。目录路径长度已排除，二进制 8db82e46 与 e6bfb0cd 在同一环境下结果相同，原因未查明。均匀读噪声 ±8–10%，同一批 off 与 offp1 逐位相同（种子 1、4），均匀读上二者的差异与运行间变化无法区分。方案比较所用的仿真里，均匀读 off 种子 1 为 " + nsFmt(V4.cells.UR.off.seeds["1"]) + " ns，重复运行逐位相同（v4_feasibility.md §2）。");
}

// ---------------------------------------------------------------- limits (2): strength of evidence, applicability
{
  const L = (t, o = {}) => ({ text: t, options: Object.assign({ align: "left" }, o) });
  const row = (a, b, c, d) => [L(a, { bold: true, color: C.navy }), L(b), L(c), L(d)];
  const nseeds = (sc) => V4.scenes[sc].expected_seeds.length;
  const s = base("limits2", "⑤ 局限与结论", "局限（2）：证据强度与适用范围",
    "来源：v4.json（种子数）、robust_v3.json（12 die 极差）、mech_v3.json、v4_feasibility.md；硬件取值、基线方案与构建的局限见第 " + PG.limits + " 页",
    `完整说明见本页备注；选择规则与结果见第 ${PG.select}、${PG.chRes} 页`);
  table(s, [
    ["项目", "证据（一句话）", "对结论的影响", "状态"],
    row("样本数与噪声",
      `6 top die 每格 ${nseeds("HW1")}–${nseeds("UR")} 个种子（HR2 的 off、srcfc 另加到 ${V4.scenes.HR2.extra_seeds.off.length + nseeds("HR2")} 个）；deficit … dbid 只有 12 die 种子 0；12 die 均匀读换种子极差 ${Math.min(...UR_RANGE).toFixed(1)}%–${Math.max(...UR_RANGE).toFixed(1)}%`,
      "小于噪声的差异不能判断快慢；srcfc 对 off 的符号随种子变化，故加种子", "补种子可缓解"),
    row("6 top die 的代表性",
      "6 top die = 12 die 的 bottom 0 半边，12 die 的 makespan 取两半边之最大值；每个 bottom 的负载与 ns 下限相同",
      "比值在同一 die 数内比较；12 die 只作交叉核对，不混表", "已核对（第 " + PG.chX + " 页）"),
    row("开环与机理证据",
      "开环 P 点间隔 2×，峰值是采样值；机理计数是终态快照，不能排序因果；tracker 不是限制因素",
      "“崩塌”机理链是计数加解释，不是因果证明", "可补细 P 扫描、逐时刻采样"),
    row("自适应窗口与少核",
      `少核 n=2。${AD} 与 ${PS} 的参数来自筛选（${PS} 为 4 轮；少核及 HR2 种子 1、UR 种子 0 有重叠，8 场景独立）。HBM 延迟 0。面积 ${fmtA(AD_BITS.proxy, 2)} / ${fmtA(PS_BITS.proxy, 2)}（计时器全片共享 ${fmtA(PS_BITS.proxy_shared, 2)}）。位宽为推断，无 RTL`,
      "少核无损与 hotspot 收益只对已测场景成立；换 RTT / 地址交织需重调阈值", "补种子与独立场景"),
    row("选择与对比口径",
      "选择规则（性能 → 面积 → 改动量）在看数据前确定；面积代理 = 1 + 位数 / 10⁵，不是综合面积；incast 三级是设定的 f、N 组合；写场景中读窗口候选按构造不起作用",
      "候选之间差距小于噪声时，由面积与改动量决定", "—"),
  ], 0.45, 1.06, 9.1, [1.3, 4.3, 2.4, 1.1], { size: 10, rowH: [0.28, 0.72, 0.60, 0.60, 0.80, 0.70], margin: 0.035 });
  notes(s, "【备注：本页被移出的完整证据】",
    `样本数与噪声：6 top die 的种子：均匀 ${nseeds("UR")} 个（order_seed ${V4.scenes.UR.expected_seeds.join("、")}），hotspot 读 ${nseeds("HR1")} 个（inject_seed ${V4.scenes.HR1.expected_seeds.join("、")}；HR2 的 off、srcfc 另加 ${V4.scenes.HR2.extra_seeds.off.join("、")}），hotspot 写 ${nseeds("HW1")} 个。12 die 的 deficit … dbid 六个方案只有种子 0；12 die 均匀读同一配置换种子极差为均值的 ${Math.min(...UR_RANGE).toFixed(1)}%–${Math.max(...UR_RANGE).toFixed(1)}%，还有运行间不可复现（第 ${PG.limits} 页）。小于噪声的差异不能判断快慢；单样本没有方差信息。`,
    "6 top die 的代表性：两个半边（bottom 0 + top 1–6，bottom 7 + top 8–13）互不交互，每核随机数 / 访问顺序只取决于核编号，所以 6 top die = 12 die 的 bottom 0 半边；12 die makespan = 两半边之最大值，因此 6 top die ≤ 12 die（20 格中 13 格逐位相同，其余 −0.1% … −19%）。6 top die 上 srcfc 对 off 的符号随种子变化（12 die 因取最大值而放大 srcfc 的尾部），所以 HR2 的 off、srcfc 用 6 个种子（v4_feasibility.md §2）。",
    `开环与机理证据：开环 P 点间隔 2×，峰值与崩塌幅度是采样值（均匀读 P=1 的 1 µs 窗口曾到 ${f0(Math.max(...MECH.ur_p1.series.map((x) => x.goodput)))} B/ns，hotspot 写闭环折算 ${f0(closedRate("hotspot_write"))} 高于开环采样峰值 ${f0(PK.hw.goodput)}）。机理计数是 tick 200000 的终态快照，不能排序因果；「tracker ${f0(MECH.ur_p16.ha_tracked_total)} → ${f0(MECH.ur_p1.ha_tracked_total)}」是 192 个 HA 的合计（平均 ${Math.round(MECH.ur_p1.ha_tracked_total / MECH.ur_p1.ha_n)} ≪ 上限 512），tracker 不是限制因素；Mux 消息率按 64 B beat 计，不是字节率；均匀写平台约 ${pc0(PK.uw.goodput / CAP("uniform_write"))} 的限制级未定位。未做逐时刻占用采样。`,
    "选择与对比口径：选择规则见第 " + PG.select + " 页（v4_plan.md，看数据前确定）；面积代理只计新增寄存器；上限 1.3 是本研究的判据，不是硬件值；incast 三级（f=0.25 / N=6，f=0.5 / N=6，f=0.5 / N=2）是为分级设定的组合；写场景中读窗口候选（srcfc_w*、dstwin12）的写窗口为 0，预期与对应基线相同。");
}

// ---------------------------------------------------------------- conclusions
{
  const dropRange = (op, p) => {
    const [lo, hi] = rngOf(op, LC.probs.findIndex((x) => Math.abs(x - p) < 1e-12)), pk = peakOf(op).goodput;
    return `${pp((lo / pk - 1) * 100, 0)}~${pp((hi / pk - 1) * 100, 0)}`;
  };
  const offHr = R3("hotspot_read", "off");
  const s = base("concl", "总结", `结论：读需要源端流控；选 ${SEL}，把 hotspot 读压到下限 ${WIN_RATIO.lo.toFixed(2)}–${WIN_RATIO.hi.toFixed(2)} 倍`, null,
    `12 die 均匀读运行间不可复现、部分基线机制未生效、硬件取值未确认（第 ${PG.limits}、${PG.limits2} 页）；所选方案的面积是代理、每格 n=2–3 个种子`);
  const items = [
    [C.red, "1 · 需要源端流控（读）", x2(offHr.mean / BOUND4("hotspot_read")), `hotspot 读 off ÷ 下限（12 die，n=${offHr.n}）`,
      `越过饱和点后读 goodput 低于峰值（均匀读 ${dropRange("uniform_read", 0.125)}、hotspot 读 ${dropRange("hotspot_read", 0.03125)}，第 ${PG.curves} 页）；写不需要（hotspot 写 off 距下限 ${pp((DV3.makespan.hotspot_write.off / DV3.bound_ns.hotspot_write - 1) * 100)}）`],
    [C.purple, "2 · 比较范围已固定", `${SCENES.length} × ${CANDS.length}`, "场景 × 候选（1 bottom + 6 top）",
      `4 种基本操作 + 三级 incast（第 ${PG.scenes} 页）；候选以 srcfc 为参照，按改动级别 L0 / L1 / L2 分类，面积代理 ${fmtA(Math.min(...CANDS.map((k) => AREA[k])))}–${fmtA(Math.max(...CANDS.map((k) => AREA[k])))}（第 ${PG.cands} 页）；部分基线机制未生效，不能据此否定机制（第 ${PG.limits} 页）`],
    [C.teal, "3 · 所选方案", pp(SELV.HR2.vo.mean_pct), `${SEL}：HR2 对 off`,
      `规则（第 ${PG.select} 页）：性能 → 面积 → 相对 srcfc 的改动量。${SEL} = srcfc + 每核每链路读窗口 W=12（L1，面积 ${fmtA(AREA[SEL], 4)}）：HR1 / HR2 / HR3 对 off ${HR3S.map((sc) => pp(SELV[sc].vo.mean_pct, 0)).join(" / ")}，写与 srcfc 逐位相同；srcfc 单独无读收益；备选 ${ALT}（面积 ${fmtA(AREA[ALT], 4)}）`],
    [C.red, "4 · 少核影响与自适应", pp(FVO("F2", SEL).mean_pct, 0), `${SEL}：单核读单个 HA 对 off`,
      `${SEL} 单核读单 HA 变慢（第 ${PG.fewImp} 页）。${AD} 修好少核，面积 ${fmtA(AD_BITS.proxy, 2)}，F5 保护消失。${PS} 少核无损，保住 HR 与 F5，面积 ${fmtA(PS_BITS.proxy, 2)}（第 ${PG.adMech}–${PG.pswRes} 页）`],
  ];
  items.forEach(([col, t, v, lab, b], i) => {
    const y = 1.04 + i * 0.73, h = 0.69;
    s.addShape(pres.shapes.RECTANGLE, { x: 0.45, y, w: 9.1, h, fill: { color: C.white }, line: { color: C.line, width: 0.75 } });
    s.addShape(pres.shapes.RECTANGLE, { x: 0.45, y, w: 0.07, h, fill: { color: col }, line: { color: col } });
    text(s, t, 0.62, y + 0.04, 2.6, 0.22, { fontSize: 10.5, bold: true, color: col });
    text(s, v, 0.62, y + 0.26, 1.0, 0.26, { fontSize: 15, bold: true, color: col, valign: "middle", fit: "shrink" });
    text(s, lab, 0.62, y + 0.52, 2.6, 0.16, { fontSize: 8.5, color: C.gray });
    text(s, b, 3.3, y + 0.03, 6.15, h - 0.06, { fontSize: 10, valign: "middle" });
  });
  card(s, 0.45, 3.99, 9.1, 0.90, C.amber, "5 · 下一步（均未验证）", [
    ["(a) 补样本与实现：", `补种子；${PS} 用独立场景验证参数、做 RTL；W 在真实地址交织下重调`],
    ["(b) 补对照与确认：", "查明 12 die 均匀读运行间差异；修复 aimd / hat / ecn / deficit / tagwin 后重测；确认 10 vs 24 core 等硬件取值"],
  ], { size: 9.5, para: 1, titleGap: 0.25, titleSize: 10.5 });
  notes(s, "【备注】",
    `12 die（robust_v3）hotspot 读：off ${nsFmt(offHr.mean)} ns（n=${offHr.n}），为下限 ${nsFmt(BOUND4("hotspot_read"))} ns 的 ${x2(offHr.mean / BOUND4("hotspot_read"))}。`,
    `所选方案：${SEL}；对 off（6 top die）HR1 / HR2 / HR3 ${HR3S.map((sc) => pp(SELV[sc].vo.mean_pct)).join(" / ")}，写与 srcfc 逐位相同，均匀读在噪声内。`,
    "证据边界：12 die 均匀读运行间不可复现、部分基线机制未生效、若干硬件取值未确认；面积为代理。");
}

// ---------------------------------------------------------------- appendix: 12-die cross-check, four basic operations (v3 data, never mixed with the 6-die tables)
{
  const s = base("app12", "附录 A", "附录 A0：12 die 的四种基本操作（交叉核对，v3 数据）",
    "来源：robust_v3.json（12 top + 2 bottom，构建 8db82e46 + pareto4_v3 9c6f06eb）；单种子 = data_v3.json 种子 0；12 die 的绝对数与 6 top die 不混表",
    `12 die 均匀读运行间不可复现（约 ±${(REPRO_SPREAD / 2).toFixed(0)}%），不据 off / offp1 之差下结论；灰斜体 = 单种子（第 ${PG.limits} 页）`);
  const base4 = (nm_) => FOUR.map((op) => { const c = fourCell(nm_, op); return ctr(`${f0(c.mean)}（${c.n}）`, { color: C.ink, bold: true }); });
  const cell = (nm_, op) => {
    const c = fourCell(nm_, op);
    if (c.kind === "none") return ctr("—", { color: C.gray });
    if (c.kind === "single") return ctr(`${pp(c.pct)}（1）`, { color: C.gray, italic: true });
    const big = Math.abs(c.pct) >= 5 && c.same;
    const col = big ? (c.pct < 0 ? C.teal : C.red) : C.ink;
    if (Math.abs(c.pct) < 0.05 && c.worst === 0 && c.best === 0) return ctr(`0（${c.n}）`, { color: C.ink });
    return ctr(`${pp(c.pct)}（${c.n}）`, { color: col, bold: big });
  };
  const ref = (n) => (n in ROB ? (ROB[n] === "rec" ? "offp1" : "off") : "off s0");
  const rows = [["方案", "对照", ...FOUR.map((o) => OP_LABEL[o])]];
  rows.push([{ text: "off（ns）", options: { bold: true } }, ctr("—"), ...base4("off")]);
  rows.push([{ text: "offp1（ns）", options: { bold: true } }, ctr("—"), ...base4("offp1")]);
  ["srcfc", "dstwin12", "etag_fc", "itag_age", "itag_deficit"].forEach((k) => {
    rows.push([{ text: k, options: { bold: k === "dstwin12", color: k === "dstwin12" ? C.teal : C.ink } }, ctr(ref(k), { color: C.gray }), ...FOUR.map((op) => cell(k, op))]);
  });
  table(s, rows, 0.45, 1.06, 6.2, [1.3, 0.55, 1.0, 1.0, 1.05, 1.3], { size: 9, rowH: [0.28].concat(Array(7).fill(0.28)), margin: 0.02 });
  const hrD = fourCell("dstwin12", "hotspot_read"), urD = fourCell("dstwin12", "uniform_read");
  card(s, 6.8, 1.06, 2.75, 1.5, C.navy, "怎么读", [
    "格 = 对照的配对均值（负 = 更快）（n）",
    "红 / 青：|Δ| ≥ 5% 且逐种子同号；黑：噪声量级",
  ], { size: 10, para: 3, titleGap: 0.27, titleSize: 10.5 });
  card(s, 6.8, 2.66, 2.75, 1.52, C.amber, "噪声水平", [
    `均匀读换种子极差 ${Math.min(...UR_RANGE).toFixed(1)}%–${Math.max(...UR_RANGE).toFixed(1)}%；dstwin12 最差种子 ${pp(urD.worst)}`,
    `hotspot 读 off 极差 ${((R3("hotspot_read", "off").max - R3("hotspot_read", "off").min) / R3("hotspot_read", "off").mean * 100).toFixed(1)}%`,
  ], { size: 10, para: 3, titleGap: 0.27, titleSize: 10.5 });
  banner(s, `12 die：hotspot 读 dstwin12 ${pp(hrD.pct)}（n=${hrD.n}，对 offp1）、srcfc ${pp(fourCell("srcfc", "hotspot_read").pct)}；均匀读在噪声内。6 top die 的结果见第 ${PG.cmp} 页，二者不混表。`, 4.37, 0.51, { size: 10 });
  const sg = (k) => { const c = fourCell(k, "hotspot_read"); return `${k} ${pp(c.pct)}${c.same ? "（逐种子同号）" : ""}`; };
  notes(s, "【备注：本页被移出的细节】",
    `对照：dstwin12 对 offp1（dst_win_port 1、窗口 0）配对，仅作预防；均匀读不可复现（同配置不同批次相差约 ±${(REPRO_SPREAD / 2).toFixed(0)}%，第 ${PG.limits} 页），不据其 off / offp1 之差下结论。dstwin12 的写在 v3 未测。`,
    `hotspot 读：${["srcfc", "etag_fc", "itag_age", "itag_deficit"].map(sg).join("，")}，其余逐种子正负混杂。`,
    `均匀读：dstwin12 ${pp(urD.pct)}（n=${urD.n}），srcfc ${pp(fourCell("srcfc", "uniform_read").pct)}（n=${fourCell("srcfc", "uniform_read").n}）；均在 ±~10% 噪声内，不能据此判断快慢。写：srcfc ${pp(fourCell("srcfc", "uniform_write").pct)} / ${pp(fourCell("srcfc", "hotspot_write").pct)}，itag_age 均匀写 ${pp(fourCell("itag_age", "uniform_write").pct)}（n=3，同号）。`,
    "其余方案的单种子数值见附录 A1。");
}

// ---------------------------------------------------------------- 22 appendix A1: other schemes, single-sample screen
const A_KEYS = ["srcfc", "itag_age", "itag_deficit", "etag_fc", "deficit", "aimd_t20", "hat_t50", "ecn_t25", "tagwin", "dbid"];
const A_NAME = { aimd_t20: "aimd", hat_t50: "hat", ecn_t25: "ecn" };
{
  const s = base("appA1", "附录 A", "附录 A1：其他方案的四种基本操作结果（12 die，v3）",
    "来源：robust_v3.json（srcfc、itag_*、etag_fc：n=3）、data_v3.json 种子 0（其余单样本，灰斜体）；uarch top3 = out/noc_uarch_top3_v3；面积代理 = data_v3.json",
    `单样本的收益在多种子复核中大多消失；失效的基线不能作为机制结论（第 ${PG.limits} 页）；12 die 数据与 6 top die 不混表`);
  const cell = (nm_, op) => {
    const c = fourCell(nm_, op);
    if (c.kind === "none") return ctr("—", { color: C.gray });
    if (c.kind === "single") return ctr(`${pp(c.pct)}（1）`, { color: C.gray, italic: true });
    const big = Math.abs(c.pct) >= 5 && c.same;
    if (Math.abs(c.pct) < 0.05 && c.worst === 0 && c.best === 0) return ctr(`0（${c.n}）`);
    return ctr(`${pp(c.pct)}（${c.n}）`, { color: big ? (c.pct < 0 ? C.teal : C.red) : C.ink, bold: big });
  };
  const rows = [["方案", ...FOUR.map((o) => OP_LABEL[o]), "面积代理"]];
  A_KEYS.forEach((k) => {
    const nm_ = A_NAME[k] || k;
    rows.push([{ text: nm_, options: { bold: true } }, ...FOUR.map((op) => cell(nm_, op)), ctr(fmtA(DV3.area[k], 3), { color: DV3.area[k] > A3.limit ? C.red : C.ink })]);
  });
  table(s, rows, 0.45, 1.06, 9.1, [1.3, 1.55, 1.55, 1.55, 1.55, 1.6], { size: 9, rowH: [0.3].concat(Array(10).fill(0.255)), margin: 0.015 });
  const uaTxt = UA_TOP3.map((k) => { const u = uarchStat(k); return `${k}_ua ${pp(u.vsOff, 2)}（${u.n} 个基本操作）`; }).join("；");
  card(s, 0.45, 4.0, 9.1, 0.86, C.purple, "细化微架构 uarch top3（种子 0，4 个基本操作对 off 几何均）", `${uaTxt}；${UA_DONE}/${UA_NEXP} 个作业完成`, { size: 10, titleGap: 0.26, titleSize: 10 });
  notes(s, "【备注】",
    `uarch top3 逐方案：${UA_TOP3.map((k) => { const u = uarchStat(k); return `${k}_ua ${pp(u.vsOff, 2)}（${u.n} 个基本操作，${u.eq} 个与未细化版本逐位相同）`; }).join("；")}。`,
    `面积代理超过 ${A3.limit} 的方案以红色标出；dbid 面积 ${fmtA(DV3.area.dbid, 2)}。`);
}

// ---------------------------------------------------------------- 23 appendix A2: mechanisms and failure checks
{
  const L = (t, o = {}) => ({ text: t, options: Object.assign({ align: "left" }, o) });
  const sa = SCOPE.area;
  const etR = ETAG_SCOPE.rows.filter((r) => FOUR.includes(r.scene)).map((r) => r.top / r.off - 1);          // etag_fc deployed on top dies only, four basic operations
  const es = { n: etR.length, worst: Math.max(...etR), best: Math.min(...etR), geomean: Math.exp(etR.reduce((a, v) => a + Math.log(1 + v), 0) / etR.length) - 1 };
  const defs = [
    ["srcfc", "top 环 NI + AIC", "NI 注入失败 → FC 等级，反向传播 ≤ 3 跳限速 112/128", "读：srcfc 未对读启用，结果 = 静态速率 112/128 的效果"],
    ["itag_age", "环注入口", "i-tag 阈值 ×4（256 拍）、每 CS 在途 tag ≤ 2", `环级机制，未见失效；面积 全 ${fmtA(sa.itag_age.all)} / top ${fmtA(sa.itag_age.top)}`],
    ["itag_deficit", "环注入口", "阈值随上窗口注入成功率缩放（窗口 64）", `环级机制，未见失效；面积 全 ${fmtA(sa.itag_deficit.all, 2)} / top ${fmtA(sa.itag_deficit.top)}`],
    ["etag_fc", "环弹出口", "e-tag 预约弹出槽 ≤ 2，并入 FC 等级", `仅部署 top：${es.n} 个基本操作：最差操作 ${pct(es.worst)}、最好场景 ${pct(es.best)}、几何 ${pct2(es.geomean)}，面积 ${fmtA(ETAG_SCOPE.area.top)}；多种子 hotspot 读 ${pp(blockOf(R3("hotspot_read", "etag_fc").vs_off).pct)}（n=3）`],
    ["deficit", "每核速率", "高于均值的核限速 112/128（固定赤字律）", "读结果由静态速率决定，控制器速率未作用于读；hotspot 读与 srcfc 逐位相同"],
    ["aimd", "每核速率", "注入失败率 EWMA > 0.20 乘性降速", "同上（控制器在 bottom die 的 HA 域，读侧无消费者）"],
    ["hat", "每核速率", "拥塞信号 EWMA > 0.50 且本核高于均值才降速", "同上；速率在 0.25–1.0 间变化但结果不变"],
    ["ecn", "每核速率", "目的端 / Mux 压力 EWMA > 0.25 按比例降速", `同上；均匀读四个方案彼此逐位相同（${INERT.fourUrEqEachOther ? "已核对" : "—"}）`],
    ["tagwin", "每核速率", "e-tag 压力 EWMA 驱动每核速率", `${INERT.tagwinEqOff}/${FOUR.length} 个基本操作与 off 逐位相同：压力低于目标；成员索引隐患只影响首个 top die`],
    ["dbid", "HA 侧", "DBID 授权队列，读深度 1，fcfs", `读 = off（${INERT.dbidEqOff}/2 逐位相同）：FCFS = HA 回复顺序；DBID 只作用于写`],
  ];
  const s = base("appA2", "附录 A", "附录 A2：其他方案的机制与失效核查（基线方案机制未生效）",
    "来源：collapse_batch.py、CongestionCtrl.h、src/TCsHighWay.cpp；inert_schemes.md（代码与运行目录核查）\n部署范围 = scope_v3.json / etag_scope_v3.json",
    `“无收益”只说明当前实现下机制未起作用，不能否定机制本身；修复后需重测（第 ${PG.limits} 页）`);
  const rows = [["方案", "作用位置", "机制（一句话）", "核查结论"]];
  defs.forEach(([k, where, mech, note]) => rows.push([L(k, { bold: true }), L(where), L(mech), L(note)]));
  table(s, rows, 0.45, 1.06, 9.1, [0.85, 1.0, 2.85, 4.4], { size: 8.5, rowH: [0.26, 0.34, 0.34, 0.34, 0.48, 0.34, 0.34, 0.34, 0.34, 0.34, 0.34], margin: 0.02 });
}

// ---------------------------------------------------------------- 24 appendix B1: data sources and reproduction
{
  const s = base("appB1", "附录 B", "附录 B1：数据来源、构建与复现命令", null);
  const B = RB.checks.builds;
  card(s, 0.45, 1.06, 4.5, 3.75, C.navy, "数据来源与构建（docs/srcfc_ca_model/*.json）", [
    ["data_v3 ← ", "noc_pareto4_v3、noc_uarch_top3_v3、noc_rank10_v3（9c6f06eb，种子 0）"],
    ["v4.json ← ", `out/noc_v4_6die_v4（1 bottom + 6 top，${V4_RUNS.expected_runs} 个运行，生成时完成 ${V4_RUNS.ok_runs} 个；部分复用 out/noc_feas6_v4），make_v4.py`],
    ["robust_v3 ← ", `noc_robust_v3、noc_oldsch_robust_v3（12 die 核对，8db82e46，${B["8db82e46d7e968d9"]} 个运行）`],
    ["load_curve_v3、mech_v3 ← ", "noc_load_curve_hw_v3（40 个开环点）"],
    ["v5.json ← ", `out/noc_v5_few（${V5.completeness.few_done} 个少核运行）、noc_v5_aw、noc_v5_aw22（${AD}）、noc_v5_scr*、noc_v5_rtt、noc_v6_full（${PS}）、noc_v6_scr*（psw 筛选），make_v5.py`],
  ], { size: 9.5, para: 4, titleGap: 0.28, titleSize: 10.5 });
  card(s, 5.05, 1.06, 4.5, 3.75, C.teal, "复现（数据脚本不启动仿真）", [
    ["数据：", "python3 docs/srcfc_ca_model/make_v4.py（v4.json，容忍部分数据）；12 die 背景：bash regen_v3.sh；python3 make_mech_v3.py"],
    ["图：", "MPLCONFIGDIR=/tmp/mpl <venv>/bin/python make_figs.py curves mech topology（选择图由 build_deck.js 直接绘制）"],
    ["幻灯片：", "node build_deck.js（DECK_OUT 可改输出；数据不全时打印缺格警告并继续）；soffice --headless --convert-to pdf"],
    ["环境变量：", "V3_OUT_ROOT、V3_JSON_DIR；仿真侧 SOC_TOP_DIES=6、SOC_ROBUST_HOT_PATTERNS、SOC_ROBUST_INJECT_SEEDS_W（collapse_batch.py）"],
    ["少核 / 自适应：", `python3 make_v5.py；--active-cores 或 SOC_ROBUST_ACTIVE；第 8 字段 sig=rtt+rtt_ns=…，或 sig=psw+priv=${PSC.priv}+pool=${PSC.pool}+epoch_ns=${PSC.epoch_ns}+k=${PSC.k}+hyst=${PSC.hyst}（另有 selfc/selfmode/halve）`],
    ["数据补齐后：", "重跑 make_v4.py / make_v5.py 与 node build_deck.js；第 " + PG.cmp + "、" + PG.select + " 页自动更新"],
  ], { size: 9.5, para: 4, titleGap: 0.28, titleSize: 10.5 });
}

// ---------------------------------------------------------------- 25 appendix B2: conventions and reproducibility
{
  const s = base("appB2", "附录 B", "附录 B2：统一口径、场景与均匀读可复现性核查",
    "来源：out/noc_ctl_*_v3 对照批、noc_robust_v3、la_screen_v3 的 summary.json；统一口径见 make_v4.py / make_data_v3.py / make_robust_v3.py",
    "均匀读运行间不可复现，原因未查明；本页只记录观测，不对原因作判断");
  card(s, 0.45, 1.06, 4.5, 3.8, C.amber, "统一口径与场景", [
    ["场景：", "4 种基本操作（均匀 / hotspot × 读 / 写），hotspot 再分三级 incast（第 " + PG.scenes + " 页）；仿真 1 bottom + 6 top，12 die 只作核对"],
    ["比较：", "负值 = makespan 更短；配对均值 = Σcfg/Σref − 1；n 为种子数，n=1 为单样本"],
    ["种子：", "6 top die：均匀 order_seed 0–2，hotspot 读 inject_seed 1–3（HR2 的 off、srcfc 到 6），hotspot 写 1–2；12 die：均匀 order_seed 0–5，hotspot inject_seed 1–3"],
    ["范围变更：", "按用户的范围变更，集合通信场景与 la16 方案已从本文移出，不再给出相关数字"],
    ["面积代理：", "1 + 新增状态位 / 10⁵，只计新增寄存器；上限 1.3 是筛选判据"],
  ], { size: 9, para: 3, titleGap: 0.27, titleSize: 10.5 });
  card(s, 5.05, 1.06, 4.5, 3.8, C.red, "可复现性核查（均匀读）", [
    REPRO_TXT + "。",
    REPRO_P1 + "。",
    "排除项：目录路径长度；二进制（8db82e46 与 e6bfb0cd 同环境结果相同）；ASLR（关闭 ASLR 重复 2 次，均 20,300 ticks，与此前 2 次单 worker 运行相同）。观察：单 worker 批次 20,300，2 / 4 个 worker 的批次 17,450，13 个 worker 的批次 19,717，似与批次并发度相关；原因未查明。" + "另：robust 批中 hotspot 读种子 2 的 off 与 offp1（同为无窗口）相差 7%（125,720 vs 134,544 ticks），原因未查明，故 hotspot 读也不宜过度精确解读。",
  ], { size: 9, para: 3, titleGap: 0.27, titleSize: 10.5 });
}

// ---------------------------------------------------------------- 26 appendix C1: hardware parameter audit (full table)
{
  const s = base("appC1", "附录 C", "附录 C1：硬件参数审计（取值、依据与真实 / 推断 / 假设标记）",
    "来源：docs/ 下 topology、noc_setup、hardware_setup、flowcontrol_setup，bottom_manyring.csv、bottom_daw.cfg 等；\n配置由 gen_config.py 生成，推断与冲突记录在各运行的 config/assumptions.json",
    `未解决的冲突（10 vs 24 core、HA 数与时钟、top 3DIO 合成）见第 ${PG.limits} 页；统计口径见第 ${PG.appC2} 页`);
  const TAG = { real: ["真实", C.teal], infer: ["推断", "9A6A1F"], assume: ["假设", C.red], exp: ["实验配置", C.purple] };
  const tagged = (...parts) => {
    const runs = [];
    parts.forEach(([kind, body], i) => {
      runs.push({ text: TAG[kind][0] + "：", options: { bold: true, color: TAG[kind][1] } });
      runs.push({ text: body + (i < parts.length - 1 ? "；" : ""), options: { color: C.ink } });
    });
    return { text: runs, options: { align: "left", fontSize: 8.5 } };
  };
  const L = (t, o = {}) => ({ text: t, options: Object.assign({ align: "left", fontSize: 8.5 }, o) });
  table(s, [
    ["项目", "仿真取值", "依据"],
    [L("Top die ×12", { bold: true }), L("2 H 环 × 21 CS，2.5 GHz；环链路延迟 1–3 拍（每环合计 42）；flit 64 B；10 core × 2 端口 = 20 AIC 端口，16 COC 端口"),
      tagged(["real", "top_ring_cfg/ring_cfg/"], ["infer", "10 core 的划分"])],
    [L("Bottom die ×2", { bold: true }), L("28 环（12 H + 16 V），1.8 GHz；环链路延迟用真实逐链路表（Dat/Rsp、Req/Snp 各一套）；flit 128 B；96 HA；48 条 3DIO 链路"),
      tagged(["real", "bottom_manyring.csv、Network_parameter0..27.csv、noc_setup.md"])],
    [L("3DIO Mux", { bold: true }), L("共 96 条（每颗 top 8 条）；每方向 32 B × 2.5 GHz = 80 B/ns；每通道 1 个 FIFO，子通道在此合流"),
      tagged(["real", "链路数（bottom_daw.cfg）"], ["infer", "宽 32 B（topology.md「typically 32B」）"], ["assume", "FIFO 与子通道合流是仿真设计"])],
    [L("HA", { bold: true }), L("每个 HA 134 B/ns；tracker 512；HBM 访问延迟取 0"),
      tagged(["infer", "hardware_setup.md 的 134 GB/s、p_req_mem_size 512 按每 HA、tracker 数解读"], ["assume", "HBM 延迟取 0"])],
    [L("AIC 与事务", { bold: true }), L("outstanding 读 512 / 写 256（每 core）；事务 512 B = top 8×64 B = bottom 4×128 B；子通道 Req 1·Rsp 2·Snp 1·Dat 2，只用子通道 0"),
      tagged(["infer", "文档每 AIC 给 4 个值（128/64），取 ConcurrentNum 512/256"], ["assume", "只用子通道 0；AIC 时钟取 1.5 GHz（文档 1.5 / 1.6 / 1.65 / 2.0）"])],
    [L("流控", { bold: true }), L("off 为关闭。srcfc / etag_fc 用限速 112/128、窗口 16、传播 3 跳；硬件文档值 72/128、窗口 64、传播 8，且 flowCtrl_En false"),
      tagged(["exp", "gen_config.py 的 experiment_srcfc"])],
  ], 0.45, 1.06, 9.1, [1.0, 4.5, 3.6], { size: 8.5, rowH: [0.26, 0.5, 0.5, 0.5, 0.42, 0.5, 0.5], margin: 0.03 });
  text(s, [
    { text: "标记：", options: { bold: true, color: C.navy } },
    { text: "真实", options: { bold: true, color: C.teal } }, { text: " 取自文档或配置文件的原值；" },
    { text: "推断", options: { bold: true, color: "9A6A1F" } }, { text: " 文档没有直接给出，由我们解读；" },
    { text: "假设", options: { bold: true, color: C.red } }, { text: " 仿真自行设定；" },
    { text: "实验配置", options: { bold: true, color: C.purple } }, { text: " 本研究方案的参数，不是硬件值" },
  ], 0.45, 4.6, 9.1, 0.28, { fontSize: 9, color: C.ink });
}

// ---------------------------------------------------------------- 27 appendix C2: topology and statistical conventions
{
  const s = base("appC2", "附录 C", "附录 C2：拓扑示意与统计口径",
    "来源：docs/topology.md、noc_setup.md、hardware_setup.md；mech_v3.json；load_curve_v3.json",
    `T1–T13 沿用 topology.md 的编号（7 是 bottom 的编号）；未确认项见第 ${PG.appC1} 页`);
  const im = imgN(s, "topology.png", 0.45, 1.06, 4.2, 2.6);
  text(s, "bottom 0 挂 T1–T6，bottom 7 挂 T8–T13。本研究流量不从 COC 发出。", 0.45, im.y + im.h + 0.08, 4.2, 0.4, { fontSize: 9.5, color: C.gray });
  card(s, 4.85, 1.06, 4.7, 3.8, C.amber, "统计口径与参数性质", [
    ["流控与面积模型：", "令牌桶 rate 224/256、桶深 16 为推断；面积模型位宽（如每核 9+12+5 位）是模型；面积上限 1.3 是本研究的判据，不是硬件值"],
    ["统计口径：", `第 ${PG.mech} 页「tracker ${f0(MECH.ur_p16.ha_tracked_total)} → ${f0(MECH.ur_p1.ha_tracked_total)}」是 192 个 HA 的合计（每 HA 上限 512）`],
    ["注入上限：", "开环 P=1 的 92,160 B/ns 是发生器的注入上限，hardware_setup.md 的 600 GB/s 是每个 AIC 端口的另一个量（均不是瓶颈）"],
  ], { size: 10, para: 6, titleGap: 0.28, titleSize: 10.5 });
}

// ---------------------------------------------------------------- 28 appendix D: collapse-mechanism counters
{
  const R1 = MECH.ur_p16, R2 = MECH.ur_p1, W2 = MECH.uw_p1;
  const rg = (r, k) => r.ring[k];
  const mn = (v, d = 1) => v.toFixed(d);
  const H1 = MECH.hr_p1, H0 = MECH.hr_p64, HW = MECH.hw_p1;
  const s = base("appD", "附录 D", "附录 D：崩塌机理计数明细（均匀读 P=1/16 → P=1，与写对照）",
    "来源：mech_v3.json（make_mech_v3.py 从 cycles.csv、ring_occ.csv、debug_hold.txt、ha_counts.csv、aic_counts.csv、summary.json 汇总）；\n环 / NI / tracker 为 tick 200000 的终态快照，Mux 消息率 = 96 条链路 delivered 合计 ÷ 40,000 ns",
    "这些计数同时出现，计数本身不区分谁先谁后，不是因果证明（第 " + PG.mech + "、" + PG.limits2 + " 页）");
  const thr = (r) => `${f0(r.goodput)}（${pc0(r.goodput / CAP("uniform_read"))}）`;
  table(s, [
    ["P=1 终态", "读（崩塌）", "写（平台）"],
    ["goodput（占上限）", thr(R2), thr(W2)],
    ["多余流量存放处", "bottom / top 环上绕圈的 flit", `top Dat NI 入口，环外 ${f0(W2.ni_in_flits.top_Dat_in)} flit`],
    ["环上弹出失败（平均/flit）", `bottom Dat ${mn(rg(R2, "bot_Dat").eject_fail_per_flit)}、Req ${f0(rg(R2, "bot_Req").eject_fail_per_flit)}；top Req ${f0(rg(R2, "top_Req").eject_fail_per_flit)}`, `bottom Dat ${mn(rg(W2, "bot_Dat").eject_fail_per_flit)}；top Dat ${mn(rg(W2, "top_Dat").eject_fail_per_flit)}`],
    ["Req credit 为 0 的 AIC 端口", `${R2.aic_ports_req_credit0} / ${R2.aic_ports_sending}`, `${W2.aic_ports_req_credit0} / ${W2.aic_ports_sending}`],
    ["在途事务", `触顶 ${f0(R2.live_max)} 后回落，20–90% 窗口平均 ${f0(R2.live_mean_20_90)}`, `稳定在 ${f0(W2.live_max)} = 120 × 256`],
    ["HA tracker 合计（上限 192 × 512）", `${f0(R1.ha_tracked_total)} → ${f0(R2.ha_tracked_total)}（平均 ${Math.round(R2.ha_tracked_total / R2.ha_n)}/HA）`, `${f0(W2.ha_tracked_total)}（平均 ${Math.round(W2.ha_tracked_total / W2.ha_n)}/HA）`],
  ].map((r, i) => i === 0 ? r : r.map((c, j) => ({ text: c, options: { align: j ? "left" : "left" } }))),
  0.45, 1.06, 9.1, [2.3, 3.7, 3.1], { size: 8.5, rowH: [0.26, 0.28, 0.28, 0.4, 0.28, 0.4, 0.4], margin: 0.03 });
  text(s, [
    { text: "为什么 goodput 下降：", options: { bold: true, color: C.red } },
    { text: `注入 ${f0(curveOf("uniform_read")[LC.probs.findIndex((x) => x === 0.125)][0])}（P=1/8）起已超过 Mux 上限 ${f0(CAP("uniform_read"))}，而 P=1/16（注入 ${f0(curveOf("uniform_read")[LC.probs.findIndex((x) => x === 0.0625)][0])}）不崩，起崩点在两者之间。突发期 Mux 跑满，Dat flit 弹出失败后留在 bufferless 环上继续绕圈、占住槽位，Req flit 同样绕圈，AIC 的 Req 进不了环；有效数据的出入口被绕圈 flit 挤占，Mux 消息率下降。开环注入率始终高于网络能消化的量，没有降速机制，40 µs 内不回升。` },
  ], 0.45, 3.55, 9.1, 0.78, { fontSize: 9, color: C.ink });
  text(s, [
    { text: "hotspot：", options: { bold: true, color: C.amber } },
    { text: `读 P=1 时 goodput ${f0(H1.goodput)}（峰值 ${f0(H0.goodput)} 的 ${pc0(H1.goodput / H0.goodput)}），Req credit 为 0 的 AIC 端口 ${H1.aic_ports_req_credit0}/${H1.aic_ports_sending}，top Req 弹出失败 ${f0(rg(H1, "top_Req").eject_fail_per_flit)} 次，同样的机理；写 P=1 top Req 环也在绕圈（${f0(rg(HW, "top_Req").eject_fail_per_flit)} 次），但 goodput ${f0(HW.goodput)}，闭环折算 ${f0(closedRate("hotspot_write"))} B/ns = 上限的 ${pc0(closedRate("hotspot_write") / CAP("hotspot_write"))}（第 ${PG.bound} 页）。` },
  ], 0.45, 4.33, 9.1, 0.55, { fontSize: 9, color: C.ink });
}

// ---- partial-data warning (the build never fails on missing v4.json cells)
if (MISSING_CELLS.length) {
  const by = {}; MISSING_CELLS.forEach((m) => { (by[m.sc] = by[m.sc] || []).push(`${m.k} ${m.n}/${m.N}`); });
  console.warn(`WARN v4.json is incomplete: ${V4_RUNS.ok_runs}/${V4_RUNS.expected_runs} runs; ${V4.scene_order.length * CANDS.length - MISSING_CELLS.length}/${V4.scene_order.length * CANDS.length} cells complete. Missing cells (candidate done/expected seeds):`);
  Object.keys(by).forEach((sc) => console.warn(`  ${sc}: ${by[sc].join(", ")}`));
}
if (pageNo !== ORDER.length) throw new Error(`built ${pageNo} slides, expected ${ORDER.length}`);
pres.writeFile({ fileName: OUT_FILE }).then(() => console.log("wrote " + OUT_FILE + " (" + pageNo + " slides)"));

