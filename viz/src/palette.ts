import * as THREE from "three";
import type { DeviceShape } from "./trace";

/** Lerp a drawing colour toward white so it reads on the dark background. */
export function brighten(hex: string, amount = 0.35): THREE.Color {
  const c = new THREE.Color(hex);
  return c.lerp(new THREE.Color("#ffffff"), amount);
}

export function brightenCss(hex: string, amount = 0.35): string {
  return "#" + brighten(hex, amount).getHexString();
}

/** Colours taken from the topology drawings (before brightening). */
export const ROLE_COLOR: Record<string, string> = {
  aic: "#1098ad",
  coc: "#2f9e44",
  ha: "#2e9e4f",
  dio: "#8e44ad",
  d2d: "#d6336c",
  sllc: "#d6336c", // legacy (schema v1) role name
  d2u: "#0b7285",
  stars: "#f2b705",
  other: "#90a4ae",
};

export const ROLE_SHAPE: Record<string, DeviceShape> = {
  aic: "box",
  coc: "cyl",
  ha: "cyl",
  dio: "oct",
  d2d: "tri",
  sllc: "tri",
  d2u: "hex",
  stars: "star",
  other: "box",
};

export const ROLE_NAME: Record<string, string> = {
  aic: "AIC",
  coc: "COC",
  ha: "HA",
  dio: "3DIO",
  d2d: "D2D_SLLC",
  sllc: "D2D_SLLC",
  d2u: "D2U_SLLC",
  stars: "STARS",
  other: "device",
};

export const FALLBACK_RING_COLOR = "#2a5a96";

export const BOTTOM_RING_COLORS = {
  aH: "#17479e",
  aV: "#4aa3e0",
  bH: "#b3430a",
  bV: "#f0a030",
};

export const TOP_RING_COLORS = {
  ring0: "#17479e",
  ring1: "#b3430a",
};

export const CONNECT_COLOR = { cc: "#5a6170", cw: "#dde3ee" };
