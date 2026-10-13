import { Html } from "@react-three/drei";
import { useSim } from "../store";

/** Reserved-CS tags on the top dies (RBIST / MN / DISP), toggled with the "Labels" layer. */
export function Tags() {
  const tags = useSim((s) => s.trace?.tags);
  const dieType = useSim((s) => s.trace?.dieType);
  const showLabels = useSim((s) => s.showLabels);
  const showTop = useSim((s) => s.showTop);
  const showBottom = useSim((s) => s.showBottom);
  if (!showLabels || !tags?.length) return null;
  return (
    <group>
      {tags.map((t, i) => {
        const kind = dieType?.get(t.die);
        if (kind === "top" && !showTop) return null;
        if (kind === "bottom" && !showBottom) return null;
        return (
          <Html
            key={i}
            position={[t.pos[0], t.pos[1] + 0.3, t.pos[2]]}
            center
            distanceFactor={60}
            zIndexRange={[1, 0]}
            style={{ pointerEvents: "none" }}
          >
            <div className="tag-label">{t.text}</div>
          </Html>
        );
      })}
    </group>
  );
}
