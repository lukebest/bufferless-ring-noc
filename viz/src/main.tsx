import { StrictMode, useEffect } from "react";
import { createRoot } from "react-dom/client";
import { Scene } from "./scene/Scene";
import { useSim } from "./store";
import { loadTrace } from "./trace";
import { HoverTip } from "./ui/HoverTip";
import { InfoPanel } from "./ui/InfoPanel";
import { LayerToggles } from "./ui/LayerToggles";
import { Legend } from "./ui/Legend";
import { Timeline } from "./ui/Timeline";
import { TxnPanel } from "./ui/TxnPanel";
import "./styles.css";

function Hud() {
  const trace = useSim((s) => s.trace);
  const demos = useSim((s) => s.demos);
  const demo = useSim((s) => s.demo);
  if (!trace) return null;
  return (
    <>
      <div className="title">
        <h1>NoC <span>SimCity</span></h1>
        <p>
          DV200 · {trace.meta.topDies} top + bottom · {trace.meta.pattern} {trace.meta.op}
          {trace.meta.hotspot ? ` · hotspot ${trace.meta.hotspot}` : ""} ·{" "}
          {trace.meta.timeNs.toFixed(0)} ns
        </p>
        <select className="demopick" value={demo} onChange={(e) => void useSim.getState().switchDemo(e.target.value)}>
          {demos.map((d) => (
            <option key={d.id} value={d.id}>{d.label}</option>
          ))}
          {!demos.some((d) => d.id === demo) && demo ? <option value={demo}>{demo}</option> : null}
        </select>
      </div>
      <Legend />
      <LayerToggles />
      <HoverTip />
      <InfoPanel />
      <TxnPanel />
      <Timeline />
      <div className="hint">drag orbit · wheel zoom · WASD/QE fly · space play · arrows step a cycle · click a flit to follow · T top-down / oblique · H home</div>
    </>
  );
}

function App() {
  const trace = useSim((s) => s.trace);
  const boot = useSim((s) => s.boot);
  const loading = useSim((s) => s.loading);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLSelectElement) return;
      const s = useSim.getState();
      if (e.code === "Space") {
        e.preventDefault();
        s.toggle();
      } else if (e.code === "ArrowRight") s.step(1);
      else if (e.code === "ArrowLeft") s.step(-1);
      else if (e.code === "KeyF") s.toggleFollow();
      else if (e.code === "KeyT" && !e.ctrlKey && !e.metaKey) s.requestView(s.view.kind === "top" ? "home" : "top");
      else if (e.code === "KeyH" && !e.ctrlKey && !e.metaKey) s.requestView("home");
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    const params = new URLSearchParams(location.search);
    const demo = params.get("demo");
    const direct = params.get("trace");
    void (async () => {
      let demos: { id: string; label: string }[] = [];
      try {
        const res = await fetch("/traces/index.json");
        if (res.ok) demos = ((await res.json()).demos ?? []) as { id: string; label: string }[];
      } catch {
        demos = [];
      }
      useSim.getState().setDemos(demos);
      const id = demo || demos[0]?.id || "";
      const url = direct || (id ? "/traces/" + id + ".json" : "");
      if (!url) {
        useSim.getState().setBoot(
          "No trace yet.\npython3 viz/scripts/make_demos.py --only small_2top\nthen reload.",
        );
        return;
      }
      useSim.getState().setBoot("loading " + url + " …");
      try {
        const loaded = await loadTrace(url);
        useSim.setState({ demo: id || loaded.meta.name });
        useSim.getState().setTrace(loaded);
      } catch (err) {
        useSim.getState().setBoot(
          "failed to load " + url + "\n" + (err instanceof Error ? err.message : String(err)) +
          "\n\npython3 viz/scripts/make_demos.py --only small_2top",
        );
      }
    })();
  }, []);

  return (
    <div className="app">
      <Scene />
      {trace ? <Hud /> : (
        <div className="boot">
          <h1>NoC <span>SimCity</span></h1>
          <pre>{boot}</pre>
        </div>
      )}
      {loading ? <div className="boot loading"><h1>NoC <span>SimCity</span></h1><pre>loading workload …</pre></div> : null}
    </div>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
