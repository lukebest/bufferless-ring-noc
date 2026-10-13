import { useMemo, useRef } from "react";
import { useFrame } from "@react-three/fiber";
import * as THREE from "three";
import { useSim, type HeatMode } from "../store";
import type { Trace } from "../trace";

const MAX = 8192;

function sample(tr: Trace, mode: HeatMode, tick: number, station: number): number {
  if (mode === "off" || !tr.heatBuckets) return 0;
  const b = Math.max(0, Math.min(tr.heatBuckets - 1, Math.floor(tick / Math.max(1, tr.bucketTicks))));
  const at = b * tr.heatStations + station;
  if (mode === "occ") return tr.heatOcc[at] / tr.heatMax;
  if (mode === "ni") return tr.heatNi[at] / 32;
  if (mode === "tag") return tr.heatTag[at] ? 1 : 0;
  return Math.min(1, tr.heatFail[at] / 64);
}

export function Stations() {
  const ref = useRef<THREE.InstancedMesh>(null);
  const dummy = useMemo(() => new THREE.Object3D(), []);
  const color = useMemo(() => new THREE.Color(), []);
  const showTop = useSim((s) => s.showTop);
  const showBottom = useSim((s) => s.showBottom);
  const n = useSim((s) => Math.min(MAX, s.trace?.stations.length ?? 0));

  useFrame(() => {
    const mesh = ref.current;
    const tr = useSim.getState().trace;
    if (!mesh || !tr) return;
    const mode = useSim.getState().heat;
    const tick = useSim.getState().t;
    const visibleTop = useSim.getState().showTop;
    const visibleBottom = useSim.getState().showBottom;
    let count = 0;
    const indexOf: number[] = [];
    for (let i = 0; i < tr.stations.length && count < MAX; i++) {
      const st = tr.stations[i];
      const kind = tr.dieType.get(st.die);
      if (kind === "top" && !visibleTop) continue;
      if (kind === "bottom" && !visibleBottom) continue;
      const p = tr.stationPos[i];
      if (!p) continue;
      const hot = sample(tr, mode, tick, i);
      const pitch = tr.layout.csPitch;
      // heat off: small flat square like the drawing's CS marker; heat on: columns that grow with load
      const h = mode === "off" ? pitch * 0.06 : pitch * (0.1 + 2.2 * hot);
      const foot = pitch * (mode === "off" ? 0.32 : 0.4);
      dummy.position.set(p[0], p[1] + h / 2, p[2]);
      dummy.scale.set(foot, h, foot);
      dummy.rotation.set(0, 0, 0);
      dummy.updateMatrix();
      mesh.setMatrixAt(count, dummy.matrix);
      if (mode === "off") color.set("#d8dde6");
      else color.setHSL(0.58 - hot * 0.5, 0.75, 0.18 + hot * 0.42);
      mesh.setColorAt(count, color);
      indexOf.push(i);
      count++;
    }
    mesh.count = count;
    mesh.instanceMatrix.needsUpdate = true;
    if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
    mesh.userData.stations = indexOf;
  });

  if (!n && !showTop && !showBottom) return null;
  return (
    <instancedMesh
      ref={ref}
      args={[undefined, undefined, MAX]}
      frustumCulled={false}
      onClick={(e) => {
        e.stopPropagation();
        const map = ref.current?.userData.stations as number[] | undefined;
        const id = e.instanceId;
        if (map && id !== undefined && map[id] !== undefined) {
          const st = useSim.getState().trace?.stations[map[id]];
          if (st) useSim.getState().focusOn(st.die, useSim.getState().trace!.stationPos[map[id]]);
          useSim.getState().setHover({ kind: "station", station: map[id] });
        }
      }}
      onPointerMove={(e) => {
        const map = ref.current?.userData.stations as number[] | undefined;
        const id = e.instanceId;
        if (map && id !== undefined && map[id] !== undefined) {
          useSim.getState().setHover({ kind: "station", station: map[id] });
        }
      }}
      onPointerOut={() => {
        const h = useSim.getState().hover;
        if (h?.kind === "station") useSim.getState().setHover(null);
      }}
    >
      <boxGeometry args={[1, 1, 1]} />
      <meshStandardMaterial roughness={0.6} metalness={0.05} />
    </instancedMesh>
  );
}
