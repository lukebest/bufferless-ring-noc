export interface Ring {
  id: number;
  horizontal: boolean;
  cs: number[][];
  cc: number[];
  cw: number[];
  /** v2: via[i] = intermediate world points on the path CS i -> cw[i]. */
  via?: number[][][];
  /** v2: lane colour from the drawing (hex). */
  color?: string;
  tier?: "outer" | "inner";
  plane?: "A" | "B" | "";
}

export interface Die {
  id: number;
  type: "top" | "bottom";
  origin: number[];
  /** v2: [x0, z0, x1, z1] */
  plate?: number[];
  /** v2: plane height */
  y?: number;
  label?: string;
  xform?: unknown;
  rings: Ring[];
}

export type DeviceShape = "box" | "cyl" | "oct" | "tri" | "hex" | "star";

export interface Device {
  die: number;
  role: string;
  port: number;
  pos: number[];
  size: number[];
  shape?: DeviceShape;
  label?: string;
  attach?: number[][];
}

export interface Link {
  a: number[];
  b: number[];
  topDie: number;
  botDie: number;
  g?: number;
  idx?: number;
}

export interface Connect {
  die: number;
  pos: number[];
  cfg: "cc" | "cw";
  h: number[];
  v: number[];
}

export interface Tag {
  die: number;
  pos: number[];
  text: string;
}

export interface Layout {
  source: string[];
  sB: number;
  topY: number;
  csPitch: number;
  /** info only: tight CS pitch on top rings (sizes never use it). */
  csPitchTop?: number;
}

/** Precomputed CW-hop polylines of one ring. poly[i] runs CS i -> cw[i]. */
export interface RingGeo {
  ring: Ring;
  poly: Float32Array[];
  cum: Float32Array[];
  len: Float32Array;
  meanHop: number;
  pitch: number;
}

export interface Station {
  die: number;
  ring: number;
  cs: number;
}

export interface TraceMeta {
  name: string;
  schema?: number;
  layout?: Layout;
  check?: { layout?: unknown } & Record<string, unknown>;
  tickNs: number;
  topPeriodNs: number;
  bottomPeriodNs: number;
  muxPeriodNs: number;
  ticks: number;
  timeNs: number;
  window: [number, number];
  op: string;
  pattern: string;
  flow: string;
  hotspot?: number;
  topDies: number;
  txnStride: number;
  truncated: boolean;
  accepted: number;
  done: number;
  bounds: { min: number[]; max: number[] };
}

export interface Trace {
  meta: TraceMeta;
  series: {
    tick: number[];
    accepted: number[];
    live: number[];
    highway: number[];
    injectFail: number[];
  };
  dies: Die[];
  devices: Device[];
  links: Link[];
  connects: Connect[];
  tags: Tag[];
  tsvAnchor: Record<string, number[]>;
  /** Resolved layout (falls back to values derived from the geometry for v1 bundles). */
  layout: Layout;
  /** CS pitch per die id (world units). */
  diePitch: number[];
  ringGeo: (RingGeo | undefined)[][];
  stations: Station[];
  txns: {
    id: number[];
    srcDie: number[];
    dstDie: number[];
    accept: number[];
    done: number[];
    lat: number[];
  };
  t0: Uint32Array;
  t1: Uint32Array;
  txn: Uint32Array;
  src: Uint32Array;
  tgt: Uint32Array;
  cs0: Uint16Array;
  hops: Uint16Array;
  ring: Uint16Array;
  die: Uint8Array;
  ch: Uint8Array;
  dir: Uint8Array;
  flags: Uint8Array;
  nSeg: number;
  tsvT0: Uint32Array;
  tsvT1: Uint32Array;
  tsvTxn: Uint32Array;
  tsvCh: Uint8Array;
  tsvSrcDie: Uint8Array;
  tsvDstDie: Uint8Array;
  tsvA: number[][];
  tsvB: number[][];
  nTsv: number;
  heatOcc: Uint8Array;
  heatFail: Uint16Array;
  heatNi: Uint8Array;
  heatTag: Uint8Array;
  heatBuckets: number;
  heatStations: number;
  bucketTicks: number;
  heatMax: number;
  bucketWidth: number;
  bucketOff: Uint32Array;
  bucketIdx: Uint32Array;
  txnRow: Map<number, number>;
  ringAt: Map<string, Ring>;
  dieType: Map<number, "top" | "bottom">;
  stationPos: number[][];
}

export const CHANNELS = [
  { id: 0, name: "Req", color: "#40c4ff" },
  { id: 1, name: "Rsp", color: "#69f0ae" },
  { id: 2, name: "Snp", color: "#ffd740" },
  { id: 3, name: "Dat", color: "#ff6e40" },
] as const;

const FLAG_NAMES = ["i-tag", "leaf", "dyn-leaf", "e-tag", "loop"];

export function flagText(flags: number): string {
  const names = FLAG_NAMES.filter((_, i) => flags & (1 << i));
  return names.length ? names.join(" ") : "";
}

function ringKey(die: number, ring: number): string {
  return die + ":" + ring;
}

export async function loadTrace(url: string): Promise<Trace> {
  const res = await fetch(url);
  if (!res.ok) throw new Error("fetch " + url + ": " + res.status);
  const doc = await res.json();
  const binUrl = url.replace(/\.json($|\?)/, ".bin$1");
  const binRes = await fetch(binUrl);
  if (!binRes.ok) throw new Error("fetch " + binUrl + ": " + binRes.status);
  const buf = await binRes.arrayBuffer();
  const view = new DataView(buf);
  const spec = doc.bin;
  const n = spec.segments as number;
  const t0 = new Uint32Array(n);
  const t1 = new Uint32Array(n);
  const txn = new Uint32Array(n);
  const src = new Uint32Array(n);
  const tgt = new Uint32Array(n);
  const cs0 = new Uint16Array(n);
  const hops = new Uint16Array(n);
  const ring = new Uint16Array(n);
  const die = new Uint8Array(n);
  const ch = new Uint8Array(n);
  const dir = new Uint8Array(n);
  const flags = new Uint8Array(n);
  let maxT = doc.meta.ticks || 1;
  for (let i = 0; i < n; i++) {
    const b = spec.segOff + i * spec.segStride;
    t0[i] = view.getUint32(b, true);
    t1[i] = view.getUint32(b + 4, true);
    txn[i] = view.getUint32(b + 8, true);
    src[i] = view.getUint32(b + 12, true);
    tgt[i] = view.getUint32(b + 16, true);
    cs0[i] = view.getUint16(b + 20, true);
    hops[i] = view.getUint16(b + 24, true);
    ring[i] = view.getUint16(b + 26, true);
    die[i] = view.getUint8(b + 28);
    ch[i] = view.getUint8(b + 29);
    dir[i] = view.getUint8(b + 31);
    flags[i] = view.getUint8(b + 32);
    if (t1[i] > maxT) maxT = t1[i];
  }
  const nt = spec.tsv as number;
  const tsvT0 = new Uint32Array(nt);
  const tsvT1 = new Uint32Array(nt);
  const tsvTxn = new Uint32Array(nt);
  const tsvCh = new Uint8Array(nt);
  const tsvSrcDie = new Uint8Array(nt);
  const tsvDstDie = new Uint8Array(nt);
  const tsvSrcRing = new Uint16Array(nt);
  const tsvSrcCs = new Uint16Array(nt);
  const tsvDstRing = new Uint16Array(nt);
  const tsvDstCs = new Uint16Array(nt);
  for (let i = 0; i < nt; i++) {
    const b = spec.tsvOff + i * spec.tsvStride;
    tsvT0[i] = view.getUint32(b, true);
    tsvT1[i] = view.getUint32(b + 4, true);
    tsvTxn[i] = view.getUint32(b + 8, true);
    tsvSrcRing[i] = view.getUint16(b + 20, true);
    tsvSrcCs[i] = view.getUint16(b + 22, true);
    tsvDstRing[i] = view.getUint16(b + 24, true);
    tsvDstCs[i] = view.getUint16(b + 26, true);
    tsvSrcDie[i] = view.getUint8(b + 28);
    tsvDstDie[i] = view.getUint8(b + 29);
    tsvCh[i] = view.getUint8(b + 30);
    if (tsvT1[i] > maxT) maxT = tsvT1[i];
  }
  const ringAt = new Map<string, Ring>();
  const dieType = new Map<number, "top" | "bottom">();
  const ringGeo: (RingGeo | undefined)[][] = [];
  const hopsByType: Record<string, number[]> = { top: [], bottom: [] };
  for (const d of doc.dies as Die[]) {
    dieType.set(d.id, d.type);
    ringGeo[d.id] = [];
    for (const r of d.rings) {
      ringAt.set(ringKey(d.id, r.id), r);
      const g = buildRingGeo(r);
      ringGeo[d.id][r.id] = g;
      if (g.meanHop > 0) hopsByType[d.type]?.push(g.meanHop);
    }
  }
  const median = (a: number[], fallback: number): number => {
    if (!a.length) return fallback;
    const b = a.slice().sort((x, y) => x - y);
    return b[Math.floor(b.length / 2)];
  };
  const layoutIn = doc.meta.layout as Partial<Layout> | undefined;
  const pitchBottom = layoutIn?.csPitch && layoutIn.csPitch > 0 ? layoutIn.csPitch : median(hopsByType.bottom, 1.4);
  const layout: Layout = {
    source: layoutIn?.source ?? [],
    sB: layoutIn?.sB ?? 0.03,
    topY: layoutIn?.topY ?? 26,
    csPitch: pitchBottom,
    csPitchTop: layoutIn?.csPitchTop,
  };
  const diePitch: number[] = [];
  for (const d of doc.dies as Die[]) {
    // every size derives from the single bottom tight pitch, for both die types
    diePitch[d.id] = pitchBottom;
    for (const g of ringGeo[d.id]) if (g) g.pitch = pitchBottom;
  }
  const tsvAnchor = (doc.tsvAnchor ?? {}) as Record<string, number[]>;
  const pointOf = (d: number, r: number, cs: number): number[] | null => {
    const anchor = tsvAnchor[d + ":" + r + ":" + cs];
    if (anchor) return anchor;
    const ring = ringAt.get(ringKey(d, r));
    if (!ring || cs >= ring.cs.length) return null;
    return ring.cs[cs];
  };
  const tsvA: number[][] = [];
  const tsvB: number[][] = [];
  for (let i = 0; i < nt; i++) {
    tsvA.push(pointOf(tsvSrcDie[i], tsvSrcRing[i], tsvSrcCs[i]) ?? [0, 0, 0]);
    tsvB.push(pointOf(tsvDstDie[i], tsvDstRing[i], tsvDstCs[i]) ?? [0, 0, 0]);
  }
  const hs = spec.heatStations as number;
  const hb = spec.heatBuckets as number;
  const heatOff = spec.heatOff as number;
  const heatOcc = new Uint8Array(buf, heatOff, hb * hs);
  const heatFail = new Uint16Array(buf, heatOff + hb * hs, hb * hs);
  const heatNi = new Uint8Array(buf, heatOff + hb * hs * 3, hb * hs);
  const heatTag = new Uint8Array(buf, heatOff + hb * hs * 4, hb * hs);
  let heatMax = 1;
  for (let i = 0; i < heatOcc.length; i++) if (heatOcc[i] > heatMax) heatMax = heatOcc[i];
  const width = 64;
  const nb = Math.floor(maxT / width) + 2;
  const lists: number[][] = Array.from({ length: nb }, () => []);
  for (let i = 0; i < n; i++) {
    const a = Math.floor(t0[i] / width);
    const c = Math.min(nb - 1, Math.floor(t1[i] / width));
    for (let b = a; b <= c; b++) lists[b].push(i);
  }
  const bucketOff = new Uint32Array(nb + 1);
  let total = 0;
  for (let b = 0; b < nb; b++) {
    bucketOff[b] = total;
    total += lists[b].length;
  }
  bucketOff[nb] = total;
  const bucketIdx = new Uint32Array(total);
  for (let b = 0; b < nb; b++) {
    const row = lists[b];
    for (let k = 0; k < row.length; k++) bucketIdx[bucketOff[b] + k] = row[k];
  }
  const txnRow = new Map<number, number>();
  const ids = doc.txns.id as number[];
  for (let i = 0; i < ids.length; i++) txnRow.set(ids[i], i);
  const stationPos: number[][] = [];
  for (const s of doc.stations as Station[]) {
    const ring = ringAt.get(ringKey(s.die, s.ring));
    stationPos.push((ring && ring.cs[s.cs]) ?? [0, 0, 0]);
  }
  if (!doc.meta.ticks || doc.meta.ticks < maxT) doc.meta.ticks = maxT;
  return {
    meta: doc.meta,
    series: doc.series,
    dies: doc.dies,
    devices: doc.devices,
    links: doc.links ?? [],
    connects: (doc.connects ?? []) as Connect[],
    tags: (doc.tags ?? []) as Tag[],
    tsvAnchor,
    layout,
    diePitch,
    ringGeo,
    stations: doc.stations,
    txns: doc.txns,
    t0, t1, txn, src, tgt, cs0, hops, ring, die, ch, dir, flags,
    nSeg: n,
    tsvT0, tsvT1, tsvTxn, tsvCh, tsvSrcDie, tsvDstDie, tsvA, tsvB,
    nTsv: nt,
    heatOcc, heatFail, heatNi, heatTag,
    heatBuckets: hb,
    heatStations: hs,
    bucketTicks: spec.bucketTicks,
    heatMax,
    bucketWidth: width,
    bucketOff,
    bucketIdx,
    txnRow,
    ringAt,
    dieType,
    stationPos,
  };
}

export function segmentsAt(tr: Trace, tick: number): Uint32Array {
  const b = Math.max(0, Math.min(tr.bucketOff.length - 2, Math.floor(tick / tr.bucketWidth)));
  const a = tr.bucketOff[b];
  const c = tr.bucketOff[b + 1];
  const tmp: number[] = [];
  for (let i = a; i < c; i++) {
    const s = tr.bucketIdx[i];
    if (tr.t0[s] <= tick && tick <= tr.t1[s]) tmp.push(s);
  }
  return Uint32Array.from(tmp);
}

function buildRingGeo(ring: Ring): RingGeo {
  const n = ring.cs.length;
  const poly: Float32Array[] = new Array(n);
  const cum: Float32Array[] = new Array(n);
  const len = new Float32Array(n);
  let total = 0;
  let count = 0;
  for (let i = 0; i < n; i++) {
    const a = ring.cs[i];
    const nxt = ring.cw[i];
    const b = (nxt !== undefined ? ring.cs[nxt] : undefined) ?? a;
    const via = ring.via?.[i] ?? [];
    const pts: number[][] = [a, ...via, b];
    const arr = new Float32Array(pts.length * 3);
    const c = new Float32Array(pts.length);
    for (let k = 0; k < pts.length; k++) {
      arr[k * 3] = pts[k][0];
      arr[k * 3 + 1] = pts[k][1];
      arr[k * 3 + 2] = pts[k][2];
      if (k > 0) {
        c[k] = c[k - 1] + Math.hypot(arr[k * 3] - arr[k * 3 - 3], arr[k * 3 + 1] - arr[k * 3 - 2], arr[k * 3 + 2] - arr[k * 3 - 1]);
      }
    }
    poly[i] = arr;
    cum[i] = c;
    len[i] = c[c.length - 1];
    if (len[i] > 0) {
      total += len[i];
      count++;
    }
  }
  return { ring, poly, cum, len, meanHop: count ? total / count : 0, pitch: count ? total / count : 1 };
}

/** Scratch result of sampleHop: x, y, z of the point and the CW tangent (tx, tz). */
const hopOut = [0, 0, 0, 1, 0];

function sampleHop(g: RingGeo, i: number, d: number): boolean {
  const arr = g.poly[i];
  const c = g.cum[i];
  if (!arr || !c) return false;
  const m = c.length;
  const total = c[m - 1];
  const dd = Math.min(total, Math.max(0, d));
  let k = 1;
  while (k < m - 1 && c[k] < dd) k++;
  const a = (k - 1) * 3;
  const b = k * 3;
  const segLen = c[k] - c[k - 1];
  const f = segLen > 1e-9 ? (dd - c[k - 1]) / segLen : 0;
  hopOut[0] = arr[a] + (arr[b] - arr[a]) * f;
  hopOut[1] = arr[a + 1] + (arr[b + 1] - arr[a + 1]) * f;
  hopOut[2] = arr[a + 2] + (arr[b + 2] - arr[a + 2]) * f;
  let tx = arr[b] - arr[a];
  let tz = arr[b + 2] - arr[a + 2];
  const tl = Math.hypot(tx, tz);
  if (tl > 1e-9) {
    tx /= tl;
    tz /= tl;
  } else {
    // zero-length segment: look for the closest non-degenerate segment in this hop
    tx = 1;
    tz = 0;
    for (let q = 1; q < m; q++) {
      const ux = arr[q * 3] - arr[q * 3 - 3];
      const uz = arr[q * 3 + 2] - arr[q * 3 - 1];
      const ul = Math.hypot(ux, uz);
      if (ul > 1e-9) {
        tx = ux / ul;
        tz = uz / ul;
        break;
      }
    }
  }
  hopOut[3] = tx;
  hopOut[4] = tz;
  return true;
}

export function dieLabel(tr: Trace, id: number): string {
  const d = tr.dies.find((x) => x.id === id);
  if (!d) return "die " + id;
  return d.label ?? (d.type === "top" ? "Top " : "Bottom ") + d.id;
}

export function ringLabel(tr: Trace, die: number, ringId: number): string {
  const r = tr.ringAt.get(ringKey(die, ringId));
  if (!r) return "ring " + ringId;
  const bottom = tr.dieType.get(die) === "bottom";
  const parts = [bottom ? (r.horizontal ? "H ring " : "V ring ") + r.id : "ring " + r.id];
  if (r.plane) parts.push("plane " + r.plane);
  if (r.tier) parts.push(r.tier);
  return parts.join(" · ");
}

export function flitPosition(tr: Trace, seg: number, tick: number, out: number[]): boolean {
  const geo = tr.ringGeo[tr.die[seg]]?.[tr.ring[seg]];
  if (!geo) return false;
  const ring = geo.ring;
  const span = Math.max(1, tr.t1[seg] - tr.t0[seg]);
  const u = Math.min(1, Math.max(0, (tick - tr.t0[seg]) / span));
  const hops = tr.hops[seg];
  const cwDir = tr.dir[seg] !== 0;
  const next = cwDir ? ring.cw : ring.cc;
  let cs = tr.cs0[seg];
  const steps = hops * u;
  const whole = Math.min(hops, Math.floor(steps));
  const frac = hops === 0 ? 0 : Math.min(1, steps - whole);
  for (let k = 0; k < whole; k++) {
    const n = next[cs];
    if (n === undefined) break;
    cs = n;
  }
  const nxt = next[cs];
  if (nxt === undefined) {
    const p = ring.cs[cs];
    if (!p) return false;
    out[0] = p[0];
    out[1] = p[1] + geo.pitch * 0.22;
    out[2] = p[2];
    return true;
  }
  // CW: hop cs -> cw[cs]. CC: hop cs -> cc[cs] is the reverse of the CW hop cc[cs] -> cs.
  const ok = cwDir ? sampleHop(geo, cs, frac * geo.len[cs]) : sampleHop(geo, nxt, (1 - frac) * geo.len[nxt]);
  if (!ok) return false;
  const lane = (cwDir ? 0.12 : -0.12) * geo.pitch; // ±0.12·pitch (ribbon half-width is 0.07·pitch)
  out[0] = hopOut[0] - hopOut[4] * lane;
  out[1] = hopOut[1] + geo.pitch * 0.22 + Math.sin(frac * Math.PI) * geo.pitch * 0.04;
  out[2] = hopOut[2] + hopOut[3] * lane;
  return true;
}

export function tsvPosition(tr: Trace, i: number, tick: number, out: number[]): boolean {
  const span = Math.max(1, tr.tsvT1[i] - tr.tsvT0[i]);
  const u = Math.min(1, Math.max(0, (tick - tr.tsvT0[i]) / span));
  const a = tr.tsvA[i];
  const b = tr.tsvB[i];
  out[0] = a[0] + (b[0] - a[0]) * u;
  out[1] = a[1] + (b[1] - a[1]) * u + Math.sin(u * Math.PI) * Math.abs(b[1] - a[1]) * 0.12;
  out[2] = a[2] + (b[2] - a[2]) * u;
  return true;
}
