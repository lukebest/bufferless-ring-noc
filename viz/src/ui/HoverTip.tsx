import { useSim } from "../store";
import { CHANNELS, dieLabel, flagText, ringLabel } from "../trace";

export function HoverTip() {
  const hover = useSim((s) => s.hover);
  const trace = useSim((s) => s.trace);
  if (!hover || !trace) return null;
  if (hover.kind === "flit" && hover.seg !== undefined) {
    const s = hover.seg;
    const flags = flagText(trace.flags[s]);
    return (
      <div className="hovertip">
        <b>txn {trace.txn[s]}</b> {CHANNELS[trace.ch[s]]?.name ?? "flit"}
        <div className="sub">
          die {trace.die[s]} ring {trace.ring[s]} {trace.dir[s] ? "CW" : "CC"} ·
          CS {trace.cs0[s]} +{trace.hops[s]} hops
          {flags ? " · " + flags : ""}
        </div>
      </div>
    );
  }
  if (hover.kind === "station" && hover.station !== undefined) {
    const st = trace.stations[hover.station];
    if (!st) return null;
    const b = Math.max(0, Math.min(trace.heatBuckets - 1, Math.floor(useSim.getState().t / Math.max(1, trace.bucketTicks))));
    const at = b * trace.heatStations + hover.station;
    return (
      <div className="hovertip">
        <b>CS {st.cs}</b> {dieLabel(trace, st.die)} · {ringLabel(trace, st.die, st.ring)}
        <div className="sub">
          occ {trace.heatOcc[at]} · inject-fail {trace.heatFail[at]} · NI {trace.heatNi[at]}
          {trace.heatTag[at] & 1 ? " · i-tag" : ""}
          {trace.heatTag[at] & 2 ? " · e-tag" : ""}
        </div>
      </div>
    );
  }
  if (hover.kind === "device" && hover.device !== undefined) {
    const d = trace.devices[hover.device];
    if (!d) return null;
    return (
      <div className="hovertip">
        <b>{d.label ?? d.role.toUpperCase()}</b>
        <div className="sub">
          {dieLabel(trace, d.die)} · port 0x{d.port.toString(16)}
          {d.attach?.length ? " · " + d.attach.map((a) => `r${a[0]}:cs${a[1]}`).join(" ") : ""}
        </div>
      </div>
    );
  }
  return null;
}
