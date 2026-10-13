import { useLayoutEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import { CONNECT_COLOR } from "../palette";
import { useSim } from "../store";

/** RBRG ConnectPoint markers at ring crossings: cc = dark cell, cw = light cell. */
export function Connects() {
  const connects = useSim((s) => s.trace?.connects);
  const pitch = useSim((s) => s.trace?.layout.csPitch ?? 1.4);
  const show = useSim((s) => s.showConnects);
  const showBottom = useSim((s) => s.showBottom);
  const dieType = useSim((s) => s.trace?.dieType);
  const ref = useRef<THREE.InstancedMesh>(null);
  const dummy = useMemo(() => new THREE.Object3D(), []);
  const list = useMemo(
    () => (connects ?? []).filter((c) => dieType?.get(c.die) !== "top"),
    [connects, dieType],
  );
  useLayoutEffect(() => {
    const mesh = ref.current;
    if (!mesh) return;
    const cc = new THREE.Color(CONNECT_COLOR.cc);
    const cw = new THREE.Color(CONNECT_COLOR.cw);
    list.forEach((c, i) => {
      dummy.position.set(c.pos[0], c.pos[1] + 0.05 * pitch, c.pos[2]);
      dummy.scale.set(0.45 * pitch, 0.1 * pitch, 0.3 * pitch);
      dummy.updateMatrix();
      mesh.setMatrixAt(i, dummy.matrix);
      mesh.setColorAt(i, c.cfg === "cc" ? cc : cw);
    });
    mesh.count = list.length;
    mesh.instanceMatrix.needsUpdate = true;
    if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
  }, [list, pitch, dummy, show, showBottom]);
  if (!show || !showBottom || !list.length) return null;
  return (
    <instancedMesh key={list.length} ref={ref} args={[undefined, undefined, list.length]} frustumCulled={false}>
      <boxGeometry args={[1, 1, 1]} />
      <meshStandardMaterial roughness={0.5} metalness={0.1} emissive={"#222a38"} />
    </instancedMesh>
  );
}
