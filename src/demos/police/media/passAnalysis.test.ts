import { expect, test } from "vitest";
import { behaviourStretches, clockAtPassEnd, shownFrameAtPassEnd } from "./passAnalysis";

test("a stretch projects clip timings and its simulated signal label", () => {
  const [stretch] = behaviourStretches({
    behaviours: [
      {
        type: "phone_use",
        start: { frame: 1198, time_s: 47.92 },
        end: { frame: 1203, time_s: 48.12 },
        duration_s: 0.24,
        label: "SIMULATED SIGNAL",
      },
    ],
  });
  expect(stretch).toEqual({
    name: "Phone use",
    seekFrame: 1198,
    endFrame: 1203,
    startTime: 47.92,
    endTime: 48.12,
    duration: 0.24,
    label: "SIMULATED SIGNAL",
  });
});

test("a Pass counts as finished once the displayed frame is its end frame, even when the clock reads just under the end time", () => {
  const pass = { clip: { fps: 25 }, end: { frame: 943, time_s: 37.72 } };
  expect(clockAtPassEnd(37.72, pass)).toBe(true);
  expect(clockAtPassEnd(37.719999, pass)).toBe(true);
  expect(clockAtPassEnd(37.76, pass)).toBe(true);
  expect(clockAtPassEnd(37.68, pass)).toBe(false);
});

test("the shown frame only reaches the Pass end once the end frame itself is displayed", () => {
  const pass = { clip: { fps: 25 }, end: { frame: 943, time_s: 37.72 } };
  expect(shownFrameAtPassEnd(37.7, pass)).toBe(false);
  expect(clockAtPassEnd(37.7, pass)).toBe(true);
  expect(shownFrameAtPassEnd(37.72, pass)).toBe(true);
  expect(shownFrameAtPassEnd(37.76, pass)).toBe(true);
});
