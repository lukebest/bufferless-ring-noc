import { useSim } from "../store";
import { dieLabel, ringLabel } from "../trace";

export function InfoPanel() {
  const trace = useSim((s) => s.trace);
  const hover = useSim((s) => s.hover);
  const focusDie = useSim((s) => s.focusDie);
  if (!trace) return null;
  let title = "DV200";
  let body = "Click a die, a station, or a flit. Hover tokens for the transaction.";
  if (hover?.kind === "device" && hover.device !== undefined) {
    const d = trace.devices[hover.device];
    if (d) {
      title = d.label ?? d.role.toUpperCase();
      body = `${dieLabel(trace, d.die)} · port 0x${d.port.toString(16)}`;
    }
  } else if (hover?.kind === "station" && hover.station !== undefined) {
    const st = trace.stations[hover.station];
    if (st) {
      title = `CS ${st.cs}`;
      body = `${dieLabel(trace, st.die)} · ${ringLabel(trace, st.die, st.ring)}`;
    }
  } else if (focusDie != null) {
    const die = trace.dies.find((d) => d.id === focusDie);
    title = die ? dieLabel(trace, die.id) : `die ${focusDie}`;
    const n = die?.rings.length ?? 0;
    body = `${n} rings`;
  }
  return (
    <div className="infopanel">
      <h3>{title}</h3>
      <div className="dim">{body}</div>
      <div className="dim">
        {trace.meta.pattern} {trace.meta.op}
        {trace.meta.hotspot ? ` · hotspot ${trace.meta.hotspot}` : ""} · flow {trace.meta.flow} · stride {trace.meta.txnStride}
        <br />
        accepted {trace.meta.accepted.toLocaleString()} · done {trace.meta.done.toLocaleString()}
        {trace.meta.truncated ? " · trace truncated" : ""}
      </div>
    </div>
  );
}
