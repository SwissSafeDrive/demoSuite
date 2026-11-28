import { expect, test, vi } from "vitest";
import fixture from "../../../../backend/fixtures/passes.json";
import type { ClipPlayback } from "../types";
import { drawVideoOverlay, overlayLabel, vehiclesAtTime, vehicleAtPoint } from "./videoOverlay";

const clip = fixture[0].clip;
const frame = 1203;
const vehicles = fixture
  .filter((pass) => pass.clip.id === "Cba002")
  .flatMap((pass) =>
    pass.geometry.flatMap(([index, box, quad]) =>
      index === frame
        ? [
            {
              passId: pass.passId,
              box: box as ClipPlayback["frames"][number][number]["box"],
              quad: quad as ClipPlayback["frames"][number][number]["quad"],
              boxColor: "#3B82F6",
              quadColor: "#F97316",
              signal: null,
            },
          ]
        : [],
    ),
  );
const playback = { clip, frames: { [frame]: vehicles } };

test("clicking a neighbouring box at the displayed time opens its own Pass", () => {
  const viewport = { width: clip.width / 2, height: clip.height / 2 + 40 };
  const hit = (x: number, y: number) => vehicleAtPoint(playback, 48.12, viewport, clip, x / 2, y / 2 + 20);

  expect(hit(3250, 2000)).toBe("Cba002-068");
  expect(hit(2225, 320)).toBe("Cba002-090");
  expect(vehicleAtPoint(playback, 48.12, viewport, clip, 10, 10)).toBeNull();
});

test("overlay selects the matching boxes and quads only for the displayed frame", () => {
  expect(vehiclesAtTime(playback, 48.12)).toEqual(vehicles);
  expect(vehiclesAtTime(playback, 48.08)).toEqual([]);
});

test.each([
  [39, "SIMULATED SIGNAL"],
  [40, "SIMULATED SIGNAL · Uncertain"],
  [60, "SIMULATED SIGNAL · Candidate"],
])("keeps the tag and any band at %i percent when confidence is hidden", (percent, label) => {
  const signal = { label: "SIMULATED SIGNAL", percent } as const;
  expect(overlayLabel(signal, false)).toBe(label);
  expect(overlayLabel(signal, true)).toBe(`${label} ${percent}%`);
});

function drawOnFakeCanvas(selectedPassId: string) {
  const calls: string[] = [];
  const context = new Proxy(
    { measureText: () => ({ width: 10 }) } as Record<string, unknown>,
    {
      get: (target, name: string) => target[name] ?? (() => void calls.push(name)),
      set: () => true,
    },
  );
  const canvas = { clientWidth: 1000, clientHeight: 600, width: 0, height: 0, getContext: () => context } as unknown as HTMLCanvasElement;
  const video = new Proxy(
    { videoWidth: clip.width, videoHeight: clip.height, readyState: 4 },
    { get: (target, name: string) => { if (name in target) return target[name as keyof typeof target]; throw new Error(`video.${name} read`); } },
  ) as unknown as HTMLVideoElement;
  vi.stubGlobal("window", { devicePixelRatio: 1 });
  drawVideoOverlay(canvas, video, { ...playback, mediaPath: "/unused" }, 48.12, selectedPassId);
  vi.unstubAllGlobals();
  return calls;
}

test("draws tracking boxes and the selected Pass outline without reading any video pixels", () => {
  const calls = drawOnFakeCanvas(vehicles[0].passId);

  expect(calls.filter((call) => call === "strokeRect")).toHaveLength(vehicles.length + 2);
  for (const pixelCall of ["drawImage", "getImageData", "putImageData", "fillRect"]) {
    expect(calls).not.toContain(pixelCall);
  }
});
