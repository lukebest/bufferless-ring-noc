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
const ORDER = ["cover", "summary", "hw", "method", "bound", "curves", "mech", "scenes", "cands", "cmp", "select", "chMech", "chRes", "chW", "chX",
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
if (SEL !== "srcfc_w12" || BEST_K !== "srcfc_w16" || NEAR.slice().sort().join() !== ["dstwin12", "srcfc_w12", "srcfc_w16", "srcfc_w8"].join() || AFTER_AREA.slice().sort().join() !== "srcfc_w12,srcfc_w8")
  throw new Error("selection rule gives " + SEL + " / near " + NEAR + " / level " + AFTER_LV + " / area " + AFTER_AREA + ", expected srcfc_w12");
const WK = ["srcfc_w8", "srcfc_w12", "srcfc_w16"];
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
  const y0 = 1.08, rh = 0.78, st = 0.83;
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
  banner(s, `结论：选 srcfc + 每核每链路读窗口 W=12（第 ${PG.chMech} 页）；srcfc 本身在本模型中无读收益，dstwin12 是更小的替代（第 ${PG.chX} 页）`, 4.47, 0.38, { size: 10 });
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
  const rows = [["场景", "说明", "热点比例 f", "热点 HA 数 N", "热点链路份额 s", "T_L（ns）", "T_HA（ns）", "下限（ns）", "约束级"]];
  SCENES.forEach((r) => {
    const uni = r.f === 0;
    rows.push([L(r.id, { bold: true, color: C.navy }), L(SC_NAME[r.id]), ctr(uni ? "—" : r.f), ctr(uni ? "—" : r.N), ctr(r.s.toFixed(4)),
      ctr(f0(r.tL), { bold: !hot(r) }), ctr(f0(r.tHA), { bold: hot(r) }), ctr(f0(r.bound), { bold: true, color: hot(r) ? C.red : C.navy }),
      L(hot(r) ? "HA 134 B/ns" : "Mux 链路 80 B/ns", { color: hot(r) ? C.red : C.ink, bold: hot(r) })]);
  });
  table(s, rows, 0.45, 1.06, 9.1, [0.6, 2.2, 0.8, 0.95, 0.9, 0.75, 0.8, 0.8, 1.3], { size: 9.5, rowH: [0.36].concat(Array(8).fill(0.25)), margin: 0.03 });
  card(s, 0.45, 3.52, 4.5, 1.36, C.navy, "下限 = max(3,072，T_L，T_HA)", [
    ["T_L = 24,576 · s：", "s = f + (1−f)/8，热点链路承担的份额（与 N 无关）"],
    ["T_HA = 88,034 · P：", "P = f/N + (1−f)/96，最忙 HA 的份额"],
    ["3,072：", "均匀时 Mux 链路的下限（8 链路 / top × 6 top × 80 B/ns）"],
  ], { size: 10, para: 2, titleGap: 0.27, titleSize: 10.5 });
  card(s, 5.05, 3.52, 4.5, 1.36, C.teal, "仿真系统：1 bottom + 6 top", [
    "= 12 die 系统中 bottom 0 的半边；每个 bottom 的负载相同，ns 下限不变",
    "比 12 die 快 2.3–3.2×，逐位可复现；12 die 数据只作核对",
  ], { size: 10, para: 3, titleGap: 0.27, titleSize: 10.5 });
  notes(s, "【备注：本页被移出的细节】",
    `常数：24,576 = ${f0(Q6)} B ÷ (${SYS6.top} top × ${LINK_BPN} B/ns)；88,034 = ${f0(Q6)} B ÷ ${HA_BPN} B/ns；3,072 = ${f0(Q6)} B ÷ (${SYS6.top} top × 8 链路 × ${LINK_BPN} B/ns)。均由 build_deck.js 按公式计算，并断言等于 3,072 / 8,448 / 13,824 / 22,467（±1 ns），且与 v4.json 的 scenes 一致。`,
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
    `来源：v4.json（make_v4.py ← out/noc_v4_6die_v4，1 bottom + 6 top，${V4_RUNS.ok_runs}/${V4_RUNS.expected_runs} 个运行）；格 = 对 off 的配对均值 Σcfg/Σoff − 1（负 = 更快），括号 = 种子数 n`,
    `只在 6 top die 内比较比值，不与 12 die 绝对数混用；每格 n=2–3 个种子（HR2 的 off、srcfc 为 6），均匀读 / 均匀写差异在种子噪声内（第 ${PG.limits2} 页）`);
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
  table(s, rows, 0.45, 1.06, 9.1, [1.1].concat(Array(SCENES.length).fill(1.0)), { size: 9, rowH: [0.5].concat(Array(rows.length - 1).fill(0.21)), margin: 0.01 });
  text(s, [
    { text: "红 / 青：|Δ| ≥ 5% 且逐种子同号；候选名颜色 = 改动级别（青 L0、黄 L1、红 L2，第 " + PG.cands + " 页）；★ = 选定（第 " + PG.select + " 页）。", options: { breakLine: true } },
    { text: `写场景：窗口类 = srcfc（写窗口 0），${ALT} = off；均匀读写各方案在噪声内；srcfc_rA / rB（调速率）无增益。` },
  ], 0.45, 4.55, 9.1, 0.36, { fontSize: 9, color: C.gray, valign: "top", paraSpaceAfter: 0 });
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
  card(s, 0.45, 1.06, 3.85, 2.18, C.navy, "决策规则（看数据前确定）", [
    ["① 性能：", "对 off 配对；关键 = HR1–HR3 增益；任一场景比 srcfc 慢 ≥5% 即淘汰"],
    ["② 面积：", "代理 = 1 + 状态位 / 10⁵，看相对 srcfc 的增量"],
    ["③ 改动量：", "L0 改参数 < L1 在 srcfc 上加计数器 < L2 换机制"],
    ["取法：", "与最优者差距在噪声内且满足约束的候选中，取（改动级别，面积）最小者"],
  ], { size: 10, para: 3, titleGap: 0.28, titleSize: 11 });
  card(s, 0.45, 3.32, 3.85, 0.78, C.teal, null, [
    [`选定 ${SEL}：`, `L1，面积 ${fmtA(AREA[SEL], 4)}（+${(AREA[SEL] - AREA.srcfc).toFixed(4)}）；与 srcfc_w8 同级同面积，按均匀读稳健性取 W=12`],
  ], { size: 10, para: 0, fill: C.tealLight });
  card(s, 0.45, 4.18, 3.85, 0.7, C.amber, null, [
    [`备选 ${ALT}：`, `读增益相同，L2，面积 ${fmtA(AREA[ALT], 4)}，写 = off；但替换 srcfc`],
  ], { size: 10, para: 0 });
  // ---- native scatter: x = area proxy, y = HR1-3 geometric-mean % vs off, marker shape = change level
  const pts = CANDS.map((k) => ({ k, g: hrGeo(k), lvl: LVL[k], x: AREA[k] })).filter((p) => p.g);
  const none = CANDS.filter((k) => !pts.some((p) => p.k === k));
  const X0 = 0.99, X1 = 1.21, PL = 5.15, PR = 9.45, PT = 1.75, PB = 4.12;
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
  text(s, "HR1–HR3 几何均，对 off（%，负 = 更快）", 4.4, 1.08, 5.15, 0.22, { fontSize: 9.5, bold: true, color: C.navy });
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
  let lx = 4.4;
  LG.forEach(([lv, t]) => {
    s.addShape(SHAPE[lv], { x: lx, y: 1.36, w: 0.12, h: 0.12, fill: { color: COL[lv] }, line: { color: COL[lv], width: 1 } });
    const w = 0.2 + textWidth(t, 9);
    text(s, t, lx + 0.17, 1.33, w, 0.18, { fontSize: 9, color: C.ink, valign: "middle" });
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
  const s = base("chMech", "③ 所选方案", `所选方案 ${SEL}：在 srcfc 上给每个核、每条 Mux 链路加读在途窗口 W=12`,
    "来源：TrafficGen.h（dst_win_read / link_inflight）、makespan_report.py 面积模型；示意图为机制说明，计数值不是仿真数据",
    `只加读窗口，不改 srcfc 原有逻辑；W 固定、不动态调整；写不受影响（第 ${PG.chRes} 页）`);
  // ---- illustrative diagram: one core, 8 per-link counters, window gate
  text(s, "示意：一个核（AIC 发 REQ 处）", 0.45, 1.06, 4.6, 0.22, { fontSize: 10, bold: true, color: C.navy });
  box(s, 0.45, 1.36, 1.25, 0.5, "读请求流\n按计划顺序", C.navyLight, C.navy, { size: 9 });
  arrow(s, 1.7, 1.61, 2.05, 1.61, C.navy);
  box(s, 2.05, 1.36, 1.1, 0.5, "队头目的链路\n< W ?", C.amberLight, "9A6A1F", { size: 9 });
  arrow(s, 3.15, 1.61, 3.5, 1.61, C.teal);
  text(s, "是：发出\n计数 +1", 3.5, 1.4, 0.8, 0.42, { fontSize: 9, color: C.teal, valign: "middle" });
  text(s, "否：队头等待\n（该链路已满）", 2.0, 1.9, 1.5, 0.32, { fontSize: 9, color: C.red });
  const cnt = [12, 7, 3, 12, 0, 5, 9, 2];   // illustrative counter values, link 0 and 3 are full
  for (let i = 0; i < 8; i++) {
    const full = cnt[i] >= 12;
    box(s, 0.45 + i * 0.57, 2.42, 0.5, 0.42, `L${i}\n${cnt[i]}/12`, full ? C.redLight : C.tealLight, full ? C.red : C.teal, { size: 8.5 });
  }
  text(s, "每核 8 个计数器（每条 3DIO Mux 链路一个）；发出时 +1，读的最后一个数据 beat 返回时 −1", 0.45, 2.9, 4.5, 0.36, { fontSize: 9, color: C.gray });
  arrow(s, 2.7, 3.3, 2.7, 3.6, C.gray);
  box(s, 0.45, 3.6, 4.56, 0.5, "8 条 Mux 链路：每条每方向 80 B/ns（读路径最窄）", C.redLight, C.red, { size: 9.5 });
  text(s, "窗口让每条链路上的在途读有上限，环不再被灌满（崩塌机理见第 " + PG.mech + " 页）。", 0.45, 4.2, 4.56, 0.4, { fontSize: 10, color: C.ink });
  card(s, 5.25, 1.06, 4.3, 1.28, C.teal, "为什么从瓶颈出发", [
    ["瓶颈：", `Mux 链路 80 B/ns 最窄；hotspot 时热点集中在少数链路（第 ${PG.scenes} 页）`],
    ["做法：", "在 AIC 发 REQ 处按目的链路限流，让在途请求数与该链路容量匹配"],
  ], { size: 10, para: 3, titleGap: 0.3, titleSize: 11 });
  card(s, 5.25, 2.42, 4.3, 1.1, C.amber, `相对 srcfc 改了什么（${LVL_TXT.L1.slice(0, 2)}）`, [
    ["新增：", `每核 8 个窗口计数器 + 发射处比较（面积代理 +${(AREA[SEL] - AREA.srcfc).toFixed(4)}）`],
    ["不动：", "srcfc 的 ring 限速逻辑及其参数"],
  ], { size: 10, para: 3, titleGap: 0.3, titleSize: 11 });
  card(s, 5.25, 3.6, 4.3, 1.2, C.red, "这个方案不做什么", [
    ["写：", "写窗口为 0，写路径与 srcfc 逐位相同"],
    ["动态 W：", "W 固定为 12，不随负载调整；不另加发射顺序上的改动"],
  ], { size: 10, para: 3, titleGap: 0.3, titleSize: 11 });
  notes(s, "【备注：本页被移出的细节】",
    "计数器语义（TrafficGen.h）：link_inflight[link] 在发出读请求时 +1，读的最后一个数据 beat 返回时 −1；队头请求的目的链路 link_inflight ≥ W 时队头等待，按端口各自判断（dst_win_port = 1）；写窗口 dst_win_write = 0，写路径不受限，写结果与 srcfc 逐位相同（第 " + PG.chRes + " 页的一致性检查）。",
    "示意图中的计数值（12 / 7 / 3 …）是为说明机制随手取的，不来自仿真。",
    `面积：窗口逻辑按 data_v3.json area_detail 的公式 (8 + 2 + 8) × bit_length(W) × 120 核 = ${dwArea(12).bits} 位（W=12 为 4 位）；srcfc 为 ${SRC_BITS} 位；合计 ${SRC_BITS + dwArea(12).bits} 位 → 面积代理 ${fmtA(AREA[SEL], 4)}（1 + 位数 / 10⁵；沿用 12 die 的 120 核常数，6 top die 仿真不改面积口径）。没有 RTL 时序证据，面积只是代理。`);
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

// ---------------------------------------------------------------- 19 limits (1): configuration, baselines, builds, reproducibility
{
  const L = (t, o = {}) => ({ text: t, options: Object.assign({ align: "left" }, o) });
  const row = (a, b, c, d, hot) => [L(a, { bold: true, color: hot ? C.red : C.navy }), L(b), L(c), L(d)];
  const s = base("limits", "④ 局限与结论", "局限（1）：硬件取值、基线方案、构建与可复现性",
    "来源：hw_audit.md 与附录 C、inert_schemes.md（代码与运行目录核查）、data_v3_final_notes.md、out/noc_ctl_*_v3 对照批（12 die 可复现性）、v4_feasibility.md",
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
    row("12 die 与 6 top die 数据不混用",
      "12 die v3 数据来自三个构建 9c6f06eb / 8db82e46 / e6bfb0cd；6 top die 是 12 die 的 bottom 0 半边，12 die 的 makespan = 两半边之最大值",
      "6 top die ≤ 12 die，绝对数不混表；12 die 只作核对（第 " + PG.scenes + " 页）", "分开呈现"),
    row("12 die 均匀读运行间不可复现",
      `12 die off 均匀读 order 种子 1 在不同批次得 ${REPRO_OK ? REPRO_NS.map((v) => f0(v)).join(" / ") : "—"} ns（极差 ${REPRO_SPREAD.toFixed(0)}%，约 ±${(REPRO_SPREAD / 2).toFixed(0)}%）；原因未查明；6 top die 的 UR off 种子 1 在并发 2 与 10 下逐位相同`,
      "均匀读只按多种子均值作统计判断，不据单格判断 srcfc / 窗口方案的快慢", "12 die 原因待查", true),
  ], 0.45, 1.06, 9.1, [1.3, 4.2, 2.5, 1.1], { size: 10, rowH: [0.28, 0.66, 0.66, 0.66, 0.56, 0.7], margin: 0.035 });
  notes(s, "【备注：本页被移出的完整证据】",
    "未确认的硬件取值：核数——仿真 10 core × 2 端口 = 20 AIC 端口 / top，文档写 24 core；HA 96 个，DAW 只列 94 个；HA 时钟仿真 1.8、hardware_setup.md 写 2.2 GHz；top 3DIO 为合成（真实 top manyring 无 3DIO 设备）。影响总工作量与绝对 makespan；Mux 80 B/ns 的容量上限与下限推导不依赖它们。",
    "未确认的模型取值与其他假设：令牌桶 224/256、桶深 16 为推断；面积位宽与上限 1.3 是模型值；srcfc 参数 112/128、窗口 16、传播 3 跳（文档 72/128、64、8，默认关闭）；按序遍历 96 HA、HBM 延迟 0、只用子通道 0、开环每对 HA 2 笔（闭环 4 笔）。srcfc 类结果与面积排序依赖这些取值。",
    `基线方案机制未生效：aimd / hat / ecn / deficit：读结果由 experiment_srcfc 静态速率决定，控制器速率未作用于读（srcfc 对读未启用，控制器挂在 bottom die；旧数据行为相同）。tagwin：e-tag 压力低于目标（采样步长 25），${INERT.tagwinEqOff}/${FOUR.length} 个基本操作与 off 逐位相同；admit_raw 成员索引隐患只影响首个 top die。dbid：读上 FCFS = HA 回复顺序，与 off 逐位相同。作为基线不在本轮修复；修复后需重测；结果按测得值呈现。`,
    "12 die 构建：pareto4 = 9c6f06eb；robust / oldsch = 8db82e46；对照批 noc_ctl = e6bfb0cd / 8db82e46；跨构建只做轻度核对：srcfc = srcfcp1，以及 2 top die 的 9 文件逐字节检查。6 top die 的新数据（out/noc_v4_6die_v4，部分由 out/noc_feas6_v4 的同配置运行复用）与 12 die 不混表。",
    REPRO_TXT + "。" + REPRO_P1 + "。目录路径长度已排除，二进制 8db82e46 与 e6bfb0cd 在同一环境下结果相同，原因未查明。均匀读噪声 ±8–10%，同一批 off 与 offp1 逐位相同（种子 1、4），均匀读上二者的差异与运行间变化无法区分。6 top die：UR off 种子 1 的 " + nsFmt(V4.cells.UR.off.seeds["1"]) + " ns 在并发 2（重跑两次）与并发 10 的批次中逐位相同（v4_feasibility.md §2）；12 die 里 off 与 offp1 的差异是否来自 bottom 7 半边尚不能判断。");
}

// ---------------------------------------------------------------- limits (2): strength of evidence, applicability
{
  const L = (t, o = {}) => ({ text: t, options: Object.assign({ align: "left" }, o) });
  const row = (a, b, c, d) => [L(a, { bold: true, color: C.navy }), L(b), L(c), L(d)];
  const nseeds = (sc) => V4.scenes[sc].expected_seeds.length;
  const s = base("limits2", "④ 局限与结论", "局限（2）：证据强度与适用范围",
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
    row("选择与对比口径",
      "选择规则（性能 → 面积 → 改动量）在看数据前确定；面积代理 = 1 + 位数 / 10⁵，不是综合面积；incast 三级是设定的 f、N 组合；写场景中读窗口候选按构造不起作用",
      "候选之间差距小于噪声时，由面积与改动量决定", "—"),
  ], 0.45, 1.06, 9.1, [1.3, 4.3, 2.4, 1.1], { size: 10, rowH: [0.28, 0.78, 0.66, 0.66, 0.78], margin: 0.035 });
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
      `规则（第 ${PG.select} 页）：性能 → 面积 → 相对 srcfc 的改动量。${SEL} = srcfc + 每核每链路读窗口 W=12（L1，面积 ${fmtA(AREA[SEL], 4)}，比 srcfc +${(AREA[SEL] - AREA.srcfc).toFixed(4)}）：HR1 / HR2 / HR3 对 off ${HR3S.map((sc) => pp(SELV[sc].vo.mean_pct, 0)).join(" / ")}，写与 srcfc 逐位相同；srcfc 单独无读收益；备选 ${ALT}（L2，面积 ${fmtA(AREA[ALT], 4)}，读增益相同，但替换 srcfc）`],
  ];
  items.forEach(([col, t, v, lab, b], i) => {
    const y = 1.06 + i * 0.87, h = 0.82;
    s.addShape(pres.shapes.RECTANGLE, { x: 0.45, y, w: 9.1, h, fill: { color: C.white }, line: { color: C.line, width: 0.75 } });
    s.addShape(pres.shapes.RECTANGLE, { x: 0.45, y, w: 0.07, h, fill: { color: col }, line: { color: col } });
    text(s, t, 0.62, y + 0.05, 2.6, 0.24, { fontSize: 10.5, bold: true, color: col });
    text(s, v, 0.62, y + 0.3, 1.3, 0.3, { fontSize: 16, bold: true, color: col, valign: "middle", fit: "shrink" });
    text(s, lab, 0.62, y + 0.6, 2.6, 0.2, { fontSize: 9, color: C.gray });
    text(s, b, 3.3, y + 0.03, 6.15, h - 0.06, { fontSize: 10, valign: "middle" });
  });
  card(s, 0.45, 3.7, 9.1, 1.18, C.amber, "4 · 下一步（均未验证）", [
    ["(a) 补样本与实现核对：", "所选方案每格 n=2–3 个种子，补种子；W 在真实地址交织下重调；窗口逻辑的 RTL 时序与面积"],
    ["(b) 补对照：", "查明 12 die 均匀读运行间差异的原因；其余方案补多种子"],
    ["(c) 修复并重测基线：", "让 aimd / hat / ecn / deficit 的速率作用于读，修 tagwin 的成员索引"],
    ["(d) 硬件确认：", "10 vs 24 core 等；所选方案的面积与时序"],
  ], { size: 10, para: 1, titleGap: 0.26, titleSize: 10.5 });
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
  ], { size: 10, para: 5, titleGap: 0.28, titleSize: 10.5 });
  card(s, 5.05, 1.06, 4.5, 3.75, C.teal, "复现（数据脚本不启动仿真）", [
    ["数据：", "python3 docs/srcfc_ca_model/make_v4.py（v4.json，容忍部分数据）；12 die 背景：bash regen_v3.sh；python3 make_mech_v3.py"],
    ["图：", "MPLCONFIGDIR=/tmp/mpl <venv>/bin/python make_figs.py curves mech topology（选择图由 build_deck.js 直接绘制）"],
    ["幻灯片：", "node build_deck.js（DECK_OUT 可改输出；数据不全时打印缺格警告并继续）；soffice --headless --convert-to pdf"],
    ["环境变量：", "V3_OUT_ROOT、V3_JSON_DIR；仿真侧 SOC_TOP_DIES=6、SOC_ROBUST_HOT_PATTERNS、SOC_ROBUST_INJECT_SEEDS_W（collapse_batch.py）"],
    ["数据补齐后：", "重跑 make_v4.py 与 node build_deck.js；第 " + PG.cmp + "、" + PG.select + " 页自动更新"],
  ], { size: 10, para: 5, titleGap: 0.28, titleSize: 10.5 });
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

