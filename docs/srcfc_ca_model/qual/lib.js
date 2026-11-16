// Shared slide primitives for the qualification decks (pptxgenjs, 16:9 LAYOUT_WIDE).
const path = require("path");
const pptxgen = require("pptxgenjs");

const FONT = "Noto Sans CJK SC";
const FIGS = path.join(__dirname, "..", "figs");
const W = 13.333;
const MINUS = "−";
const C = {
  navy: "1B2A41", teal: "0F7C82", amber: "D98E2B", red: "C8553D", gray: "6B7280", ink: "1F2937",
  line: "D5DCE4", bg: "F5F7FA", white: "FFFFFF",
  navyL: "E8EEF5", tealL: "E3F2F2", amberL: "FBF0DF", redL: "F8E5E1", grayL: "EEF0F3",
};

function createDeck({ title, subject, tags }) {
  const pptx = new pptxgen();
  pptx.layout = "LAYOUT_WIDE";
  pptx.title = title;
  pptx.author = "Luke Liu";
  pptx.subject = subject;
  let pageNo = 0;

  function T(s, text, x, y, w, h, o = {}) {
    s.addText(text, Object.assign({
      x, y, w, h, fontFace: FONT, fontSize: 12, color: C.ink, valign: "top", margin: 0.04, paraSpaceAfter: 2,
    }, o));
  }
  function R(s, x, y, w, h, fill, o = {}) {
    s.addShape(pptx.ShapeType.rect, {
      x, y, w, h, fill: { color: fill }, line: { color: o.lineColor || fill, width: o.lineWidth || 0.75 },
    });
  }
  function RR(s, x, y, w, h, fill, lineColor) {
    s.addShape(pptx.ShapeType.roundRect, {
      x, y, w, h, fill: { color: fill }, line: { color: lineColor || fill, width: 1 }, rectRadius: 0.08,
    });
  }
  function arrow(s, x1, y1, x2, y2, color = C.gray, width = 1.5) {
    s.addShape(pptx.ShapeType.line, {
      x: Math.min(x1, x2), y: Math.min(y1, y2), w: Math.abs(x2 - x1) || 0.001, h: Math.abs(y2 - y1) || 0.001,
      flipH: x2 < x1, flipV: y2 < y1, line: { color, width, endArrowType: "triangle" },
    });
  }
  function runs(list) {
    return list.map((r) => (typeof r === "string" ? { text: r, options: {} } : { text: r[0], options: r[1] || {} }));
  }
  // items: string | [string, {sub:true}] | array of [text, opts] runs
  function bullets(items, o = {}) {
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
        if (sub) { ro.indentLevel = 1; ro.fontSize = ro.fontSize || (o.subSize || 10.5); }
        if (i === parts.length - 1) ro.breakLine = true;
        out.push({ text, options: ro });
      });
    });
    return out;
  }
  function header(s, section, ttl, tagKeys) {
    s.background = { color: C.white };
    R(s, 0, 0, W, 0.08, C.navy);
    T(s, section, 0.5, 0.22, 6.5, 0.3, { fontSize: 11, color: C.teal, bold: true });
    T(s, ttl, 0.5, 0.48, 10.4, 0.62, { fontSize: 20.5, bold: true, color: C.navy, valign: "middle" });
    let x = W - 0.45;
    (tagKeys || []).slice().reverse().forEach((k) => {
      const tg = tags[k]; const w = 0.26 + tg.t.length * 0.165;
      x -= w;
      RR(s, x, 0.27, w, 0.3, tg.c);
      T(s, tg.t, x, 0.27, w, 0.3, { fontSize: 10, color: C.white, bold: true, align: "center", valign: "middle", margin: 0 });
      x -= 0.08;
    });
    s.addShape(pptx.ShapeType.line, { x: 0.5, y: 1.14, w: W - 1.0, h: 0, line: { color: C.line, width: 0.75 } });
  }
  function footer(s, src) {
    pageNo += 1;
    s.addShape(pptx.ShapeType.line, { x: 0.5, y: 7.02, w: W - 1.0, h: 0, line: { color: C.line, width: 0.5 } });
    T(s, "数据与代码依据：" + src, 0.5, 7.06, 11.4, 0.36, { fontSize: 8.5, color: C.gray, valign: "middle" });
    T(s, String(pageNo), W - 1.0, 7.06, 0.5, 0.36, { fontSize: 9, color: C.gray, align: "right", valign: "middle" });
  }
  function takeaway(s, text, y = 6.38, color = C.navy, fill = C.navyL) {
    R(s, 0.5, y, W - 1.0, 0.54, fill);
    R(s, 0.5, y, 0.07, 0.54, color);
    T(s, text, 0.7, y, W - 1.35, 0.54, { fontSize: 12.2, bold: true, color, valign: "middle" });
  }
  function card(s, x, y, w, h, ttl, body, color, fill, o = {}) {
    R(s, x, y, w, h, fill || C.white, { lineColor: o.border || C.line });
    R(s, x, y, w, 0.06, color);
    const th = o.titleH || 0.36;
    T(s, ttl, x + 0.12, y + 0.12, w - 0.24, th, { fontSize: o.titleSize || 13, bold: true, color });
    if (body) T(s, body, x + 0.12, y + 0.12 + th, w - 0.24, h - 0.24 - th, Object.assign({ fontSize: o.size || 11 }, o.bodyOpts || {}));
  }
  function band(s, x, y, w, h, ttl, body, color, fill, o = {}) {
    R(s, x, y, w, h, fill, { lineColor: fill });
    R(s, x, y, 0.07, h, color);
    T(s, ttl, x + 0.17, y + 0.05, w - 0.25, 0.3, { fontSize: o.titleSize || 11.5, bold: true, color });
    if (body) T(s, body, x + 0.17, y + 0.36, w - 0.25, h - 0.4, { fontSize: o.size || 10.5 });
  }
  function table(s, rows, x, y, w, colW, o = {}) {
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
    s.addTable(data, Object.assign({
      x, y, w, colW, fontFace: FONT, fontSize: o.fontSize || 10.5, valign: "middle",
      border: { type: "solid", pt: 0.5, color: C.line }, margin: [2, 5, 2, 5], autoPage: false,
    }, o.rowH ? { rowH: o.rowH } : {}));
  }
  function kpi(s, x, y, w, h, big, label, color = C.teal, fill = C.tealL) {
    R(s, x, y, w, h, fill, { lineColor: fill });
    T(s, big, x + 0.08, y + 0.08, w - 0.16, h * 0.48, { fontSize: 17.5, bold: true, color, align: "center", valign: "middle" });
    T(s, label, x + 0.08, y + h * 0.52, w - 0.16, h * 0.45, { fontSize: 10, align: "center" });
  }
  function chart(s, type, data, o) {
    s.addChart(type, data, Object.assign({
      valAxisLabelFontSize: 9, catAxisLabelFontSize: 9, catAxisLabelFontFace: FONT, valAxisLabelFontFace: FONT,
      showLegend: true, legendPos: "t", legendFontSize: 9.5, legendFontFace: FONT,
      valGridLine: { color: "E5E7EB", size: 0.5 }, catGridLine: { style: "none" },
    }, o));
  }

  function cover({ kicker, title: t, sub, criterion, tiles, note }) {
    const s = pptx.addSlide();
    s.background = { color: C.navy };
    R(s, 0, 0, 0.18, 7.5, C.teal);
    T(s, kicker, 0.8, 0.58, 11, 0.4, { fontSize: 15, color: "9FC9CC", bold: true });
    T(s, t, 0.8, 1.05, 11.8, 0.85, { fontSize: 34, bold: true, color: C.white });
    T(s, sub, 0.8, 1.9, 11.8, 0.48, { fontSize: 15.2, color: "D5DEE8" });
    R(s, 0.8, 2.52, 11.75, 1.25, "24395A", { lineColor: "34507A" });
    T(s, runs([["任职资格标准：", { bold: true, color: "F2C46D" }], [criterion, { color: "E6ECF3" }]]),
      0.95, 2.57, 11.45, 1.15, { fontSize: 12.5, valign: "middle" });
    T(s, runs([
      ["申请人：", { color: "9FC9CC" }], ["Luke Liu", { color: C.white }],
      ["      举证项目：", { color: "9FC9CC" }], ["多裸片无缓存环形片上网络（Bufferless Ring NoC）源端流控算法研究（2026.09 — 2026.11）", { color: C.white }],
    ]), 0.8, 3.92, 11.8, 0.35, { fontSize: 12.2 });
    const tw = (11.75 - 0.18 * (tiles.length - 1)) / tiles.length;
    tiles.forEach((tl, i) => {
      const x = 0.8 + i * (tw + 0.18);
      R(s, x, 4.46, tw, 1.68, "24395A", { lineColor: "34507A" });
      T(s, tl[0], x + 0.15, 4.54, tw - 0.3, 0.68, { fontSize: tl[0].length > 9 ? 18.5 : 23.5, bold: true, color: "F2C46D", valign: "middle" });
      T(s, tl[1], x + 0.15, 5.22, tw - 0.3, 0.36, { fontSize: 12.2, bold: true, color: C.white });
      T(s, tl[2], x + 0.15, 5.58, tw - 0.3, 0.48, { fontSize: 10.2, color: "C5D2E0" });
    });
    T(s, note || "注：评估基于自建周期精确级（CA）全芯片架构仿真（同随机种子配对比较；任务总耗时变化为负代表提速，1.00× 为物理极限下限）；硬件开销按全芯片新增状态寄存器位宽折算（芯片架构设计阶段通用评估口径）。",
      0.8, 6.38, 11.8, 0.58, { fontSize: 10, color: "9FB0C4" });
    pageNo += 1;
    return s;
  }

  // criteria map: rows of [sub-requirement, how I meet it, pages]
  function criteriaMap(sectionTitle, ttl, rows, tagKeys, footSrc, take) {
    const s = pptx.addSlide();
    header(s, sectionTitle, ttl, tagKeys);
    table(s, [["标准要点", "本人举证（核心事实与量化结果）", "对应页码"]].concat(rows.map((r) => [
      { t: r[0], bold: true, color: r[3] || C.navy }, r[1], { t: r[2], color: C.teal, bold: true },
    ])), 0.5, 1.38, 12.3, [2.9, 7.6, 1.8], {
      fontSize: 11, align: "left", hdrAlign: "left",
      rowH: [0.42].concat(rows.map(() => (4.75 - 0.42) / rows.length)),
    });
    if (take) takeaway(s, take);
    footer(s, footSrc);
    return s;
  }

  function slide() { return pptx.addSlide(); }
  function save(file) { return pptx.writeFile({ fileName: file }); }

  return { pptx, slide, T, R, RR, arrow, runs, bullets, header, footer, takeaway, card, band, table, kpi, chart, cover, criteriaMap, save };
}

const good = (t) => ({ t, color: C.teal, bold: true });
const bad = (t) => ({ t, color: C.red, bold: true });
const warn = (t) => ({ t, color: C.amber, bold: true });

module.exports = { createDeck, C, W, FONT, FIGS, MINUS, good, bad, warn };
