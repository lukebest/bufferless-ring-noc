import { OrbitControls } from "@react-three/drei";
import { useFrame, useThree } from "@react-three/fiber";
import { useEffect, useRef, type ElementRef } from "react";
import * as THREE from "three";
import { liveFocus, useSim } from "../store";

export function CameraRig() {
  const controls = useRef<ElementRef<typeof OrbitControls>>(null);
  const keys = useRef(new Set<string>());
  const { camera } = useThree();
  const trace = useSim((s) => s.trace);
  const forward = useMemoVec();
  const right = useMemoVec();
  const move = useMemoVec();

  useEffect(() => {
    const down = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLSelectElement) return;
      keys.current.add(e.code);
    };
    const up = (e: KeyboardEvent) => keys.current.delete(e.code);
    const blur = () => keys.current.clear();
    window.addEventListener("keydown", down);
    window.addEventListener("keyup", up);
    window.addEventListener("blur", blur);
    return () => {
      window.removeEventListener("keydown", down);
      window.removeEventListener("keyup", up);
      window.removeEventListener("blur", blur);
    };
  }, []);

  const view = useSim((s) => s.view);
  const size = useThree((st) => st.size);
  const sizeRef = useRef(size);
  sizeRef.current = size;

  useEffect(() => {
    if (!trace || !controls.current) return;
    const ctl = controls.current;
    const MARGIN = 1.06;
    const st = useSim.getState();
    // corners of every visible die plate (plate = [x0, z0, x1, z1] at plane height y)
    const corners: [number, number, number][] = [];
    for (const d of trace.dies) {
      if (d.type === "top" ? !st.showTop : !st.showBottom) continue;
      if (!d.plate) continue;
      const y = d.y ?? d.origin[1];
      const [x0, z0, x1, z1] = d.plate;
      corners.push([x0, y, z0], [x1, y, z0], [x0, y, z1], [x1, y, z1]);
    }
    if (!corners.length) {
      const b = trace.meta.bounds;
      for (const x of [b.min[0], b.max[0]]) for (const z of [b.min[2], b.max[2]]) {
        corners.push([x, b.min[1] ?? 0, z], [x, b.max[1] ?? 0, z]);
      }
    }
    let minX = Infinity, maxX = -Infinity, minZ = Infinity, maxZ = -Infinity, minY = Infinity, maxY = -Infinity;
    for (const [x, y, z] of corners) {
      minX = Math.min(minX, x); maxX = Math.max(maxX, x);
      minY = Math.min(minY, y); maxY = Math.max(maxY, y);
      minZ = Math.min(minZ, z); maxZ = Math.max(maxZ, z);
    }
    const cx = (minX + maxX) / 2;
    const cz = (minZ + maxZ) / 2;
    const cy = (minY + maxY) / 2;
    const cam = camera as THREE.PerspectiveCamera;
    const tanY = Math.tan((cam.fov * Math.PI) / 360);
    const aspect = Math.max(0.1, sizeRef.current.width / Math.max(1, sizeRef.current.height));
    const tanX = tanY * aspect;
    if (view.kind === "top") {
      // Look straight down; a hair of tilt toward +Z keeps screen-up = -Z (the drawings' orientation).
      // Each plate sits at its own height, so the camera height must clear every corner individually.
      let h = 5;
      for (const [x, y, z] of corners) {
        h = Math.max(h, y - minY + (Math.abs(x - cx) * MARGIN) / tanX, y - minY + (Math.abs(z - cz) * MARGIN) / tanY);
      }
      cam.position.set(cx, minY + h, cz + h * 0.003);
      ctl.target.set(cx, minY, cz);
    } else {
      // Oblique from front-above (+Z side, looking toward -Z): fit every corner in the projected view.
      const el = (32 * Math.PI) / 180;
      const fy = -Math.sin(el), fz = -Math.cos(el); // forward
      const uy = Math.cos(el), uz = -Math.sin(el); // up
      let dist = 5;
      for (const [x, y, z] of corners) {
        const px = x - cx, py = y - cy, pz = z - cz;
        const along = py * fy + pz * fz; // depth offset from the target plane
        const sx = Math.abs(px);
        const sy = Math.abs(py * uy + pz * uz);
        dist = Math.max(dist, (sx * MARGIN) / tanX - along, (sy * MARGIN) / tanY - along);
      }
      cam.position.set(cx, cy + dist * Math.sin(el), cz + dist * Math.cos(el));
      ctl.target.set(cx, cy, cz);
    }
    ctl.update();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [trace, camera, view]);

  useFrame((_, dt) => {
    const ctl = controls.current;
    if (!ctl) return;
    const pressed = keys.current;
    if (pressed.size) {
      const speed = (pressed.has("ShiftLeft") || pressed.has("ShiftRight") ? 160 : 60) * dt;
      camera.getWorldDirection(forward);
      forward.y = 0;
      if (forward.lengthSq() < 1e-6) forward.set(0, 0, -1);
      forward.normalize();
      right.crossVectors(forward, new THREE.Vector3(0, 1, 0)).normalize();
      move.set(0, 0, 0);
      if (pressed.has("KeyW") || pressed.has("ArrowUp")) move.add(forward);
      if (pressed.has("KeyS") || pressed.has("ArrowDown")) move.sub(forward);
      if (pressed.has("KeyA")) move.sub(right);
      if (pressed.has("KeyD")) move.add(right);
      if (pressed.has("KeyE")) move.y += 1;
      if (pressed.has("KeyQ")) move.y -= 1;
      if (move.lengthSq() > 0) {
        move.normalize().multiplyScalar(speed);
        camera.position.add(move);
        ctl.target.add(move);
        ctl.update();
      }
    }
    const focus = useSim.getState().focusAt;
    if (focus && !useSim.getState().follow) {
      ctl.target.lerp(new THREE.Vector3(focus[0], focus[1], focus[2]), 0.08);
      ctl.update();
    }
    if (useSim.getState().follow && liveFocus.ok) {
      ctl.target.lerp(new THREE.Vector3(liveFocus.x, liveFocus.y, liveFocus.z), 0.12);
      ctl.update();
    }
  });

  return (
    <OrbitControls
      ref={controls}
      makeDefault
      enableDamping
      dampingFactor={0.08}
      maxPolarAngle={Math.PI / 2.05}
      minDistance={1}
      maxDistance={700}
    />
  );
}

function useMemoVec(): THREE.Vector3 {
  const ref = useRef<THREE.Vector3 | null>(null);
  if (!ref.current) ref.current = new THREE.Vector3();
  return ref.current;
}
