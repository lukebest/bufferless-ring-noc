// Builds docs/srcfc_ca_model/源端流控_CA_model_研究.pptx (21 slides).
// Inputs (all re-simulated "v3" data, no hand-typed result numbers): data_v3.json, robust_v3.json, coll_v3.json, dstwin_sweep_v3.json,
// load_curve_v3.json, mech_v3.json, scope_v3.json, etag_scope_v3.json, la_abl_v3.json (W/L ablation; unfinished cells are shown as pending),
// alw_screen.json (qualitative only), figs/*.png (make_figs.py).
// Run: cd docs/srcfc_ca_model && node build_deck.js   (needs the pptxgenjs module, resolved from the node path)
// Rebuild after the ablation batch ends: bash regen_v3.sh; make_figs.py la_abl; node build_deck.js.
const fs = require("fs");
const path = require("path");
const pptxgen = require("pptxgenjs");

const HERE = __dirname;
const FIGS = path.join(HERE, "figs");
const readJson = (p) => JSON.parse(fs.readFileSync(p, "utf8"));
const DV3 = readJson(path.join(HERE, "data_v3.json"));    // re-simulated seed-0 table (corrected configuration)
const LC = readJson(path.join(HERE, "load_curve_v3.json"));            // open-loop load curve, 40 points (pass 2a)
const RB = readJson(path.join(HERE, "robust_v3.json"));                 // multi-seed four ops (pass 2b)
const CV = readJson(path.join(HERE, "coll_v3.json"));                   // collectives, jitter seeds (pass 2b)
const SW = readJson(path.join(HERE, "dstwin_sweep_v3.json"));           // seed-0 window sweep incl. port-1 points (pass 2b)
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
const ORDER = ["cover", "summary", "hw", "method", "bound", "curves", "mech", "little", "cands", "cmp4", "cmpcoll", "select",
  "la_idea", "la_result", "uarch", "param", "limits", "limits2", "concl", "appA", "appB"];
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
const SCENE_LABEL = Object.assign({
  broadcast: "broadcast", gather: "gather", reduce: "reduce", allgather: "allgather",
  allreduce: "allreduce", alltoall: "alltoall", broadcast_c32: "broadcast×32",
  gather_c32: "gather×32", reduce_c32: "reduce×32", allgather_c4: "allgather×4",
  allreduce_c32: "allreduce×32",
}, OP_LABEL);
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
// Little's law at the sampled peak: in-flight txns = goodput x avg latency / 512 B; per core = / 120
const NEED_U = (PK.ur.goodput * PK.ur.lat / 512) / 120, NEED_H = (PK.hr.goodput * PK.hr.lat / 512) / 120;   // must match fig_bdp in make_figs.py
const OUT_XU = (512 / NEED_U).toFixed(0), OUT_XH = (512 / NEED_H).toFixed(0);
const HOLD_BITS = 240 * 8;                                       // conservative per-port hold register
const fmtA = (v, d = 3) => (v === null || v === undefined ? "—" : v.toFixed(d));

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

// ============================================================================================
// PASS 2b — candidates / four ops / collectives / selection. Numbers come from robust_v3.json (RB), coll_v3.json (CV),
// data_v3.json (DV3), dstwin_sweep_v3.json (SW), alw_screen.json (ALW). No number on these four slides is typed in.
// ============================================================================================
const FOUR = ["uniform_read", "uniform_write", "hotspot_read", "hotspot_write"];
const R3 = (op, cfg) => RB.four_ops[op].schemes[cfg];
const C3 = (sc, cfg) => CV.scenes[sc].schemes[cfg];
const CSUM3 = (cfg) => CV.summary[cfg].vs_off;
const COLL3 = CV.collective_scenes;
const A3 = DV3.area_detail;
const bitLen = (w) => w.toString(2).length;
const dwArea = (W) => { const bits = (8 + 2 + 8) * bitLen(W) * 120; return { proxy: 1 + bits / 1e5, cons: 1 + (bits + HOLD_BITS) / 1e5 }; };
if (COLL3.length !== 7 || COLL3.some((s) => /c32|^broadcast_/.test(s))) throw new Error("coll_v3.json collective list changed: " + COLL3);
if (!CV.complete || !RB.completeness.complete) throw new Error("robust_v3 / coll_v3 incomplete");
if (Math.abs(dwArea(12).proxy - A3.rec.proxy) > 5e-5 || Math.abs(dwArea(16).proxy - A3.rec.w16) > 5e-5 ||
  Math.abs(dwArea(16).proxy - A3.la16.proxy) > 5e-5 || Math.abs(dwArea(12).cons - A3.rec.conservative) > 5e-5 ||
  Math.abs(dwArea(16).cons - A3.la16.conservative) > 5e-5) throw new Error("dstwin W-formula area mismatch with data_v3.area_detail");
if (RB.checks.write_la16_fix.max_abs_diff_vs_offp1_ns !== 0) throw new Error("la16 writes are not identical to offp1");

// display name -> source. ROB: robust_v3 four-op config (multi-seed); D3: data_v3 seed-0 scheme (single seed);
// SWK: dstwin_sweep_v3 key (port 0, seed 0, read scenes only). COLLK: coll_v3 config.
const ROB = { srcfc: "srcfc", etag_fc: "etag_fc", itag_age: "itag_age", itag_deficit: "itag_deficit", dstwin12: "rec", la16: "la16" };
const D3S = { deficit: "deficit", aimd: "aimd_t20", hat: "hat_t50", ecn: "ecn_t25", tagwin: "tagwin", dbid: "dbid" };
const SWK = { dstwin8: "off_dw8", dstwin16: "off_dw16" };
const COLLK = { srcfc: "srcfc", deficit: "deficit", aimd: "aimd_t20", hat: "hat_t50", ecn: "ecn_t25", tagwin: "tagwin", dbid: "dbid",
  itag_age: "itag_age", itag_deficit: "itag_deficit", etag_fc: "etag_fc", dstwin8: "w8", dstwin12: "rec", dstwin16: "w16", la16: "la16" };
function fourCell(name, op) {
  if (name === "off" || name === "offp1") { const b = R3(op, name); return { kind: "base", n: b.n, mean: b.mean }; }
  if (name in ROB) {
    const p = R3(op, ROB[name]).vs_off;
    if (!p || !p.n) return { kind: "none" };
    const ps = Object.values(p.per_seed_pct);
    return { kind: "multi", pct: p.mean_pct, n: p.n, worst: p.worst_pct, best: p.best_pct, ref: p.ref, same: ps.every((v) => v < 0) || ps.every((v) => v > 0) };
  }
  if (name in D3S) return { kind: "single", pct: (DV3.makespan[op][D3S[name]] / DV3.makespan[op].off - 1) * 100, n: 1, ref: "off" };
  if (name in SWK) {
    if (!op.endsWith("_read")) return { kind: "none" };
    const sc = SW.scenes[op];
    return { kind: "single", pct: (sc[SWK[name]].makespan / sc.off.makespan - 1) * 100, n: 1, ref: "off" };
  }
  throw new Error("unknown scheme " + name);
}
const collNRange = (name) => {
  const ns = COLL3.map((sc) => C3(sc, COLLK[name]).n), lo = Math.min(...ns), hi = Math.max(...ns);
  return lo === hi ? String(lo) : `${lo}–${hi}`;
};
const collWorstSeed = (name) => Math.max(...COLL3.map((sc) => Math.max(...Object.values(C3(sc, COLLK[name]).vs_off.per_seed_pct))));
const collBestSeed = (name) => Math.min(...COLL3.map((sc) => Math.min(...Object.values(C3(sc, COLLK[name]).vs_off.per_seed_pct))));
const pct1 = (v) => pp(v, 1);
// selection criteria evaluated once from the data: hotspot read at least 40% faster, collective geomean < 0 and worst scene <= +1%
const HR_PCT = (n) => fourCell(n, "hotspot_read").pct;
const GEO = (n) => CSUM3(COLLK[n]).geomean_pct, WORST = (n) => CSUM3(COLLK[n]).worst_pct;
const PASS_ALL = Object.keys(COLLK).filter((n) => HR_PCT(n) <= -40 && GEO(n) < 0 && WORST(n) <= 1);
if (PASS_ALL.join() !== "la16") throw new Error("selection claim 'only la16' no longer holds: " + PASS_ALL);
const HR_WIN = Object.keys(COLLK).filter((n) => HR_PCT(n) <= -40);      // hotspot-read winners (dstwin family + la16)
const UR_RANGE = Object.keys(RB.four_ops.uniform_read.schemes).map((k) => R3("uniform_read", k)).filter((b) => b.n >= 5).map((b) => (b.max - b.min) / b.mean * 100);
const HR_WIN_RANGE = ["rec", "la16"].map((k) => { const b = R3("hotspot_read", k); return (b.max - b.min) / b.mean * 100; });
const ALW = readJson(path.join(HERE, "alw_screen.json"));
const alwRange = (prefix, f) => { const v = Object.keys(ALW.criteria).filter((k) => k.startsWith(prefix)).map((k) => f(ALW.criteria[k])); return [Math.min(...v), Math.max(...v)]; };
const alwHotVsOff = (prefix) => { const v = Object.keys(ALW.criteria).filter((k) => k.startsWith(prefix)).map((k) => ALW.configs[k].scenes.hotspot_read.vs_off_pct); return [Math.min(...v), Math.max(...v)]; };
const rg1 = (a, d = 1) => (pp(a[0], d) === pp(a[1], d) ? `约 ${pp(a[0], d)}` : `${pp(a[0], d)}~${pp(a[1], d)}`);


// ============================================================================================
// PASS 2c-1 — selected scheme la16: principle / result / microarchitecture / ablation / limits / conclusions / appendices.
// Every number below is read from robust_v3.json (RB), coll_v3.json (CV), data_v3.json (DV3), dstwin_sweep_v3.json (SW),
// la_abl_v3.json (LA), scope_v3 / etag_scope_v3 (SCOPE / ETAG_SCOPE), mech_v3.json (MECH) or computed from them.
// ============================================================================================
const LA = readJson(path.join(HERE, "la_abl_v3.json"));                 // W / L ablation (batch may be unfinished)
const SCOPE = readJson(path.join(HERE, "scope_v3.json"));
const ETAG_SCOPE = readJson(path.join(HERE, "etag_scope_v3.json"));
const W_LA = 16, L_LA = 16;                                              // the selected configuration (robust_v3 'la16')
const BOUND4 = (op) => RB.four_ops[op].bound_ns;
const nsFmt = (v) => v.toLocaleString("en-US", { minimumFractionDigits: 0, maximumFractionDigits: 1 });
const sameSign = (xs) => xs.length > 0 && (xs.every((v) => v < 0) || xs.every((v) => v > 0));
// paired comparison of two robust_v3 configs on their common seeds: sum(a) / sum(b) - 1
function pairedVs(op, a, b) {
  const A = R3(op, a).seeds, B = R3(op, b).seeds;
  const com = Object.keys(A).filter((k) => k in B);
  if (!com.length) return { n: 0 };
  const sa = com.reduce((s, k) => s + A[k], 0), sb = com.reduce((s, k) => s + B[k], 0);
  const per = com.map((k) => (A[k] / B[k] - 1) * 100);
  return { n: com.length, pct: (sa / sb - 1) * 100, worst: Math.max(...per), best: Math.min(...per), same: sameSign(per) };
}
// a vs_off / vs_srcfc block of robust_v3 / coll_v3 -> the same shape
const blockOf = (p) => {
  if (!p || !p.n) return { n: 0 };
  const per = p.per_seed_pct ? Object.values(p.per_seed_pct) : [];
  return { n: p.n, pct: p.mean_pct, worst: p.worst_pct, best: p.best_pct, same: sameSign(per), conf: !!p.confounded };
};
// cell text "−45.8% (3)"; red / teal only when |mean| >= 5% and every paired seed has the same sign
function pc(c, o = {}) {
  if (!c || !c.n) return ctr(o.none || "未测", { color: C.gray });
  const big = Math.abs(c.pct) >= 5 && c.same;
  if (Math.abs(c.pct) < 0.05 && c.worst === 0 && c.best === 0) return ctr(`0 (${c.n})`, Object.assign({ color: C.ink }, o.opt || {}));
  return ctr(`${pp(c.pct, o.d || 1)} (${c.n})`, Object.assign({ color: big ? (c.pct < 0 ? C.teal : C.red) : C.ink, bold: big }, o.opt || {}));
}
// la16 / dstwin12 shortcuts
const LA_HR = blockOf(R3("hotspot_read", "la16").vs_off), DW_HR = blockOf(R3("hotspot_read", "rec").vs_off);
const LA_UR = blockOf(R3("uniform_read", "la16").vs_off), DW_UR = blockOf(R3("uniform_read", "rec").vs_off);
const LA_HR_SRC = blockOf(R3("hotspot_read", "la16").vs_srcfc);
const LA_COLL = CSUM3("la16"), DW_COLL = CSUM3("rec"), W16_COLL = CSUM3("w16"), W8_COLL = CSUM3("w8"), SRC_COLL = CSUM3("srcfc");
const COLL_ROW = (sc, cfg) => blockOf(C3(sc, cfg).vs_off);
const COLL_PER = (sc, cfg) => Object.keys(C3(sc, cfg).vs_off.per_seed_pct).sort().map((k) => C3(sc, cfg).vs_off.per_seed_pct[k]);
const AG4 = (cfg) => C3("allgather_c4", cfg).vs_off.mean_pct;
const GATHER_RATE = CV.root_read_rate.info_gather_phase1_seed0;          // B/ns, phase-1 read rate of gather, seed 0 (informational)
const AREA_LA = A3.la16, AREA_DW = A3.rec;
const LINK_B = 10 * W_LA * 512;                                          // bytes a top die's 10 cores can have in flight toward one link
const LA_DONE = LA.completeness.ok, LA_TOT = LA.completeness.expected;
// consistency check w16L16 vs la16 recorded by make_la_abl_v3.py
const LA_CONS = LA.consistency_w16L16_vs_la16;
// the older microarchitecture variants of the top-3 schemes (data_v3 'uarch'): ua vs plain, ua vs off
function uarchStat(sch) {
  const rows = Object.keys(DV3.uarch).filter((sc) => DV3.uarch[sc][`${sch}_ua`] != null);
  const eq = rows.filter((sc) => Math.abs(DV3.uarch[sc][`${sch}_ua`] - DV3.makespan[sc][sch]) < 1e-6).length;
  const geo = (f) => (Math.exp(rows.reduce((s, sc) => s + Math.log(f(sc)), 0) / rows.length) - 1) * 100;
  return { n: rows.length, eq, vsOff: geo((sc) => DV3.uarch[sc][`${sch}_ua`] / DV3.makespan[sc].off), vsPlain: geo((sc) => DV3.uarch[sc][`${sch}_ua`] / DV3.makespan[sc][sch]) };
}
const UA_TOP3 = DV3.uarch_schemes.map((k) => k.replace(/_ua$/, ""));
const UA_NEXP = Object.keys(DV3.uarch).length * UA_TOP3.length;           // 10 rank scenes x 3 schemes = 30
const UA_DONE = DV3.completeness.uarch.ok;
// single-sample screen of one scheme over the 11 scenes of data_v3.json (seed 0; hotspot seed 1)
function screen11(k) {
  const scs = DV3.scenes.filter((sc) => DV3.makespan[sc][k] != null);
  const r = scs.map((sc) => DV3.makespan[sc][k] / DV3.makespan[sc].off);
  let w = 0, t = 0, l = 0;
  r.forEach((v) => { if (v < 0.9995) w += 1; else if (v > 1.0005) l += 1; else t += 1; });
  return { n: scs.length, w, t, l, best: (Math.min(...r) - 1) * 100, worst: (Math.max(...r) - 1) * 100, geo: (Math.exp(r.reduce((s, v) => s + Math.log(v), 0) / r.length) - 1) * 100 };
}
const frontCount3 = (k) => DV3.scenes.filter((sc) => (DV3.front[sc] || []).includes(k)).length;
// facts of inert_schemes.md that are checked against the data at build time
const SEED0 = DV3.makespan;
const INERT = {
  tagwinEqOff: DV3.scenes.filter((sc) => SEED0[sc].tagwin === SEED0[sc].off).length,
  dbidEqOff: ["uniform_read", "hotspot_read"].filter((sc) => SEED0[sc].dbid === SEED0[sc].off).length,
  fourHrEqSrcfc: ["deficit", "aimd_t20", "hat_t50", "ecn_t25"].every((k) => SEED0.hotspot_read[k] === SEED0.hotspot_read.srcfc),
  fourUrEqEachOther: ["deficit", "aimd_t20", "hat_t50", "ecn_t25"].every((k) => SEED0.uniform_read[k] === SEED0.uniform_read.deficit),
};
if (!INERT.fourHrEqSrcfc || INERT.tagwinEqOff !== DV3.scenes.length || INERT.dbidEqOff !== 2) throw new Error("inert-scheme facts of inert_schemes.md no longer match data_v3.json: " + JSON.stringify(INERT));
const rngOf = (op, from) => { const g = curveOf(op).slice(from).map((p) => p[1]); return [Math.min(...g), Math.max(...g)]; };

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

// ---------------------------------------------------------------- 2 summary (executive summary = the 5 revision points)
{
  const s = base("summary", "概要", "概要：五个修订要点与结论",
    "数字来源：data_v3.json（闭环 off 种子 0）、load_curve_v3.json、mech_v3.json、robust_v3.json（四操作多种子）、coll_v3.json（集合通信 3 个 jitter 种子）；构建与单样本说明见第 " + PG.limits + " 页");
  const urCol = rngOf("uniform_read", LC.probs.findIndex((x) => x === 0.125));
  const hrCol = rngOf("hotspot_read", LC.probs.findIndex((x) => x === 0.03125));
  const oth = ["srcfc", "etag_fc", "itag_age", "itag_deficit"].map((k) => `${k} ${pp(blockOf(R3("hotspot_read", k).vs_off).pct)}`).join("、");
  const rows = [
    [C.navy, "① 硬件一致性", `第 ${PG.hw} 页`, "80 B/ns", "3DIO Mux 链路，读路径上最窄的一级",
      `按最新文档与配置重建：bottom flit 128 B、真实环链路延迟表、真实 top 环；容量上限 ${f0(CAP("uniform_read"))} / ${f0(CAP("hotspot_read"))} B/ns，理论下限 ${f0(DV3.bound_ns.uniform_read)} / ${f0(DV3.bound_ns.hotspot_read)} ns（均匀 / hotspot）。10 vs 24 core、HA 数与时钟、top 3DIO 合成等未确认项见第 ${PG.limits} 页。`],
    [C.teal, "② 开环与闭环", `第 ${PG.method}、${PG.curves} 页`, x2(DV3.makespan.hotspot_read.off / DV3.bound_ns.hotspot_read), "hotspot 读闭环 off / 下限（种子 1，单样本）",
      `开环看网络能消化多少：均匀读峰值 ${f0(PK.ur.goodput)} B/ns（上限的 ${pc0(PK.ur.goodput / CAP("uniform_read"))}），P ≥ 1/8 降到 ${f0(urCol[0])}–${f0(urCol[1])}；hotspot 读峰值 ${f0(PK.hr.goodput)}，P ≥ 1/32 降到 ${f0(hrCol[0])}–${f0(hrCol[1])}；写不崩塌。方案比较用闭环（固定工作量看 makespan）。`],
    [C.red, "③ 崩塌的瓶颈解释", `第 ${PG.mech}、${PG.little} 页`, `${OUT_XU}× / ${OUT_XH}×`, "硬件 outstanding 512 相对峰值所需（均匀 / hotspot）",
      `超过上限后 Dat flit 在 bottom 环绕圈（${f0(MECH.ur_p16.ring.bot_Dat.flits)} → ${f0(MECH.ur_p1.ring.bot_Dat.flits)} 个），Req 进不了环（credit 为 0 的 AIC 端口 ${MECH.ur_p1.aic_ports_req_credit0}/${MECH.ur_p1.aic_ports_sending}），Mux 消息率反而 ${MECH.ur_p16.mux_msg_per_ns.toFixed(1)} → ${MECH.ur_p1.mux_msg_per_ns.toFixed(1)} /ns。这些计数同时出现，不能区分先后。`],
    [C.purple, "④ la16 的设计与验证", `第 ${PG.la_idea}、${PG.uarch} 页`, `${fmtA(AREA_LA.proxy)}+`, "面积代理（不含前瞻缓冲，未建模）",
      `每核每链路读窗口 W=${W_LA} 限制在途量（瓶颈是 Mux 链路），加前瞻发射 L=${L_LA}：队头链路满时越过，发首个有空位的请求。写不受影响（与 off 逐种子相同，最大差 ${RB.checks.write_la16_fix.max_abs_diff_vs_offp1_ns.toFixed(1)} ns，${RB.checks.write_la16_fix.n_pairs} 对）；L ≥ 2 时各 HA 收到的请求数与 L 无关（la_verify.md）。`],
    [C.amber, "⑤ 结果", `第 ${PG.select}、${PG.la_result} 页`, pp(LA_HR.pct), `hotspot 读，la16 相对 offp1（n=${LA_HR.n}）；相对 srcfc ${pp(LA_HR_SRC.pct)}`,
      `集合通信 7 场景几何平均 ${pp(LA_COLL.geomean_pct, 2)}、最差场景 ${pp(LA_COLL.worst_pct)}（dstwin12 ${pp(DW_COLL.geomean_pct)} / ${pp(DW_COLL.worst_pct)}）；均匀读 ${pp(LA_UR.pct)}（n=${LA_UR.n}，在 ±~10% 噪声内）；写 = off。其余方案 hotspot 读（相对 off）：${oth}，无同号收益。`],
  ];
  const y0 = 1.08, rh = 0.68, st = 0.72;
  rows.forEach(([col, head, pg, val, lab, body], i) => {
    const y = y0 + i * st;
    s.addShape(pres.shapes.RECTANGLE, { x: 0.45, y, w: 9.1, h: rh, fill: { color: C.white }, line: { color: C.line, width: 0.75 } });
    s.addShape(pres.shapes.RECTANGLE, { x: 0.45, y, w: 0.07, h: rh, fill: { color: col }, line: { color: col } });
    text(s, head, 0.62, y + 0.05, 1.75, 0.22, { fontSize: 10.5, bold: true, color: col });
    text(s, pg, 0.62, y + 0.28, 1.75, 0.2, { fontSize: 8.5, color: C.gray });
    text(s, val, 2.3, y + 0.03, 1.35, 0.34, { fontSize: 16, bold: true, color: col, valign: "middle", fit: "shrink" });
    text(s, lab, 2.3, y + 0.36, 1.35, 0.3, { fontSize: 8.5, color: C.gray });
    text(s, body, 3.75, y + 0.03, 5.72, rh - 0.05, { fontSize: 8.8, valign: "middle" });
  });
  banner(s, `选择 la16：hotspot 读 ${pp(LA_HR.pct)}，集合通信几何平均 ${pp(LA_COLL.geomean_pct, 2)}，最差场景 ${pp(LA_COLL.worst_pct)}，写 = off。证据边界：其余方案多为单样本、部分基线方案机制未生效、若干硬件取值未确认、前瞻改变请求发射次序且面积未估计（第 ${PG.limits} 页）。`, 4.72, 0.44, { size: 9 });
}

// ---------------------------------------------------------------- 3 hardware conditions
{
  const s = base("hw", "背景", "硬件条件：仿真用了什么、依据是什么",
    "来源：docs/ 下 topology、noc_setup、hardware_setup、flowcontrol_setup（.md）、bottom_manyring.csv、bottom_daw.cfg、Network_parameter*.csv、top_ring_cfg；\n仿真配置由 tests/soc_sim/gen_config.py 生成，推断与冲突记录在各运行的 config/assumptions.json");
  img(s, "topology.png", 0.45, 1.05, 3.0, 1.62, "left");
  text(s, "T1–T13 为 top die 编号（沿用 topology.md，7 是 bottom 的编号）：bottom 0 挂 T1–T6，bottom 7 挂 T8–T13。本研究流量不从 COC 发出。",
    0.45, 2.72, 3.0, 0.5, { fontSize: 7.4, color: C.gray });
  const TAG = { real: ["真实", C.teal], infer: ["推断", "9A6A1F"], assume: ["假设", C.red], exp: ["实验配置", C.purple] };
  const tagged = (...parts) => {
    const runs = [];
    parts.forEach(([kind, body], i) => {
      runs.push({ text: TAG[kind][0] + "：", options: { bold: true, color: TAG[kind][1] } });
      runs.push({ text: body + (i < parts.length - 1 ? "；" : ""), options: { color: C.ink } });
    });
    return { text: runs, options: { align: "left", fontSize: 7.1 } };
  };
  const L = (t, o = {}) => ({ text: t, options: Object.assign({ align: "left", fontSize: 7.5 }, o) });
  text(s, [
    { text: "标记：", options: { bold: true, color: C.navy } },
    { text: "真实", options: { bold: true, color: C.teal } }, { text: " 取自文档或配置文件的原值；" },
    { text: "推断", options: { bold: true, color: "9A6A1F" } }, { text: " 文档没有直接给出，由我们解读；", options: { breakLine: true } },
    { text: "假设", options: { bold: true, color: C.red } }, { text: " 仿真自行设定；" },
    { text: "实验配置", options: { bold: true, color: C.purple } }, { text: " 本研究方案的参数，不是硬件值" },
  ], 0.45, 3.28, 3.0, 0.55, { fontSize: 7.4, color: C.ink, paraSpaceAfter: 1 });
  table(s, [
    ["项目", "仿真取值", "依据"],
    [L("Top die ×12", { bold: true }), L("2 H 环 × 21 CS，2.5 GHz；环链路延迟 1–3 拍（每环合计 42）；flit 64 B；10 core × 2 端口 = 20 AIC 端口，16 COC 端口"),
      tagged(["real", "top_ring_cfg/ring_cfg/"], ["infer", "10 core 的划分（见下方）"])],
    [L("Bottom die ×2", { bold: true }), L("28 环（12 H + 16 V），1.8 GHz；环链路延迟用真实逐链路表（Dat/Rsp、Req/Snp 各一套）；flit 128 B；96 HA；48 条 3DIO 链路"),
      tagged(["real", "bottom_manyring.csv、Network_parameter0..27.csv、noc_setup.md"])],
    [L("3DIO Mux", { bold: true }), L("共 96 条（每颗 top 8 条）；每方向 32 B × 2.5 GHz = 80 B/ns"),
      tagged(["real", "链路数（bottom_daw.cfg）"], ["infer", "宽 32 B（topology.md「typically 32B」）"])],
    [L("HA", { bold: true }), L("每个 HA 134 B/ns；tracker 512；HBM 访问延迟取 0"),
      tagged(["infer", "hardware_setup.md 的 134 GB/s、p_req_mem_size 512 按每 HA、tracker 数解读"], ["assume", "HBM 延迟取 0"])],
    [L("AIC 与事务", { bold: true }), L("outstanding 读 512 / 写 256（每 core）；事务 512 B = top 8×64 B = bottom 4×128 B；子通道 Req 1·Rsp 2·Snp 1·Dat 2，只用子通道 0"),
      tagged(["infer", "文档每 AIC 给 4 个值（128/64），取 ConcurrentNum 512/256"], ["assume", "只用子通道 0"])],
    [L("流控", { bold: true }), L("off 为关闭。srcfc / etag_fc 用限速 112/128、窗口 16、传播 3 跳；硬件文档值 72/128、窗口 64、传播 8，且 flowCtrl_En false"),
      tagged(["exp", "gen_config.py 的 experiment_srcfc"])],
  ], 3.6, 1.05, 5.95, [0.72, 3.18, 2.05], { size: 7.4, rowH: 0.3, margin: 0.03 });
  // unconfirmed / differences block
  const by = 3.92, bh = 1.22;
  s.addShape(pres.shapes.RECTANGLE, { x: 0.45, y: by, w: 9.1, h: bh, fill: { color: C.amberLight }, line: { color: C.amber, width: 0.75 } });
  s.addShape(pres.shapes.RECTANGLE, { x: 0.45, y: by, w: 0.07, h: bh, fill: { color: C.amber }, line: { color: C.amber } });
  text(s, "未确认 / 与文档的差异（结果依赖这些取值，需硬件侧确认）", 0.62, by + 0.05, 8.8, 0.2, { fontSize: 9, bold: true, color: "9A6A1F" });
  bullets(s, [
    ["core 数：", "仿真 10 core × 2 端口 = 20 AIC 端口 / die（top 真实 manyring 有 20 个 AIC 端口）；topology.md、hardware_setup.md 写 24 core，无端口表"],
    ["HA：", "每 bottom die 96 个，bottom_daw.cfg 的 DAW 只列 94 个；时钟仿真 1.8 GHz，hardware_setup.md 写 2.2 GHz；134 B/ns 文档只在 MPAM 上限处写「每分区」"],
    ["top 3DIO：", "真实 top manyring 里没有 3DIO 设备；仿真把 8 个 3DIO 端口合成挂在 AIC 所在 CS 的 DOWN 口。AIC 时钟文档有 1.5 / 1.6 / 1.65 / 2.0 GHz，取 1.5"],
    ["Mux：", "每通道 1 个 FIFO、子通道在此合流是仿真设计；32 B 宽见上表"],
  ], 0.62, by + 0.27, 4.5, bh - 0.3, { fontSize: 7.1, paraSpaceAfter: 2 });
  bullets(s, [
    ["流控与面积模型：", "令牌桶 rate 224/256、桶深 16 为推断；面积模型位宽（如每核 9+12+5 位）是模型；面积上限 1.3 是本研究的判据，不是硬件值"],
    ["抖动：", "start_jitter 为 0–15 个仿真步 × 0.2 ns = 0–3 ns，不是 0–15 个时钟拍"],
    ["统计口径：", `第 ${PG.mech} 页「tracker ${f0(MECH.ur_p16.ha_tracked_total)} → ${f0(MECH.ur_p1.ha_tracked_total)}」是 192 个 HA 的合计（每 HA 上限 512）`],
    ["注入上限：", "开环 P=1 的 92,160 B/ns 是发生器的注入上限，hardware_setup.md 的 600 GB/s 是每个 AIC 端口的另一个量（均不是瓶颈）"],
  ], 5.2, by + 0.27, 4.28, bh - 0.3, { fontSize: 7.1, paraSpaceAfter: 2 });
}

// ---------------------------------------------------------------- 4 evaluation method: closed loop and open loop
{
  const s = base("method", "背景", "评估方法：闭环（看完成时间）与开环（看网络能消化多少）",
    "工作量 = 120 core × 96 HA × 4 笔 × 512 B = 23,592,960 B；outstanding 读 512 / 写 256（每 core，见第 " + PG.hw + " 页）；开环的「拍」为 AIC 时钟（1.5 GHz）");
  const cw = 4.5, cy = 1.05, ch = 2.95;
  // one explanation card with a three-box diagram; feedback = closed loop
  const loopCard = (x, col, title, sub, boxes, feedback, items) => {
    s.addShape(pres.shapes.RECTANGLE, { x, y: cy, w: cw, h: ch, fill: { color: C.white }, line: { color: C.line, width: 0.75 } });
    s.addShape(pres.shapes.RECTANGLE, { x, y: cy, w: 0.07, h: ch, fill: { color: col }, line: { color: col } });
    text(s, title, x + 0.2, cy + 0.07, cw - 0.3, 0.26, { fontSize: 12.5, bold: true, color: col });
    text(s, sub, x + 0.2, cy + 0.33, cw - 0.3, 0.2, { fontSize: 8.6, color: C.gray });
    const bx = [x + 0.2, x + 1.75, x + 3.3], by = cy + 0.62, bw = 1.2, bhh = 0.5;
    boxes.forEach((t, i) => box(s, bx[i], by, bw, bhh, t, i === 1 ? C.navyLight : C.white, i === 1 ? C.navy : col, { size: 8, border: i === 1 ? C.navy : col }));
    arrow(s, bx[0] + bw + 0.01, by + bhh / 2, bx[1] - 0.01, by + bhh / 2, C.gray);
    arrow(s, bx[1] + bw + 0.01, by + bhh / 2, bx[2] - 0.01, by + bhh / 2, C.gray);
    const fy = by + bhh + 0.2;
    if (feedback) {
      s.addShape(pres.shapes.LINE, { x: bx[2] + bw / 2, y: by + bhh, w: 0, h: 0.2, line: { color: col, width: 1.5, dashType: "dash" } });
      s.addShape(pres.shapes.LINE, { x: bx[0] + bw / 2, y: fy, w: bx[2] - bx[0], h: 0, line: { color: col, width: 1.5, dashType: "dash" } });
      arrow(s, bx[0] + bw / 2, fy, bx[0] + bw / 2, by + bhh + 0.01, col, { dash: "dash" });
      text(s, "完成回传：有名额才发下一笔", bx[0] + bw / 2 + 0.12, fy + 0.03, 3.0, 0.2, { fontSize: 8.4, bold: true, color: col });
    } else {
      s.addShape(pres.shapes.LINE, { x: bx[2] + bw / 2, y: by + bhh, w: 0, h: 0.2, line: { color: C.gray, width: 1.2, dashType: "dash" } });
      s.addShape(pres.shapes.LINE, { x: bx[0] + bw / 2, y: fy, w: bx[2] - bx[0], h: 0, line: { color: C.gray, width: 1.2, dashType: "dash" } });
      text(s, "×", bx[1] + bw / 2 - 0.12, fy - 0.15, 0.24, 0.3, { fontSize: 16, bold: true, color: C.red, align: "center", valign: "middle", fill: { color: C.white } });
      text(s, "没有反馈：照 P 注入，不管网络消化了多少", bx[0] + bw / 2 + 0.12, fy + 0.1, 3.3, 0.2, { fontSize: 8.4, bold: true, color: C.red });
    }
    bullets(s, items, x + 0.2, fy + 0.34, cw - 0.32, ch - (fy + 0.34 - cy) - 0.05, { fontSize: 8.2, paraSpaceAfter: 2 });
  };
  loopCard(0.45, C.teal, "闭环：固定工作量，看完成时间", "类比：搬完一堆货要多久",
    ["发送端\n每 core 一批事务", "网络\n（环 + 3DIO Mux）", "完成\n数据 / 响应回到 core"], true, [
      ["怎么发：", "每个 core 对 96 个 HA 各发 4 笔 = 384 笔，120 个 core 共 23,592,960 B，尽快发完"],
      ["为什么叫闭环：", "在途数达到 outstanding 上限（读 512 / 写 256）就要等一笔完成才能再发，完成信息回到发送端，形成反馈环"],
      ["测什么：", "makespan = 第一笔发出到最后一笔完成的时间（ns），越短越好"],
      ["用在哪：", `真实芯片运行算子就是这种情形，所以方案比较（第 ${PG.cmp4} 页起）都用闭环`],
    ]);
  loopCard(5.05, C.navy, "开环：固定注入率，看网络能消化多少", "类比：每秒来多少车，路能通过多少车",
    ["发生器\n每拍以概率 P 发一笔", "网络\n（环 + 3DIO Mux）", "完成\n只统计完成的字节"], false, [
      ["怎么发：", "每个 core 每个 AIC 时钟以概率 P 发起一笔请求，P = 1/512 … 1 共 10 点"],
      ["为什么叫开环：", "发多少只由 P 决定，与网络消化得了多少无关（被 outstanding / credit 挡住的也算进注入率），没有反馈"],
      ["测什么：", "注入率 → 实际吞吐 goodput（B/ns，取 20%–90% 时间窗）和平均时延；看饱和点，以及饱和后吞吐是否崩塌"],
      ["用在哪：", `找瓶颈和崩塌机理（第 ${PG.curves}、${PG.mech} 页），不用来比方案`],
    ]);
  const by2 = 4.07, bh2 = 1.05, w3 = 2.95;
  card(s, 0.45, by2, w3, bh2, C.purple, "场景", [
    "4 种基本操作：均匀 / hotspot × 读 / 写",
    "7 个集合通信：broadcast、gather、reduce、allgather、allreduce、alltoall、allgather×4",
  ], { size: 8.2, titleSize: 10.5, titleGap: 0.27, para: 2 });
  card(s, 0.45 + w3 + 0.125, by2, w3, bh2, C.purple, "多种子配对比较", [
    "种子：均匀 order_seed，hotspot inject_seed，集合通信 start_jitter_seed（核启动随机延迟 0–15 步 × 0.2 ns = 0–3 ns）",
    "配对均值 = Σcfg/Σref − 1，负值更快",
  ], { size: 8.2, titleSize: 10.5, titleGap: 0.27, para: 2 });
  card(s, 0.45 + 2 * (w3 + 0.125), by2, w3, bh2, C.amber, "面积代理", [
    "1 + 新增状态位 / 10⁵，只计新增寄存器，不是综合面积",
    "上限 1.3 是本研究的筛选判据，不是硬件值",
  ], { size: 8.2, titleSize: 10.5, titleGap: 0.27, para: 2 });
}

// ---------------------------------------------------------------- 5 bound
{
  const s = base("bound", "① 问题与上限", "瓶颈与上下限：3DIO Mux 链路是读路径上最窄的一级",
    "下限 = 23,592,960 B ÷ 容量上限；闭环 off = data_v3.json 种子 0 的 makespan（单样本）；仿真取值见 tests/soc_sim。\n开环 = load_curve_v3.json（P = 2^-9…1，相邻点 2×，峰值为采样点）；P=1 的 92,160 B/ns = 120 core × 512 B × 1.5 GHz 是发生器上限，不是硬件带宽（600 GB/s 是每个 AIC 端口的另一个量）。");
  // ---- left: the read path of ONE 3DIO link (data flows HA -> bottom ring -> Mux -> top ring -> AIC)
  text(s, "一条 3DIO 链路上的读路径：每一级每方向最多能过多少字节（B/ns）", 0.45, 1.04, 4.9, 0.2, { fontSize: 9.3, bold: true, color: C.navy });
  text(s, "读数据的流向：HA → bottom 环 → 3DIO Mux → top 环 → AIC；条长按数值线性比例", 0.45, 1.25, 4.9, 0.18, { fontSize: 7.8, color: C.gray });
  const stages = [
    ["HA 读出数据", "12 个 HA × 134 B/ns（分区 p、p+8 共用）", 12 * 134, "1,608", false],
    ["bottom 环站点", "每拍 1 个 flit：128 B × 1.8 GHz", 128 * 1.8, "230", false],
    ["3DIO Mux 链路", "每方向 32 B × 2.5 GHz", 32 * 2.5, "80", true],
    ["top 环站点", "每拍 1 个 flit：64 B × 2.5 GHz", 64 * 2.5, "160", false],
    ["AIC 接收端口", "每端口 64 B × 1.5 GHz = 96；每颗 top 20 端口共 1,920 ÷ 8 链路", 20 * 64 * 1.5 / 8, "240", false],
  ];
  const rx0 = 0.45, ry0 = 1.5, rh = 0.5, rgap = 0.035, barX = 3.12, barScale = 1.45 / (12 * 134);
  s.addShape(pres.shapes.LINE, { x: rx0 + 0.13, y: ry0 + rh / 2, w: 0, h: 4 * (rh + rgap), line: { color: C.gray, width: 1, endArrowType: "triangle" } });
  stages.forEach(([name, basis, v, label, hot], i) => {
    const y = ry0 + i * (rh + rgap);
    if (hot) s.addShape(pres.shapes.RECTANGLE, { x: rx0 + 0.3, y: y - 0.01, w: 4.68, h: rh + 0.02, fill: { color: C.redLight }, line: { color: C.red, width: 1 } });
    s.addShape(pres.shapes.OVAL, { x: rx0 + 0.01, y: y + rh / 2 - 0.12, w: 0.24, h: 0.24, fill: { color: hot ? C.red : C.navy }, line: { color: C.white, width: 1 } });
    text(s, String(i + 1), rx0 + 0.01, y + rh / 2 - 0.12, 0.24, 0.24, { fontSize: 8, bold: true, color: C.white, align: "center", valign: "middle" });
    text(s, name, rx0 + 0.36, y + 0.02, 2.3, 0.2, { fontSize: 9.2, bold: true, color: hot ? C.red : C.ink });
    text(s, basis, rx0 + 0.36, y + 0.21, 2.3, 0.28, { fontSize: 6.8, color: C.gray });
    const bw = Math.max(0.05, v * barScale);
    s.addShape(pres.shapes.RECTANGLE, { x: barX, y: y + 0.12, w: bw, h: 0.26, fill: { color: hot ? C.red : "9FB3C8" }, line: { color: hot ? C.red : "9FB3C8" } });
    text(s, label + (hot ? "　最窄" : ""), barX + bw + 0.07, y + 0.12, 1.1, 0.26, { fontSize: hot ? 10.5 : 9.5, bold: true, color: hot ? C.red : C.ink, valign: "middle" });
  });
  text(s, "仿真验证（修正配置）：只让 1 条链路承载流量时实测 79.3（读）/ 79.7（写）B/ns ≈ 80；单个 HA 压满时 1 μs 窗口峰值 134.1 B/ns（out/cfg_cap、cfg_cap2）。",
    0.45, 4.2, 4.9, 0.36, { fontSize: 7.4, color: C.gray });
  // ---- right: the two bounds in words + table
  card(s, 5.45, 1.05, 4.1, 1.85, C.navy, "怎么读这两个量", [
    ["容量上限（B/ns）：", "最窄一级每秒能过的最大字节数，系统吞吐不可能超过它"],
    ["均匀读：", "流量均摊到 96 条链路，96 × 80 = 7,680 B/ns"],
    ["hotspot 读：", "每颗 top 有 18/32 的流量挤在同一条链路（热点分区 17/32 = 0.5 + 0.5 × 6/96，分区 8 共用这条链路再加 1/32），12 × 80 ÷ (18/32) = 1,707 B/ns；热点 HA 自身上限 2 × 6 × 134 ÷ (17/32) ≈ 3,027 B/ns 更宽，先满的是链路"],
    ["理论下限（ns）：", "总字节 ÷ 容量上限，闭环 makespan 不可能低于它：均匀 3,072 ns，hotspot 13,821 ns"],
  ], { size: 7.9, para: 2, titleGap: 0.26, titleSize: 11 });
  text(s, "闭环 off 与开环实测峰值，各自相对理论上限", 5.45, 2.94, 4.1, 0.2, { fontSize: 8.2, bold: true, color: C.navy });
  const opsB = ["uniform_read", "uniform_write", "hotspot_read", "hotspot_write"];
  const offB = (op) => DV3.makespan[op].off, lowB = (op) => DV3.bound_ns[op];
  const ratioB = (op) => offB(op) / lowB(op);
  const fmtNs = (v) => v.toLocaleString("en-US", { minimumFractionDigits: 0, maximumFractionDigits: 1 });
  const olCell = (op, pt, collapsed) => {      // "goodput (占上限)"
    const r = pt / CAP(op);
    return ctr(`${f0(pt)} (${pc0(r)})`, { bold: true, color: collapsed ? C.red : C.ink });
  };
  table(s, [
    ["操作", "上限\nB/ns", "下限\nns", "闭环 off\nns", "off /\n下限", "开环峰值\nB/ns（占上限）", "开环 P=1\nB/ns（占上限）"],
    ...opsB.map((op) => {
      const pk = peakOf(op), lastG = pk.last[1];
      return [OP_LABEL[op], ctr(f0(CAP(op))), ctr(fmtNs(Math.round(lowB(op)))), ctr(fmtNs(offB(op))),
        ctr(x2(ratioB(op)), { bold: true, color: ratioB(op) >= 1.8 ? C.red : ratioB(op) < 1.1 ? C.teal : C.ink }),
        olCell(op, pk.goodput, false), olCell(op, lastG, lastG < 0.8 * pk.goodput)];
    }),
  ], 5.45, 3.14, 4.1, [0.66, 0.42, 0.46, 0.5, 0.4, 0.83, 0.83], { size: 7.4, rowH: [0.32, 0.2, 0.2, 0.2, 0.2], margin: 0.012 });
  text(s, [
    { text: "差距的含义：", options: { bold: true, color: C.navy } },
    { text: `均匀读 P=1 时 Mux 消息率由 ${MECH.ur_p16.mux_msg_per_ns.toFixed(1)} 降到 ${MECH.ur_p1.mux_msg_per_ns.toFixed(1)} /ns，goodput 只剩上限的 ${pc0(PK.ur.last[1] / CAP("uniform_read"))}：损失来自环上拥塞而非链路带宽（第 ${PG.mech} 页）；前几 µs 的 1 µs 窗口曾达 ${f0(Math.max(...MECH.ur_p1.series.map((x) => x.goodput)))}（${pc0(Math.max(...MECH.ur_p1.series.map((x) => x.goodput)) / CAP("uniform_read"))}），上限可达。写不崩塌，均匀写平台约 ${pc0(PK.uw.goodput / CAP("uniform_write"))}，卡在哪一级本页无法判断。` },
  ], 5.45, 4.27, 4.1, 0.4, { fontSize: 6.9, color: C.gray });
  banner(s, `瓶颈是 3DIO Mux 链路：每条每方向 80 B/ns，是读路径上最窄的一级（其余各级 160–1,608 B/ns），理论下限由它决定。hotspot 读的 off 实测是下限的 ${x2(ratioB("hotspot_read"))}，离下限最远，是源端流控要争取的空间；hotspot 写只有 ${x2(ratioB("hotspot_write"))}，已到顶。`, 4.68, 0.44, { size: 9 });
}

// ---------------------------------------------------------------- 6 open-loop curves
{
  const s = base("curves", "① 问题与上限", "开环负载曲线：读在峰值后崩塌，写进入平台",
    "开环、流控关闭、outstanding 为硬件值（读 512 / 写 256）；out/noc_load_curve_hw_v3 的 40 个点（200000 拍 = 40 µs）→ load_curve_v3.json；闭环 off 取 data_v3.json 种子 0。★ = 采样峰值，P 点相差 2×，真实峰值可能略高（hotspot 写的闭环折算高于它）");
  img(s, "curve_goodput.png", 0.45, 1.08, 5.55, 2.35, "left");
  img(s, "curve_latency.png", 0.45, 3.48, 5.55, 1.4, "left");
  const rng = (op, from) => { const g = curveOf(op).slice(from).map((p) => p[1]); return [Math.min(...g), Math.max(...g)]; };
  const dropPct = (op, from) => { const [lo, hi] = rng(op, from), pk = peakOf(op).goodput; return `${pp((lo / pk - 1) * 100, 0)}~${pp((hi / pk - 1) * 100, 0)}`; };
  const iP = (op, p) => LC.probs.findIndex((x) => Math.abs(x - p) < 1e-12);
  const fr = (op) => `峰值 ${f0(PK[{ uniform_read: "ur", uniform_write: "uw", hotspot_read: "hr", hotspot_write: "hw" }[op]].goodput)}（P=${pStr(PK[{ uniform_read: "ur", uniform_write: "uw", hotspot_read: "hr", hotspot_write: "hw" }[op]].p)}，上限的 ${pc0(PK[{ uniform_read: "ur", uniform_write: "uw", hotspot_read: "hr", hotspot_write: "hw" }[op]].goodput / CAP(op))}）`;
  const ur = rng("uniform_read", iP("uniform_read", 0.125)), hr = rng("hotspot_read", iP("hotspot_read", 0.03125));
  const uw = rng("uniform_write", iP("uniform_write", 0.0625)), hw = rng("hotspot_write", iP("hotspot_write", 0.03125));
  const facts = [
    [C.navy, "均匀读：崩塌", `${fr("uniform_read")}；P≥1/8 降到 ${f0(ur[0])}–${f0(ur[1])}（${dropPct("uniform_read", iP("uniform_read", 0.125))}）`],
    [C.red, "hotspot 读：崩塌", `${fr("hotspot_read")}；P≥1/32 降到 ${f0(hr[0])}–${f0(hr[1])}（${dropPct("hotspot_read", iP("hotspot_read", 0.03125))}）`],
    [C.navy, "均匀写：平台，不崩塌", `P≥1/16 稳定在 ${f0(uw[0])}–${f0(uw[1])}（上限的 ${pc0(uw[0] / CAP("uniform_write"))}–${pc0(uw[1] / CAP("uniform_write"))}），只有时延上升`],
    [C.red, "hotspot 写：小幅回落", `${fr("hotspot_write")}；P≥1/32 为 ${f0(hw[0])}–${f0(hw[1])}（${dropPct("hotspot_write", iP("hotspot_write", 0.03125))}）`],
  ];
  facts.forEach(([col, a, b], i) => {
    const y = 1.08 + i * 0.555;
    s.addShape(pres.shapes.RECTANGLE, { x: 6.15, y, w: 3.4, h: 0.5, fill: { color: C.white }, line: { color: C.line } });
    s.addShape(pres.shapes.RECTANGLE, { x: 6.15, y, w: 0.07, h: 0.5, fill: { color: col }, line: { color: col } });
    text(s, a, 6.3, y + 0.03, 3.2, 0.18, { fontSize: 9, bold: true, color: col });
    text(s, b, 6.3, y + 0.2, 3.2, 0.3, { fontSize: 7.4 });
  });
  // closed-loop baselines vs the open-loop curves
  text(s, "闭环 off 基线（折算 = 总字节 ÷ makespan）", 6.15, 3.32, 3.4, 0.2, { fontSize: 8, bold: true, color: C.navy });
  const clRel = (op) => {
    const r = closedRate(op), pk = peakOf(op), c = curveOf(op);
    if (op === "uniform_read") return `峰值的 ${pc0(r / pk.goodput)}`;
    if (op === "uniform_write") { const [lo, hi] = rng(op, iP(op, 0.0625)); return `平台的 ${pc0(r / hi)}–${pc0(r / lo)}`; }
    if (op === "hotspot_read") {
      const [lo, hi] = rng(op, iP(op, 0.03125));
      if (r < lo || r > hi) throw new Error("hotspot read closed-loop rate is outside the open-loop collapse range");
      return `在崩塌区 ${f0(lo)}–${f0(hi)} 内`;
    }
    return `开环峰值的 ${pc0(r / pk.goodput)}`;
  };
  table(s, [
    ["操作", "makespan ns", "÷下限", "折算 B/ns", "与开环对照"],
    ...["uniform_read", "uniform_write", "hotspot_read", "hotspot_write"].map((op) => [
      OP_LABEL[op], ctr(fmtNum1(DV3.makespan[op].off)), ctr(x2(DV3.makespan[op].off / DV3.bound_ns[op])),
      ctr(f0(closedRate(op)), { bold: true }), clRel(op)]),
  ], 6.15, 3.54, 3.4, [0.68, 0.7, 0.42, 0.55, 1.05], { size: 7, rowH: [0.22, 0.21, 0.21, 0.21, 0.21], margin: 0.012 });
  const unsat = [].concat(...["uniform_read", "uniform_write", "hotspot_read", "hotspot_write"].map((op) => curveOf(op).slice(0, iP(op, 0.015625) + 1).map((p) => p[2])));
  text(s, [
    { text: "怎么读：", options: { bold: true, color: C.navy } },
    { text: `开环 = 每拍以概率 P 发起一笔（含被 outstanding / credit 挡住的），不管网络是否消化；闭环 = 固定总工作量，看 makespan（第 ${PG.method} 页）。goodput = 20%–90% 窗口内完成字节 ÷ 窗口时长；P ≤ 1/64 时延 ${Math.min(...unsat).toFixed(1)}–${Math.max(...unsat).toFixed(0)} ns；P=1 注入 92,160 B/ns 是发生器上限。` },
  ], 0.45, 4.9, 9.1, 0.26, { fontSize: 7, color: C.gray });
}

// ---------------------------------------------------------------- 7 mechanism
{
  const s = base("mech", "① 问题与上限", "机理：超过上限后环被绕圈 flit 占满，读 goodput 崩塌",
    "out/noc_load_curve_hw_v3 均匀读 P=1/16（峰值点）与 P=1 对比；mech_v3.json（make_mech_v3.py 从 cycles.csv、ring_occ.csv、debug_hold.txt、ha_counts.csv、aic_counts.csv、summary.json 汇总）；环 / NI / tracker 为 tick 200000 的终态快照，Mux 消息率 = 96 条链路 delivered 合计 ÷ 40,000 ns");
  const R1 = MECH.ur_p16, R2 = MECH.ur_p1, W2 = MECH.uw_p1;
  const rg = (r, k) => r.ring[k];
  const burst = Math.max(...R2.series.map((x) => x.goodput));
  const mn = (v, d = 1) => v.toFixed(d);
  const chain = [
    ["① 超过上限的突发", `P=1 前几 µs 的 1 µs 窗口 goodput 最高 ${f0(burst)}（上限的 ${pc0(burst / CAP("uniform_read"))}）；在途 ${f0(R2.live_max)} ≈ 120 × 512，触到 outstanding 上限`, C.navy],
    ["② Dat 在 bottom 环绕圈", `环上 Dat flit ${f0(rg(R1, "bot_Dat").flits)} → ${f0(rg(R2, "bot_Dat").flits)}；平均弹出失败 ${mn(rg(R1, "bot_Dat").eject_fail_per_flit)} → ${mn(rg(R2, "bot_Dat").eject_fail_per_flit)} 次`, C.red],
    ["③ Req 也在两层环绕圈", `bottom Req ${f0(rg(R1, "bot_Req").flits)} → ${f0(rg(R2, "bot_Req").flits)}（失败 ${f0(rg(R1, "bot_Req").eject_fail_per_flit)} → ${f0(rg(R2, "bot_Req").eject_fail_per_flit)}）；top Req ${f0(rg(R1, "top_Req").flits)} → ${f0(rg(R2, "top_Req").flits)}（${f0(rg(R1, "top_Req").eject_fail_per_flit)} → ${f0(rg(R2, "top_Req").eject_fail_per_flit)}）`, C.red],
    ["④ AIC 的 Req 进不了环", `Req 入环 credit 为 0 的 AIC 端口 ${R1.aic_ports_req_credit0} → ${R2.aic_ports_req_credit0} / ${R2.aic_ports_sending}；被接受的请求 ${pc0(R1.accept_frac)} → ${(R2.accept_frac * 100).toFixed(1)}%`, C.red],
    ["⑤ Mux 反而闲下来", `Mux 消息率 ${mn(R1.mux_msg_per_ns)} → ${mn(R2.mux_msg_per_ns)} /ns（${pp((R2.mux_msg_per_ns / R1.mux_msg_per_ns - 1) * 100, 0)}）；单链路 ${mn(R1.mux_link_min, 2)}–${mn(R1.mux_link_max, 2)} → ${mn(R2.mux_link_min, 2)}–${mn(R2.mux_link_max, 2)} /ns；goodput ${f0(R1.goodput)} → ${f0(R2.goodput)}`, C.red],
  ];
  chain.forEach(([a, b, col], i) => {
    const x = 0.45 + i * 1.86;
    box(s, x, 1.1, 1.62, 0.36, a, col, C.white, { size: 8.6, border: col });
    s.addShape(pres.shapes.RECTANGLE, { x, y: 1.46, w: 1.62, h: 0.9, fill: { color: C.white }, line: { color: col } });
    text(s, b, x + 0.05, 1.49, 1.52, 0.84, { fontSize: 7.4, align: "left", valign: "middle" });
    if (i < chain.length - 1) arrow(s, x + 1.63, 1.28, x + 1.85, 1.28, C.gray);
  });
  text(s, [
    { text: "为什么 goodput 下降：", options: { bold: true, color: C.red } },
    { text: `注入 ${f0(curveOf("uniform_read")[LC.probs.findIndex((x) => x === 0.125)][0])}（P=1/8）起已超过 Mux 上限 ${f0(CAP("uniform_read"))}，而 P=1/16（注入 ${f0(curveOf("uniform_read")[LC.probs.findIndex((x) => x === 0.0625)][0])}）不崩，起崩点在两者之间。突发期 Mux 跑满，Dat flit 弹出失败后留在 bufferless 环上继续绕圈、占住槽位，Req flit 同样绕圈，AIC 的 Req 进不了环（④）；有效数据的出入口被绕圈 flit 挤占，Mux 的实际消息率下降（⑤）。开环注入率始终高于网络能消化的量，没有降速机制，40 µs 内不回升。（②–⑤ 为同时出现的计数，计数本身不区分谁先谁后。）` },
  ], 0.45, 2.4, 9.1, 0.56, { fontSize: 7.8, color: C.ink });
  img(s, "mech_time.png", 0.45, 3.0, 4.35, 2.1, "left");
  const thr = (r) => `${f0(r.goodput)}（${pc0(r.goodput / CAP("uniform_read"))}）`;
  table(s, [
    ["P=1 终态", "读（崩塌）", "写（平台）"],
    ["goodput（占上限）", thr(R2), thr(W2)],
    ["多余流量存放处", "bottom / top 环上绕圈的 flit", `top Dat NI 入口，环外 ${f0(W2.ni_in_flits.top_Dat_in)} flit`],
    ["环上弹出失败（平均/flit）", `bottom Dat ${mn(rg(R2, "bot_Dat").eject_fail_per_flit)}、Req ${f0(rg(R2, "bot_Req").eject_fail_per_flit)}；top Req ${f0(rg(R2, "top_Req").eject_fail_per_flit)}`, `bottom Dat ${mn(rg(W2, "bot_Dat").eject_fail_per_flit)}；top Dat ${mn(rg(W2, "top_Dat").eject_fail_per_flit)}`],
    ["Req credit 为 0 的 AIC 端口", `${R2.aic_ports_req_credit0} / ${R2.aic_ports_sending}`, `${W2.aic_ports_req_credit0} / ${W2.aic_ports_sending}`],
    ["在途事务", `触顶 ${f0(R2.live_max)} 后回落，20–90% 窗口平均 ${f0(R2.live_mean_20_90)}`, `稳定在 ${f0(W2.live_max)} = 120 × 256`],
    ["HA tracker 合计（上限 192 × 512）", `${f0(R1.ha_tracked_total)} → ${f0(R2.ha_tracked_total)}（平均 ${Math.round(R2.ha_tracked_total / R2.ha_n)}/HA）`, `${f0(W2.ha_tracked_total)}（平均 ${Math.round(W2.ha_tracked_total / W2.ha_n)}/HA）`],
  ], 4.95, 3.0, 4.6, [1.35, 1.7, 1.55], { size: 6.9, rowH: [0.2, 0.2, 0.26, 0.26, 0.2, 0.26, 0.26], margin: 0.015 });
  const H1 = MECH.hr_p1, H0 = MECH.hr_p64, HW = MECH.hw_p1;
  text(s, [
    { text: "hotspot：", options: { bold: true, color: C.amber } },
    { text: `读 P=1 时 goodput ${f0(H1.goodput)}（峰值 ${f0(H0.goodput)} 的 ${pc0(H1.goodput / H0.goodput)}），Req credit 为 0 的 AIC 端口 ${H1.aic_ports_req_credit0}/${H1.aic_ports_sending}，top Req 弹出失败 ${f0(rg(H1, "top_Req").eject_fail_per_flit)} 次，同样的机理；写 P=1 top Req 环也在绕圈（${f0(rg(HW, "top_Req").eject_fail_per_flit)} 次），但 goodput ${f0(HW.goodput)}，闭环折算 ${f0(closedRate("hotspot_write"))} B/ns = 上限的 ${pc0(closedRate("hotspot_write") / CAP("hotspot_write"))}（第 ${PG.bound} 页）。` },
  ], 4.95, 4.78, 4.6, 0.34, { fontSize: 6.8, color: C.ink });
}

// ---------------------------------------------------------------- 8 Little
{
  const s = base("little", "① 问题与上限", "Little 定律：硬件 outstanding 远高于峰值所需 → 设计要求",
    "在途量 N = goodput × 平均时延 ÷ 512 B（每笔 512 B），再除以 120 个 core；goodput、时延取 load_curve_v3.json 的采样峰值点；实测在途取 mech_v3.json（cycles.csv 的 live = 已发出未完成，20%–90% 窗口平均）");
  const needU = NEED_U, needH = NEED_H;
  const nTot = (pk) => pk.goodput * pk.lat / 512;
  img(s, "bdp.png", 0.45, 1.1, 3.4, 2.85, "left");
  card(s, 4.0, 1.1, 5.55, 1.85, C.teal, "计算（峰值点 = 开环采样峰值）", [
    `均匀读：${f0(PK.ur.goodput)} B/ns × ${PK.ur.lat.toFixed(1)} ns ÷ 512 = ${f0(nTot(PK.ur))} 笔 → ${needU.toFixed(1)} 笔/core；hotspot 读：${f0(PK.hr.goodput)} × ${PK.hr.lat.toFixed(1)} ÷ 512 = ${f0(nTot(PK.hr))} 笔 → ${needH.toFixed(1)} 笔/core`,
    `硬件允许 512 笔/core → 超出 ${OUT_XU}× / ${OUT_XH}×`,
    `核对：这两个点实测的平均在途为 ${f0(MECH.ur_p16.live_mean_20_90)} / ${f0(MECH.hr_p64.live_mean_20_90)} 笔，与公式一致。`,
    `outstanding 只在突发初期触发：P=1 时在途一度达 ${f0(MECH.ur_p1.live_max)} = 120 × 512，之后回落到平均 ${f0(MECH.ur_p1.live_mean_20_90)}（${f0(MECH.ur_p1.live_mean_20_90 / 120)} 笔/core，是峰值所需的 ${(MECH.ur_p1.live_mean_20_90 / 120 / needU).toFixed(0)}×），时延 ${f0(MECH.ur_p1.avg_latency)} ns，这些在途事务是环上和 NI 里的排队，不是有效吞吐（第 ${PG.mech} 页）。`,
  ], { size: 9, para: 3, titleGap: 0.28 });
  card(s, 4.0, 3.05, 5.55, 1.3, C.red, "对源端流控的三条要求", [
    ["作用在 AIC 发 REQ 处：", "多余流量必须在入网前被挡住（第 " + PG.mech + " 页）。"],
    ["按目的地区分：", `hotspot 的瓶颈是特定链路；全局降速会压住冷流量，两种流量峰值所需的窗口相差约 ${(needU / needH).toFixed(0)}×。`],
    ["有界且不依赖全局降速：", "窗口计数直接限制在途数量。"],
  ], { size: 9, para: 2, titleGap: 0.28 });
  banner(s, `结论①：读方向需要源端流控，且应当有界、感知目的地、作用在 AIC 发 REQ 处。这三条作为比较各方案的标准（第 ${PG.cands}–${PG.select} 页）。`, 4.48, 0.6, { size: 10.5 });
}

// ---------------------------------------------------------------- 9 candidates
{
  const s = base("cands", "② 方案比较与选择", "候选方案：全部配置一览（作用位置、原理、面积、数据覆盖）",
    "面积代理 = 1 + 新增状态位 / 10⁵（data_v3.json；dstwin8 / 16 按同一公式计算并与 W=12、16 对账）。n = 公共种子数（四操作依次为均匀读 / 均匀写 / hotspot 读 / hotspot 写；集合通信为每场景 jitter 种子数）；deficit … dbid 只有种子 0。方案定义：collapse_batch.py、CongestionCtrl.h");
  const rows = [["方案", "作用位置", "原理（一句话）", "面积代理", "细化 / 按部署", "n 四操作", "n 集合"]];
  const nm = (k, t, rec) => ({ text: k, options: { bold: true, color: rec ? C.teal : C.ink, fontSize: 7.4 } });
  const L = (t) => ({ text: t, options: { align: "left", fontSize: 7 } });
  const ar = (v) => ctr(fmtA(v), { color: v > A3.limit ? C.red : C.ink, bold: v > A3.limit });
  const four = (k) => ctr(FOUR.map((op) => { const c = fourCell(k, op); return c.kind === "none" ? "—" : c.n; }).join("/"), { color: C.gray, fontSize: 7 });
  const dstw = (k, W) => { const a = dwArea(W); return [ar(a.proxy), ctr(`保守 ${fmtA(a.cons)}`)]; };
  const R = (k, where, what, areaCells, nFour, nColl, rec) => rows.push([nm(k, null, rec), L(where), L(what), ...areaCells, nFour, nColl]);
  const nc = (k) => ctr(k === "off" ? String(C3(COLL3[0], "off").n) : collNRange(k), { color: C.gray, fontSize: 7 });
  R("off", "—", "不加源端流控（硬件基线）", [ctr("1.000"), ctr("1.000")], four("off"), nc("off"));
  R("srcfc", "top 环 NI + AIC", "每核全局速率：注入失败等级沿环反向通告，限速 112/128", [ar(DV3.area.srcfc), ctr(`细化 ${fmtA(A3.srcfc.refined)}`)], four("srcfc"), nc("srcfc"));
  R("deficit", "每核速率（AIC）", "注入量高于均值的核限速 112/128（固定赤字律）", [ar(DV3.area.deficit), ctr("—")], four("deficit"), nc("deficit"));
  R("aimd", "每核速率（AIC）", "AIMD：注入失败率 EWMA 超目标 0.20 则乘性降速，否则加性升速", [ar(DV3.area.aimd_t20), ctr("—")], four("aimd"), nc("aimd"));
  R("hat", "每核速率（AIC）", "AIMD：拥塞信号 EWMA 超 0.50 且本核注入量高于均值才降速", [ar(DV3.area.hat_t50), ctr("—")], four("hat"), nc("hat"));
  R("ecn", "每核速率（AIC）", "AIMD：目的端 / Mux 压力 EWMA 超 0.25 即按压力比例降速", [ar(DV3.area.ecn_t25), ctr("—")], four("ecn"), nc("ecn"));
  R("tagwin", "每核速率（AIC）", "AIMD：由 e-tag 压力 EWMA 驱动每核速率", [ar(DV3.area.tagwin), ctr("—")], four("tagwin"), nc("tagwin"));
  R("dbid", "HA 侧", "DBID 授权队列（深度 8，读深度 1，fcfs）按目的端调度", [ar(DV3.area.dbid), ctr("—")], four("dbid"), nc("dbid"));
  R("itag_age", "环注入口（CS）", "i-tag 触发阈值 ×4（256 拍），每 CS 在途 tag 上限 1 → 2", [ar(DV3.area.itag_age), ctr(`全 ${fmtA(A3.itag_age.all)} / top ${fmtA(A3.itag_age.top)}`)], four("itag_age"), nc("itag_age"));
  R("itag_deficit", "环注入口（CS）", "i-tag 阈值随上一窗口注入成功率缩放（窗口 64）", [ar(DV3.area.itag_deficit), ctr(`全 ${fmtA(A3.itag_deficit.all, 2)} / top ${fmtA(A3.itag_deficit.top, 2)}`)], four("itag_deficit"), nc("itag_deficit"));
  R("etag_fc", "环弹出口（NI）", "e-tag 预约弹出槽 ≤ 2，按压力分级并入环级流控", [ar(DV3.area.etag_fc), ctr(`全 ${fmtA(A3.etag_fc.all, 2)} / top ${fmtA(A3.etag_fc.top, 2)}`)], four("etag_fc"), nc("etag_fc"));
  R("dstwin8", "AIC 发 REQ 处（每核）", "每核按目的 3DIO 链路计在途读，达窗口 W=8 即阻塞该端口", dstw("dstwin8", 8), four("dstwin8"), nc("dstwin8"), true);
  R("dstwin12", "AIC 发 REQ 处（每核）", "同上，W=12（此前的推荐配置）", dstw("dstwin12", 12), four("dstwin12"), nc("dstwin12"), true);
  R("dstwin16", "AIC 发 REQ 处（每核）", "同上，W=16", dstw("dstwin16", 16), four("dstwin16"), nc("dstwin16"), true);
  R("la16", "AIC 发 REQ 处（每核）", "dstwin16 + 前瞻发射：队头链路窗口已满时，向后扫 16 项发首个有空位的请求",
    [ctr(`${fmtA(A3.la16.proxy)}+`, { bold: true }), ctr(`保守 ${fmtA(A3.la16.conservative)}+`)], four("la16"), nc("la16"), true);
  table(s, rows, 0.45, 1.04, 9.1, [0.78, 1.18, 3.72, 0.62, 1.2, 0.95, 0.65], { size: 7, rowH: [0.2].concat(Array(15).fill(0.2)), margin: 0.012 });
  card(s, 0.45, 4.3, 4.45, 0.82, C.teal, "la16 的硬件代价（面积未建模）", [
    `表中 ${fmtA(A3.la16.proxy)}+ 只是 W=16 的窗口计数器（与 dstwin16 相同，data_v3 注明「前瞻状态位未建模」）；前瞻另需每核一个 16 项发射前瞻缓冲（保存待发请求的目的链路号）和 find-first 选择逻辑，位数尚无估计，不给数字。`,
  ], { size: 7.8, para: 1, titleGap: 0.26, titleSize: 10 });
  card(s, 5.05, 4.3, 4.5, 0.82, C.navy, "比较标准与参数性质（第 " + PG.little + "、" + PG.hw + " 页）", [
    "标准：作用在 AIC 发 REQ 处、按目的链路区分、有界；面积代理 < 1.3（红色 = 超过）。各方案参数（112/128、窗口 16、i-tag 阈值 ×4 等）是实验配置，不是硬件值。",
  ], { size: 7.8, para: 1, titleGap: 0.26, titleSize: 10 });
}

// ---------------------------------------------------------------- 10 comparison 1: four operations
{
  const s = base("cmp4", "② 方案比较与选择", "比较 1：四种基本操作（全部方案，多种子配对）",
    "来源：robust_v3.json（构建 8db82e46）+ pareto4_v3（9c6f06eb）；la16 写 = out/la_wfix（e6bfb0cd）；单种子 = data_v3.json 种子 0；dstwin8 / 16 = dstwin_sweep_v3.json 的 port 0（整核阻塞）单种子扫描，不是 port 1");
  const base4 = (nm_) => FOUR.map((op) => { const c = fourCell(nm_, op); return ctr(`${f0(c.mean)}（${c.n}）`, { color: C.ink, bold: true }); });
  const cell = (nm_, op) => {
    const c = fourCell(nm_, op);
    if (c.kind === "none") return ctr(nm_ in SWK || nm_ === "dstwin12" ? "未测" : "—", { color: C.gray });
    if (c.kind === "single") return ctr(`${pp(c.pct)}（1）`, { color: C.gray, italic: true });
    const big = Math.abs(c.pct) >= 5 && c.same;
    const col = big ? (c.pct < 0 ? C.teal : C.red) : C.ink;
    if (Math.abs(c.pct) < 0.05 && c.worst === 0 && c.best === 0) return ctr(`0（${c.n}）`, { color: C.ink });
    return ctr(`${pp(c.pct)}（${c.n}）`, { color: col, bold: big });
  };
  const ref = (n) => (n in ROB ? (ROB[n] === "rec" || ROB[n] === "la16" ? "offp1" : "off") : n in SWK ? "off s0 (p0)" : "off s0");
  const rows = [["方案", "对照", ...FOUR.map((o) => OP_LABEL[o])]];
  rows.push([{ text: "off（ns）", options: { bold: true } }, ctr("—"), ...base4("off")]);
  rows.push([{ text: "offp1（ns）", options: { bold: true } }, ctr("—"), ...base4("offp1")]);
  const order = ["srcfc", "etag_fc", "itag_age", "itag_deficit", "deficit", "aimd", "hat", "ecn", "tagwin", "dbid", "dstwin8", "dstwin12", "dstwin16", "la16"];
  order.forEach((k) => {
    const win = k.startsWith("dstwin") || k === "la16";
    const single = !(k in ROB);
    rows.push([{ text: k + (single ? "*" : ""), options: { bold: win, color: k === "la16" ? C.red : win ? C.teal : single ? C.gray : C.ink } },
      ctr(ref(k), { color: C.gray, fontSize: 6.8 }), ...FOUR.map((op) => cell(k, op))]);
  });
  table(s, rows, 0.45, 1.04, 6.2, [0.95, 0.72, 1.13, 1.13, 1.13, 1.14], { size: 7.2, rowH: Array(17).fill(0.19), margin: 0.01 });
  text(s, "单元格 = 相对对照的配对均值（负 = 更快）（n）。红 / 青 = |Δ| ≥ 5% 且各配对种子同号；黑 = 噪声量级；灰斜体 = 单种子（*），不能判断显著性。off / offp1 行为 makespan 均值 ns（n）。",
    0.45, 4.36, 6.2, 0.3, { fontSize: 7, color: C.gray });
  const wr = fourCell("la16", "uniform_write"), wh = fourCell("la16", "hotspot_write");
  const TW = { uniform_read: RB.checks.port1_vs_port0_twins["uniform_read:offp1_vs_off"]["1"] };
  card(s, 6.8, 1.04, 2.75, 1.62, C.navy, "对照与写场景", [
    ["对照：", `offp1 与 off 在均匀读 / hotspot 读上不同（如均匀读种子 1：${f0(TW.uniform_read.offp1)} vs ${f0(TW.uniform_read.off)} ns），写场景逐种子相同。`],
    ["la16 写：", `来自 la_wfix，与 offp1 逐种子相同（最大差 ${RB.checks.write_la16_fix.max_abs_diff_vs_offp1_ns.toFixed(1)} ns，${RB.checks.write_la16_fix.n_pairs} 对；n=${wr.n}/${wh.n}），即 la16 写 = off。dstwin8 / 12 / 16 的写在 v3 未测。`],
  ], { size: 7.4, para: 2, titleGap: 0.26, titleSize: 10 });
  card(s, 6.8, 2.74, 2.75, 1.58, C.amber, "噪声水平", [
    `均匀读同一配置换种子，makespan 极差为均值的 ${Math.min(...UR_RANGE).toFixed(1)}%–${Math.max(...UR_RANGE).toFixed(1)}%（n ≥ 5 的 ${UR_RANGE.length} 个配置），即 ±~10%；配对差也正负都有。`,
    `hotspot 读：off 极差 ${((R3("hotspot_read", "off").max - R3("hotspot_read", "off").min) / R3("hotspot_read", "off").mean * 100).toFixed(1)}%，窗口方案仅 ${Math.min(...HR_WIN_RANGE).toFixed(1)}%–${Math.max(...HR_WIN_RANGE).toFixed(1)}%。`,
  ], { size: 7.4, para: 2, titleGap: 0.26, titleSize: 10 });
  const hrD = fourCell("dstwin12", "hotspot_read"), hrL = fourCell("la16", "hotspot_read"), urD = fourCell("dstwin12", "uniform_read"), urL = fourCell("la16", "uniform_read");
  const hrOth = ["srcfc", "etag_fc", "itag_age", "itag_deficit"].map((k) => fourCell(k, "hotspot_read").pct);
  const urOth = ["srcfc", "etag_fc", "itag_age", "itag_deficit"].map((k) => fourCell(k, "uniform_read").pct);
  const sg = (k) => { const c = fourCell(k, "hotspot_read"); return `${k} ${pp(c.pct)}${c.same ? "（逐种子同号）" : ""}`; };
  const urS = (k) => fourCell(k, "uniform_read");
  banner(s, `hotspot 读：dstwin12 ${pp(hrD.pct)}、la16 ${pp(hrL.pct)}（n=${hrL.n}，la16 逐种子 ${pp(hrL.best)}~${pp(hrL.worst)}；两者相差 ${Math.abs(hrL.pct - hrD.pct).toFixed(1)} 个百分点，小于种子间极差 ${Math.min(...HR_WIN_RANGE).toFixed(1)}–${Math.max(...HR_WIN_RANGE).toFixed(1)}%）。其余 n=3 方案：${["srcfc", "etag_fc", "itag_age", "itag_deficit"].map(sg).join("，")}，其余逐种子正负混杂。均匀读：dstwin12 ${pp(urD.pct)}、la16 ${pp(urL.pct)}（n=${urL.n}，最差种子 ${pp(urD.worst)} / ${pp(urL.worst)}），srcfc ${pp(urS("srcfc").pct)}（n=${urS("srcfc").n}，同号）；均在 ±~10% 噪声内，不能据此判断快慢。写：la16 = off；srcfc ${pp(fourCell("srcfc", "uniform_write").pct)} / ${pp(fourCell("srcfc", "hotspot_write").pct)}，itag_age 均匀写 ${pp(fourCell("itag_age", "uniform_write").pct)}（n=3，同号）。`, 4.62, 0.52, { size: 7.6 });
}

// ---------------------------------------------------------------- 11 comparison 2: collectives
{
  const s = base("cmpcoll", "② 方案比较与选择", "比较 2：集合通信（7 个场景 × 全部方案）",
    "格内 = 相对 off 的配对均值（%，负 = 更快），jitter = start_jitter_seed 0–2；coll_v3.json（la16 构建 8db82e46，其余 9c6f06eb）；port 1 配置与普通 off 配对（无 offp1 集合通信运行，假设负载与 port 无关）。alw = alw_screen.json（推断 top 配置，未在 v3 重跑）");
  img(s, "coll_heat.png", 0.45, 1.04, 5.85, 3.6, "left");
  const w8 = CSUM3("w8"), w12 = CSUM3("rec"), w16 = CSUM3("w16"), la = CSUM3("la16");
  const g = CV.root_read_rate.info_gather_phase1_seed0;
  const ag = (k) => C3("allgather_c4", k).vs_off.mean_pct;
  card(s, 6.4, 1.04, 3.15, 1.98, C.red, "为什么 dstwin 在集合通信上回退", [
    "集合通信按计划严格顺序发射，两个端口共用一个计划：队头指向的链路窗口一满，整个核停发，而后面的请求可能指向空闲链路。",
    "此时该链路上确有 W 笔在途读，链路确实在忙，拥塞信号没有可检测的「误限」，所以无法靠「检测拥塞」修复。",
    `窗口越小越慢：allgather×4 dstwin8 ${pp(ag("w8"))} → dstwin12 ${pp(ag("rec"))} → dstwin16 ${pp(ag("w16"))}；gather 读阶段 off ${num(g.off.rate_B_per_ns, 1)} → dstwin12 ${num(g.rec.rate_B_per_ns, 1)} / dstwin8 ${num(g.w8.rate_B_per_ns, 1)} B/ns（种子 0）。la16 让核越过队头：allgather×4 ${pp(ag("la16"))}，gather ${num(g.la16.rate_B_per_ns, 1)} B/ns。`,
  ], { size: 7.2, para: 2, titleGap: 0.26, titleSize: 10 });
  const rttC = alwRange("rtt", (c) => c.coll_vs_off_pct.allgather_c4), rttU = alwRange("rtt", (c) => c.uniform_vs_off_pct), rttH = alwRange("rtt", (c) => c.hotspot_vs_dstwin12_pct);
  const muxC = alwRange("mux", (c) => c.coll_vs_off_pct.allgather_c4), muxH = alwHotVsOff("mux");
  const nRtt = Object.keys(ALW.criteria).filter((k) => k.startsWith("rtt")).length, nMux = Object.keys(ALW.criteria).filter((k) => k.startsWith("mux")).length;
  if (Object.values(ALW.criteria).some((c) => c.winner)) throw new Error("an alw config is flagged winner in alw_screen.json");
  card(s, 6.4, 3.08, 3.15, 1.56, C.amber, "alw（自适应窗口）为什么没成", [
    `alw = 窗口随拥塞信号自适应（rtt 探针 / Mux 占用）；筛选 ${nRtt + nMux} 个配置（推断 top 配置，未在 v3 重跑），无一达标。`,
    `rtt 类（${nRtt} 个）：hotspot 读与 dstwin12 差 ${rg1(rttH)}，但 allgather×4 ${rg1(rttC, 0)}、均匀读 ${rg1(rttU)}；mux 占用类（${nMux} 个）：hotspot 读相对 off ${rg1(muxH, 0)}（几乎无收益），allgather×4 ${rg1(muxC, 0)}。`,
    "根因同左：队头阻塞时链路确实繁忙，信号无从区分。",
  ], { size: 7.2, para: 2, titleGap: 0.26, titleSize: 10 });
  const many = Object.keys(COLLK).filter((k) => collNRange(k) === "1");
  banner(s, `样本数：dstwin8 / 12 / 16、la16、srcfc 每场景 3 个 jitter 种子（配对均值）；${many.length} 个方案（${many.join("、")}）每场景只有 1 个样本（淡色斜体），不能估计方差。7 场景几何平均 / 最差场景：la16 ${pp(la.geomean_pct, 2)} / ${pp(la.worst_pct)}（${sceneLabel(la.worst_scene)}），dstwin12 ${pp(w12.geomean_pct, 2)} / ${pp(w12.worst_pct)}，dstwin16 ${pp(w16.geomean_pct, 2)} / ${pp(w16.worst_pct)}，dstwin8 ${pp(w8.geomean_pct, 2)} / ${pp(w8.worst_pct)}（${sceneLabel(w8.worst_scene)}）；la16 逐种子最差仍有 ${pp(collWorstSeed("la16"))}，最好 ${pp(collBestSeed("la16"))}（均在 allgather×4，差异来自 jitter）。`, 4.7, 0.44, { size: 7.4 });
}

// ---------------------------------------------------------------- 12 comparison + selection
{
  const s = base("select", "② 方案比较与选择", "综合对比与选择：hotspot 读收益 × 集合通信代价（全部方案）",
    "实心 = n=3 多种子配对（robust_v3.json，对同端口对照），空心 = 单种子（data_v3.json；dstwin8 / 16 为 port 0 扫描）；横轴 = coll_v3.json 几何平均。构建：pareto4 / coll_dw 9c6f06eb，robust / coll_la 8db82e46，la_wfix 写 e6bfb0cd；跨构建配对只轻度核对（均匀读 off 种子 0、srcfc = srcfcp1）");
  img(s, "select_scatter.png", 0.45, 1.04, 4.25, 3.0, "left");
  const hdr = ["方案", "hotspot 读", "集合 几何均 / 最差", "均匀读", "写 均匀 / hotspot", "面积"];
  const cellP = (c) => (c.kind === "none" ? ctr("未测", { color: C.gray }) : c.kind === "single" ? ctr(`${pp(c.pct)}(1)`, { color: C.gray, italic: true }) : ctr(`${pp(c.pct)}(${c.n})`, { color: Math.abs(c.pct) >= 5 && c.same ? (c.pct < 0 ? C.teal : C.red) : C.ink, bold: Math.abs(c.pct) >= 5 && c.same }));
  const wcell = (k) => {
    const a = fourCell(k, "uniform_write"), b = fourCell(k, "hotspot_write");
    if (a.kind === "none") return ctr("未测", { color: C.gray });
    const z = (c) => (Math.abs(c.pct) < 0.05 && c.worst === 0 && c.best === 0 ? "0" : pp(c.pct));
    return ctr(`${z(a)} / ${z(b)}`);
  };
  const areaOf = (k) => (k === "la16" ? `${fmtA(A3.la16.proxy)}+` : k === "dstwin8" ? fmtA(dwArea(8).proxy) : k === "dstwin12" ? fmtA(A3.rec.proxy) : k === "dstwin16" ? fmtA(A3.rec.w16) : fmtA(DV3.area[k === "aimd" ? "aimd_t20" : k === "hat" ? "hat_t50" : k === "ecn" ? "ecn_t25" : k]));
  const rowFor = (k, label) => {
    const win = k.startsWith("dstwin") || k === "la16", L = k === "la16";
    const cs = CSUM3(COLLK[k]), nn = collNRange(k);
    const o = L ? { bold: true, color: C.red, fill: { color: C.redLight } } : {};
    const mk = (c) => { const t = c; if (L) t.options = Object.assign({}, t.options, { fill: { color: C.redLight } }); return t; };
    return [{ text: label || k, options: Object.assign({ bold: win, color: L ? C.red : win ? C.teal : C.ink }, L ? { fill: { color: C.redLight } } : {}) },
      mk(cellP(fourCell(k, "hotspot_read"))),
      mk(ctr(`${pp(cs.geomean_pct, 2)} / ${pp(cs.worst_pct)}(${nn})`, { color: cs.worst_pct > 5 ? C.red : C.ink, bold: cs.worst_pct > 5, italic: nn === "1" })),
      mk(cellP(fourCell(k, "uniform_read"))), mk(wcell(k)), mk(ctr(areaOf(k)))];
  };
  const rows = [hdr];
  ["la16", "dstwin16", "dstwin12", "dstwin8", "srcfc", "etag_fc", "itag_age", "itag_deficit"].forEach((k) => rows.push(rowFor(k)));
  const oth = ["deficit", "aimd", "hat", "ecn", "tagwin", "dbid"];
  rows.push([{ text: "deficit … dbid（6 个，单种子）", options: { color: C.gray } },
    ctr(`${pp(Math.min(...oth.map(HR_PCT)))}~${pp(Math.max(...oth.map(HR_PCT)))}`, { color: C.gray, italic: true }),
    ctr(`${pp(Math.min(...oth.map(GEO)), 1)}~${pp(Math.max(...oth.map(GEO)), 1)} / 最差 ${pp(Math.max(...oth.map(WORST)))}`, { color: C.gray, italic: true }),
    ctr("第 " + PG.cmp4 + " 页", { color: C.gray }), ctr("第 " + PG.cmp4 + " 页", { color: C.gray }), ctr(`${fmtA(DV3.area.deficit, 2)}~${fmtA(DV3.area.dbid, 2)}`, { color: C.gray })]);
  table(s, rows, 4.8, 1.04, 4.75, [0.85, 0.72, 1.25, 0.62, 0.86, 0.45], { size: 6.5, rowH: [0.3].concat(Array(9).fill(0.27)), margin: 0.01 });
  const la = CSUM3("la16"), hrL = fourCell("la16", "hotspot_read"), urL = fourCell("la16", "uniform_read");
  text(s, "选择规则（按数据）：hotspot 读 ≤ −40% 的配置有 " + HR_WIN.join("、") + "；其中集合通信几何平均 < 0 且最差场景 ≤ +1% 的只有 " + PASS_ALL.join("、") + "。",
    4.8, 3.86, 4.75, 0.42, { fontSize: 7.4, color: C.navy, bold: true });
  banner(s, `选择 la16：hotspot 读 ${pp(hrL.pct)}（≈ dstwin12 ${pp(fourCell("dstwin12", "hotspot_read").pct)}，n=3），集合通信 ${pp(la.geomean_pct, 2)} / 最差场景 ${pp(la.worst_pct)}（dstwin12 ${pp(CSUM3("rec").geomean_pct, 2)} / ${pp(CSUM3("rec").worst_pct)}；dstwin16 ${pp(CSUM3("w16").geomean_pct, 2)} / ${pp(CSUM3("w16").worst_pct)}），均匀读 ${pp(urL.pct)}（n=${urL.n}，噪声内），写 = off。` +
    `证据强度有限：集合通信每场景 3 个 jitter 种子，la16 逐种子 ${pp(collBestSeed("la16"))}~${pp(collWorstSeed("la16"))}；均匀读差异在 ±~10% 噪声内，只能说「无回退证据」；dstwin16 的四操作只有 port 0 单种子，与 la16 的差距主要来自集合通信（最差场景）；跨构建配对仅轻度核对；面积 ${fmtA(A3.la16.proxy)}+ 不含前瞻缓冲（未建模）。原理与适用范围见第 ${PG.dstwin}、${PG.limits} 页。`, 4.4, 0.74, { size: 7.4 });
}

// ---------------------------------------------------------------- 13 la16 principle
{
  const s = base("la_idea", "③ 最优方案 la16", "la16 原理：每链路在途窗口 + 前瞻发射",
    "来源：la_plan.md（设计）、TrafficGen.h（实现）、la_verify.md（L ≥ 2 时请求目标集合与 L 无关）。\n回退数据 = coll_v3.json（port 1 配对普通 off，jitter 种子 0–2）；gather 读阶段速率为种子 0 的信息性数字；图为示意，不含实测数据");
  img(s, "la_idea.png", 0.45, 1.04, 9.1, 2.25, "left");
  card(s, 0.45, 3.36, 4.5, 1.78, C.teal, "为什么这样设计（由瓶颈推出）", [
    ["瓶颈：", `读路径最窄的一级是 3DIO Mux 链路（每方向 80 B/ns，第 ${PG.bound} 页）；在途读超过一条链路排得空的量，多出的 Dat flit 就在 bufferless 环上绕圈（第 ${PG.mech} 页）。`],
    ["窗口 W：", `每核每链路在途读 ≤ W。一颗 top 的 10 个核共享一条链路，在途 ≤ 10 × ${W_LA} × 512 B = ${f0(LINK_B)} B，80 B/ns 下约 ${f0(LINK_B / 80)} ns 排空（推导，非测量）。只数在途量，不看拥塞。`],
    ["前瞻 L：", `链路不会同时满。队头链路已满时，在队头起 ≤ ${L_LA} 项里发首个目的链路有空位的请求：每条链路各自限流，其余链路继续干活（源端的每链路发射队列）。`],
  ], { size: 8.4, para: 2, titleGap: 0.27, titleSize: 11 });
  card(s, 5.05, 3.36, 4.5, 1.78, C.red, "dstwin 为什么在集合通信上回退", [
    ["机理：", "集合通信按计划顺序发射，两个端口共用一个计划：队头链路一满，整个核停发，后面指向空闲链路的请求发不出去。"],
    ["为什么拥塞检测修不了：", "此时该链路上确有 W 笔在途读，确实在忙（la_plan.md 的分析：allgather×4 同链路连续约 24 项，gather 每链路约 15 项分 2 段；未做链路占用测量）。"],
    ["数据：", `窗口越小越慢：allgather×4 dstwin8 ${pp(AG4("w8"))}、dstwin12 ${pp(AG4("rec"))}、dstwin16 ${pp(AG4("w16"))}；gather 读速率 off ${num(GATHER_RATE.off.rate_B_per_ns, 1)}、dstwin12 ${num(GATHER_RATE.rec.rate_B_per_ns, 1)}、dstwin8 ${num(GATHER_RATE.w8.rate_B_per_ns, 1)} B/ns。la16：allgather×4 ${pp(AG4("la16"))}，gather ${num(GATHER_RATE.la16.rate_B_per_ns, 1)} B/ns。`],
  ], { size: 8.4, para: 2, titleGap: 0.27, titleSize: 11 });
}

// ---------------------------------------------------------------- 14 la16 results
{
  const s = base("la_result", "③ 最优方案 la16", "la16 结果：相对 off、srcfc、dstwin12",
    "来源：robust_v3.json（四操作多种子；port 1 配置对 offp1 配对；la16 写 = out/la_wfix，e6bfb0cd）、coll_v3.json（7 场景 × 3 个 jitter 种子，对普通 off）。\n单元格 = 配对均值 Σcfg/Σref − 1（括号内为 n），红 / 青 = |Δ| ≥ 5% 且逐种子同号；broadcast 四个方案均 = off（" + f0(C3("broadcast", "off").mean) + " ns）；reduce 与 gather 同一计划、数值相同，均计入 7 场景统计");
  text(s, "四种基本操作（闭环，makespan）", 0.45, 1.02, 4, 0.18, { fontSize: 9, bold: true, color: C.navy });
  const dag = (c, o) => { const t = pc(c, o); if (c && c.n && c.conf) t.text += "†"; return t; };
  const rows = [["操作", "off  ns (n)  ×下限", "srcfc\n对 off", "dstwin12\n对 off", "la16  ns (n)  ×下限", "la16\n对 off", "la16\n对 srcfc", "la16 对\ndstwin12"]];
  FOUR.forEach((op) => {
    const off = R3(op, "off"), la = R3(op, "la16");
    rows.push([{ text: OP_LABEL[op], options: { bold: true, align: "left" } },
      ctr(`${f0(off.mean)} (${off.n})  ${x2(off.mean / BOUND4(op))}`),
      pc(blockOf(R3(op, "srcfc").vs_off)), pc(blockOf(R3(op, "rec").vs_off)),
      ctr(`${f0(la.mean)} (${la.n})  ${x2(la.mean / BOUND4(op))}`, { bold: true }),
      pc(blockOf(la.vs_off), { opt: { bold: true } }), dag(blockOf(la.vs_srcfc)), pc(pairedVs(op, "la16", "rec"))]);
  });
  table(s, rows, 0.45, 1.2, 9.1, [0.95, 1.6, 0.9, 1.0, 1.6, 0.9, 0.95, 1.2], { size: 8.2, rowH: [0.34, 0.23, 0.23, 0.23, 0.23], margin: 0.02 });
  text(s, `† 写场景 la16 = off（写窗口 0），对 srcfc 的差即 srcfc 与 off 的差；未测 = v3 没有 dstwin12 的写运行；读场景对照 offp1，均匀读 offp1 缺种子 0（n=${LA_UR.n}）。`,
    0.45, 2.5, 9.1, 0.17, { fontSize: 7.8, color: C.gray });
  text(s, "集合通信（7 个场景 × 3 个 jitter 种子，对 off）", 0.45, 2.72, 5.4, 0.18, { fontSize: 9, bold: true, color: C.navy });
  const cn = (sc) => C3(sc, "off").n;
  const crow = (sc, label) => [{ text: label, options: { align: "left", bold: true } }, ctr(`${f0(C3(sc, "off").mean)} (${cn(sc)})`),
    pc(COLL_ROW(sc, "srcfc"), { d: 1 }), pc(COLL_ROW(sc, "rec")), pc(COLL_ROW(sc, "la16"), { opt: { bold: true } }),
    ctr(COLL_PER(sc, "la16").map((v) => (Math.abs(v) < 0.05 ? "0" : pp(v, 1))).join(" / "), { color: C.gray })];
  const crows = [["场景", "off  ns (n)", "srcfc", "dstwin12", "la16", "la16 逐种子"],
    crow("gather", "gather ≡ reduce"), crow("allgather", "allgather"), crow("allreduce", "allreduce"), crow("alltoall", "alltoall"), crow("allgather_c4", "allgather×4")];
  const sm = (k) => { const x = CSUM3(k); return ctr(`${pp(x.geomean_pct, 2)} / ${pp(x.worst_pct)}`, { bold: true, color: x.worst_pct > 5 ? C.red : C.ink }); };
  crows.push([{ text: "7 场景几何平均 / 最差", options: { align: "left", bold: true } }, ctr("—"), sm("srcfc"), sm("rec"), sm("la16"), ctr(`${pp(collBestSeed("la16"))} ~ ${pp(collWorstSeed("la16"))}`, { color: C.gray })]);
  table(s, crows, 0.45, 2.92, 5.5, [1.4, 0.85, 0.75, 0.9, 0.75, 0.85], { size: 8, rowH: [0.22, 0.21, 0.21, 0.21, 0.21, 0.21, 0.23], margin: 0.015 });
  img(s, "la_result.png", 6.05, 2.72, 3.5, 1.7, "right");
  banner(s, `诚实说明：集合通信每场景只有 ${C3("gather", "la16").n} 个 jitter 种子，la16 逐种子 ${pp(collBestSeed("la16"))} ~ ${pp(collWorstSeed("la16"))}（均在 allgather×4，jitter 即可使单一方案波动约 ±10%），所以 la16 的 ${pp(LA_COLL.geomean_pct, 2)} 只能读作「相对 off 无回退」，不是确定的提速。均匀读 ${pp(LA_UR.pct)}（n=${LA_UR.n}）在 ±~10% 噪声内，不能判断快慢；hotspot 读 la16 与 dstwin12 只差 ${Math.abs(LA_HR.pct - DW_HR.pct).toFixed(1)} 个百分点，小于种子间极差，二者等效。写 = off 是构造结果（写窗口 0）并已核对。`, 4.5, 0.62, { size: 8.4 });
}

// ---------------------------------------------------------------- 15 microarchitecture, algorithm, area
{
  const s = base("uarch", "③ 最优方案 la16", "la16 微架构、算法与面积",
    "来源：TrafficGen.h issue()（算法）、la_plan.md（硬件草案）、la_verify.md / la_write_fix.md（默认关闭与等价性核对）；面积 = makespan_report.pareto4_components 的公式（面积代理 = 1 + 状态位 / 10⁵），data_v3.json area_detail；\n其余方案的细化微架构（uarch top3）= out/noc_uarch_top3_v3，data_v3.json uarch，种子 0");
  const wb = bitLen(W_LA), bits = (8 + 2 + 8) * wb, tot = bits * 120, w12 = bitLen(12), dbits = (8 + 2 + 8) * w12 * 120;
  const steps = [
    ["按 port_rr 选可发射端口（端口信用可用、配额未用完）", "代码"],
    [`取前瞻窗口：集合通信 = 计划 plan[游标 … 游标+L−1]（不跨 phase）；非集合 = 本核预生成目标序列的前 L 项（两个端口共用）`, "代码"],
    ["查静态表得每项的目的链路号 0–7；读且 inflight[link] < W，或写（W=0），算「有空位」", "代码"],
    ["find-first：取窗口内第一个有空位的项（队头满则越过）；L ≤ 1 时退化为 dstwin 的队头判断", "代码；硬件实现为推断"],
    ["发出该项，inflight[link] +1；集合通信把它旋转到游标（被跳过的项保持原序），非集合从序列中取出", "代码"],
    ["释放：读在最后一个 DAT beat 到达、写在 RSP 到达时 inflight[link] −1", "代码"],
  ];
  steps.forEach(([t, tag], i) => {
    const y = 1.05 + i * 0.5;
    const hot = i === 3;
    s.addShape(pres.shapes.OVAL, { x: 0.45, y: y + 0.07, w: 0.3, h: 0.3, fill: { color: hot ? C.red : C.navy }, line: { color: hot ? C.red : C.navy } });
    text(s, String(i + 1), 0.45, y + 0.07, 0.3, 0.3, { fontSize: 10, bold: true, color: C.white, align: "center", valign: "middle" });
    s.addShape(pres.shapes.RECTANGLE, { x: 0.83, y, w: 4.5, h: 0.44, fill: { color: hot ? C.redLight : C.white }, line: { color: hot ? C.red : C.line } });
    text(s, t, 0.9, y + 0.01, 4.36, 0.3, { fontSize: 8.4, valign: "middle" });
    text(s, tag, 0.9, y + 0.29, 4.36, 0.14, { fontSize: 7.6, color: tag.includes("推断") ? "9A6A1F" : C.teal, bold: true });
  });
  table(s, [
    [`状态位（W=${W_LA}，w=${wb} 位）`, "位 / core", "总计"],
    [`8 个在途计数器 × ${wb}`, ctr(8 * wb), ""],
    [`2 个窗口寄存器 × ${wb}（读 / 写）`, ctr(2 * wb), ""],
    [`8 个比较器 × ${wb}`, ctr(8 * wb), ""],
    [{ text: "合计 → 面积代理", options: { bold: true } }, ctr(bits, { bold: true }), ctr(`${f0(tot)} 位 → ${fmtA(AREA_LA.proxy, 4)}`, { bold: true, color: C.teal })],
    ["保守：+每端口保持队头 8 位 × 240", ctr("—"), ctr(`+${f0(HOLD_BITS)} 位 → ${fmtA(AREA_LA.conservative, 4)}`)],
    [{ text: "前瞻缓冲 + find-first", options: { bold: true, color: C.red } }, ctr("未建模", { color: C.red }), ctr("L=16 项/核；位数未估计", { color: C.red })],
    [`对照 dstwin12（w=${w12}）`, ctr(18 * w12), ctr(`${f0(dbits)} 位 → ${fmtA(AREA_DW.proxy, 4)}`)],
  ], 5.45, 1.05, 4.1, [1.85, 0.65, 1.6], { size: 7.8, rowH: 0.235, margin: 0.02 });
  card(s, 5.45, 3.0, 4.1, 1.3, C.amber, "来自代码 vs 推断", [
    ["来自代码：", "窗口计数、前瞻扫描与旋转；L ≤ 1 ≡ dstwin；默认关闭，L 缺省时与旧构建 9 个输出文件逐字节相同（la_verify.md）；链路表取自 bottom_daw.cfg。"],
    ["推断 / 未估计：", "前瞻缓冲每项的内容与位数（链路号 3 位 + 请求描述符）、16 项 find-first 能否在一拍内完成、保持队头寄存器可复用、真实 AIC 的地址交织。"],
  ], { size: 7.9, para: 2, titleGap: 0.26, titleSize: 10 });
  const uaTxt = UA_TOP3.map((k) => { const u = uarchStat(k); return `${k}_ua ${pp(u.vsOff, 2)}（${u.n} 场景，${u.eq} 个与未细化版本逐位相同）`; }).join("；");
  const miss = DV3.completeness.uarch.issues.map((x) => `${sceneLabel(x.scene)} × ${x.scheme}`).join("、");
  banner(s, `对照：其余方案的细化微架构变体（uarch top3，种子 0，相对 off 几何平均）：${uaTxt}。${UA_DONE}/${UA_NEXP} 个作业完成${UA_DONE < UA_NEXP ? `，缺 ${miss} 1 格，该方案只按已有 ${uarchStat("srcfc").n} 个场景统计` : ""}；srcfc 的面积代理 ${fmtA(A3.srcfc.proxy, 4)}（120 × 46 位），细化后 ${fmtA(A3.srcfc.refined, 4)}。`, 4.4, 0.72, { size: 8.4 });
}

// ---------------------------------------------------------------- 16 parameter choice: W and L ablation
{
  const cons = LA_CONS && LA_CONS.n_compared ? `w16L16 与既有 la16 同种子对账：${LA_CONS.n_compared} 格，最大差 ${LA_CONS.max_abs_diff_ns} ns` : "w16L16 与既有 la16 的对账待该批完成";
  const s = base("param", "③ 最优方案 la16", "参数选择：窗口 W 与前瞻深度 L（消融）",
    `来源：dstwin_sweep_v3.json（图 a，out/noc_dstwin*_v3 的 port 0 种子 0 单样本 + port 1 种子 1 点）、coll_v3.json（图 b）、la_abl_v3.json（图 c，out/noc_la_abl_v3，${LA_DONE}/${LA_TOT} 个作业已完成）。\n图 c：port 1、写窗口 0；L=0 即仅窗口；对照 hotspot 读 / 均匀读 = offp1，集合通信 = off；均匀读种子 0 无 offp1（每格 n 最多 5）；${cons}`);
  img(s, "param_w.png", 0.45, 1.03, 9.1, 1.62, "left");
  const done = LA.completeness.complete;
  const best = (() => {
    if (!done) return "";
    const c = LA.configs.filter((k) => LA.summary[k].overall_mean_pct !== null).sort((a, b) => LA.summary[a].overall_mean_pct - LA.summary[b].overall_mean_pct)[0];
    return c ? `；23 格均值最低：${c}（${pp(LA.summary[c].overall_mean_pct, 2)}，最差格 ${pp(LA.summary[c].worst_case_pct)}）` : "";
  })();
  text(s, [
    { text: "(c) W / L 消融：", options: { bold: true, color: C.navy } },
    { text: `行 1–2 为既有数据（dstwin12、la16），行 3–8 为本批消融；格内 = 对照的配对均值 %（n = 已完成 / 应有种子），灰色斜线格 = 尚无数据${LA_DONE < LA_TOT ? `（批作业 ${LA_DONE}/${LA_TOT}，待补）` : ""}${best}。` },
  ], 0.45, 2.68, 9.1, 0.3, { fontSize: 8.4 });
  img(s, "la_abl.png", 0.45, 2.98, 9.1, 2.14, "left");
}

// ---------------------------------------------------------------- 17 limits (1): configuration, baselines, builds
{
  const s = base("limits", "④ 局限与结论", "局限与未确认项（1）：配置、基线方案、构建",
    "来源：hw_audit.md 与附录 / 第 " + PG.hw + " 页，inert_schemes.md（代码与运行目录核查），data_v3_final_notes.md；证据强度与适用范围见第 " + PG.limits2 + " 页");
  const L = (t, o = {}) => ({ text: t, options: Object.assign({ align: "left" }, o) });
  const row = (a, b, c, d) => [L(a, { bold: true, color: C.navy }), L(b), L(c), L(d)];
  table(s, [
    ["项目", "证据", "对结论的影响", "状态"],
    row("未确认的硬件取值",
      "核数：仿真 10 core × 2 端口 = 20 AIC 端口 / top，文档写 24 core；HA 96 个，DAW 只列 94 个；HA 时钟仿真 1.8、hardware_setup.md 写 2.2 GHz；top 3DIO 为合成（真实 top manyring 无 3DIO 设备）。",
      "影响总工作量与绝对 makespan；3DIO Mux 80 B/ns 的容量上限与下限推导不依赖它们（24 core 会抬高总需求）。",
      "待硬件侧确认；已在第 " + PG.hw + " 页披露"),
    row("未确认的模型取值",
      "令牌桶 224/256、桶深 16 为推断；面积位宽（9+12+5 等）与面积上限 1.3 是模型值；srcfc 参数 112/128、窗口 16、传播 3 跳（文档 72/128、64、8，且默认关闭）；jitter 为 0–15 个 0.2 ns 步（0–3 ns）。",
      "srcfc 类结果与面积排序依赖这些取值；la16 的窗口法不使用这些参数。",
      "标为「实验配置 / 模型值」"),
    row("基线方案机制未生效",
      "aimd / hat / ecn / deficit：读结果由 experiment_srcfc 静态速率决定，控制器速率未作用于读（srcfc 对读未启用，控制器挂在 bottom die；旧数据行为相同）。tagwin：e-tag 压力低于目标（采样步长 25），" + INERT.tagwinEqOff + "/" + DV3.scenes.length + " 个场景与 off 逐位相同；admit_raw 的成员索引隐患只影响首个 top die。dbid：读上 FCFS = HA 回复顺序，与 off 逐位相同。",
      "这些方案的「无收益」只说明当前实现下机制未起作用，不能据此否定机制本身；结果按测得值如实呈现。",
      "作为比较基线，不在本轮修复；修复后需重测"),
    row("混合构建",
      "pareto4 / coll_dw / coll_dw_j = 9c6f06eb；robust / oldsch / coll_la = 8db82e46；la16 写 = la_wfix，e6bfb0cd。跨构建只做了轻度核对：均匀读 off 种子 0 相同（4,334.0）、srcfc = srcfcp1（全部均匀 / hotspot 读种子）、la16 写 = offp1（最大差 0.0 ns），以及 2 top die 的 9 文件逐字节检查。",
      "la16 与 off 的集合通信配对是跨构建的，只有上述间接印证。",
      "建议同构建整体重跑"),
    row("其他仿真假设",
      "按顺序遍历 96 个 HA（同一分区 6 个 HA 连续），窗口因此对队头阻塞敏感，真实地址交织会改变连续长度；HBM 延迟取 0；只用子通道 0；开环每对 HA 发 2 笔（闭环 4 笔）。",
      "最优的 W、L 需在真实交织下重调。",
      "未验证"),
  ], 0.45, 1.05, 9.1, [1.2, 4.6, 2.2, 1.1], { size: 8.2, rowH: [0.26, 0.62, 0.62, 0.9, 0.72, 0.56], margin: 0.03 });
}

// ---------------------------------------------------------------- 18 limits (2): strength of evidence, applicability
{
  const urRange = (cfg) => { const b = R3("uniform_read", cfg); return (b.max - b.min) / b.mean * 100; };
  const s = base("limits2", "④ 局限与结论", "局限与未确认项（2）：证据强度与适用范围",
    "来源：robust_v3.json / coll_v3.json（种子数与极差）、mech_v3.json、pass 2a / 2b 的核对记录、la_plan.md、la_verify.md；配置与基线方案的局限见第 " + PG.limits + " 页");
  const L = (t, o = {}) => ({ text: t, options: Object.assign({ align: "left" }, o) });
  const row = (a, b, c, d) => [L(a, { bold: true, color: C.navy }), L(b), L(c), L(d)];
  const single = Object.keys(COLLK).filter((k) => collNRange(k) === "1").length;
  table(s, [
    ["项目", "证据", "对结论的影响", "状态"],
    row("样本数与噪声",
      `deficit … dbid 六个方案只有种子 0，集合通信 ${Object.keys(COLLK).length} 个方案中有 ${single} 个每场景只有 1 个样本；均匀读同一配置换种子极差为均值的 ${Math.min(...UR_RANGE).toFixed(1)}%–${Math.max(...UR_RANGE).toFixed(1)}%；offp1 均匀读种子 0 未运行；集合通信每场景 3 个 jitter 种子。`,
      "小于噪声的差异不能判断快慢；单样本没有方差信息；均匀读的 la16 与 srcfc 之间无法排序。",
      "补种子可缓解"),
    row("开环与机理证据",
      `开环 P 点间隔 2×，峰值与崩塌幅度是采样值（均匀读 P=1 的 1 µs 窗口曾到 ${f0(Math.max(...MECH.ur_p1.series.map((x) => x.goodput)))} B/ns，hotspot 写闭环折算 ${f0(closedRate("hotspot_write"))} 高于开环采样峰值 ${f0(PK.hw.goodput)}）。机理计数是 tick 200000 的终态快照，不能排序因果；「tracker ${f0(MECH.ur_p16.ha_tracked_total)} → ${f0(MECH.ur_p1.ha_tracked_total)}」是 192 个 HA 的合计（平均 ${Math.round(MECH.ur_p1.ha_tracked_total / MECH.ur_p1.ha_n)} ≪ 上限 512），tracker 不是限制因素；Mux 消息率按 64 B beat 计，不是字节率；均匀写平台约 ${pc0(PK.uw.goodput / CAP("uniform_write"))} 的限制级未定位。`,
      "「崩塌」机理链是同时出现的计数加解释，不是因果证明。",
      "未做逐时刻占用采样；可补细 P 扫描"),
    row("集合通信回退的原因",
      "「链路确实繁忙」来自 la_plan.md 的分析，支持证据是 allgather×4 随 W 单调（dstwin8 / 12 / 16）与 gather 读速率表，没有链路占用时序测量；alw 的筛选结果来自推断 top 配置，未在 v3 重跑，只作定性引用。",
      "解释合理，但未被直接验证。",
      "待测"),
    row("前瞻改变发射次序",
      "模拟器把计划中的读当作相互独立的；真实集合通信若有数据依赖或次序要求，则不能越过队头，这一点未建模。前瞻缓冲（每核 L 项 + find-first）没有面积数字，只作定性说明。",
      "la16 在真实集合通信上的适用范围与面积代价未证。",
      "需协议 / RTL 侧评估"),
    row("选择与对比口径",
      "「hotspot 读 ≤ −40%」与面积 1.3 是展示判据，不是设计判据；dstwin8 / 16 的四操作只有 port 0 单种子，w16L0 消融（第 " + PG.param + " 页）将补 port 1；dstwin 的写在 v3 未测；la16 写 = off 为构造结果（写窗口 0）并核对过。",
      "「只有 la16 同时满足」依赖这些阈值。",
      "—"),
  ], 0.45, 1.05, 9.1, [1.2, 4.8, 2.1, 1.0], { size: 8.2, rowH: [0.26, 0.72, 1.05, 0.62, 0.58, 0.62], margin: 0.03 });
}

// ---------------------------------------------------------------- 19 conclusions
{
  const s = base("concl", "总结", "结论与下一步");
  const dropRange = (op, p) => {
    const [lo, hi] = rngOf(op, LC.probs.findIndex((x) => Math.abs(x - p) < 1e-12)), pk = peakOf(op).goodput;
    return `${pp((lo / pk - 1) * 100, 0)}~${pp((hi / pk - 1) * 100, 0)}`;
  };
  const offHr = R3("hotspot_read", "off");
  const othHr = ["srcfc", "etag_fc", "itag_age", "itag_deficit"].map((k) => `${k} ${pp(blockOf(R3("hotspot_read", k).vs_off).pct)}`).join("、");
  const items = [
    [C.red, "1 · 需要源端流控（读）", x2(offHr.mean / BOUND4("hotspot_read")), `hotspot 读 off / 下限（n=${offHr.n}）`,
      `越过饱和点后读 goodput 比峰值低：均匀读 ${dropRange("uniform_read", 0.125)}、hotspot 读 ${dropRange("hotspot_read", 0.03125)}（第 ${PG.curves} 页）；硬件 outstanding 是峰值所需的 ${OUT_XU}–${OUT_XH}×。写不需要：hotspot 写 off 距下限 ${pp((DV3.makespan.hotspot_write.off / DV3.bound_ns.hotspot_write - 1) * 100)}。`],
    [C.purple, "2 · 其余方案没有稳定收益", pp(blockOf(R3("hotspot_read", "srcfc").vs_off).pct), `srcfc 的 hotspot 读（对 off，n=${R3("hotspot_read", "srcfc").vs_off.n}）`,
      `hotspot 读对 off：${othHr}；均匀类场景差异在 ±~10% 噪声内。aimd / hat / ecn / deficit、tagwin、dbid 的机制在本配置下未生效（第 ${PG.limits} 页），不能据此否定机制。`],
    [C.teal, "3 · la16 是当前最佳", pp(LA_HR.pct), `hotspot 读，对 offp1（n=${LA_HR.n}）`,
      `集合通信几何平均 ${pp(LA_COLL.geomean_pct, 2)} / 最差 ${pp(LA_COLL.worst_pct)}（dstwin12 ${pp(DW_COLL.geomean_pct)} / ${pp(DW_COLL.worst_pct)}）；均匀读 ${pp(LA_UR.pct)}（n=${LA_UR.n}，噪声内）；写 = off；面积代理 ${fmtA(AREA_LA.proxy)}+（前瞻缓冲未建模）。`],
  ];
  items.forEach(([col, t, v, lab, b], i) => {
    const x = 0.45 + (i % 2) * 4.6, y = 1.06 + Math.floor(i / 2) * 1.68;
    const w = 4.5, ch = 1.6;
    s.addShape(pres.shapes.RECTANGLE, { x, y, w, h: ch, fill: { color: C.white }, line: { color: C.line, width: 0.75 } });
    s.addShape(pres.shapes.RECTANGLE, { x, y, w: 0.07, h: ch, fill: { color: col }, line: { color: col } });
    text(s, t, x + 0.2, y + 0.07, w - 0.3, 0.26, { fontSize: 11.5, bold: true, color: col });
    text(s, v, x + 0.2, y + 0.4, 1.35, 0.45, { fontSize: 17, bold: true, color: col, valign: "middle", fit: "shrink" });
    text(s, lab, x + 0.2, y + 0.88, 1.35, 0.65, { fontSize: 8.5, color: C.gray });
    text(s, b, x + 1.65, y + 0.38, w - 1.78, ch - 0.42, { fontSize: 8.7 });
  });
  card(s, 5.05, 2.74, 4.5, 1.6, C.amber, "4 · 下一步（均未验证）", [
    ["(a) 完成 W / L 消融：", `${LA_DONE}/${LA_TOT} 个作业已完成，确定 L 与 W（第 ${PG.param} 页）`],
    ["(b) 补样本与对照：", "其余方案补多种子；offp1 均匀读种子 0；同构建重跑跨构建配对"],
    ["(c) 修复并重测基线：", "让 aimd / hat / ecn / deficit 的速率作用于读，修 tagwin 的成员索引"],
    ["(d) 硬件与协议确认：", "10 vs 24 core 等未确认项；集合通信的数据依赖是否允许越过队头；前瞻缓冲的面积"],
  ], { size: 8.5, para: 2, titleGap: 0.27, titleSize: 11 });
  banner(s, `la16 保留 dstwin 的 hotspot 读收益（${pp(LA_HR.pct)}，n=${LA_HR.n}），并消除其集合通信回退（几何平均 ${pp(LA_COLL.geomean_pct, 2)}、最差场景 ${pp(LA_COLL.worst_pct)}，dstwin12 为 ${pp(DW_COLL.geomean_pct)} / ${pp(DW_COLL.worst_pct)}），写 = off。证据边界：其余方案多为单样本、部分基线机制未生效、若干硬件取值未确认、前瞻的发射次序语义与面积未验证（第 ${PG.limits}、${PG.limits2} 页）。`, 4.42, 0.7, { size: 9 });
}

// ---------------------------------------------------------------- 20 appendix A: other schemes
{
  const s = base("appA", "附录 A", "其他方案：机制、单样本筛选与失效核查",
    "来源：collapse_batch.py SCHEMES、CongestionCtrl.h、src/TCsHighWay.cpp；单样本 = data_v3.json 种子 0（hotspot 种子 1），11 个场景相对 off；inert_schemes.md（代码与运行目录核查）；部署范围 = scope_v3.json / etag_scope_v3.json；alw = alw_screen.json（推断 top 配置，未在 v3 重跑）\n多种子比较见第 " + PG.cmp4 + "、" + PG.cmpcoll + " 页；面积见第 " + PG.cands + " 页");
  const L = (t, o = {}) => ({ text: t, options: Object.assign({ align: "left" }, o) });
  const sa = SCOPE.area, es = ETAG_SCOPE.stats.top;
  const NAME2 = { aimd_t20: "aimd", hat_t50: "hat", ecn_t25: "ecn" };
  const defs = [
    ["srcfc", "top 环 NI + AIC", "NI 注入失败 → FC 等级，反向传播 ≤ 3 跳限速 112/128", "读：srcfc 未对读启用，结果 = 静态速率 112/128（experiment_srcfc）的效果"],
    ["itag_age", "环注入口", "i-tag 阈值 ×4（256 拍）、每 CS 在途 tag ≤ 2", `环级机制，未见失效；面积 全 ${fmtA(sa.itag_age.all)} / top ${fmtA(sa.itag_age.top)}`],
    ["itag_deficit", "环注入口", "阈值随上窗口注入成功率缩放（窗口 64）", `环级机制，未见失效；面积 全 ${fmtA(sa.itag_deficit.all, 2)} / top ${fmtA(sa.itag_deficit.top)}`],
    ["etag_fc", "环弹出口", "e-tag 预约弹出槽 ≤ 2，并入 FC 等级", `仅部署 top：${es.n} 场景最差 ${pct(es.worst)}、最好 ${pct(es.best)}、几何 ${pct2(es.geomean)}，面积 ${fmtA(ETAG_SCOPE.area.top)}；多种子下 hotspot 读 ${pp(blockOf(R3("hotspot_read", "etag_fc").vs_off).pct)}（n=3）`],
    ["deficit", "每核速率", "高于均值的核限速 112/128（固定赤字律）", "读结果由静态速率决定，控制器速率未作用于读；hotspot 读与 srcfc 逐位相同"],
    ["aimd_t20", "每核速率", "注入失败率 EWMA > 0.20 乘性降速", "同上（控制器在 bottom die 的 HA 域，读侧无消费者）"],
    ["hat_t50", "每核速率", "拥塞信号 EWMA > 0.50 且本核高于均值才降速", "同上；速率在 0.25–1.0 间变化但结果不变"],
    ["ecn_t25", "每核速率", "目的端 / Mux 压力 EWMA > 0.25 按比例降速", `同上；均匀读四个方案彼此逐位相同（${INERT.fourUrEqEachOther ? "已核对" : "—"}）`],
    ["tagwin", "每核速率", "e-tag 压力 EWMA 驱动每核速率", `${INERT.tagwinEqOff}/${DV3.scenes.length} 个场景与 off 逐位相同：压力低于目标；成员索引隐患只影响首个 top die`],
    ["dbid", "HA 侧", "DBID 授权队列，读深度 1，fcfs", `读 = off（${INERT.dbidEqOff}/2 逐位相同）：FCFS = HA 回复顺序；DBID 只作用于写`],
  ];
  const rows = [["方案", "作用位置", "机制（一句话）", "快 / 平 / 慢", "几何平均", "最好 ~ 最差", "核查结论"]];
  defs.forEach(([k, where, mech, note]) => {
    const st = screen11(k);
    rows.push([L(NAME2[k] || k, { bold: true }), L(where), L(mech), ctr(`${st.w} / ${st.t} / ${st.l}`), ctr(pp(st.geo, 2)), ctr(`${pp(st.best)} ~ ${pp(st.worst)}`), L(note)]);
  });
  table(s, rows, 0.45, 1.04, 9.1, [0.7, 0.8, 2.15, 0.7, 0.62, 0.95, 3.18], { size: 7.4, rowH: [0.24].concat(Array(10).fill(0.285)), margin: 0.015 });
  const nRtt = Object.keys(ALW.criteria).filter((k) => k.startsWith("rtt")).length, nMux = Object.keys(ALW.criteria).filter((k) => k.startsWith("mux")).length;
  const rttC = alwRange("rtt", (c) => c.coll_vs_off_pct.allgather_c4), rttU = alwRange("rtt", (c) => c.uniform_vs_off_pct), rttH = alwRange("rtt", (c) => c.hotspot_vs_dstwin12_pct);
  const muxC = alwRange("mux", (c) => c.coll_vs_off_pct.allgather_c4), muxH = alwHotVsOff("mux");
  card(s, 0.45, 4.18, 4.5, 0.95, C.red, "alw（自适应窗口）：筛选未达标", `${nRtt + nMux} 个配置无一达标：rtt 类 hotspot 读与 dstwin12 差 ${rg1(rttH)}，但 allgather×4 ${rg1(rttC, 0)}、均匀读 ${rg1(rttU)}；mux 占用类 hotspot 读对 off ${rg1(muxH, 0)}。根因同第 ${PG.la_idea} 页：队头阻塞时链路确实繁忙，信号无从区分，转为 la16 的前瞻。`, { size: 7.9, titleGap: 0.25, titleSize: 10 });
  card(s, 5.05, 4.18, 4.5, 0.95, C.purple, "单样本筛选规则与结论", `11 个场景各 1 个样本；进前沿 ≥ 2 次且面积代理 < 1.3 入选：itag_deficit ${frontCount3("itag_deficit")}、itag_age ${frontCount3("itag_age")}、srcfc ${frontCount3("srcfc")}、etag_fc ${frontCount3("etag_fc")} 次；dbid 面积 ${fmtA(DV3.area.dbid, 2)} 超限。单样本的收益在多种子复核中大多消失；失效的基线不能作为机制结论（第 ${PG.limits} 页）。`, { size: 7.9, titleGap: 0.25, titleSize: 10 });
}

// ---------------------------------------------------------------- 21 appendix B: data sources, builds, regeneration
{
  const s = base("appB", "附录 B", "数据来源、构建、复现命令与口径");
  const B = RB.checks.builds;
  card(s, 0.45, 1.06, 4.5, 2.5, C.navy, "数据来源与构建（docs/srcfc_ca_model/*_v3.json）", [
    ["data_v3 ← ", `noc_pareto4_v3、noc_uarch_top3_v3、noc_rank10_v3（9c6f06eb，种子 0）`],
    ["robust_v3 ← ", `noc_robust_v3、noc_oldsch_robust_v3（8db82e46，${B["8db82e46d7e968d9"]} 个运行）；la16 写 ← out/la_wfix（e6bfb0cd，${B.e6bfb0cdc0f9a6e7} 个）`],
    ["coll_v3 ← ", "noc_coll_dw_v3、noc_coll_dw_j_v3（9c6f06eb）、noc_coll_la_v3（8db82e46）"],
    ["load_curve_v3、mech_v3 ← ", "noc_load_curve_hw_v3（40 个开环点）"],
    ["dstwin_sweep_v3、scope_v3、etag_scope_v3 ← ", "各 *_v3 目录（sweep 的 la16 写来自 la_wfix）"],
    ["la_abl_v3 ← ", `noc_la_abl_v3（${LA_TOT} 个作业，collapse_batch --batch-alw-screen）；当前 ${LA_DONE} 个完成`],
  ], { size: 8.3, para: 2, titleGap: 0.28, titleSize: 11 });
  card(s, 5.05, 1.06, 4.5, 2.5, C.teal, "复现（均为本地命令，数据脚本不启动仿真）", [
    ["数据：", "bash docs/srcfc_ca_model/regen_v3.sh（make_data → robust → coll → misc → la_abl，日志 /tmp/regen_v3）；python3 make_mech_v3.py"],
    ["图：", "MPLCONFIGDIR=/tmp/mpl <venv>/bin/python make_figs.py curves mech bdp coll_heat select la_idea la_result param_w la_abl"],
    ["幻灯片：", "node build_deck.js；soffice --headless --convert-to pdf 渲染"],
    ["环境变量：", "V3_OUT_ROOT、V3_JSON_DIR（数据脚本），LA_ABL_JSON、LA_ABL_PNG（消融图试算），DECK_OUT"],
    ["消融批完成后：", "重跑 regen_v3.sh 与 make_figs.py la_abl，再 node build_deck.js，第 " + PG.param + " 页自动更新"],
  ], { size: 8.3, para: 2, titleGap: 0.28, titleSize: 11 });
  card(s, 0.45, 3.64, 9.1, 1.48, C.red, "统一口径与假设", [
    ["比较：", "负值 = makespan 更短；四操作顺序 = 均匀读、均匀写、hotspot 读、hotspot 写；配对均值 = Σcfg/Σref − 1；n = 种子数，n=1 为单样本。port 1 的配置对 offp1 配对；集合通信的 port 1 配置对普通 off 配对（无 offp1 集合通信运行，假设计划顺序负载与 port 无关）。"],
    ["种子：", "均匀 order_seed 0–5，hotspot inject_seed 1–3（旧标签 0–2 对应新 1–3），集合通信 jitter 0–2；集合通信 makespan = max(last_done) − min(first_issue)；开环点要求 200000 拍完成、无 abort。"],
    ["配置：", "12 top + 2 bottom；top 真实 manyring；bottom flit 128 B、真实环延迟表；其余取值与未确认项见第 " + PG.hw + "、" + PG.limits + " 页。"],
  ], { size: 8.3, para: 2, titleGap: 0.28, titleSize: 11 });
}

if (pageNo !== ORDER.length) throw new Error(`built ${pageNo} slides, expected ${ORDER.length}`);
pres.writeFile({ fileName: OUT_FILE }).then(() => console.log("wrote " + OUT_FILE + " (" + pageNo + " slides)"));
