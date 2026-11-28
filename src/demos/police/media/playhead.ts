import type { CropStrip } from "./cropStrip";
import { seconds } from "./passAnalysis";

export type Playhead = {
  frame: () => number | null;
  set: (frame: number | null) => void;
  subscribe: (listener: () => void) => () => void;
};

export function createPlayhead(): Playhead {
  let current: number | null = null;
  const listeners = new Set<() => void>();
  return {
    frame: () => current,
    set: (frame) => {
      if (frame === current) return;
      current = frame;
      listeners.forEach((listener) => listener());
    },
    subscribe: (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
  };
}

export function subscribeSelected<T>(playhead: Playhead, select: (frame: number | null) => T, onChange: () => void) {
  let selected = select(playhead.frame());
  return playhead.subscribe(() => {
    const next = select(playhead.frame());
    if (Object.is(next, selected)) return;
    selected = next;
    onChange();
  });
}

type PassSpan = { start: { frame: number }; end: { frame: number }; fps: number };

export function followClipTime(
  playhead: Playhead,
  { start, end, fps }: PassSpan,
  { time, scrubber }: {
    time: { textContent: string | null };
    scrubber: { value: string; setAttribute: (name: string, value: string) => void };
  },
) {
  const show = () => {
    const frame = playhead.frame() ?? start.frame;
    time.textContent = `Clip time ${seconds(frame / fps)}`;
    scrubber.value = String(Math.min(end.frame, Math.max(start.frame, frame)));
    scrubber.setAttribute("aria-valuetext", seconds(frame / fps));
  };
  show();
  return playhead.subscribe(show);
}

export function followCrop(playhead: Playhead, strip: CropStrip, tolerance: number, image: { src: string }) {
  const show = () => {
    const url = strip.cropAt(playhead.frame(), tolerance);
    if (url) image.src = url;
  };
  show();
  return playhead.subscribe(show);
}
