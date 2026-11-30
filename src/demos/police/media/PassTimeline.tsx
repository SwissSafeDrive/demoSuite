import { useCallback, useLayoutEffect, useMemo, useRef } from "react";
import type { Pass } from "../types";
import { followClipTime, type Playhead } from "./playhead";
import { usePlayheadSelected } from "./usePlayheadSelected";
import "./media.css";

type PassTimelineProps = {
  pass: Pass;
  playhead: Playhead;
  playing: boolean;
  onTogglePlayback: () => void;
  onSeek: (time: number) => void;
};

import { behaviourStretches, seconds } from "./passAnalysis";

export default function PassTimeline({ pass, playhead, playing, onTogglePlayback, onSeek }: PassTimelineProps) {
  const { start, end, clip } = pass;
  const stretches = useMemo(() => behaviourStretches(pass), [pass]);
  const timeRef = useRef<HTMLSpanElement>(null);
  const scrubberRef = useRef<HTMLInputElement>(null);
  const activeStretchAt = useCallback(
    (frame: number | null) => {
      const currentFrame = frame ?? start.frame;
      return stretches.findIndex((stretch) => currentFrame >= stretch.seekFrame && currentFrame <= stretch.endFrame);
    },
    [stretches, start.frame],
  );
  const activeStretch = usePlayheadSelected(playhead, activeStretchAt);
  const span = end.frame - start.frame + 1;

  useLayoutEffect(() => {
    const time = timeRef.current;
    const scrubber = scrubberRef.current;
    return time && scrubber ? followClipTime(playhead, { start, end, fps: clip.fps }, { time, scrubber }) : undefined;
  }, [playhead, start, end, clip.fps]);

  return (
    <section className="pass-timeline" aria-label="Whole Pass timeline">
      <h3>Whole Pass</h3>
      <div className="pass-playback">
        <button type="button" onClick={onTogglePlayback}>
          {playing ? "Pause" : "Play"}
        </button>
        <span ref={timeRef} />
        <button type="button" onClick={() => onSeek(start.time_s)}>
          Go to Pass start
        </button>
      </div>
      <input
        aria-label="Whole Pass scrubber"
        ref={scrubberRef}
        type="range"
        min={start.frame}
        max={end.frame}
        onChange={(event) => onSeek(Number(event.target.value) / clip.fps)}
      />
      {stretches.length > 0 && (
        <div className="pass-stretch-track">
          {stretches.map((stretch, index) => (
            <button
              type="button"
              aria-label={`Seek to ${stretch.name.toLowerCase()} · ${stretch.label}`}
              aria-current={index === activeStretch ? "true" : undefined}
              title={`${stretch.name} · ${stretch.label}`}
              onClick={() => onSeek(stretch.startTime)}
              key={`${stretch.name}-${stretch.seekFrame}`}
              style={{
                left: `${(100 * (stretch.seekFrame - start.frame)) / span}%`,
                width: `${(100 * (stretch.endFrame - stretch.seekFrame + 1)) / span}%`,
              }}
            />
          ))}
        </div>
      )}
      <div className="pass-time-bounds">
        <span>Start {seconds(start.time_s)}</span>
        <span>End {seconds(end.time_s)}</span>
      </div>
      {pass.flag_time && <p>Far approach footage provides context for the bridge decision.</p>}
      {stretches.length > 0 && (
        <ul className="pass-stretches">
          {stretches.map((stretch) => (
            <li key={`${stretch.name}-${stretch.seekFrame}`}>
              <button type="button" onClick={() => onSeek(stretch.startTime)}>
                <strong>{stretch.name}</strong>
                <span>
                  Start {seconds(stretch.startTime)} · End {seconds(stretch.endTime)} · Duration {seconds(stretch.duration)}
                </span>
                <span className="simulated-signal">{stretch.label}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
