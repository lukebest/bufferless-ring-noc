import { useMemo } from "react";
import * as THREE from "three";
import { useSim } from "../store";

export function Tsv() {
  const links = useSim((s) => s.trace?.links);
  const showTop = useSim((s) => s.showTop);
  const showBottom = useSim((s) => s.showBottom);
  const geo = useMemo(() => {
    const pts: number[] = [];
    if (showTop && showBottom) {
      for (const link of links ?? []) {
        pts.push(link.a[0], link.a[1], link.a[2], link.b[0], link.b[1], link.b[2]);
      }
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(pts, 3));
    return g;
  }, [links, showTop, showBottom]);
  return (
    <lineSegments geometry={geo} frustumCulled={false}>
      <lineBasicMaterial color={"#e0b93a"} transparent opacity={0.4} depthWrite={false} />
    </lineSegments>
  );
}
