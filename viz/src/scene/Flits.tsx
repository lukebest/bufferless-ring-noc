import { useMemo, useRef } from "react";
import { useFrame } from "@react-three/fiber";
import * as THREE from "three";
import { liveFocus, useSim } from "../store";
import { CHANNELS, flitPosition, segmentsAt, tsvPosition, type Trace } from "../trace";

const CAP = 20000;

function dieVisible(tr: Trace, die: number, top: boolean, bottom: boolean): boolean {
  const kind = tr.dieType.get(die);
  if (kind === "top") return top;
  if (kind === "bottom") return bottom;
  return true;
}

export function Flits() {
  const refs = useRef<(THREE.InstancedMesh | null)[]>([]);
  const tsvRef = useRef<THREE.InstancedMesh>(null);
  const trail = useMemo(
    () => new THREE.Line(new THREE.BufferGeometry(), new THREE.LineBasicMaterial({ color: "#ffffff" })),
    [],
  );
  const dummy = useMemo(() => new THREE.Object3D(), []);
  const color = useMemo(() => new THREE.Color(), []);
  const colors = useMemo(() => CHANNELS.map((c) => new THREE.Color(c.color)), []);
  const red = useMemo(() => new THREE.Color("#ff2244"), []);
  const gold = useMemo(() => new THREE.Color("#ffe082"), []);
  const ids = useRef<number[][]>([[], [], [], []]);

  useFrame(() => {
    const st = useSim.getState();
    const tr = st.trace;
    if (!tr) return;
    const tick = st.t;
    const active = segmentsAt(tr, tick);
    for (const row of ids.current) row.length = 0;
    const pos = [0, 0, 0];
    let focusHit = false;
    for (let k = 0; k < active.length; k++) {
      const s = active[k];
      const ch = tr.ch[s];
      if (!st.channels[ch]) continue;
      if (!dieVisible(tr, tr.die[s], st.showTop, st.showBottom)) continue;
      const row = ids.current[ch];
      if (!row || row.length >= CAP) continue;
      if (st.selectedTxn != null && tr.txn[s] !== st.selectedTxn && row.length > CAP - 64) continue;
      row.push(s);
    }
    for (let ch = 0; ch < 4; ch++) {
      const mesh = refs.current[ch];
      if (!mesh) continue;
      const row = ids.current[ch];
      for (let i = 0; i < row.length; i++) {
        const s = row[i];
        if (!flitPosition(tr, s, tick, pos)) continue;
        const picked = st.selectedTxn != null && tr.txn[s] === st.selectedTxn;
        const hot = (tr.flags[s] & 17) !== 0;
        const radius = 0.3 * (tr.diePitch[tr.die[s]] ?? tr.layout.csPitch);
        const scale = radius * (picked ? 1.7 : hot ? 1.25 : 0.95);
        dummy.position.set(pos[0], pos[1], pos[2]);
        dummy.scale.setScalar(scale);
        dummy.rotation.set(0, 0, 0);
        dummy.updateMatrix();
        mesh.setMatrixAt(i, dummy.matrix);
        color.copy(hot ? red : colors[ch]);
        if (picked) color.multiplyScalar(1.8);
        mesh.setColorAt(i, color);
        if (picked && st.follow) {
          liveFocus.x = pos[0];
          liveFocus.y = pos[1];
          liveFocus.z = pos[2];
          focusHit = true;
        }
      }
      mesh.count = row.length;
      mesh.instanceMatrix.needsUpdate = true;
      if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
    }
    const tsv = tsvRef.current;
    if (tsv) {
      let n = 0;
      if (st.showTop && st.showBottom) {
        for (let i = 0; i < tr.nTsv && n < CAP; i++) {
          if (tr.tsvT0[i] > tick || tr.tsvT1[i] < tick) continue;
          if (!st.channels[tr.tsvCh[i]]) continue;
          if (st.selectedTxn != null && tr.tsvTxn[i] !== st.selectedTxn && n > CAP - 32) continue;
          tsvPosition(tr, i, tick, pos);
          const picked = st.selectedTxn != null && tr.tsvTxn[i] === st.selectedTxn;
          dummy.position.set(pos[0], pos[1], pos[2]);
          const pitch = tr.layout.csPitch;
          dummy.scale.setScalar(0.3 * pitch * (picked ? 1.5 : 0.9));
          dummy.rotation.set(0, 0, 0);
          dummy.updateMatrix();
          tsv.setMatrixAt(n, dummy.matrix);
          color.copy(gold);
          if (picked) color.multiplyScalar(1.6);
          tsv.setColorAt(n, color);
          if (picked && st.follow) {
            liveFocus.x = pos[0];
            liveFocus.y = pos[1];
            liveFocus.z = pos[2];
            focusHit = true;
          }
          n++;
        }
      }
      tsv.count = n;
      tsv.instanceMatrix.needsUpdate = true;
      if (tsv.instanceColor) tsv.instanceColor.needsUpdate = true;
    }
    liveFocus.ok = focusHit;
    const line = trail;
    if (st.selectedTxn != null) {
      const pts: THREE.Vector3[] = [];
      for (let ch = 0; ch < 4; ch++) {
        for (const s of ids.current[ch]) {
          if (tr.txn[s] !== st.selectedTxn) continue;
          if (flitPosition(tr, s, tick, pos)) pts.push(new THREE.Vector3(pos[0], pos[1], pos[2]));
        }
      }
      if (pts.length >= 2) {
        line.geometry.dispose();
        line.geometry = new THREE.BufferGeometry().setFromPoints(pts);
        line.visible = true;
      } else {
        line.visible = false;
      }
    } else {
      line.visible = false;
    }
  });

  return (
    <group>
      {CHANNELS.map((c) => (
        <instancedMesh
          key={c.id}
          ref={(m) => { refs.current[c.id] = m; }}
          args={[undefined, undefined, CAP]}
          frustumCulled={false}
          onClick={(e) => {
            e.stopPropagation();
            const id = e.instanceId;
            const s = id === undefined ? undefined : ids.current[c.id]?.[id];
            const tr = useSim.getState().trace;
            if (s === undefined || !tr) return;
            useSim.getState().selectTxn(tr.txn[s]);
          }}
          onPointerMove={(e) => {
            const id = e.instanceId;
            const s = id === undefined ? undefined : ids.current[c.id]?.[id];
            if (s !== undefined) useSim.getState().setHover({ kind: "flit", seg: s });
          }}
          onPointerOut={() => {
            if (useSim.getState().hover?.kind === "flit") useSim.getState().setHover(null);
          }}
        >
          <sphereGeometry args={[1, 10, 8]} />
          <meshBasicMaterial toneMapped={false} />
        </instancedMesh>
      ))}
      <instancedMesh ref={tsvRef} args={[undefined, undefined, CAP]} frustumCulled={false}>
        <sphereGeometry args={[1, 8, 6]} />
        <meshBasicMaterial toneMapped={false} />
      </instancedMesh>
      <primitive object={trail} />
    </group>
  );
}
