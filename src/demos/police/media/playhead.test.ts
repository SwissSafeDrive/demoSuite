import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { loadCropStrip } from "./cropStrip";
import { createPlayhead, followClipTime, followCrop, subscribeSelected } from "./playhead";

const pass = { start: { frame: 100 }, end: { frame: 200 }, fps: 25 };

function fakeScrubber() {
  const attributes: Record<string, string> = {};
  return { value: "", setAttribute: (name: string, value: string) => (attributes[name] = value), attributes };
}

it("moves the scrubber, clip time and its text on every frame without notifying selectors", () => {
  const playhead = createPlayhead();
  const time = { textContent: "" };
  const scrubber = fakeScrubber();
  followClipTime(playhead, pass, { time, scrubber });
  const onStretchChange = vi.fn();
  subscribeSelected(playhead, () => "same", onStretchChange);

  playhead.set(125);
  expect(time.textContent).toBe("Clip time 5.00 s");
  expect(scrubber.value).toBe("125");
  expect(scrubber.attributes["aria-valuetext"]).toBe("5.00 s");

  playhead.set(150);
  expect(time.textContent).toBe("Clip time 6.00 s");
  expect(scrubber.value).toBe("150");
  expect(onStretchChange).not.toHaveBeenCalled();
});

it("shows the Pass start while no frame is displayed, and clamps the scrubber to the Pass", () => {
  const playhead = createPlayhead();
  const time = { textContent: "" };
  const scrubber = fakeScrubber();
  followClipTime(playhead, pass, { time, scrubber });

  expect(time.textContent).toBe("Clip time 4.00 s");
  expect(scrubber.value).toBe("100");

  playhead.set(250);
  expect(scrubber.value).toBe("200");
  playhead.set(null);
  expect(scrubber.value).toBe("100");
});

it("notifies a selector only when its selected value changes", () => {
  const playhead = createPlayhead();
  const inStretch = (frame: number | null) => frame !== null && frame >= 110 && frame <= 120;
  const listener = vi.fn();
  subscribeSelected(playhead, inStretch, listener);

  playhead.set(105);
  playhead.set(106);
  expect(listener).not.toHaveBeenCalled();
  playhead.set(110);
  playhead.set(111);
  expect(listener).toHaveBeenCalledTimes(1);
  playhead.set(121);
  expect(listener).toHaveBeenCalledTimes(2);
});

it("stops notifying after unsubscribe", () => {
  const playhead = createPlayhead();
  const listener = vi.fn();
  const stop = subscribeSelected(playhead, (frame) => frame, listener);
  stop();
  playhead.set(1);
  expect(listener).not.toHaveBeenCalled();
});

let objectUrls = 0;
beforeEach(() => {
  objectUrls = 0;
  vi.stubGlobal("URL", { createObjectURL: () => `blob:${objectUrls++}`, revokeObjectURL: () => {} });
});
afterEach(() => vi.unstubAllGlobals());

const stripOf = (frames: number[]) =>
  loadCropStrip(
    frames.map((frame) => ({ frame, time_s: 0, url: `/crops/${frame}` })),
    async () => new Blob(["crop"]),
  );

it("points the windshield image at the crop of each frame, keeping the previous one within tolerance", async () => {
  const playhead = createPlayhead();
  const image = { src: "" };
  const strip = await stripOf([10, 14]);
  followCrop(playhead, strip, 2, image);

  playhead.set(10);
  expect(image.src).toBe(strip.cropAt(10));
  playhead.set(12);
  expect(image.src).toBe(strip.cropAt(10));
  playhead.set(14);
  expect(image.src).toBe(strip.cropAt(14));
  expect(strip.cropAt(10)).not.toBe(strip.cropAt(14));
});

it("keeps the shown crop when a frame has none, and stops following after unsubscribe", async () => {
  const playhead = createPlayhead();
  const image = { src: "" };
  const strip = await stripOf([10]);
  const stop = followCrop(playhead, strip, 0, image);
  playhead.set(10);
  playhead.set(50);
  expect(image.src).toBe(strip.cropAt(10));
  stop();
  playhead.set(11);
  playhead.set(10);
  expect(image.src).toBe(strip.cropAt(10));
});
