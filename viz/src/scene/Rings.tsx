import { useMemo } from "react";
import * as THREE from "three";
import { FALLBACK_RING_COLOR, brighten } from "../palette";
import { useSim } from "../store";
import type { Die } from "../trace";

/**
 * Every ring is drawn as a closed ribbon following cs + via, so racetrack
 * arcs show up as real curves. Outer-tier rings are wider / more opaque than
 * inner-tier ones; colours come from the drawings, lerped toward white.
 */
function buildRibbons(
  dies: Die[],
  diePitch: number[],
  visible: (type: "top" | "bottom") => boolean,
  tier: "outer" | "inner",
): THREE.BufferGeometry {
  const pos: number[] = [];
  const col: number[] = [];
  const idx: number[] = [];
  const tmp = new THREE.Color();
  for (const die of dies) {
    if (!visible(die.type)) continue;
    const pitch = diePitch[die.id] || 1.4;
    for (const ring of die.rings) {
      if (!ring.cw.length) continue;
      if ((ring.tier ?? "inner") !== tier) continue;
      tmp.copy(brighten(ring.color ?? FALLBACK_RING_COLOR));
      const half = (tier === "outer" ? 0.07 : 0.05) * pitch;
      const y = 0.035 * pitch;
      const seen = new Uint8Array(ring.cs.length);
      for (let start = 0; start < ring.cs.length; start++) {
        if (seen[start]) continue;
        let cs = start;
        // walk one cycle of the CW successor map
        while (cs !== undefined && !seen[cs]) {
          seen[cs] = 1;
          const a = ring.cs[cs];
          const nxt = ring.cw[cs];
          const b = nxt !== undefined ? ring.cs[nxt] : undefined;
          if (a && b) {
            const pts = [a, ...(ring.via?.[cs] ?? []), b];
            for (let k = 0; k + 1 < pts.length; k++) {
              const p = pts[k];
              const q = pts[k + 1];
              const dx = q[0] - p[0];
              const dz = q[2] - p[2];
              const l = Math.hypot(dx, dz);
              if (l < 1e-6) continue;
              const nx = (-dz / l) * half;
              const nz = (dx / l) * half;
              const base = pos.length / 3;
              pos.push(
                p[0] + nx, p[1] + y, p[2] + nz,
                p[0] - nx, p[1] + y, p[2] - nz,
                q[0] + nx, q[1] + y, q[2] + nz,
                q[0] - nx, q[1] + y, q[2] - nz,
              );
              for (let v = 0; v < 4; v++) col.push(tmp.r, tmp.g, tmp.b);
              idx.push(base, base + 1, base + 2, base + 1, base + 3, base + 2);
            }
          }
          if (nxt === undefined) break;
          cs = nxt;
        }
      }
    }
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
  g.setAttribute("color", new THREE.Float32BufferAttribute(col, 3));
  g.setIndex(idx);
  return g;
}

export function Rings() {
  const dies = useSim((s) => s.trace?.dies);
  const diePitch = useSim((s) => s.trace?.diePitch);
  const showTop = useSim((s) => s.showTop);
  const showBottom = useSim((s) => s.showBottom);
  const { outer, inner } = useMemo(() => {
    const vis = (t: "top" | "bottom") => (t === "top" ? showTop : showBottom);
    return {
      outer: buildRibbons(dies ?? [], diePitch ?? [], vis, "outer"),
      inner: buildRibbons(dies ?? [], diePitch ?? [], vis, "inner"),
    };
  }, [dies, diePitch, showTop, showBottom]);
  return (
    <group>
      <mesh geometry={inner} frustumCulled={false} renderOrder={1}>
        <meshBasicMaterial vertexColors transparent opacity={0.72} side={THREE.DoubleSide} depthWrite={false} toneMapped={false} />
      </mesh>
      <mesh geometry={outer} frustumCulled={false} renderOrder={2}>
        <meshBasicMaterial vertexColors transparent opacity={1} side={THREE.DoubleSide} depthWrite={false} toneMapped={false} />
      </mesh>
    </group>
  );
}
