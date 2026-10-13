import type { ReactNode } from "react";
import {
  BOTTOM_RING_COLORS,
  CONNECT_COLOR,
  ROLE_COLOR,
  TOP_RING_COLORS,
  brightenCss,
} from "../palette";
import { CHANNELS } from "../trace";

function Icon({ shape, color }: { shape: string; color: string }) {
  let body: ReactNode;
  switch (shape) {
    case "box":
      body = <rect x="1.5" y="3" width="11" height="8" rx="2" />;
      break;
    case "cyl":
      body = <circle cx="7" cy="7" r="5.5" />;
      break;
    case "oct":
      body = <polygon points="7,0.8 13.2,7 7,13.2 0.8,7" />;
      break;
    case "tri":
      body = <polygon points="7,1 13,12.5 1,12.5" />;
      break;
    case "hex":
      body = <polygon points="3.6,1.6 10.4,1.6 13.4,7 10.4,12.4 3.6,12.4 0.6,7" />;
      break;
    default: {
      const pts: string[] = [];
      for (let i = 0; i < 10; i++) {
        const r = i % 2 === 0 ? 6.6 : 2.8;
        const a = -Math.PI / 2 + (i * Math.PI) / 5;
        pts.push(`${(7 + Math.cos(a) * r).toFixed(2)},${(7.4 + Math.sin(a) * r).toFixed(2)}`);
      }
      body = <polygon points={pts.join(" ")} />;
    }
  }
  return (
    <svg className="icon" width="14" height="14" viewBox="0 0 14 14" fill={color}>
      {body}
    </svg>
  );
}

const DEVICES: [string, string, string][] = [
  ["aic", "box", "AIC"],
  ["coc", "cyl", "COC"],
  ["ha", "cyl", "HA"],
  ["dio", "oct", "3DIO"],
  ["d2d", "tri", "D2D_SLLC"],
  ["d2u", "hex", "D2U_SLLC"],
  ["stars", "star", "STARS"],
];

const RINGS_BOTTOM: [string, string][] = [
  [BOTTOM_RING_COLORS.aH, "A·H"],
  [BOTTOM_RING_COLORS.aV, "A·V"],
  [BOTTOM_RING_COLORS.bH, "B·H"],
  [BOTTOM_RING_COLORS.bV, "B·V"],
];

export function Legend() {
  return (
    <div className="legend">
      <div className="row">
        <b>flits</b>
        {CHANNELS.map((c) => (
          <span key={c.name}><i className="swatch" style={{ background: c.color }} />{c.name}</span>
        ))}
        <span><i className="swatch" style={{ background: "#ff2244" }} />i-tag / loop</span>
      </div>
      <div className="row">
        <b>bottom rings</b>
        {RINGS_BOTTOM.map(([color, name]) => (
          <span key={name}><i className="ln" style={{ background: brightenCss(color) }} />{name}</span>
        ))}
      </div>
      <div className="row">
        <b>top rings</b>
        <span><i className="ln thick" style={{ background: brightenCss(TOP_RING_COLORS.ring0) }} />ring0 outer</span>
        <span><i className="ln" style={{ background: brightenCss(TOP_RING_COLORS.ring1) }} />ring1 inner</span>
      </div>
      <div className="row">
        <b>devices</b>
        {DEVICES.map(([role, shape, name]) => (
          <span key={name}><Icon shape={shape} color={brightenCss(ROLE_COLOR[role])} />{name}</span>
        ))}
      </div>
      <div className="row">
        <b>RBRG</b>
        <span><i className="swatch sq" style={{ background: CONNECT_COLOR.cc }} />cc</span>
        <span><i className="swatch sq" style={{ background: CONNECT_COLOR.cw }} />cw</span>
      </div>
    </div>
  );
}
