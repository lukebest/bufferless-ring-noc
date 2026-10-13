import { Grid } from "@react-three/drei";
import { Canvas, useFrame } from "@react-three/fiber";
import { Bloom, EffectComposer, Vignette } from "@react-three/postprocessing";
import { CameraRig } from "./CameraRig";
import { Connects } from "./Connects";
import { Devices } from "./Devices";
import { Dies } from "./Dies";
import { Flits } from "./Flits";
import { Rings } from "./Rings";
import { Stations } from "./Stations";
import { Tags } from "./Tags";
import { Tsv } from "./Tsv";
import { useSim } from "../store";

function Clock() {
  useFrame((_, dt) => {
    const s = useSim.getState();
    if (!s.playing || !s.trace) return;
    const ticksPerSec = s.speed / s.trace.meta.tickNs;
    let t = s.t + dt * ticksPerSec;
    if (t >= s.trace.meta.ticks) t = s.trace.meta.window[0] || 0;
    s.setT(t);
  });
  return null;
}

export function Scene() {
  return (
    <Canvas
      camera={{ position: [0, 150, 220], fov: 48, near: 0.1, far: 3000 }}
      gl={{ antialias: true }}
      onPointerMissed={() => {
        useSim.getState().setHover(null);
      }}
    >
      <color attach="background" args={["#05060f"]} />
      <fog attach="fog" args={["#05060f", 320, 1100]} />
      <ambientLight intensity={0.6} />
      <directionalLight position={[80, 160, 60]} intensity={0.9} color={"#cfe0ff"} />
      <Grid
        args={[800, 800]}
        cellSize={5}
        cellColor={"#101a33"}
        sectionSize={25}
        sectionColor={"#1d2c52"}
        fadeDistance={520}
        fadeStrength={2}
        position={[0, -0.7, 0]}
      />
      <Dies />
      <Rings />
      <Connects />
      <Stations />
      <Devices />
      <Tsv />
      <Tags />
      <Flits />
      <Clock />
      <CameraRig />
      <EffectComposer>
        <Bloom intensity={0.8} luminanceThreshold={0.35} luminanceSmoothing={0.2} mipmapBlur />
        <Vignette eskil={false} offset={0.2} darkness={0.7} />
      </EffectComposer>
    </Canvas>
  );
}
