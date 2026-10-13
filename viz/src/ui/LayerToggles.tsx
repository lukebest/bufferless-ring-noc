import { useSim, type HeatMode } from "../store";
import { CHANNELS } from "../trace";

const HEATS: HeatMode[] = ["occ", "fail", "ni", "tag", "off"];

export function LayerToggles() {
  const channels = useSim((s) => s.channels);
  const showTop = useSim((s) => s.showTop);
  const showBottom = useSim((s) => s.showBottom);
  const showConnects = useSim((s) => s.showConnects);
  const showLabels = useSim((s) => s.showLabels);
  const view = useSim((s) => s.view.kind);
  const heat = useSim((s) => s.heat);
  const follow = useSim((s) => s.follow);
  return (
    <div className="layers">
      {CHANNELS.map((c) => (
        <button key={c.id} className={channels[c.id] ? "on" : ""} onClick={() => useSim.getState().toggleChannel(c.id)}>
          {c.name}
        </button>
      ))}
      <button className={showTop ? "on" : ""} onClick={() => useSim.getState().toggleTop()}>Top</button>
      <button className={showBottom ? "on" : ""} onClick={() => useSim.getState().toggleBottom()}>Bottom</button>
      <button className={showConnects ? "on" : ""} onClick={() => useSim.getState().toggleConnects()}>RBRG</button>
      <button className={showLabels ? "on" : ""} onClick={() => useSim.getState().toggleLabels()}>Labels</button>
      <button
        title="T: toggle top-down (drawing orientation) / oblique view"
        onClick={() => useSim.getState().requestView(view === "top" ? "home" : "top")}
      >
        {view === "top" ? "Oblique (T)" : "Top-down (T)"}
      </button>
      <button className={follow ? "on" : ""} onClick={() => useSim.getState().toggleFollow()}>Follow</button>
      <select value={heat} onChange={(e) => useSim.getState().setHeat(e.target.value as HeatMode)}>
        {HEATS.map((h) => (
          <option key={h} value={h}>heat {h}</option>
        ))}
      </select>
    </div>
  );
}
