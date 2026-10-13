import { useLayoutEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import { ROLE_COLOR, ROLE_SHAPE, brightenCss } from "../palette";
import { useSim } from "../store";
import type { DeviceShape } from "../trace";

/** Unit-sized (extents of 1 on every axis) geometry per drawing shape. */
function makeGeometry(shape: DeviceShape): THREE.BufferGeometry {
  switch (shape) {
    case "cyl":
      return new THREE.CylinderGeometry(0.5, 0.5, 1, 24);
    case "oct":
      return new THREE.OctahedronGeometry(0.5);
    case "tri": {
      const g = new THREE.CylinderGeometry(0.5, 0.5, 1, 3);
      g.rotateY(Math.PI); // apex toward -Z, i.e. up the page like the drawing
      return g;
    }
    case "hex": {
      const g = new THREE.CylinderGeometry(0.5, 0.5, 1, 6);
      g.rotateY(Math.PI / 6);
      return g;
    }
    case "star": {
      const shapeObj = new THREE.Shape();
      for (let i = 0; i < 10; i++) {
        const r = i % 2 === 0 ? 0.5 : 0.21;
        const a = Math.PI / 2 + (i * Math.PI) / 5;
        const x = Math.cos(a) * r;
        const y = Math.sin(a) * r;
        if (i === 0) shapeObj.moveTo(x, y);
        else shapeObj.lineTo(x, y);
      }
      shapeObj.closePath();
      const g = new THREE.ExtrudeGeometry(shapeObj, { depth: 1, bevelEnabled: false });
      g.translate(0, 0, -0.5);
      g.rotateX(-Math.PI / 2); // extrusion -> +Y, shape apex -> -Z
      return g;
    }
    default:
      return new THREE.BoxGeometry(1, 1, 1);
  }
}

export function Devices() {
  const devices = useSim((s) => s.trace?.devices);
  const showTop = useSim((s) => s.showTop);
  const showBottom = useSim((s) => s.showBottom);
  const dieType = useSim((s) => s.trace?.dieType);
  const groups = useMemo(() => {
    const out = new Map<string, { role: string; shape: DeviceShape; idx: number[] }>();
    (devices ?? []).forEach((dev, i) => {
      const kind = dieType?.get(dev.die);
      if (kind === "top" && !showTop) return;
      if (kind === "bottom" && !showBottom) return;
      const role = ROLE_COLOR[dev.role] ? dev.role : "other";
      const shape = dev.shape ?? ROLE_SHAPE[role] ?? "box";
      const key = role + "|" + shape;
      let g = out.get(key);
      if (!g) {
        g = { role, shape, idx: [] };
        out.set(key, g);
      }
      g.idx.push(i);
    });
    return [...out.entries()];
  }, [devices, dieType, showTop, showBottom]);
  return (
    <group>
      {groups.map(([key, g]) => (
        <ShapeMesh key={key + ":" + g.idx.length} role={g.role} shape={g.shape} indices={g.idx} />
      ))}
    </group>
  );
}

function ShapeMesh({ role, shape, indices }: { role: string; shape: DeviceShape; indices: number[] }) {
  const ref = useRef<THREE.InstancedMesh>(null);
  const devices = useSim((s) => s.trace?.devices);
  const dummy = useMemo(() => new THREE.Object3D(), []);
  const geometry = useMemo(() => makeGeometry(shape), [shape]);
  const color = useMemo(() => brightenCss(ROLE_COLOR[role] ?? ROLE_COLOR.other), [role]);
  useLayoutEffect(() => {
    const mesh = ref.current;
    if (!mesh || !devices) return;
    indices.forEach((di, i) => {
      const d = devices[di];
      dummy.position.set(d.pos[0], d.pos[1], d.pos[2]);
      dummy.scale.set(d.size[0], d.size[1], d.size[2]);
      dummy.rotation.set(0, 0, 0);
      dummy.updateMatrix();
      mesh.setMatrixAt(i, dummy.matrix);
    });
    mesh.count = indices.length;
    mesh.instanceMatrix.needsUpdate = true;
    mesh.computeBoundingSphere();
  }, [devices, indices, dummy]);
  if (!indices.length) return null;
  return (
    <instancedMesh
      ref={ref}
      args={[geometry, undefined, Math.max(1, indices.length)]}
      frustumCulled={false}
      onClick={(e) => {
        e.stopPropagation();
        const id = e.instanceId;
        if (id === undefined) return;
        const di = indices[id];
        const dev = useSim.getState().trace?.devices[di];
        if (!dev) return;
        useSim.getState().setHover({ kind: "device", device: di });
        useSim.getState().focusOn(dev.die, dev.pos);
      }}
      onPointerMove={(e) => {
        const id = e.instanceId;
        if (id === undefined) return;
        useSim.getState().setHover({ kind: "device", device: indices[id] });
      }}
      onPointerOut={() => {
        if (useSim.getState().hover?.kind === "device") useSim.getState().setHover(null);
      }}
    >
      <meshStandardMaterial color={color} emissive={color} emissiveIntensity={0.28} roughness={0.45} metalness={0.15} />
    </instancedMesh>
  );
}
