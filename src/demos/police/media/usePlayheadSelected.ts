import { useCallback, useSyncExternalStore } from "react";
import { subscribeSelected, type Playhead } from "./playhead";

export function usePlayheadSelected<T>(playhead: Playhead, select: (frame: number | null) => T): T {
  const subscribe = useCallback((onChange: () => void) => subscribeSelected(playhead, select, onChange), [playhead, select]);
  return useSyncExternalStore(subscribe, () => select(playhead.frame()));
}
