import { useEffect, useState } from "react";
import { fetchWindshieldCrop, getPassCrops } from "../api";
import type { Pass } from "../types";
import { loadCropStrip, type CropStrip } from "./cropStrip";
import "./media.css";

type Seek = (time: number) => void;
export type FlagControls = {
  onFlag: () => void;
  flagDisabled: boolean;
  flagError: boolean;
};

type WindshieldPanelProps = FlagControls & {
  pass: Pass;
  frame: number | null;
  playing: boolean;
  onSeek: Seek;
};

import { bridgeDecision, seconds } from "./passAnalysis";

function WindshieldCrop({ strip, frame, playing }: { strip: CropStrip } & Pick<WindshieldPanelProps, "frame" | "playing">) {
  const [zoom, setZoom] = useState(1);
  const url = strip.cropAt(frame, playing ? 2 : 0);
  return (
    <>
      <div className="windshield-viewport" tabIndex={url && zoom > 1 ? 0 : undefined} aria-label="Windshield crop">
        {url ? (
          <img src={url} alt="Windshield" draggable={false} style={{ width: `${zoom * 100}%` }} />
        ) : (
          <p>Not assessable</p>
        )}
      </div>
      <label className="windshield-zoom">
        Zoom
        <input
          type="range"
          min="1"
          max="4"
          step="0.25"
          value={zoom}
          disabled={!strip.size}
          onChange={(event) => setZoom(Number(event.target.value))}
        />
        <output>{zoom}×</output>
      </label>
    </>
  );
}

function Snapshot({ strip, snapshot, onSeek }: { strip: CropStrip; snapshot: { frame: number; time: number }; onSeek: Seek }) {
  const url = strip.cropAt(snapshot.frame);
  return (
    <figure className="bridge-snapshot">
      {url ? <img src={url} alt="Best windshield Snapshot" /> : <p>Snapshot unavailable</p>}
      <figcaption>
        <button type="button" onClick={() => onSeek(snapshot.time)}>
          Best Snapshot · Seek to {seconds(snapshot.time)}
        </button>
      </figcaption>
    </figure>
  );
}

export default function WindshieldPanel({ pass, frame, playing, onSeek, onFlag, flagDisabled, flagError }: WindshieldPanelProps) {
  const { passId, flagged_manually: flaggedManually } = pass;
  const [strip, setStrip] = useState<CropStrip | null>(null);
  const [cropError, setCropError] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    let loaded: CropStrip | undefined;
    getPassCrops(passId, controller.signal)
      .then((metadata) => loadCropStrip(metadata.status === "available" ? metadata.frames : [], fetchWindshieldCrop, controller.signal))
      .then(
        (cropStrip) => {
          loaded = cropStrip;
          if (!controller.signal.aborted) setStrip(cropStrip);
        },
        () => {
          if (!controller.signal.aborted) setCropError(true);
        },
      );
    return () => {
      controller.abort();
      loaded?.release();
      setStrip(null);
      setCropError(false);
    };
  }, [passId]);

  const { flagTime, snapshots } = bridgeDecision(pass);

  return (
    <aside className="windshield-panel" aria-label="Windshield and bridge Snapshots">
      <div className="windshield-case">
        <h3>Windshield</h3>
      </div>
      {cropError ? (
        <div className="windshield-viewport">
          <p role="alert">Windshield crops are unavailable.</p>
        </div>
      ) : strip === null ? (
        <div className="windshield-viewport">
          <p>Loading windshield…</p>
        </div>
      ) : (
        <WindshieldCrop strip={strip} frame={frame} playing={playing} />
      )}
      <div className="windshield-case">
        <button type="button" onClick={onFlag} disabled={flagDisabled || flaggedManually}>
          {flaggedManually ? "Flagged manually" : "Flag manually"}
        </button>
        {flagError && <p role="alert">The manual flag could not be saved.</p>}
      </div>
      {(flagTime !== null || snapshots.length > 0) && (
        <section className="windshield-case">
          <h3>{flagTime === null ? "Best Snapshots" : "Candidate decision at the bridge"}</h3>
          {flagTime !== null && (
            <p>
              Flag time {seconds(flagTime)} <span className="simulated-signal">SIMULATED SIGNAL</span>
            </p>
          )}
          {strip !== null && snapshots.map((snapshot) => <Snapshot key={snapshot.frame} strip={strip} snapshot={snapshot} onSeek={onSeek} />)}
        </section>
      )}
    </aside>
  );
}
