// Builds docs/srcfc_ca_model/源端流控_CA_model_研究.pptx (28 slides; 10 x 5.625 in; readability pass: body >= 10 pt, tables >= 8.5 pt, details in appendices / speaker notes).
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
  "la_idea", "la_result", "la_coll", "uarch", "param", "abl", "limits", "limits2", "concl",
  "appA1", "appA2", "appB1", "appB2", "appC1", "appC2", "appD"];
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
pres.title = "12 top + 2 bottom 源端流控研究：瓶颈、全部方案的统一比较与最优方案 la16";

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
// worst / best SINGLE cell (scene x jitter seed) of a collective config vs off, as opposed to the worst scene MEAN (CSUM3(cfg).worst_pct)
const collExtCell = (cfg, sign) => {
  let b = null;
  COLL3.forEach((sc) => { const p = C3(sc, cfg).vs_off.per_seed_pct; Object.keys(p).forEach((j) => { if (!b || sign * p[j] > sign * b.pct) b = { pct: p[j], scene: sc, seed: j }; }); });
  return b;
};
const WORST_CELL = (cfg) => collExtCell(cfg, 1), BEST_CELL = (cfg) => collExtCell(cfg, -1);
const cellTxt = (c) => `${pp(c.pct)}（${sceneLabel(c.scene)} jitter ${c.seed}）`;
const wsTxt = (cfg) => { const x = CSUM3(cfg); return `${pp(x.worst_pct)}（${sceneLabel(x.worst_scene)}）`; };   // worst scene MEAN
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
const LA_CONS_N = LA_CONS ? LA_CONS.n_compared : 0;
const LA_CONS_NZ = LA_CONS && LA_CONS.nonzero ? Object.keys(LA_CONS.nonzero) : [];
const LA_CONS_MAX = LA_CONS && LA_CONS.max_abs_diff_ns != null ? LA_CONS.max_abs_diff_ns : 0;
const LA_CONS_HR = LA_CONS && LA_CONS.cells ? Object.keys(LA_CONS.cells).filter((k) => k.startsWith("hotspot_read") && LA_CONS.cells[k].abs_diff_ns === 0).length : 0;
const laCell = (cfg, sc) => (((LA.cells || {})[cfg] || {})[sc]) || {};
const LA_NPAIR = LA.summary.w16L16.n_expected_paired;
LA.configs.forEach((k) => { const m = LA.summary[k]; if (m.n_paired !== m.n_expected_paired || m.n_paired !== LA_NPAIR) throw new Error("la_abl_v3: unpaired cells in " + k); });
const laCellName = (key) => { const m = /^(.*)_([js])(\d+)$/.exec(key); return m ? `${sceneLabel(m[1])} ${m[2] === "j" ? "jitter" : "种子"} ${m[3]}` : key; };
const laUrAbl = laCell("w16L16", "uniform_read");
const LA_UR_ABL = laUrAbl.n_paired ? { n: laUrAbl.n_paired, pct: laUrAbl.mean_pct } : null;     // la16 re-run in the ablation batch
const LA_REF_UR = (LA.references && LA.references.uniform_read) || "offp1";
const URBOTH = `${pp(LA_UR.pct)}（robust_v3，n=${LA_UR.n}）/ ${LA_UR_ABL ? pp(LA_UR_ABL.pct) + "（消融批重跑，n=" + LA_UR_ABL.n + "）" : "消融批无数据"}`;
// run-to-run reproducibility of uniform_read (read straight from the run directories under out/)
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
  ? `off 均匀读 order 种子 1 在不同批次得 ${REPRO_TICKS.map((v) => f0(v)).join(" / ")} tick（${REPRO_NS.map((v) => f0(v)).join(" / ")} ns；极差 ${REPRO_SPREAD.toFixed(0)}%，约 ±${(REPRO_SPREAD / 2).toFixed(0)}%；依次来自 out/noc_ctl_e6bf_v3 与 noc_ctl_8db8_v3（二者相同）、noc_robust_v3、la_screen_v3）`
  : "off 均匀读 order 种子 1 在不同批次的 tick 数不同（运行目录缺失，数字未能读取）";
const REPRO_P1 = REPRO.ctlP1s1 && REPRO.ctlOff4 && REPRO.ctlP1s4
  ? `同一批（noc_ctl_e6bf_v3）里 off 与 offp1 在种子 1、4 逐位相同（${f0(REPRO.ctl.ticks)} / ${f0(REPRO.ctlP1s1.ticks)}，${f0(REPRO.ctlOff4.ticks)} / ${f0(REPRO.ctlP1s4.ticks)} tick），而 noc_robust_v3 里 off 与 offp1 的种子 1 为 ${nsFmt(R3("uniform_read", "off").seeds["1"])} 与 ${nsFmt(R3("uniform_read", "offp1").seeds["1"])} ns`
  : "";
const CONS_TXT = LA_CONS_N ? `w16L16 与 robust / coll_la 的 la16 同种子对账：${LA_CONS_N} 格中 ${LA_CONS_N - LA_CONS_NZ.length} 格逐位相同（hotspot 读 ${LA_CONS_HR}/${Object.keys(LA_CONS.cells || {}).filter((k) => k.startsWith("hotspot_read")).length}），${LA_CONS_NZ.length} 格不同（${LA_CONS_NZ.join("、")}；最大差 ${nsFmt(LA_CONS_MAX)} ns）：这是运行间变化，不是方案差异` : "w16L16 与 la16 的对账缺失";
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
  text(s, "瓶颈与上限分析 · 全部方案的统一比较与选择 · 最优方案 la16（链路在途窗口 + 前瞻发射）",
    0.8, 3.05, 8.8, 0.4, { fontSize: 13, color: "CADCFC" });
  const tags = [["周期级仿真", C.teal], ["12 top + 2 bottom", C.amber], ["bufferless 多环 NoC", "5B7FA6"]];
  let tx = 0.8;
  tags.forEach(([t, col]) => {
    const w = 0.3 + t.length * 0.15;
    s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: tx, y: 3.75, w, h: 0.34, fill: { color: col }, line: { color: col }, rectRadius: 0.08 });
    text(s, t, tx, 3.75, w, 0.34, { fontSize: 10.5, bold: true, color: C.white, align: "center", valign: "middle" });
    tx += w + 0.15;
  });
  text(s, "数据来源：tests/soc_sim 仿真结果（out/noc_load_curve_hw_v3、noc_pareto4_v3、noc_uarch_top3_v3、noc_robust_v3、noc_coll_dw_v3、noc_coll_la_v3、la_wfix、noc_la_abl_v3 等）",
    0.8, 4.75, 8.7, 0.55, { fontSize: 9, color: "9FB3C8" });
}

// ---------------------------------------------------------------- 2 summary (executive summary = the 5 revision points)
{
  const s = base("summary", "概要", `概要：la16 hotspot 读 ${pp(LA_HR.pct)}，集合通信无回退，写 = off`,
    "数字来源：data_v3 / load_curve_v3 / mech_v3 / robust_v3 / coll_v3 的 JSON（见第 " + PG.appB1 + " 页）",
    `均匀读运行间不可复现（原因未查明）、其余方案多为单样本、部分硬件取值未确认（第 ${PG.limits} 页）`);
  const oth = ["srcfc", "etag_fc", "itag_age", "itag_deficit"].map((k) => `${k} ${pp(blockOf(R3("hotspot_read", k).vs_off).pct)}`).join("、");
  const rows = [
    [C.navy, "① 硬件一致性", `第 ${PG.hw} 页`, "80 B/ns", "3DIO Mux 链路，读路径最窄",
      `容量上限 ${f0(CAP("uniform_read"))} / ${f0(CAP("hotspot_read"))} B/ns，理论下限 ${f0(DV3.bound_ns.uniform_read)} / ${f0(DV3.bound_ns.hotspot_read)} ns（均匀 / hotspot 读）；硬件取值有待确认项（第 ${PG.hw} 页）`],
    [C.teal, "② 开环与闭环", `第 ${PG.method}、${PG.curves} 页`, x2(DV3.makespan.hotspot_read.off / DV3.bound_ns.hotspot_read), "hotspot 读闭环 off ÷ 下限",
      `开环看网络能消化多少，闭环比较方案；均匀读开环峰值 ${f0(PK.ur.goodput)} B/ns，之后崩塌；写不崩塌`],
    [C.red, "③ 崩塌的瓶颈解释", `第 ${PG.mech}、${PG.little} 页`, `${OUT_XU}× / ${OUT_XH}×`, "硬件 outstanding ÷ 峰值所需",
      `超过上限后 flit 在环上绕圈、Req 进不了环，Mux 消息率反而 ${MECH.ur_p16.mux_msg_per_ns.toFixed(1)} → ${MECH.ur_p1.mux_msg_per_ns.toFixed(1)} /ns；这些计数同时出现，不能排先后`],
    [C.purple, "④ la16 设计", `第 ${PG.la_idea}、${PG.uarch} 页`, `${fmtA(AREA_LA.proxy)}+`, "面积代理（不含前瞻缓冲）",
      `每核每链路读窗口 W=${W_LA} + 前瞻发射 L=${L_LA}；写与 off 逐种子相同（${RB.checks.write_la16_fix.n_pairs} 对）`],
    [C.amber, "⑤ 验证结果", `第 ${PG.la_result}、${PG.la_coll} 页`, pp(LA_HR.pct), `hotspot 读，对 offp1（n=${LA_HR.n}）`,
      `集合通信几何均 ${pp(LA_COLL.geomean_pct, 2)}（最差场景均值 ${wsTxt("la16")}，最差单格 ${cellTxt(WORST_CELL("la16"))}）；均匀读 ${pp(LA_UR.pct)}（n=${LA_UR.n}），在噪声内；其余方案 hotspot 读无同号收益`],
  ];
  const y0 = 1.08, rh = 0.66, st = 0.7;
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
  banner(s, `选择 la16：hotspot 读 ${pp(LA_HR.pct)}，集合通信几何均 ${pp(LA_COLL.geomean_pct, 2)}，写 = off；其余方案无稳定收益`, 4.58, 0.3, { size: 10 });
  notes(s, "【备注：本页被移出的细节】",
    `其余方案 hotspot 读（对 off）：${oth}，无同号收益。`,
    `dstwin12：hotspot 读 ${pp(DW_HR.pct)}，集合通信几何均 ${pp(DW_COLL.geomean_pct, 2)}，最差场景均值 ${wsTxt("rec")}，最差单格 ${pp(WORST_CELL("rec").pct)}。`,
    `开环：均匀读峰值是上限的 ${pc0(PK.ur.goodput / CAP("uniform_read"))}；hotspot 读峰值 ${f0(PK.hr.goodput)} B/ns。`,
    `均匀读 la16 ${URBOTH}；同配置重跑本身相差约 ±${(REPRO_SPREAD / 2).toFixed(0)}%，不能判断快慢。`,
    `Req 入环 credit 为 0 的 AIC 端口 ${MECH.ur_p1.aic_ports_req_credit0}/${MECH.ur_p1.aic_ports_sending}；bottom Dat flit ${f0(MECH.ur_p16.ring.bot_Dat.flits)} → ${f0(MECH.ur_p1.ring.bot_Dat.flits)}。`,
    `写与 off 逐种子相同，最大差 ${RB.checks.write_la16_fix.max_abs_diff_vs_offp1_ns.toFixed(1)} ns；L ≥ 2 时各 HA 收到的请求数与 L 无关（la_verify.md）。`,
    "其余证据边界：其余方案多为单样本、部分基线机制未生效、前瞻改变发射次序且面积未估计。");
}

// ---------------------------------------------------------------- 3 hardware conditions
{
  const s = base("hw", "背景", "硬件条件：核心参数有出处，4 项仍待硬件侧确认",
    "来源：docs/ 下 topology、noc_setup、hardware_setup、flowcontrol_setup，bottom_manyring.csv、bottom_daw.cfg 等；\n配置由 gen_config.py 生成，推断与冲突记录在各运行的 config/assumptions.json",
    `未确认项影响绝对 makespan，不影响 80 B/ns 的瓶颈推导；完整审计表见第 ${PG.appC1}、${PG.appC2} 页`);
  const TAG = { real: ["真实", C.teal], infer: ["推断", "9A6A1F"], assume: ["假设", C.red], exp: ["实验配置", C.purple] };
  const tagged = (...parts) => {
    const runs = [];
    parts.forEach(([kind, body], i) => {
      runs.push({ text: TAG[kind][0] + "：", options: { bold: true, color: TAG[kind][1] } });
      runs.push({ text: body + (i < parts.length - 1 ? "；" : ""), options: { color: C.ink } });
    });
    return { text: runs, options: { align: "left", fontSize: 8.5 } };
  };
  const L = (t, o = {}) => ({ text: t, options: Object.assign({ align: "left", fontSize: 9 }, o) });
  table(s, [
    ["项目", "仿真取值", "依据（标记见下）"],
    [L("Top die ×12", { bold: true }), L("2 H 环 × 21 CS，2.5 GHz；10 core × 2 端口 = 20 AIC 端口"),
      tagged(["real", "top_ring_cfg"], ["infer", "10 core 的划分"])],
    [L("Bottom die ×2", { bold: true }), L("28 环，1.8 GHz；flit 128 B；96 HA；48 条 3DIO 链路"),
      tagged(["real", "bottom_manyring.csv、noc_setup.md"])],
    [L("3DIO Mux", { bold: true }), L("共 96 条；每方向 32 B × 2.5 GHz = 80 B/ns"),
      tagged(["real", "链路数"], ["infer", "宽 32 B（topology.md）"])],
    [L("HA 与事务", { bold: true }), L("HA 134 B/ns，tracker 512；outstanding 读 512 / 写 256；HBM 延迟 0"),
      tagged(["infer", "134 与 512 的解读"], ["assume", "HBM 延迟 0"])],
    [L("流控参数", { bold: true }), L(`srcfc 限速 112/128、窗口 16、传播 3 跳（硬件文档 72/128、64、8，默认关闭）`),
      tagged(["exp", "gen_config.py，不是硬件值"])],
  ], 0.45, 1.06, 9.1, [1.05, 4.6, 3.45], { size: 9, rowH: [0.25, 0.4, 0.4, 0.4, 0.4, 0.4], margin: 0.04 });
  text(s, [
    { text: "标记：", options: { bold: true, color: C.navy } },
    { text: "真实", options: { bold: true, color: C.teal } }, { text: " = 文档或配置原值；" },
    { text: "推断", options: { bold: true, color: "9A6A1F" } }, { text: " = 文档未直接给出、由我们解读；" },
    { text: "假设", options: { bold: true, color: C.red } }, { text: " = 仿真自设；" },
    { text: "实验配置", options: { bold: true, color: C.purple } }, { text: " = 本研究方案参数" },
  ], 0.45, 3.5, 9.1, 0.22, { fontSize: 9, color: C.ink });
  const by = 3.8, bh = 1.08;
  s.addShape(pres.shapes.RECTANGLE, { x: 0.45, y: by, w: 9.1, h: bh, fill: { color: C.amberLight }, line: { color: C.amber, width: 0.75 } });
  s.addShape(pres.shapes.RECTANGLE, { x: 0.45, y: by, w: 0.07, h: bh, fill: { color: C.amber }, line: { color: C.amber } });
  text(s, "未解决的冲突与差异（结果依赖这些取值，需硬件侧确认）", 0.62, by + 0.04, 8.8, 0.22, { fontSize: 10, bold: true, color: "9A6A1F" });
  bullets(s, [
    ["core 数：", "仿真 10 core × 2 端口 = 20 AIC 端口；topology.md、hardware_setup.md 写 24 core，无端口表"],
    ["HA：", "每 bottom die 96 个，bottom_daw.cfg 的 DAW 只列 94 个；时钟仿真 1.8 GHz，文档写 2.2 GHz"],
    ["top 3DIO：", "真实 top manyring 里没有 3DIO 设备，仿真合成；AIC 时钟文档有 4 个值，取 1.5 GHz"],
    ["Mux：", "每通道 1 个 FIFO、子通道在此合流，是仿真设计，不是文档值"],
  ], 0.62, by + 0.29, 8.8, bh - 0.31, { fontSize: 10, paraSpaceAfter: 1 });
  notes(s, "【备注：本页被移出的细节】",
    "完整参数审计（每项的取值 / 依据 / 标记）见附录 C1；拓扑图与统计口径见附录 C2。",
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
    "工作量 = 120 core × 96 HA × 4 笔 × 512 B = 23,592,960 B；outstanding 读 512 / 写 256（第 " + PG.hw + " 页）；开环的「拍」为 AIC 时钟（1.5 GHz）",
    `4 种基本操作 + 7 个集合通信、多种子口径、面积代理的定义见第 ${PG.appB2} 页`);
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
      ["怎么发：", "每核向 96 个 HA 各发 4 笔，120 核共 23,592,960 B"],
      ["为什么叫闭环：", "在途数到 outstanding 上限就等完成再发，完成信息回到发送端，形成反馈"],
      ["测什么：", "makespan = 首笔发出到末笔完成的时间（ns），越短越好"],
    ]);
  loopCard(5.05, C.navy, "开环：固定注入率，看网络能消化多少", "类比：每秒来多少车，路能通过多少车",
    ["发生器\n每拍概率 P 发一笔", "网络\n（环 + 3DIO Mux）", "完成\n只统计完成字节"], false, [
      ["怎么发：", "每核每个 AIC 时钟以概率 P 发一笔，P = 1/512 … 1 共 10 点"],
      ["为什么叫开环：", "发多少只由 P 决定，与网络消化多少无关，没有反馈"],
      ["测什么：", "注入率 → 吞吐 goodput（B/ns）和时延；看饱和点与饱和后是否崩塌"],
    ]);
  banner(s, `用法：方案比较一律用闭环（第 ${PG.cmp4} 页起），因为真实芯片跑算子就是闭环；开环只用来找瓶颈和崩塌机理（第 ${PG.curves}、${PG.mech} 页），不用来比方案。`, 4.15, 0.62, { size: 10.5 });
  notes(s, "【备注：本页被移出的细节】",
    "场景：4 种基本操作（均匀 / hotspot × 读 / 写）+ 7 个集合通信（broadcast、gather、reduce、allgather、allreduce、alltoall、allgather×4）。",
    "多种子配对比较：种子 = 均匀 order_seed、hotspot inject_seed、集合通信 start_jitter_seed（核启动随机延迟 0–15 步 × 0.2 ns = 0–3 ns）；配对均值 = Σcfg/Σref − 1，负值更快。",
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
  img(s, "curve_goodput.png", 0.45, 1.06, 5.5, 3.5, "left");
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
    "开环 = 每拍以概率 P 发起一笔（含被 outstanding / credit 挡住的），不管网络是否消化；goodput = 20%–90% 窗口内完成字节 ÷ 窗口时长；P=1 注入 92,160 B/ns 是发生器上限。",
    "平均时延曲线（curve_latency.png）不在页面上：P ≤ 1/64 时延 " + (() => { const u = [].concat(...["uniform_read", "uniform_write", "hotspot_read", "hotspot_write"].map((op) => curveOf(op).slice(0, iP(op, 0.015625) + 1).map((p) => p[2]))); return `${Math.min(...u).toFixed(1)}–${Math.max(...u).toFixed(0)} ns`; })() + "，饱和后上升。",
    `闭环对照：${["uniform_read", "uniform_write", "hotspot_read", "hotspot_write"].map((op) => `${OP_LABEL[op]} makespan ${fmtNum1(DV3.makespan[op].off)} ns（${x2(DV3.makespan[op].off / DV3.bound_ns[op])} 下限）`).join("；")}。`);
  text(s, "goodput = 20%–90% 窗口内完成字节 ÷ 窗口时长；P=1 注入 92,160 B/ns 是发生器上限，不是硬件带宽。", 0.45, 4.58, 5.5, 0.3, { fontSize: 9, color: C.gray });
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
  img(s, "mech_time.png", 0.45, 1.06, 4.45, 3.25, "left");
  const chain = [
    ["① 突发超过上限", `P=1 前几 µs goodput 达 ${f0(burst)}（上限的 ${pc0(burst / CAP("uniform_read"))}），在途触到 ${f0(R2.live_max)} = 120 × 512`, C.navy],
    ["② Dat 在 bottom 环绕圈", `环上 Dat flit ${f0(rg(R1, "bot_Dat").flits)} → ${f0(rg(R2, "bot_Dat").flits)}；平均弹出失败 ${mn(rg(R1, "bot_Dat").eject_fail_per_flit)} → ${mn(rg(R2, "bot_Dat").eject_fail_per_flit)} 次`, C.red],
    ["③ AIC 的 Req 进不了环", `credit 为 0 的 AIC 端口 ${R1.aic_ports_req_credit0} → ${R2.aic_ports_req_credit0} / ${R2.aic_ports_sending}；被接受的请求 ${pc0(R1.accept_frac)} → ${(R2.accept_frac * 100).toFixed(1)}%`, C.red],
    ["④ Mux 反而闲下来", `Mux 消息率 ${mn(R1.mux_msg_per_ns)} → ${mn(R2.mux_msg_per_ns)} /ns；goodput ${f0(R1.goodput)} → ${f0(R2.goodput)}`, C.red],
  ];
  chain.forEach(([a, b, col], i) => {
    const y = 1.06 + i * 0.82, h = 0.76;
    s.addShape(pres.shapes.RECTANGLE, { x: 5.1, y, w: 4.45, h, fill: { color: C.white }, line: { color: C.line } });
    s.addShape(pres.shapes.RECTANGLE, { x: 5.1, y, w: 0.07, h, fill: { color: col }, line: { color: col } });
    text(s, a, 5.27, y + 0.04, 4.2, 0.22, { fontSize: 10.5, bold: true, color: col });
    text(s, b, 5.27, y + 0.28, 4.2, h - 0.3, { fontSize: 10 });
  });
  banner(s, `对照：写 P=1 不崩塌——goodput ${f0(W2.goodput)}（上限的 ${pc0(W2.goodput / CAP("uniform_read"))}），多余流量停在 top Dat NI 入口（环外 ${f0(W2.ni_in_flits.top_Dat_in)} flit），环上不绕圈。`, 4.4, 0.45, { size: 10 });
  const H1 = MECH.hr_p1, H0 = MECH.hr_p64, HW = MECH.hw_p1;
  notes(s, "【备注：本页被移出的细节；读 / 写对照表与 hotspot 数据见附录 D】",
    `为什么 goodput 下降：注入 ${f0(curveOf("uniform_read")[LC.probs.findIndex((x) => x === 0.125)][0])}（P=1/8）起已超过 Mux 上限 ${f0(CAP("uniform_read"))}，而 P=1/16（注入 ${f0(curveOf("uniform_read")[LC.probs.findIndex((x) => x === 0.0625)][0])}）不崩，起崩点在两者之间。突发期 Mux 跑满，Dat flit 弹出失败后留在 bufferless 环上继续绕圈、占住槽位，Req flit 同样绕圈，AIC 的 Req 进不了环；有效数据的出入口被绕圈 flit 挤占，Mux 的实际消息率下降。开环注入率始终高于网络能消化的量，没有降速机制，40 µs 内不回升。`,
    `Req 也在两层环绕圈：bottom Req ${f0(rg(R1, "bot_Req").flits)} → ${f0(rg(R2, "bot_Req").flits)}（失败 ${f0(rg(R1, "bot_Req").eject_fail_per_flit)} → ${f0(rg(R2, "bot_Req").eject_fail_per_flit)}）；top Req ${f0(rg(R1, "top_Req").flits)} → ${f0(rg(R2, "top_Req").flits)}（${f0(rg(R1, "top_Req").eject_fail_per_flit)} → ${f0(rg(R2, "top_Req").eject_fail_per_flit)}）。单链路 Mux 消息率 ${mn(R1.mux_link_min, 2)}–${mn(R1.mux_link_max, 2)} → ${mn(R2.mux_link_min, 2)}–${mn(R2.mux_link_max, 2)} /ns；Mux 消息率变化 ${pp((R2.mux_msg_per_ns / R1.mux_msg_per_ns - 1) * 100, 0)}。`,
    `hotspot：读 P=1 时 goodput ${f0(H1.goodput)}（峰值 ${f0(H0.goodput)} 的 ${pc0(H1.goodput / H0.goodput)}），Req credit 为 0 的 AIC 端口 ${H1.aic_ports_req_credit0}/${H1.aic_ports_sending}，top Req 弹出失败 ${f0(rg(H1, "top_Req").eject_fail_per_flit)} 次，同样的机理；写 P=1 top Req 环也在绕圈（${f0(rg(HW, "top_Req").eject_fail_per_flit)} 次），但 goodput ${f0(HW.goodput)}，闭环折算 ${f0(closedRate("hotspot_write"))} B/ns = 上限的 ${pc0(closedRate("hotspot_write") / CAP("hotspot_write"))}（第 ${PG.bound} 页）。`);
}

// ---------------------------------------------------------------- 8 Little
{
  const needU = NEED_U, needH = NEED_H;
  const nTot = (pk) => pk.goodput * pk.lat / 512;
  const s = base("little", "① 问题与上限", `Little 定律：硬件 outstanding 是峰值所需的 ${OUT_XU}× / ${OUT_XH}×`,
    "在途量 N = goodput × 平均时延 ÷ 512 B（每笔 512 B），再除以 120 个 core；goodput、时延取 load_curve_v3.json 的采样峰值点；\n实测在途取 mech_v3.json（cycles.csv 的 live = 已发出未完成，20%–90% 窗口平均）",
    `所需窗口按开环采样峰值估算（量级判断）；P=1 的在途排队分析见第 ${PG.mech} 页`);
  img(s, "bdp.png", 0.45, 1.06, 3.6, 3.3, "left");
  card(s, 4.25, 1.06, 5.3, 1.75, C.teal, "每核所需在途事务（峰值点）", [
    `均匀读：${f0(PK.ur.goodput)} B/ns × ${PK.ur.lat.toFixed(1)} ns ÷ 512 = ${f0(nTot(PK.ur))} 笔 → ${needU.toFixed(1)} 笔/core`,
    `hotspot 读：${f0(PK.hr.goodput)} × ${PK.hr.lat.toFixed(1)} ÷ 512 = ${f0(nTot(PK.hr))} 笔 → ${needH.toFixed(1)} 笔/core`,
    `硬件允许 512 笔/core → 超出 ${OUT_XU}× / ${OUT_XH}×；实测平均在途 ${f0(MECH.ur_p16.live_mean_20_90)} / ${f0(MECH.hr_p64.live_mean_20_90)} 笔，与公式一致`,
  ], { size: 10, para: 3, titleGap: 0.28, titleSize: 10.5 });
  card(s, 4.25, 2.9, 5.3, 1.4, C.red, "对源端流控的三条要求", [
    ["作用在 AIC 发 REQ 处：", "多余流量须在入网前挡住"],
    ["按目的地区分：", `hotspot 瓶颈是特定链路，全局降速压冷流量（窗口需求相差约 ${(needU / needH).toFixed(0)}×）`],
    ["有界：", "窗口计数直接限制在途数量"],
  ], { size: 10, para: 3, titleGap: 0.28, titleSize: 10.5 });
  banner(s, `结论①：读方向需要源端流控，且应当有界、感知目的地、作用在 AIC 发 REQ 处；这三条是比较各方案的标准（第 ${PG.cands}–${PG.select} 页）。`, 4.4, 0.45, { size: 10 });
  notes(s, "【备注：本页被移出的细节】",
    `outstanding 只在突发初期触发：P=1 时在途一度达 ${f0(MECH.ur_p1.live_max)} = 120 × 512，之后回落到平均 ${f0(MECH.ur_p1.live_mean_20_90)}（${f0(MECH.ur_p1.live_mean_20_90 / 120)} 笔/core，是峰值所需的 ${(MECH.ur_p1.live_mean_20_90 / 120 / needU).toFixed(0)}×），时延 ${f0(MECH.ur_p1.avg_latency)} ns，这些在途事务是环上和 NI 里的排队，不是有效吞吐（第 ${PG.mech} 页）。`,
    "三条要求的依据：多余流量必须在入网前被挡住（机理见机理页）；hotspot 的瓶颈是特定链路，全局降速会压住冷流量；窗口计数直接限制在途数量，不依赖全局降速。");
}

// ---------------------------------------------------------------- 9 candidates
{
  const s = base("cands", "② 方案比较与选择", "候选方案：14 种，只有 dstwin 族与 la16 按目的链路限流",
    "面积代理 = 1 + 新增状态位 / 10⁵（data_v3.json；dstwin8 / 16 按同一公式计算并与 W=12、16 对账）；方案定义：collapse_batch.py、CongestionCtrl.h",
    `la16 面积 ${fmtA(A3.la16.proxy)}+ 不含前瞻缓冲（未建模）；红色 = 面积超过 1.3；方案参数是实验配置（第 ${PG.hw} 页）`);
  const rows = [["方案", "作用位置", "原理（一句话）", "面积代理"]];
  const nm = (k, rec) => ({ text: k, options: { bold: true, color: k === "la16" ? C.red : rec ? C.teal : C.ink } });
  const L = (t) => ({ text: t, options: { align: "left" } });
  const ar = (v, plus) => ctr(fmtA(v) + (plus ? "+" : ""), { color: v > A3.limit ? C.red : C.ink, bold: v > A3.limit || !!plus });
  const R = (k, where, what, areaCell, rec) => rows.push([nm(k, rec), L(where), L(what), areaCell]);
  R("off", "—", "不加源端流控（硬件基线）", ctr("1.000"));
  R("srcfc", "top 环 NI + AIC", "每核全局限速 112/128，失败等级沿环反向通告", ar(DV3.area.srcfc));
  R("deficit", "每核速率（AIC）", "注入量高于均值的核限速 112/128（固定赤字律）", ar(DV3.area.deficit));
  R("aimd", "每核速率（AIC）", "AIMD：注入失败率 EWMA > 0.20 乘性降速", ar(DV3.area.aimd_t20));
  R("hat", "每核速率（AIC）", "AIMD：拥塞 EWMA > 0.50 且本核高于均值才降速", ar(DV3.area.hat_t50));
  R("ecn", "每核速率（AIC）", "AIMD：目的端 / Mux 压力 EWMA > 0.25 按比例降速", ar(DV3.area.ecn_t25));
  R("tagwin", "每核速率（AIC）", "AIMD：由 e-tag 压力 EWMA 驱动每核速率", ar(DV3.area.tagwin));
  R("dbid", "HA 侧", "DBID 授权队列（深度 8，读深度 1）按目的端调度", ar(DV3.area.dbid));
  R("itag_age", "环注入口（CS）", "i-tag 触发阈值 ×4（256 拍），在途 tag 上限 1 → 2", ar(DV3.area.itag_age));
  R("itag_deficit", "环注入口（CS）", "i-tag 阈值随上一窗口注入成功率缩放", ar(DV3.area.itag_deficit));
  R("etag_fc", "环弹出口（NI）", "e-tag 预约弹出槽 ≤ 2，按压力分级并入环级流控", ar(DV3.area.etag_fc));
  R("dstwin8", "AIC 发 REQ 处（每核）", "每核按目的 3DIO 链路计在途读，达 W=8 即阻塞", ar(dwArea(8).proxy), true);
  R("dstwin12", "AIC 发 REQ 处（每核）", "同上，W=12（此前的推荐配置）", ar(dwArea(12).proxy), true);
  R("dstwin16", "AIC 发 REQ 处（每核）", "同上，W=16", ar(dwArea(16).proxy), true);
  R("la16", "AIC 发 REQ 处（每核）", "dstwin16 + 前瞻：队头链路满时向后扫 16 项发首个有空位的", ar(A3.la16.proxy, true), true);
  table(s, rows, 0.45, 1.06, 9.1, [1.0, 1.75, 5.35, 1.0], { size: 8.5, rowH: Array(16).fill(0.232), margin: 0.01 });
  notes(s, "【备注：本页被移出的细节】",
    `保守面积 / 细化面积：srcfc 细化 ${fmtA(A3.srcfc.refined)}；itag_age 全 ${fmtA(A3.itag_age.all)} / top ${fmtA(A3.itag_age.top)}；itag_deficit 全 ${fmtA(A3.itag_deficit.all, 2)} / top ${fmtA(A3.itag_deficit.top, 2)}；etag_fc 全 ${fmtA(A3.etag_fc.all, 2)} / top ${fmtA(A3.etag_fc.top, 2)}；dstwin8 保守 ${fmtA(dwArea(8).cons)}、dstwin12 保守 ${fmtA(dwArea(12).cons)}、dstwin16 保守 ${fmtA(dwArea(16).cons)}、la16 保守 ${fmtA(A3.la16.conservative)}+。`,
    `la16 的硬件代价（面积未建模）：表中 ${fmtA(A3.la16.proxy)}+ 只是 W=16 的窗口计数器（与 dstwin16 相同，data_v3 注明“前瞻状态位未建模”）；前瞻另需每核一个 16 项发射前瞻缓冲（保存待发请求的目的链路号）和 find-first 选择逻辑，位数尚无估计，不给数字。`,
    `数据覆盖 n（四操作依次为均匀读 / 均匀写 / hotspot 读 / hotspot 写；集合通信为每场景 jitter 种子数）：${["off", "srcfc", "deficit", "aimd", "hat", "ecn", "tagwin", "dbid", "itag_age", "itag_deficit", "etag_fc", "dstwin8", "dstwin12", "dstwin16", "la16"].map((k) => `${k} ${FOUR.map((op) => { const c = fourCell(k, op); return c.kind === "none" ? "—" : c.n; }).join("/")}；集合 ${k === "off" ? String(C3(COLL3[0], "off").n) : collNRange(k)}`).join("；")}。deficit … dbid 只有种子 0。`,
    "比较标准（第 " + PG.little + " 页）：作用在 AIC 发 REQ 处、按目的链路区分、有界；面积代理 < 1.3。各方案参数（112/128、窗口 16、i-tag 阈值 ×4 等）是实验配置，不是硬件值（第 " + PG.hw + " 页）。");
}

// ---------------------------------------------------------------- 10 comparison 1: four operations
{
  const s = base("cmp4", "② 方案比较与选择", "四种基本操作：只有窗口类方案大幅加速 hotspot 读",
    "来源：robust_v3.json（构建 8db82e46）+ pareto4_v3（9c6f06eb）；la16 写 = out/la_wfix（e6bfb0cd）；单种子 = data_v3.json 种子 0；\ndstwin8 / 16 = dstwin_sweep_v3.json 的 port 0 单种子扫描（不是 port 1）；窗口类 = dstwin 族 + la16",
    `均匀读运行间不可复现（约 ±${(REPRO_SPREAD / 2).toFixed(0)}%），不据 off / offp1 之差下结论；灰斜体 = 单种子（第 ${PG.limits} 页）`);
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
  const ref = (n) => (n in ROB ? (ROB[n] === "rec" || ROB[n] === "la16" ? "offp1" : "off") : "off s0");
  const rows = [["方案", "对照", ...FOUR.map((o) => OP_LABEL[o])]];
  rows.push([{ text: "off（ns）", options: { bold: true } }, ctr("—"), ...base4("off")]);
  rows.push([{ text: "offp1（ns）", options: { bold: true } }, ctr("—"), ...base4("offp1")]);
  const rowOf = (k) => {
    const win = k.startsWith("dstwin") || k === "la16", single = !(k in ROB);
    rows.push([{ text: k + (single ? "*" : ""), options: { bold: win, color: k === "la16" ? C.red : win ? C.teal : single ? C.gray : C.ink } },
      ctr(ref(k), { color: C.gray }), ...FOUR.map((op) => cell(k, op))]);
  };
  ["srcfc", "etag_fc", "itag_age", "itag_deficit"].forEach(rowOf);
  const five = ["deficit", "aimd", "hat", "ecn", "tagwin"];
  rows.push([{ text: "deficit … tagwin*（5）", options: { color: C.gray } }, ctr("off s0", { color: C.gray }),
    ...FOUR.map((op) => { const v = five.map((k) => fourCell(k, op).pct), lo = Math.min(...v), hi = Math.max(...v); return ctr(`${pp(lo)}~${pp(hi)}（1）`, { color: C.gray, italic: true }); })]);
  ["dbid", "dstwin8", "dstwin12", "dstwin16", "la16"].forEach(rowOf);
  table(s, rows, 0.45, 1.06, 6.2, [1.3, 0.55, 1.0, 1.0, 1.05, 1.3], { size: 8.5, rowH: [0.26].concat(Array(12).fill(0.245)), margin: 0.01 });
  const wr = fourCell("la16", "uniform_write"), wh = fourCell("la16", "hotspot_write");
  const hrD = fourCell("dstwin12", "hotspot_read"), hrL = fourCell("la16", "hotspot_read"), urD = fourCell("dstwin12", "uniform_read"), urL = fourCell("la16", "uniform_read");
  card(s, 6.8, 1.06, 2.75, 1.5, C.navy, "怎么读", [
    "格 = 对照的配对均值（负 = 更快）（n）",
    "红 / 青：|Δ| ≥ 5% 且逐种子同号；黑：噪声量级；灰斜体 *：单种子",
  ], { size: 10, para: 3, titleGap: 0.27, titleSize: 10.5 });
  card(s, 6.8, 2.66, 2.75, 1.52, C.amber, "噪声水平", [
    `均匀读换种子极差 ${Math.min(...UR_RANGE).toFixed(1)}%–${Math.max(...UR_RANGE).toFixed(1)}%；最差种子 dstwin12 ${pp(urD.worst)}、la16 ${pp(urL.worst)}`,
    `hotspot 读窗口方案极差仅 ${Math.min(...HR_WIN_RANGE).toFixed(1)}%–${Math.max(...HR_WIN_RANGE).toFixed(1)}%`,
  ], { size: 10, para: 3, titleGap: 0.27, titleSize: 10.5 });
  banner(s, `hotspot 读：dstwin12 ${pp(hrD.pct)}、la16 ${pp(hrL.pct)}（n=${hrL.n}，相差 ${Math.abs(hrL.pct - hrD.pct).toFixed(1)} 个百分点，小于种子间极差）；其余 n=3 方案无收益（srcfc ${pp(fourCell("srcfc", "hotspot_read").pct)} 反而更慢）。均匀读均在噪声内；写：la16 = off。`, 4.37, 0.51, { size: 10 });
  const sg = (k) => { const c = fourCell(k, "hotspot_read"); return `${k} ${pp(c.pct)}${c.same ? "（逐种子同号）" : ""}`; };
  const urS = (k) => fourCell(k, "uniform_read");
  notes(s, "【备注：本页被移出的细节】",
    `对照：port 1 配置（dstwin12、la16）对 offp1（dst_win_port 1、窗口 0）配对，仅作预防；均匀读不可复现（同配置不同批次相差约 ±${(REPRO_SPREAD / 2).toFixed(0)}%，第 ${PG.limits} 页），不据其 off / offp1 之差下结论。`,
    `la16 写：来自 la_wfix，与 offp1 逐种子相同（最大差 ${RB.checks.write_la16_fix.max_abs_diff_vs_offp1_ns.toFixed(1)} ns，${RB.checks.write_la16_fix.n_pairs} 对；n=${wr.n}/${wh.n}），即 la16 写 = off。dstwin8 / 12 / 16 的写在 v3 未测。`,
    `hotspot 读：off 极差 ${((R3("hotspot_read", "off").max - R3("hotspot_read", "off").min) / R3("hotspot_read", "off").mean * 100).toFixed(1)}%；la16 逐种子 ${pp(hrL.best)}~${pp(hrL.worst)}。`,
    `其余 n=3 方案：${["srcfc", "etag_fc", "itag_age", "itag_deficit"].map(sg).join("，")}，其余逐种子正负混杂。`,
    `均匀读：dstwin12 ${pp(urD.pct)}、la16 ${pp(urL.pct)}（n=${urL.n}），srcfc ${pp(urS("srcfc").pct)}（n=${urS("srcfc").n}，同号）；均在 ±~10% 噪声内，不能据此判断快慢。写：srcfc ${pp(fourCell("srcfc", "uniform_write").pct)} / ${pp(fourCell("srcfc", "hotspot_write").pct)}，itag_age 均匀写 ${pp(fourCell("itag_age", "uniform_write").pct)}（n=3，同号）。`,
    "单种子行的逐方案数值与 11 场景筛选见附录 A1。");
}

// ---------------------------------------------------------------- 11 comparison 2: collectives
{
  const w8 = CSUM3("w8"), w12 = CSUM3("rec"), w16 = CSUM3("w16"), la = CSUM3("la16");
  const s = base("cmpcoll", "② 方案比较与选择", "集合通信：dstwin 随 W 变小而回退，la16 不回退",
    "格内 = 相对 off 的配对均值（%，负 = 更快），jitter = start_jitter_seed 0–2；coll_v3.json（la16 构建 8db82e46，其余 9c6f06eb）；\nport 1 配置与普通 off 配对（无 offp1 集合通信运行，假设负载与 port 无关）；alw = alw_screen.json（旧筛选批，未在 v3 重跑）",
    `每场景仅 3 个 jitter 种子；la16 最好 / 最差单格 ${pp(BEST_CELL("la16").pct)} / ${pp(WORST_CELL("la16").pct)}，jitter 即可使单方案波动约 ±10%`);
  const hp = imgN(s, "coll_heat.png", 0.45, 1.06, 5.7, 3.62);
  const g = CV.root_read_rate.info_gather_phase1_seed0;
  const ag = (k) => C3("allgather_c4", k).vs_off.mean_pct;
  const many = Object.keys(COLLK).filter((k) => collNRange(k) === "1");
  text(s, "格 = 相对 off 的配对均值（%，负 = 更快）；淡色斜体 = 每场景仅 1 个样本", 0.45, 4.7, 5.0, 0.22, { fontSize: 9, color: C.gray });
  const sm = (c, bold) => ctr(`${pp(c.geomean_pct, 2)} / ${pp(c.worst_pct)}`, { bold, color: bold ? C.red : c.worst_pct > 5 ? C.red : C.ink });
  table(s, [
    ["方案", "几何均 / 最差场景均值"],
    [{ text: "la16", options: { bold: true, color: C.red } }, sm(la, true)],
    [{ text: "dstwin12", options: { bold: true, color: C.teal } }, sm(w12)],
    [{ text: "dstwin16", options: { bold: true, color: C.teal } }, sm(w16)],
    [{ text: "dstwin8", options: { bold: true, color: C.teal } }, sm(w8)],
  ], 5.6, 1.06, 3.95, [1.1, 2.85], { size: 9, rowH: [0.26, 0.25, 0.25, 0.25, 0.25], margin: 0.02 });
  card(s, 5.6, 2.5, 3.95, 2.32, C.red, "为什么 dstwin 回退", [
    "集合通信按计划顺序发射：队头链路窗口一满，整核停发，后面空闲链路的请求发不出去",
    "此时该链路确实繁忙，拥塞信号无法区分，检测拥塞修不了",
    `la16 让核越过队头；alw 自适应窗口同样无一达标（第 ${PG.appA1} 页）`,
  ], { size: 10, para: 3, titleGap: 0.27, titleSize: 10.5 });
  const rttC = alwRange("rtt", (c) => c.coll_vs_off_pct.allgather_c4), rttU = alwRange("rtt", (c) => c.uniform_vs_off_pct), rttH = alwRange("rtt", (c) => c.hotspot_vs_dstwin12_pct);
  const muxC = alwRange("mux", (c) => c.coll_vs_off_pct.allgather_c4), muxH = alwHotVsOff("mux");
  const nRtt = Object.keys(ALW.criteria).filter((k) => k.startsWith("rtt")).length, nMux = Object.keys(ALW.criteria).filter((k) => k.startsWith("mux")).length;
  if (Object.values(ALW.criteria).some((c) => c.winner)) throw new Error("an alw config is flagged winner in alw_screen.json");
  notes(s, "【备注：本页被移出的细节】",
    `窗口越小越慢：allgather×4 dstwin8 ${pp(ag("w8"))} → dstwin12 ${pp(ag("rec"))} → dstwin16 ${pp(ag("w16"))}；gather 读阶段 off ${num(g.off.rate_B_per_ns, 1)} → dstwin12 ${num(g.rec.rate_B_per_ns, 1)} / dstwin8 ${num(g.w8.rate_B_per_ns, 1)} B/ns（种子 0）。la16 让核越过队头：allgather×4 ${pp(ag("la16"))}，gather ${num(g.la16.rate_B_per_ns, 1)} B/ns。`,
    `alw（窗口随拥塞信号自适应：rtt 探针 / Mux 占用）：筛选 ${nRtt + nMux} 个配置（旧筛选批，未在 v3 重跑），无一达标。rtt 类（${nRtt} 个）：hotspot 读与 dstwin12 差 ${rg1(rttH)}，但 allgather×4 ${rg1(rttC, 0)}、均匀读 ${rg1(rttU)}；mux 占用类（${nMux} 个）：hotspot 读相对 off ${rg1(muxH, 0)}（几乎无收益），allgather×4 ${rg1(muxC, 0)}。根因同：队头阻塞时链路确实繁忙，信号无从区分。`,
    `样本数：dstwin8 / 12 / 16、la16、srcfc 每场景 3 个 jitter 种子（配对均值）；${many.length} 个方案（${many.join("、")}）每场景只有 1 个样本，不能估计方差。`,
    `la16 最差场景均值 ${wsTxt("la16")}；dstwin8 最差场景 ${sceneLabel(w8.worst_scene)}；la16 最好单格 ${cellTxt(BEST_CELL("la16"))}，最差单格 ${cellTxt(WORST_CELL("la16"))}，差异来自 jitter。`);
}

// ---------------------------------------------------------------- 12 comparison + selection
{
  const la = CSUM3("la16"), hrL = fourCell("la16", "hotspot_read"), urL = fourCell("la16", "uniform_read");
  const s = base("select", "② 方案比较与选择", `选择：只有 la16 同时做到 hotspot 读 ${pp(hrL.pct, 0)} 且集合通信无回退`,
    "实心 = n=3（robust_v3.json，对同端口对照），空心 = 单种子（data_v3.json；dstwin8 / 16 为 port 0）\n横轴 = coll_v3.json 几何平均；构建 9c6f06eb / 8db82e46 / e6bfb0cd，跨构建配对只轻度核对",
    `集合通信每场景 3 个 jitter 种子；均匀读差异在噪声内；dstwin16 四操作仅 port 0 单种子；la16 面积不含前瞻缓冲（第 ${PG.limits2} 页）`);
  imgN(s, "select_scatter.png", 0.45, 1.06, 4.7, 3.8);
  const cellP = (c) => (c.kind === "none" ? ctr("未测", { color: C.gray }) : c.kind === "single" ? ctr(`${pp(c.pct)}(1)`, { color: C.gray, italic: true }) : ctr(`${pp(c.pct)}(${c.n})`, { color: Math.abs(c.pct) >= 5 && c.same ? (c.pct < 0 ? C.teal : C.red) : C.ink, bold: Math.abs(c.pct) >= 5 && c.same }));
  const rowFor = (k) => {
    const win = k.startsWith("dstwin") || k === "la16", L = k === "la16";
    const cs = CSUM3(COLLK[k]), nn = collNRange(k);
    const fill = L ? { fill: { color: C.redLight } } : {};
    const mk = (c) => { if (L) c.options = Object.assign({}, c.options, fill); return c; };
    return [{ text: k, options: Object.assign({ bold: win, color: L ? C.red : win ? C.teal : C.ink }, fill) },
      mk(cellP(fourCell(k, "hotspot_read"))),
      mk(ctr(`${pp(cs.geomean_pct, 2)} / ${pp(cs.worst_pct)}(${nn})`, { color: cs.worst_pct > 5 ? C.red : C.ink, bold: cs.worst_pct > 5 || L, italic: nn === "1" }))];
  };
  const rows = [["方案", "hotspot 读", "集合：几何均 / 最差场景均值"]];
  ["la16", "dstwin16", "dstwin12", "dstwin8", "srcfc", "etag_fc", "itag_age", "itag_deficit"].forEach((k) => rows.push(rowFor(k)));
  const oth = ["deficit", "aimd", "hat", "ecn", "tagwin", "dbid"];
  rows.push([{ text: "deficit…dbid*", options: { color: C.gray } },
    ctr(`${pp(Math.min(...oth.map(HR_PCT)))}~${pp(Math.max(...oth.map(HR_PCT)))}`, { color: C.gray, italic: true }),
    ctr(`${pp(Math.min(...oth.map(GEO)), 1)}~${pp(Math.max(...oth.map(GEO)), 1)} / ${pp(Math.max(...oth.map(WORST)))}`, { color: C.gray, italic: true })]);
  table(s, rows, 5.3, 1.06, 4.25, [1.05, 1.0, 2.2], { size: 9, rowH: [0.3].concat(Array(9).fill(0.265)), margin: 0.015 });
  card(s, 5.3, 3.88, 4.25, 0.98, C.navy, null,
    "选择规则（按数据）：hotspot 读 ≤ −40% 的配置有 " + HR_WIN.join("、") + "；其中集合几何均 < 0 且最差场景均值 ≤ +1% 的只有 " + PASS_ALL.join("、") + "。",
    { size: 10 });
  notes(s, "【备注：本页被移出的细节】",
    `均匀读 la16 ${pp(urL.pct)}（n=${urL.n}，噪声内）；写 = off。hotspot 读 la16 ${pp(hrL.pct)}（≈ dstwin12 ${pp(fourCell("dstwin12", "hotspot_read").pct)}，n=3）。`,
    `集合通信对照：la16 ${pp(la.geomean_pct, 2)} / ${pp(la.worst_pct)}；dstwin12 ${pp(CSUM3("rec").geomean_pct, 2)} / ${pp(CSUM3("rec").worst_pct)}；dstwin16 ${pp(CSUM3("w16").geomean_pct, 2)} / ${pp(CSUM3("w16").worst_pct)}。la16 单格（场景 × jitter）最好 ${pp(BEST_CELL("la16").pct)}、最差 ${pp(WORST_CELL("la16").pct)}（${sceneLabel(WORST_CELL("la16").scene)} jitter ${WORST_CELL("la16").seed}）。`,
    `面积：la16 ${fmtA(A3.la16.proxy)}+（不含前瞻缓冲，未建模）；dstwin8 ${fmtA(dwArea(8).proxy)}、dstwin12 ${fmtA(A3.rec.proxy)}、dstwin16 ${fmtA(A3.rec.w16)}。`,
    "证据强度：“只有 la16 同时满足”依赖 −40% 与 +1% 两个阈值（展示判据，不是设计判据）；dstwin16 的四操作只有 port 0 单种子，与 la16 的差距主要来自集合通信（最差场景均值）；跨构建配对仅轻度核对（均匀读 off 种子 0、srcfc = srcfcp1）。原理与适用范围见第 " + PG.la_idea + "、" + PG.limits2 + " 页。",
    `deficit … dbid 六个方案的均匀读 / 写与面积见第 ${PG.cmp4}、${PG.cands} 页。`);
}

// ---------------------------------------------------------------- 13 la16 principle
{
  const s = base("la_idea", "③ 最优方案 la16", "la16 设计：每链路在途窗口 W + 前瞻发射 L，越过被堵的队头",
    "来源：la_plan.md（设计）、TrafficGen.h（实现）、la_verify.md（L ≥ 2 时请求目标集合与 L 无关）；回退数据 = coll_v3.json（port 1 配对普通 off，jitter 种子 0–2）；图为示意，不含实测数据",
    `“链路确实繁忙”来自 la_plan.md 的分析，未做链路占用时序测量（第 ${PG.limits2} 页）`);
  const im = imgN(s, "la_idea.png", 0.45, 1.06, 9.1, 2.5);
  const cy = Math.max(im.y + im.h + 0.1, 3.5);
  card(s, 0.45, cy, 4.5, 4.88 - cy, C.teal, null, [
    ["瓶颈：", `Mux 链路最窄（第 ${PG.bound} 页）；在途读超过链路排得空的量，就在环上绕圈`],
    ["窗口 W=" + W_LA + "：", "每核每链路在途读 ≤ W，只数在途量，不看拥塞"],
    ["前瞻 L=" + L_LA + "：", "队头链路满时，向后扫 16 项发首个有空位的请求"],
  ], { size: 10, para: 2 });
  card(s, 5.05, cy, 4.5, 4.88 - cy, C.red, null, [
    ["dstwin 的机理：", "集合通信按计划顺序发射，队头链路一满整核停发"],
    ["拥塞检测修不了：", "满的链路上确有 W 笔在途读，确实在忙"],
    ["数据：", `allgather×4 dstwin8 ${pp(AG4("w8"))} → dstwin12 ${pp(AG4("rec"))} → dstwin16 ${pp(AG4("w16"))}；la16 ${pp(AG4("la16"))}`],
  ], { size: 10, para: 2 });
  notes(s, "【备注：本页被移出的细节】",
    `窗口 W：一颗 top 的 10 个核共享一条链路，在途 ≤ 10 × ${W_LA} × 512 B = ${f0(LINK_B)} B，80 B/ns 下约 ${f0(LINK_B / 80)} ns 排空（推导，非测量）。`,
    `前瞻 L：链路不会同时满；队头链路已满时，在队头起 ≤ ${L_LA} 项里发首个目的链路有空位的请求：每条链路各自限流，其余链路继续干活（源端的每链路发射队列）。`,
    "回退机理的分析来自 la_plan.md：allgather×4 同链路连续约 24 项，gather 每链路约 15 项分 2 段；未做链路占用测量。",
    `gather 读速率（种子 0）：off ${num(GATHER_RATE.off.rate_B_per_ns, 1)}、dstwin12 ${num(GATHER_RATE.rec.rate_B_per_ns, 1)}、dstwin8 ${num(GATHER_RATE.w8.rate_B_per_ns, 1)}、la16 ${num(GATHER_RATE.la16.rate_B_per_ns, 1)} B/ns。`);
}

// ---------------------------------------------------------------- 14 la16 results: four operations
{
  const s = base("la_result", "③ 最优方案 la16", `la16 四种基本操作：hotspot 读 ${pp(LA_HR.pct)}，与 dstwin12 等效，写 = off`,
    "来源：robust_v3.json（四操作多种子；port 1 配置对 offp1 配对；la16 写 = out/la_wfix，e6bfb0cd）；\n单元格 = 配对均值 Σcfg/Σref − 1（括号内为 n），红 / 青 = |Δ| ≥ 5% 且逐种子同号",
    `均匀读运行间不可复现（原因未查明）：只按多种子均值作统计判断，不据单格判断快慢（第 ${PG.limits} 页）`);
  const dag = (c, o) => { const t = pc(c, o); if (c && c.n && c.conf) t.text += "†"; return t; };
  const rows = [["操作", "off  ns (n)  ×下限", "srcfc\n对 off", "dstwin12\n对 off", "la16\n对 off", "la16\n对 srcfc", "la16 对\ndstwin12"]];
  FOUR.forEach((op) => {
    const off = R3(op, "off"), la = R3(op, "la16");
    rows.push([{ text: OP_LABEL[op], options: { bold: true, align: "left" } },
      ctr(`${f0(off.mean)} (${off.n})  ${x2(off.mean / BOUND4(op))}`),
      pc(blockOf(R3(op, "srcfc").vs_off)), pc(blockOf(R3(op, "rec").vs_off)),
      pc(blockOf(la.vs_off), { opt: { bold: true } }), dag(blockOf(la.vs_srcfc)), pc(pairedVs(op, "la16", "rec"))]);
  });
  table(s, rows, 0.45, 1.06, 9.1, [1.2, 2.0, 1.0, 1.1, 1.0, 1.1, 1.7], { size: 9.5, rowH: [0.4, 0.33, 0.33, 0.33, 0.33], margin: 0.02 });
  text(s, `† 写场景 la16 = off（写窗口 0），对 srcfc 的差即 srcfc 与 off 的差；v3 没有 dstwin12 的写运行；读场景对照 offp1。`,
    0.45, 2.94, 9.1, 0.22, { fontSize: 9, color: C.gray });
  card(s, 0.45, 3.3, 9.1, 1.55, C.teal, null, [
    ["hotspot 读：", `la16 ${pp(LA_HR.pct)}（对 srcfc ${pp(LA_HR_SRC.pct)}）；与 dstwin12 只差 ${Math.abs(LA_HR.pct - DW_HR.pct).toFixed(1)} 个百分点，小于种子间极差，二者等效`],
    ["均匀读：", `la16 ${pp(LA_UR.pct)}（n=${LA_UR.n}）、消融批重跑 ${LA_UR_ABL ? pp(LA_UR_ABL.pct) : "—"}；同配置重跑本身相差约 ±${(REPRO_SPREAD / 2).toFixed(0)}%，不能判断快慢`],
    ["写：", `la16 = off 是构造结果（写窗口 0），逐种子相同（最大差 ${RB.checks.write_la16_fix.max_abs_diff_vs_offp1_ns.toFixed(1)} ns，${RB.checks.write_la16_fix.n_pairs} 对），已核对`],
    ["对 srcfc：", `hotspot 读 ${pp(LA_HR_SRC.pct)}；均匀读 ${pp(blockOf(R3("uniform_read", "la16").vs_srcfc).pct)}（n=${blockOf(R3("uniform_read", "la16").vs_srcfc).n}，噪声内）`],
  ], { size: 11, para: 6 });
  notes(s, "【备注：本页被移出的细节】",
    `均匀读 la16 ${URBOTH}。`,
    `la16 对 srcfc 的均匀读 n=${blockOf(R3("uniform_read", "la16").vs_srcfc).n}（srcfcp1 缺种子 0）。`,
    `la16 四操作 makespan（ns，n，×下限）：${FOUR.map((op) => { const la = R3(op, "la16"); return `${OP_LABEL[op]} ${f0(la.mean)}（${la.n}）${x2(la.mean / BOUND4(op))}`; }).join("；")}。`,
    "写场景 la16 = off 是构造结果（写窗口 0）并已核对。");
}

// ---------------------------------------------------------------- 15 la16 results: collectives
{
  const s = base("la_coll", "③ 最优方案 la16", `la16 集合通信：几何均 ${pp(LA_COLL.geomean_pct, 2)}，最差场景均值 ${pp(LA_COLL.worst_pct)}`,
    "来源：coll_v3.json（7 场景 × 3 个 jitter 种子，对普通 off）；单元格 = 配对均值 Σcfg/Σref − 1，括号内为 n，红 / 青 = |Δ| ≥ 5% 且逐种子同号；\nbroadcast 四个方案均 = off（" + f0(C3("broadcast", "off").mean) + " ns）；reduce 与 gather 同一计划、数值相同，均计入 7 场景统计",
    `la16 与 off 的集合通信配对跨构建、只有间接印证；每场景仅 3 个 jitter 种子（第 ${PG.limits} 页）`);
  const cn = (sc) => C3(sc, "off").n;
  const crow = (sc, label) => [{ text: label, options: { align: "left", bold: true } }, ctr(`${f0(C3(sc, "off").mean)} (${cn(sc)})`),
    pc(COLL_ROW(sc, "srcfc"), { d: 1 }), pc(COLL_ROW(sc, "rec")), pc(COLL_ROW(sc, "la16"), { opt: { bold: true } }),
    ctr(COLL_PER(sc, "la16").map((v) => (Math.abs(v) < 0.05 ? "0" : pp(v, 1).replace("%", ""))).join("/"), { color: C.gray })];
  const crows = [["场景", "off  ns (n)", "srcfc", "dstwin12", "la16", "la16 单格 (3)"],
    crow("gather", "gather ≡ reduce"), crow("allgather", "allgather"), crow("allreduce", "allreduce"), crow("alltoall", "alltoall"), crow("allgather_c4", "allgather×4")];
  const sm = (k, f, d) => { const x = CSUM3(k); return ctr(pp(x[f], d), { bold: true, color: x.worst_pct > 5 && f === "worst_pct" ? C.red : C.ink }); };
  crows.push([{ text: "几何均", options: { align: "left", bold: true } }, ctr("—"), sm("srcfc", "geomean_pct", 2), sm("rec", "geomean_pct", 2), sm("la16", "geomean_pct", 2), ctr("—", { color: C.gray })]);
  crows.push([{ text: "最差场景均值", options: { align: "left", bold: true } }, ctr("—"), sm("srcfc", "worst_pct", 1), sm("rec", "worst_pct", 1), sm("la16", "worst_pct", 1), ctr(`${pp(collBestSeed("la16"))} ~ ${pp(collWorstSeed("la16"))}`, { color: C.gray })]);
  table(s, crows, 0.45, 1.06, 5.25, [1.15, 0.8, 0.6, 0.75, 0.75, 1.2], { size: 9, rowH: [0.3].concat(Array(7).fill(0.3)), margin: 0.02 });
  const fg = imgN(s, "la_result.png", 5.8, 1.06, 3.75, 2.9);
  banner(s, `诚实说明：每场景只有 ${C3("gather", "la16").n} 个 jitter 种子，la16 最好 / 最差单格（场景 × jitter）为 ${cellTxt(BEST_CELL("la16"))} / ${cellTxt(WORST_CELL("la16"))}；几何均 ${pp(LA_COLL.geomean_pct, 2)} 只能读作“相对 off 无回退”，不是确定的提速；最差场景均值只有 ${wsTxt("la16")}。`, 4.1, 0.75, { size: 10.5 });
  notes(s, "【备注：本页被移出的细节】",
    `la16 单格范围：${pp(collBestSeed("la16"))} ~ ${pp(collWorstSeed("la16"))}（全部 7 场景 × 3 jitter）；jitter 即可使单一方案波动约 ±10%。`,
    `其余方案每场景 3 种子的对照：dstwin12 几何均 ${pp(DW_COLL.geomean_pct, 2)}、最差场景均值 ${wsTxt("rec")}。`,
    "写 = off 是构造结果（写窗口 0）并已核对。");
}

// ---------------------------------------------------------------- 16 microarchitecture, algorithm, area
{
  const wb = bitLen(W_LA), bits = (8 + 2 + 8) * wb, tot = bits * 120, w12 = bitLen(12), dbits = (8 + 2 + 8) * w12 * 120;
  const s = base("uarch", "③ 最优方案 la16", `la16 实现：每核 8 个在途计数器，窗口逻辑面积代理 ${fmtA(AREA_LA.proxy)}+`,
    "来源：TrafficGen.h issue()（算法）、la_plan.md（硬件草案）、la_verify.md / la_write_fix.md（默认关闭与等价性核对）；\n面积 = makespan_report.pareto4_components 的公式（面积代理 = 1 + 状态位 / 10⁵），data_v3.json area_detail",
    `前瞻缓冲的内容与位数、find-first 时序均为推断，面积未估计；其余方案的细化微架构见第 ${PG.appA1} 页`);
  const steps = [
    ["按 port_rr 选可发射端口（信用可用、配额未用完）", "代码"],
    [`取前瞻窗口：集合通信 = 计划前 L 项（不跨 phase）；非集合 = 本核目标序列前 L 项`, "代码"],
    ["查静态表得目的链路号 0–7；读且 inflight[link] < W，或写（W=0），为「有空位」", "代码"],
    ["find-first：取窗口内第一个有空位的项（队头满则越过）；L ≤ 1 退化为 dstwin", "硬件实现为推断"],
    ["发出并 inflight[link] +1；读在末个 DAT beat、写在 RSP 到达时 −1", "代码"],
  ];
  steps.forEach(([t, tag], i) => {
    const y = 1.06 + i * 0.76, hot = i === 3;
    s.addShape(pres.shapes.OVAL, { x: 0.45, y: y + 0.19, w: 0.3, h: 0.3, fill: { color: hot ? C.red : C.navy }, line: { color: hot ? C.red : C.navy } });
    text(s, String(i + 1), 0.45, y + 0.19, 0.3, 0.3, { fontSize: 10, bold: true, color: C.white, align: "center", valign: "middle" });
    s.addShape(pres.shapes.RECTANGLE, { x: 0.83, y, w: 4.5, h: 0.7, fill: { color: hot ? C.redLight : C.white }, line: { color: hot ? C.red : C.line } });
    text(s, [{ text: t }, { text: "　" + tag, options: { bold: true, fontSize: 9, color: tag.includes("推断") ? "9A6A1F" : C.teal } }],
      0.92, y + 0.02, 4.34, 0.66, { fontSize: 10, valign: "middle" });
  });
  table(s, [
    ["状态位", "位 / core", "总计 → 面积代理"],
    [`窗口计数逻辑（W=${W_LA}，${wb} 位）`, ctr(bits, { bold: true }), ctr(`${f0(tot)} 位 → ${fmtA(AREA_LA.proxy, 4)}`, { bold: true, color: C.teal })],
    ["保守：+保持队头 8 位 × 240", ctr("—"), ctr(`+${f0(HOLD_BITS)} 位 → ${fmtA(AREA_LA.conservative, 4)}`)],
    [{ text: "前瞻缓冲 + find-first", options: { bold: true, color: C.red } }, ctr("未建模", { color: C.red }), ctr(`L=${L_LA} 项/核，位数未估计`, { color: C.red })],
    [`对照 dstwin12（${w12} 位）`, ctr(18 * w12), ctr(`${f0(dbits)} 位 → ${fmtA(AREA_DW.proxy, 4)}`)],
  ], 5.5, 1.06, 4.05, [1.75, 0.7, 1.6], { size: 9, rowH: [0.28, 0.36, 0.36, 0.36, 0.36], margin: 0.03 });
  card(s, 5.5, 2.95, 4.05, 1.92, C.amber, "来自代码 vs 推断", [
    ["来自代码：", "窗口计数、前瞻扫描与旋转；L ≤ 1 ≡ dstwin；默认关闭，与旧构建 9 个输出文件逐字节相同"],
    ["推断 / 未估计：", "前瞻缓冲位数、16 项 find-first 能否一拍完成、真实 AIC 地址交织"],
  ], { size: 10, para: 3, titleGap: 0.27, titleSize: 10.5 });
  notes(s, "【备注：本页被移出的细节】",
    `状态位明细（W=${W_LA}，w=${wb} 位）：8 个在途计数器 × ${wb} = ${8 * wb} 位；2 个窗口寄存器 × ${wb}（读 / 写）= ${2 * wb} 位；8 个比较器 × ${wb} = ${8 * wb} 位；合计 ${bits} 位 / core，× 120 = ${f0(tot)} 位。`,
    `前瞻窗口细节：集合通信 = 计划 plan[游标 … 游标+L−1]；非集合 = 本核预生成目标序列的前 L 项（两个端口共用）；发出后集合通信把它旋转到游标（被跳过的项保持原序），非集合从序列中取出。`,
    "链路表取自 bottom_daw.cfg；前瞻缓冲每项内容（链路号 3 位 + 请求描述符）、保持队头寄存器可复用等均为推断。",
    `srcfc 的面积代理 ${fmtA(A3.srcfc.proxy, 4)}（120 × 46 位），细化后 ${fmtA(A3.srcfc.refined, 4)}。`);
}

// ---------------------------------------------------------------- 17 parameter choice (1): window W
{
  const hrAll = LA.configs.map((k) => laCell(k, "hotspot_read").mean_pct).filter((v) => v != null);
  const s = base("param", "③ 最优方案 la16", "窗口 W：W 越小集合通信回退越大，hotspot 读与 W 无关",
    "来源：dstwin_sweep_v3.json（图 a：读 W 扫描，port 0 整核阻塞，种子 0）、coll_v3.json（图 b：7 场景 × 3 个 jitter 种子，port 1，对 off）；\n窗口 W=8 / 12 / 16 的 L=0 即 dstwin8 / 12 / 16，W=16 L=16 即 la16",
    `图 (a) 是 port 0 单种子；均匀读运行间噪声约 ±${(REPRO_SPREAD / 2).toFixed(0)}%，不据其排序（第 ${PG.limits} 页）`);
  const im = imgN(s, "param_w.png", 0.45, 1.06, 9.25, 2.8);
  bullets(s, [
    ["集合通信：", `窗口越小越慢：几何均 dstwin8 ${pp(W8_COLL.geomean_pct, 2)} → dstwin12 ${pp(DW_COLL.geomean_pct, 2)} → dstwin16 ${pp(W16_COLL.geomean_pct, 2)}；加前瞻（la16）${pp(LA_COLL.geomean_pct, 2)}`],
    ["hotspot 读：", `与 W、L 无关：消融各配置 ${pp(Math.min(...hrAll))} ~ ${pp(Math.max(...hrAll))}（第 ${PG.abl} 页）`],
    ["均匀读：", "随 W 的差异在运行间噪声内，不可解读"],
  ], 0.45, im.y + im.h + 0.1, 9.1, 4.88 - (im.y + im.h + 0.1), { fontSize: 10.5, paraSpaceAfter: 4 });
  notes(s, "【备注：本页被移出的细节】",
    "图 (a) 中 W 较小时的均匀读 / hotspot 读点若超过 +50% 会被截断并在图上标注；(a) 为 port 0 整核阻塞的单样本扫描，与 port 1 的 W / L 消融（下一页）不是同一设置。",
    `W8_COLL / W16_COLL 最差场景均值：dstwin8 ${wsTxt("w8")}，dstwin16 ${wsTxt("w16")}，la16 ${wsTxt("la16")}。`);
}

// ---------------------------------------------------------------- 18 parameter choice (2): lookahead depth L (ablation)
{
  const pct1x = (cfg, sc) => { const v = laCell(cfg, sc).mean_pct; return v == null ? "—" : pp(v); };
  const hrAll = LA.configs.map((k) => laCell(k, "hotspot_read").mean_pct).filter((v) => v != null);
  const arrowS = (cfgs, f) => cfgs.map(f).join(" → ");
  const wc = (k) => pp(LA.summary[k].worst_case_pct);
  const wcName = (k) => laCellName(LA.summary[k].worst_cell);
  const worstSceneMean = Math.max(...Object.values(LA.summary.w16L16.scene_mean_pct));
  const LS = ["w16L0", "w16L4", "w16L8", "w16L16"], WS = ["w8L16", "w12L16", "w16L16"];
  const s = base("abl", "③ 最优方案 la16", "前瞻 L：L 增大消除 allgather×4 回退，但分不清 L=8 与 16",
    `来源：la_abl_v3.json（${LA_DONE}/${LA_TOT} 个作业，每配置 ${LA_NPAIR} 格全部配对；hotspot 读对 robust 的 offp1，均匀读对同批 offp1c，集合通信对 off）；\n${LA_NPAIR} 格均值 = 单格简单平均；w16L16 与 la16 对账 ${LA_CONS_N} 格中 ${LA_CONS_NZ.length} 格不同（运行间变化，第 ${PG.limits} 页）`,
    `均匀读各配置之差在运行间噪声（约 ±${(REPRO_SPREAD / 2).toFixed(0)}%）内，不可解读；n=3，不能区分 L=8 与 L=16（第 ${PG.limits} 页）`);
  const im = imgN(s, "la_abl.png", 0.45, 1.06, 9.25, 3.0);
  bullets(s, [
    ["L（W=16）= 0 → 4 → 8 → 16：", `allgather×4 场景均值 ${arrowS(LS, (k) => pct1x(k, "allgather_c4"))}（n=3）；w16L16 最差单格 ${wc("w16L16")}（${wcName("w16L16")}），最差场景均值 ${pp(worstSceneMean)}`],
    ["W（L=16）= 8 → 12 → 16：", `allgather×4 ${arrowS(WS, (k) => pct1x(k, "allgather_c4"))}；W=8 的 gather ${pct1x("w8L16", "gather")}；hotspot 读各配置 ${pp(Math.min(...hrAll))} ~ ${pp(Math.max(...hrAll))}，与 W、L 无关`],
  ], 0.45, im.y + im.h + 0.08, 9.1, 4.88 - (im.y + im.h + 0.08), { fontSize: 10, paraSpaceAfter: 3 });
  notes(s, "【备注：本页被移出的细节】",
    `${LA_NPAIR} 格最差单格（L 系列）：${arrowS(LS, wc)}；W 系列：${arrowS(WS, wc)}。最差单格 ≠ 最差场景均值。`,
    `W=8 的 gather 场景均值 ${pct1x("w8L16", "gather")}；hotspot 读各配置 ${pp(Math.min(...hrAll))} ~ ${pp(Math.max(...hrAll))}。均匀读各配置之差在运行间噪声内，不可解读。`,
    `只能说 L 增大消除了 allgather×4 的场景均值回退（n=3），不能区分 L=8 与 L=16。`,
    CONS_TXT + "。");
}

// ---------------------------------------------------------------- 19 limits (1): configuration, baselines, builds, reproducibility
{
  const L = (t, o = {}) => ({ text: t, options: Object.assign({ align: "left" }, o) });
  const row = (a, b, c, d, hot) => [L(a, { bold: true, color: hot ? C.red : C.navy }), L(b), L(c), L(d)];
  const s = base("limits", "④ 局限与结论", "局限（1）：硬件取值、基线方案、构建与可复现性",
    "来源：hw_audit.md 与附录 C、inert_schemes.md（代码与运行目录核查）、data_v3_final_notes.md、out/noc_ctl_*_v3 对照批（可复现性）",
    `完整证据（对账、tick 数、排除项）见第 ${PG.appB2} 页与本页备注；证据强度与适用范围见第 ${PG.limits2} 页`);
  table(s, [
    ["项目", "证据（一句话）", "对结论的影响", "状态"],
    row("未确认的硬件取值",
      "10 vs 24 core；HA 96 vs DAW 94；HA 时钟 1.8 vs 2.2 GHz；top 3DIO 为合成（真实 top manyring 无此设备）",
      "影响绝对 makespan；不影响 Mux 80 B/ns 的瓶颈推导", "待硬件确认（第 " + PG.hw + " 页）"),
    row("模型取值与假设",
      "令牌桶 224/256、面积位宽、上限 1.3 为模型值；srcfc 参数 112/128 为实验配置；HBM 延迟 0、只用子通道 0",
      "srcfc 类结果与面积排序依赖这些取值；最优 W、L 需在真实地址交织下重调", "已标注"),
    row("基线方案机制未生效",
      `aimd / hat / ecn / deficit 的速率未作用于读；tagwin ${INERT.tagwinEqOff}/${DV3.scenes.length} 个场景与 off 逐位相同；dbid 读 = off`,
      "“无收益”只说明当前实现下机制未起作用，不能否定机制本身", "不在本轮修复；修复后重测"),
    row("混合构建",
      "三个构建 9c6f06eb / 8db82e46 / e6bfb0cd；la16 与 off 的集合通信配对跨构建",
      "只有间接印证（写场景 la16 = offp1，最大差 0.0 ns）", "建议同构建重跑"),
    row("均匀读运行间不可复现",
      `off 均匀读 order 种子 1 在不同批次得 ${REPRO_OK ? REPRO_NS.map((v) => f0(v)).join(" / ") : "—"} ns（极差 ${REPRO_SPREAD.toFixed(0)}%，约 ±${(REPRO_SPREAD / 2).toFixed(0)}%）；原因未查明`,
      "均匀读只按多种子均值作统计判断；不得据单格判断 la16 / srcfc / dstwin 的快慢", "原因待查", true),
  ], 0.45, 1.06, 9.1, [1.3, 4.2, 2.5, 1.1], { size: 10, rowH: [0.28, 0.66, 0.66, 0.66, 0.56, 0.7], margin: 0.035 });
  notes(s, "【备注：本页被移出的完整证据】",
    "未确认的硬件取值：核数——仿真 10 core × 2 端口 = 20 AIC 端口 / top，文档写 24 core；HA 96 个，DAW 只列 94 个；HA 时钟仿真 1.8、hardware_setup.md 写 2.2 GHz；top 3DIO 为合成（真实 top manyring 无 3DIO 设备）。影响总工作量与绝对 makespan；Mux 80 B/ns 的容量上限与下限推导不依赖它们。",
    "未确认的模型取值与其他假设：令牌桶 224/256、桶深 16 为推断；面积位宽与上限 1.3 是模型值；srcfc 参数 112/128、窗口 16、传播 3 跳（文档 72/128、64、8，默认关闭）；jitter 为 0–15 个 0.2 ns 步；按序遍历 96 HA、HBM 延迟 0、只用子通道 0、开环每对 HA 2 笔（闭环 4 笔）。srcfc 类结果与面积排序依赖这些取值。",
    `基线方案机制未生效：aimd / hat / ecn / deficit：读结果由 experiment_srcfc 静态速率决定，控制器速率未作用于读（srcfc 对读未启用，控制器挂在 bottom die；旧数据行为相同）。tagwin：e-tag 压力低于目标（采样步长 25），${INERT.tagwinEqOff}/${DV3.scenes.length} 个场景与 off 逐位相同；admit_raw 成员索引隐患只影响首个 top die。dbid：读上 FCFS = HA 回复顺序，与 off 逐位相同。作为基线不在本轮修复；修复后需重测；结果按测得值呈现。`,
    "混合构建：pareto4 / coll_dw / coll_dw_j = 9c6f06eb；robust / oldsch / coll_la = 8db82e46；la16 写 = la_wfix（e6bfb0cd）；跨构建只做轻度核对：写场景 la16 = offp1（最大差 0.0 ns）、srcfc = srcfcp1，以及 2 top die 的 9 文件逐字节检查。la16 与 off 的集合通信配对是跨构建的，只有间接印证。",
    REPRO_TXT + "。" + REPRO_P1 + "。目录路径长度已排除，二进制 8db82e46 与 e6bfb0cd 在同一环境下结果相同，原因未查明；hotspot 读（la16 3/3）、写场景（7/7）与多数集合通信格逐位相同。" + CONS_TXT + "（不能算“通过”：hotspot 读一致，均匀读随运行变化）。均匀读噪声 ±8–10%，同一批 off 与 offp1 逐位相同（种子 1、4），均匀读上二者的差异与运行间变化无法区分；消融的均匀读用同批 offp1 对照（noc_la_abl_ref_v3，6 种子）。");
}

// ---------------------------------------------------------------- 20 limits (2): strength of evidence, applicability
{
  const L = (t, o = {}) => ({ text: t, options: Object.assign({ align: "left" }, o) });
  const row = (a, b, c, d) => [L(a, { bold: true, color: C.navy }), L(b), L(c), L(d)];
  const single = Object.keys(COLLK).filter((k) => collNRange(k) === "1").length;
  const s = base("limits2", "④ 局限与结论", "局限（2）：证据强度与适用范围",
    "来源：robust_v3.json / coll_v3.json（种子数与极差）、mech_v3.json、la_plan.md、la_verify.md；硬件取值、基线方案与构建的局限见第 " + PG.limits + " 页",
    `完整说明见本页备注；均匀读不可复现见第 ${PG.limits} 页`);
  table(s, [
    ["项目", "证据（一句话）", "对结论的影响", "状态"],
    row("样本数与噪声",
      `deficit … dbid 六个方案只有种子 0；集合通信 ${Object.keys(COLLK).length} 个方案中 ${single} 个每场景仅 1 个样本；均匀读换种子极差 ${Math.min(...UR_RANGE).toFixed(1)}%–${Math.max(...UR_RANGE).toFixed(1)}%`,
      "小于噪声的差异不能判断快慢；均匀读无法给 la16 与 srcfc 排序", "补种子可缓解"),
    row("开环与机理证据",
      "开环 P 点间隔 2×，峰值是采样值；机理计数是终态快照，不能排序因果；tracker 不是限制因素",
      "“崩塌”机理链是计数加解释，不是因果证明", "可补细 P 扫描、逐时刻采样"),
    row("集合通信回退的原因",
      "“链路确实繁忙”来自 la_plan.md 的分析；支持证据是 allgather×4 随 W 单调与 gather 读速率；无链路占用时序测量",
      "解释合理，但未被直接验证", "待测"),
    row("前瞻改变发射次序",
      "模拟器把计划中的读视为相互独立；真实集合通信若有数据依赖则不能越过队头；前瞻缓冲面积未估计",
      "la16 在真实集合通信上的适用范围与面积代价未证", "需协议 / RTL 评估"),
    row("选择与对比口径",
      `“hotspot 读 ≤ −40%”与面积 1.3 是展示判据；dstwin8 / 16 四操作仅 port 0 单种子；dstwin 的写在 v3 未测；W / L 消融见第 ${PG.abl} 页`,
      "“只有 la16 同时满足”依赖这些阈值", "—"),
  ], 0.45, 1.06, 9.1, [1.3, 4.3, 2.4, 1.1], { size: 10, rowH: [0.28, 0.7, 0.62, 0.7, 0.62, 0.7], margin: 0.035 });
  notes(s, "【备注：本页被移出的完整证据】",
    `样本数与噪声：deficit … dbid 六个方案只有种子 0，集合通信 ${Object.keys(COLLK).length} 个方案中有 ${single} 个每场景只有 1 个样本；均匀读同一配置换种子极差为均值的 ${Math.min(...UR_RANGE).toFixed(1)}%–${Math.max(...UR_RANGE).toFixed(1)}%；均匀读还有运行间不可复现（第 ${PG.limits} 页）；集合通信每场景 3 个 jitter 种子。小于噪声的差异不能判断快慢；单样本没有方差信息。`,
    `开环与机理证据：开环 P 点间隔 2×，峰值与崩塌幅度是采样值（均匀读 P=1 的 1 µs 窗口曾到 ${f0(Math.max(...MECH.ur_p1.series.map((x) => x.goodput)))} B/ns，hotspot 写闭环折算 ${f0(closedRate("hotspot_write"))} 高于开环采样峰值 ${f0(PK.hw.goodput)}）。机理计数是 tick 200000 的终态快照，不能排序因果；「tracker ${f0(MECH.ur_p16.ha_tracked_total)} → ${f0(MECH.ur_p1.ha_tracked_total)}」是 192 个 HA 的合计（平均 ${Math.round(MECH.ur_p1.ha_tracked_total / MECH.ur_p1.ha_n)} ≪ 上限 512），tracker 不是限制因素；Mux 消息率按 64 B beat 计，不是字节率；均匀写平台约 ${pc0(PK.uw.goodput / CAP("uniform_write"))} 的限制级未定位。未做逐时刻占用采样。`,
    "集合通信回退的原因：“链路确实繁忙”来自 la_plan.md 的分析，支持证据是 allgather×4 随 W 单调（dstwin8 / 12 / 16）与 gather 读速率表，没有链路占用时序测量；alw 的筛选来自旧筛选批（alw_screen.json），未在 v3 重跑，只作定性引用。",
    "前瞻改变发射次序：模拟器把计划中的读当作相互独立的；真实集合通信若有数据依赖或次序要求，则不能越过队头，这一点未建模。前瞻缓冲（每核 L 项 + find-first）没有面积数字，只作定性说明。",
    `选择与对比口径：「hotspot 读 ≤ −40%」与面积 1.3 是展示判据，不是设计判据；dstwin8 / 16 的四操作只有 port 0 单种子，port 1 的 W / L 消融见第 ${PG.abl} 页（均匀读 6 种子、其余 3 种子）；dstwin 的写在 v3 未测；la16 写 = off 为构造结果（写窗口 0）并核对过。`);
}

// ---------------------------------------------------------------- 21 conclusions
{
  const dropRange = (op, p) => {
    const [lo, hi] = rngOf(op, LC.probs.findIndex((x) => Math.abs(x - p) < 1e-12)), pk = peakOf(op).goodput;
    return `${pp((lo / pk - 1) * 100, 0)}~${pp((hi / pk - 1) * 100, 0)}`;
  };
  const offHr = R3("hotspot_read", "off");
  const othHr = ["srcfc", "etag_fc", "itag_age", "itag_deficit"].map((k) => `${k} ${pp(blockOf(R3("hotspot_read", k).vs_off).pct)}`).join("、");
  const s = base("concl", "总结", "结论：读需要源端流控，la16 是当前最佳方案", null,
    `均匀读运行间不可复现、其余方案多为单样本、部分基线机制未生效、硬件取值与前瞻次序语义未确认（第 ${PG.limits}、${PG.limits2} 页）`);
  const items = [
    [C.red, "1 · 需要源端流控（读）", x2(offHr.mean / BOUND4("hotspot_read")), `hotspot 读 off ÷ 下限（n=${offHr.n}）`,
      `越过饱和点后读 goodput 低于峰值（均匀读 ${dropRange("uniform_read", 0.125)}、hotspot 读 ${dropRange("hotspot_read", 0.03125)}，第 ${PG.curves} 页）；硬件 outstanding 是峰值所需的 ${OUT_XU}–${OUT_XH}×；写不需要（hotspot 写 off 距下限 ${pp((DV3.makespan.hotspot_write.off / DV3.bound_ns.hotspot_write - 1) * 100)}）`],
    [C.purple, "2 · 其余方案没有稳定收益", pp(blockOf(R3("hotspot_read", "srcfc").vs_off).pct), `srcfc 的 hotspot 读（对 off，n=${R3("hotspot_read", "srcfc").vs_off.n}）`,
      `hotspot 读对 off：${othHr}；均匀类差异在噪声内；部分基线机制在本配置下未生效（第 ${PG.limits} 页），不能据此否定机制`],
    [C.teal, "3 · la16 是当前最佳", pp(LA_HR.pct), `hotspot 读，对 offp1（n=${LA_HR.n}）`,
      `集合通信几何均 ${pp(LA_COLL.geomean_pct, 2)}，最差场景均值 ${pp(LA_COLL.worst_pct)}，最差单格 ${pp(WORST_CELL("la16").pct)}（dstwin12：${pp(DW_COLL.geomean_pct, 2)} / ${pp(DW_COLL.worst_pct)} / ${pp(WORST_CELL("rec").pct)}）；均匀读 ${pp(LA_UR.pct)}（n=${LA_UR.n}，重跑 ${LA_UR_ABL ? pp(LA_UR_ABL.pct) : "—"}）在噪声内；写 = off；面积 ${fmtA(AREA_LA.proxy)}+（前瞻缓冲未建模）`],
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
    ["(a) 加种子确认 L：", `W / L 消融已完成（${LA_DONE}/${LA_TOT}，第 ${PG.abl} 页）；n=3，需更多 jitter 种子区分 L=8 与 16`],
    ["(b) 补样本与对照：", "查明均匀读运行间差异的原因；其余方案补多种子；同构建重跑"],
    ["(c) 修复并重测基线：", "让 aimd / hat / ecn / deficit 的速率作用于读，修 tagwin 的成员索引"],
    ["(d) 硬件与协议确认：", "10 vs 24 core 等；集合通信数据依赖是否允许越过队头；前瞻缓冲面积"],
  ], { size: 10, para: 1, titleGap: 0.26, titleSize: 10.5 });
  notes(s, "【备注】",
    `la16 保留 dstwin 的 hotspot 读收益（${pp(LA_HR.pct)}，n=${LA_HR.n}），并消除其集合通信回退（几何均 ${pp(LA_COLL.geomean_pct, 2)}、最差场景均值 ${pp(LA_COLL.worst_pct)}、最差单格 ${pp(WORST_CELL("la16").pct)}；dstwin12 为 ${pp(DW_COLL.geomean_pct)} / ${pp(DW_COLL.worst_pct)} / ${pp(WORST_CELL("rec").pct)}），写 = off。`,
    "证据边界：均匀读运行间不可复现、其余方案多为单样本、部分基线机制未生效、若干硬件取值未确认、前瞻的发射次序语义与面积未验证。");
}

// ---------------------------------------------------------------- 22 appendix A1: other schemes, single-sample screen
const A_KEYS = ["srcfc", "itag_age", "itag_deficit", "etag_fc", "deficit", "aimd_t20", "hat_t50", "ecn_t25", "tagwin", "dbid"];
const A_NAME = { aimd_t20: "aimd", hat_t50: "hat", ecn_t25: "ecn" };
{
  const s = base("appA1", "附录 A", "附录 A1：其他方案的四操作结果与 11 场景单样本筛选", 
    "来源：robust_v3.json（srcfc、itag_*、etag_fc：n=3）、data_v3.json 种子 0（其余单样本，灰斜体）\n11 场景 = 单样本相对 off；alw = alw_screen.json（旧筛选批，未重跑）；uarch top3 = out/noc_uarch_top3_v3",
    `单样本的收益在多种子复核中大多消失；失效的基线不能作为机制结论（第 ${PG.limits} 页）`);
  const cell = (nm_, op) => {
    const c = fourCell(nm_, op);
    if (c.kind === "none") return ctr("—", { color: C.gray });
    if (c.kind === "single") return ctr(`${pp(c.pct)}（1）`, { color: C.gray, italic: true });
    const big = Math.abs(c.pct) >= 5 && c.same;
    if (Math.abs(c.pct) < 0.05 && c.worst === 0 && c.best === 0) return ctr(`0（${c.n}）`);
    return ctr(`${pp(c.pct)}（${c.n}）`, { color: big ? (c.pct < 0 ? C.teal : C.red) : C.ink, bold: big });
  };
  const rows = [["方案", ...FOUR.map((o) => OP_LABEL[o]), "11 场景 快/平/慢", "几何均", "最好 ~ 最差场景", "前沿次数"]];
  A_KEYS.forEach((k) => {
    const nm_ = A_NAME[k] || k, st = screen11(k);
    rows.push([{ text: nm_, options: { bold: true } }, ...FOUR.map((op) => cell(nm_, op)), ctr(`${st.w} / ${st.t} / ${st.l}`), ctr(pp(st.geo, 2)), ctr(`${pp(st.best)} ~ ${pp(st.worst)}`), ctr(String(frontCount3(k)))]);
  });
  table(s, rows, 0.45, 1.06, 9.1, [0.95, 0.92, 0.92, 0.92, 0.92, 1.1, 0.75, 1.62, 0.75], { size: 8.5, rowH: [0.34].concat(Array(10).fill(0.245)), margin: 0.01 });
  const nRtt = Object.keys(ALW.criteria).filter((k) => k.startsWith("rtt")).length, nMux = Object.keys(ALW.criteria).filter((k) => k.startsWith("mux")).length;
  const rttC = alwRange("rtt", (c) => c.coll_vs_off_pct.allgather_c4), rttU = alwRange("rtt", (c) => c.uniform_vs_off_pct), rttH = alwRange("rtt", (c) => c.hotspot_vs_dstwin12_pct);
  const muxC = alwRange("mux", (c) => c.coll_vs_off_pct.allgather_c4), muxH = alwHotVsOff("mux");
  card(s, 0.45, 3.95, 4.5, 0.92, C.red, "alw（自适应窗口）：筛选未达标", `${nRtt + nMux} 个配置无一达标：rtt 类 hotspot 读与 dstwin12 差 ${rg1(rttH)}，但 allgather×4 ${rg1(rttC, 0)}、均匀读 ${rg1(rttU)}；mux 类 hotspot 读对 off ${rg1(muxH, 0)}`, { size: 9, titleGap: 0.24, titleSize: 10 });
  const uaTxt = UA_TOP3.map((k) => { const u = uarchStat(k); return `${k}_ua ${pp(u.vsOff, 2)}（${u.n} 场景）`; }).join("；");
  const miss = DV3.completeness.uarch.issues.map((x) => `${sceneLabel(x.scene)} × ${x.scheme}`).join("、");
  card(s, 5.05, 3.95, 4.5, 0.92, C.purple, "细化微架构 uarch top3（种子 0，对 off 几何均）", `${uaTxt}；${UA_DONE}/${UA_NEXP} 个作业完成${UA_DONE < UA_NEXP ? `，缺 ${miss} 1 格` : ""}`, { size: 9, titleGap: 0.24, titleSize: 10 });
  notes(s, "【备注】",
    `单样本筛选规则：11 个场景各 1 个样本；进前沿 ≥ 2 次且面积代理 < 1.3 入选：itag_deficit ${frontCount3("itag_deficit")}、itag_age ${frontCount3("itag_age")}、srcfc ${frontCount3("srcfc")}、etag_fc ${frontCount3("etag_fc")} 次；dbid 面积 ${fmtA(DV3.area.dbid, 2)} 超限。`,
    `uarch top3 逐方案：${UA_TOP3.map((k) => { const u = uarchStat(k); return `${k}_ua ${pp(u.vsOff, 2)}（${u.n} 场景，${u.eq} 个与未细化版本逐位相同）`; }).join("；")}。`,
    "alw 根因同集合通信回退：队头阻塞时链路确实繁忙，信号无从区分，转为 la16 的前瞻（第 " + PG.la_idea + " 页）。");
}

// ---------------------------------------------------------------- 23 appendix A2: mechanisms and failure checks
{
  const L = (t, o = {}) => ({ text: t, options: Object.assign({ align: "left" }, o) });
  const sa = SCOPE.area, es = ETAG_SCOPE.stats.top;
  const defs = [
    ["srcfc", "top 环 NI + AIC", "NI 注入失败 → FC 等级，反向传播 ≤ 3 跳限速 112/128", "读：srcfc 未对读启用，结果 = 静态速率 112/128 的效果"],
    ["itag_age", "环注入口", "i-tag 阈值 ×4（256 拍）、每 CS 在途 tag ≤ 2", `环级机制，未见失效；面积 全 ${fmtA(sa.itag_age.all)} / top ${fmtA(sa.itag_age.top)}`],
    ["itag_deficit", "环注入口", "阈值随上窗口注入成功率缩放（窗口 64）", `环级机制，未见失效；面积 全 ${fmtA(sa.itag_deficit.all, 2)} / top ${fmtA(sa.itag_deficit.top)}`],
    ["etag_fc", "环弹出口", "e-tag 预约弹出槽 ≤ 2，并入 FC 等级", `仅部署 top：${es.n} 场景：最差场景 ${pct(es.worst)}、最好场景 ${pct(es.best)}、几何 ${pct2(es.geomean)}，面积 ${fmtA(ETAG_SCOPE.area.top)}；多种子 hotspot 读 ${pp(blockOf(R3("hotspot_read", "etag_fc").vs_off).pct)}（n=3）`],
    ["deficit", "每核速率", "高于均值的核限速 112/128（固定赤字律）", "读结果由静态速率决定，控制器速率未作用于读；hotspot 读与 srcfc 逐位相同"],
    ["aimd", "每核速率", "注入失败率 EWMA > 0.20 乘性降速", "同上（控制器在 bottom die 的 HA 域，读侧无消费者）"],
    ["hat", "每核速率", "拥塞信号 EWMA > 0.50 且本核高于均值才降速", "同上；速率在 0.25–1.0 间变化但结果不变"],
    ["ecn", "每核速率", "目的端 / Mux 压力 EWMA > 0.25 按比例降速", `同上；均匀读四个方案彼此逐位相同（${INERT.fourUrEqEachOther ? "已核对" : "—"}）`],
    ["tagwin", "每核速率", "e-tag 压力 EWMA 驱动每核速率", `${INERT.tagwinEqOff}/${DV3.scenes.length} 个场景与 off 逐位相同：压力低于目标；成员索引隐患只影响首个 top die`],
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
  card(s, 0.45, 1.06, 4.5, 3.75, C.navy, "数据来源与构建（docs/srcfc_ca_model/*_v3.json）", [
    ["data_v3 ← ", "noc_pareto4_v3、noc_uarch_top3_v3、noc_rank10_v3（9c6f06eb，种子 0）"],
    ["robust_v3 ← ", `noc_robust_v3、noc_oldsch_robust_v3（8db82e46，${B["8db82e46d7e968d9"]} 个运行）；la16 写 ← out/la_wfix（e6bfb0cd，${B.e6bfb0cdc0f9a6e7} 个）`],
    ["coll_v3 ← ", "noc_coll_dw_v3、noc_coll_dw_j_v3（9c6f06eb）、noc_coll_la_v3（8db82e46）"],
    ["load_curve_v3、mech_v3 ← ", "noc_load_curve_hw_v3（40 个开环点）"],
    ["la_abl_v3 ← ", `noc_la_abl_v3（${LA_TOT} 个作业，${LA_DONE} 个完成）；均匀读同批对照批 noc_la_abl_ref_v3（offp1c，6 种子）`],
  ], { size: 10, para: 5, titleGap: 0.28, titleSize: 10.5 });
  card(s, 5.05, 1.06, 4.5, 3.75, C.teal, "复现（数据脚本不启动仿真）", [
    ["数据：", "bash docs/srcfc_ca_model/regen_v3.sh（make_data → robust → coll → misc → la_abl）；python3 make_mech_v3.py"],
    ["图：", "MPLCONFIGDIR=/tmp/mpl <venv>/bin/python make_figs.py curves mech bdp topology coll_heat select la_idea la_result param_w la_abl"],
    ["幻灯片：", "node build_deck.js（DECK_OUT 可改输出）；soffice --headless --convert-to pdf"],
    ["环境变量：", "V3_OUT_ROOT、V3_JSON_DIR；LA_ABL_JSON、LA_ABL_PNG（消融图试算）"],
    ["更新消融后：", "重跑 regen_v3.sh 与 make_figs.py la_abl param_w，再 node build_deck.js；第 " + PG.abl + " 页自动更新"],
  ], { size: 10, para: 5, titleGap: 0.28, titleSize: 10.5 });
}

// ---------------------------------------------------------------- 25 appendix B2: conventions and reproducibility
{
  const s = base("appB2", "附录 B", "附录 B2：统一口径、场景与均匀读可复现性核查",
    "来源：out/noc_ctl_*_v3 对照批、noc_robust_v3、la_screen_v3 的 summary.json；统一口径见 make_data_v3.py / make_robust_v3.py / make_coll_v3.py",
    "均匀读运行间不可复现，原因未查明；本页只记录观测，不对原因作判断");
  card(s, 0.45, 1.06, 4.5, 3.8, C.amber, "统一口径与场景", [
    ["场景：", "4 种基本操作（均匀 / hotspot × 读 / 写）+ 7 个集合通信（broadcast、gather、reduce、allgather、allreduce、alltoall、allgather×4）"],
    ["比较：", "负值 = makespan 更短；配对均值 = Σcfg/Σref − 1；n 为种子数，n=1 为单样本。port 1 配置对 offp1 配对；集合通信的 port 1 配置对普通 off 配对（假设计划顺序负载与 port 无关）"],
    ["种子：", "均匀 order_seed 0–5，hotspot inject_seed 1–3，集合通信 jitter 0–2（核启动随机延迟 0–3 ns）；集合通信 makespan = max(last_done) − min(first_issue)"],
    ["面积代理：", "1 + 新增状态位 / 10⁵，只计新增寄存器；上限 1.3 是筛选判据"],
  ], { size: 9, para: 3, titleGap: 0.27, titleSize: 10.5 });
  card(s, 5.05, 1.06, 4.5, 3.8, C.red, "可复现性核查（均匀读）", [
    REPRO_TXT + "。",
    REPRO_P1 + "。",
    "排除项：目录路径长度；二进制（8db82e46 与 e6bfb0cd 同环境结果相同）；ASLR（关闭 ASLR 重复 2 次，均 20,300 ticks，与此前 2 次单 worker 运行相同）。观察：单 worker 批次 20,300，2 / 4 个 worker 的批次 17,450，13 个 worker 的批次 19,717，似与批次并发度相关；原因未查明。hotspot 读（la16 3/3）、写（7/7）、多数集合通信格逐位相同。" + CONS_TXT + "。另：robust 批中 hotspot 读种子 2 的 off 与 offp1（同为无窗口）相差 7%（125,720 vs 134,544 ticks），原因未查明，故 hotspot 读也不宜过度精确解读。",
  ], { size: 9, para: 3, titleGap: 0.27, titleSize: 10.5 });
}

// ---------------------------------------------------------------- 26 appendix C1: hardware parameter audit (full table)
{
  const s = base("appC1", "附录 C", "附录 C1：硬件参数审计（取值、依据与真实 / 推断 / 假设标记）",
    "来源：docs/ 下 topology、noc_setup、hardware_setup、flowcontrol_setup，bottom_manyring.csv、bottom_daw.cfg 等；\n配置由 gen_config.py 生成，推断与冲突记录在各运行的 config/assumptions.json",
    `未解决的冲突（10 vs 24 core、HA 数与时钟、top 3DIO 合成）见第 ${PG.hw} 页；统计口径见第 ${PG.appC2} 页`);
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
    `T1–T13 沿用 topology.md 的编号（7 是 bottom 的编号）；未确认项见第 ${PG.hw}、${PG.appC1} 页`);
  const im = imgN(s, "topology.png", 0.45, 1.06, 4.2, 2.6);
  text(s, "bottom 0 挂 T1–T6，bottom 7 挂 T8–T13。本研究流量不从 COC 发出。", 0.45, im.y + im.h + 0.08, 4.2, 0.4, { fontSize: 9.5, color: C.gray });
  card(s, 4.85, 1.06, 4.7, 3.8, C.amber, "统计口径与参数性质", [
    ["流控与面积模型：", "令牌桶 rate 224/256、桶深 16 为推断；面积模型位宽（如每核 9+12+5 位）是模型；面积上限 1.3 是本研究的判据，不是硬件值"],
    ["抖动：", "start_jitter 为 0–15 个仿真步 × 0.2 ns = 0–3 ns，不是 0–15 个时钟拍"],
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

if (pageNo !== ORDER.length) throw new Error(`built ${pageNo} slides, expected ${ORDER.length}`);
pres.writeFile({ fileName: OUT_FILE }).then(() => console.log("wrote " + OUT_FILE + " (" + pageNo + " slides)"));
