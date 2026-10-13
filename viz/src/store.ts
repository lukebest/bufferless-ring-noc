import { create } from "zustand";
import { loadTrace, type Trace } from "./trace";

export type HeatMode = "occ" | "fail" | "ni" | "tag" | "off";

export interface Hover {
  kind: "flit" | "tsv" | "station" | "device";
  seg?: number;
  tsv?: number;
  station?: number;
  device?: number;
}

interface SimState {
  trace: Trace | null;
  demos: { id: string; label: string }[];
  demo: string;
  loading: boolean;
  boot: string;
  t: number;
  playing: boolean;
  speed: number;
  selectedTxn: number | null;
  hover: Hover | null;
  focusDie: number | null;
  focusAt: number[] | null;
  follow: boolean;
  showTop: boolean;
  showBottom: boolean;
  showConnects: boolean;
  showLabels: boolean;
  view: { kind: "home" | "top"; n: number };
  channels: boolean[];
  heat: HeatMode;
  setTrace: (trace: Trace) => void;
  setDemos: (demos: { id: string; label: string }[]) => void;
  setBoot: (boot: string) => void;
  setT: (t: number) => void;
  play: () => void;
  pause: () => void;
  toggle: () => void;
  setSpeed: (speed: number) => void;
  step: (dir: number) => void;
  selectTxn: (id: number | null) => void;
  setHover: (hover: Hover | null) => void;
  focusOn: (die: number, at: number[]) => void;
  toggleFollow: () => void;
  toggleChannel: (ch: number) => void;
  toggleTop: () => void;
  toggleBottom: () => void;
  toggleConnects: () => void;
  toggleLabels: () => void;
  requestView: (kind: "home" | "top") => void;
  setHeat: (heat: HeatMode) => void;
  switchDemo: (id: string) => Promise<void>;
}

function clampTick(trace: Trace | null, t: number): number {
  if (!trace) return 0;
  return Math.max(0, Math.min(trace.meta.ticks, t));
}

export const useSim = create<SimState>((set, get) => ({
  trace: null,
  demos: [],
  demo: "",
  loading: false,
  boot: "loading trace …",
  t: 0,
  playing: false,
  speed: 200,
  selectedTxn: null,
  hover: null,
  focusDie: null,
  focusAt: null,
  follow: false,
  showTop: true,
  showBottom: true,
  showConnects: true,
  showLabels: true,
  view: { kind: "home", n: 0 },
  channels: [true, true, true, true],
  heat: "occ",
  setTrace: (trace) => set({ trace, t: trace.meta.window[0] || 0, playing: true, boot: "" }),
  setDemos: (demos) => set({ demos }),
  setBoot: (boot) => set({ boot }),
  setT: (t) => set({ t: clampTick(get().trace, t) }),
  play: () => set({ playing: true }),
  pause: () => set({ playing: false }),
  toggle: () => set({ playing: !get().playing }),
  setSpeed: (speed) => set({ speed }),
  step: (dir) => {
    const trace = get().trace;
    if (!trace) return;
    const ticks = Math.max(1, Math.round(trace.meta.topPeriodNs / trace.meta.tickNs));
    set({ t: clampTick(trace, Math.floor(get().t) + dir * ticks), playing: false });
  },
  selectTxn: (id) => set({ selectedTxn: id, follow: id != null }),
  setHover: (hover) => set({ hover }),
  focusOn: (die, at) => set({ focusDie: die, focusAt: at }),
  toggleFollow: () => set({ follow: !get().follow }),
  toggleChannel: (ch) => {
    const channels = get().channels.slice();
    channels[ch] = !channels[ch];
    set({ channels });
  },
  toggleTop: () => set({ showTop: !get().showTop }),
  toggleBottom: () => set({ showBottom: !get().showBottom }),
  toggleConnects: () => set({ showConnects: !get().showConnects }),
  toggleLabels: () => set({ showLabels: !get().showLabels }),
  requestView: (kind) => set({ view: { kind, n: get().view.n + 1 }, focusAt: null, follow: false }),
  setHeat: (heat) => set({ heat }),
  switchDemo: async (id) => {
    if (get().loading || get().demo === id) return;
    const url = new URL(location.href);
    url.searchParams.set("demo", id);
    history.pushState(null, "", url);
    set({ demo: id, loading: true, playing: false });
    try {
      const trace = await loadTrace("/traces/" + id + ".json");
      set({ trace, t: trace.meta.window[0] || 0, loading: false, playing: true, selectedTxn: null, hover: null });
    } catch (err) {
      set({ loading: false, boot: "failed to load " + id + " — " + (err instanceof Error ? err.message : String(err)) });
    }
  },
}));

export const liveFocus = { x: 0, y: 0, z: 0, ok: false };
