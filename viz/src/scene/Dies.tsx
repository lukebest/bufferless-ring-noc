import { Html } from "@react-three/drei";
import { useMemo } from "react";
import { useSim } from "../store";
import type { Die } from "../trace";

/** [x0, z0, x1, z1] from die.plate, or padded ring bounds for schema v1 bundles. */
function plateOf(die: Die): [number, number, number, number] | null {
  if (die.plate && die.plate.length >= 4) return [die.plate[0], die.plate[1], die.plate[2], die.plate[3]];
  let x0 = Infinity, x1 = -Infinity, z0 = Infinity, z1 = -Infinity;
  for (const ring of die.rings) {
    for (const p of ring.cs) {
      if (!p[0] && !p[2]) continue;
      x0 = Math.min(x0, p[0]);
      x1 = Math.max(x1, p[0]);
      z0 = Math.min(z0, p[2]);
      z1 = Math.max(z1, p[2]);
    }
  }
  if (!Number.isFinite(x0)) return null;
  const pad = die.type === "top" ? 2.2 : 4;
  return [x0 - pad, z0 - pad, x1 + pad, z1 + pad];
}

export function Dies() {
  const dies = useSim((s) => s.trace?.dies);
  const showTop = useSim((s) => s.showTop);
  const showBottom = useSim((s) => s.showBottom);
  const showLabels = useSim((s) => s.showLabels);
  const plates = useMemo(() => {
    return (dies ?? []).map((die) => ({ die, box: plateOf(die) })).filter((d) => d.box);
  }, [dies]);
  return (
    <group>
      {plates.map(({ die, box }) => {
        if (!box) return null;
        if (die.type === "top" && !showTop) return null;
        if (die.type === "bottom" && !showBottom) return null;
        const [x0, z0, x1, z1] = box;
        const w = x1 - x0;
        const d = z1 - z0;
        const planeY = die.y ?? die.origin[1];
        const thick = die.type === "top" ? 0.25 : 0.35;
        const y = planeY - 0.05 - thick / 2;
        const cx = (x0 + x1) / 2;
        const cz = (z0 + z1) / 2;
        const isTop = die.type === "top";
        const label = die.label ?? (isTop ? "Top " : "Bottom ") + die.id;
        return (
          <group key={die.id}>
            <mesh
              position={[cx, y, cz]}
              onClick={(e) => {
                e.stopPropagation();
                useSim.getState().focusOn(die.id, [cx, planeY + 2, cz]);
              }}
            >
              <boxGeometry args={[w, thick, d]} />
              <meshStandardMaterial
                color={isTop ? "#162a45" : "#3a2b1a"}
                metalness={0.3}
                roughness={0.6}
                transparent
                opacity={isTop ? 0.5 : 0.62}
                depthWrite={false}
              />
            </mesh>
            {showLabels ? (
              <Html
                position={[cx, planeY + 0.5, z0 - (isTop ? 1.5 : 3)]}
                center
                distanceFactor={isTop ? 140 : 200}
                zIndexRange={[1, 0]}
                style={{ pointerEvents: "none" }}
              >
                <div className="die-label">{label}</div>
              </Html>
            ) : null}
          </group>
        );
      })}
    </group>
  );
}
