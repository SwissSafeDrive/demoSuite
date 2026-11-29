import type { PassCrops } from "../types";

type FetchCrop = (url: string, signal?: AbortSignal) => Promise<Blob>;

export type CropStrip = {
  size: number;
  cropAt: (frame: number | null, tolerance?: number) => string | null;
  release: () => void;
};

const skipFailedCrop = () => null;

export async function loadCropStrip(crops: PassCrops["frames"], fetchCrop: FetchCrop, signal?: AbortSignal): Promise<CropStrip> {
  const urls = new Map<number, string>();
  const release = () => {
    urls.forEach((url) => URL.revokeObjectURL(url));
    urls.clear();
  };

  await Promise.all(
    crops.map(async ({ frame, url }) => {
      const blob = await fetchCrop(url, signal).catch(skipFailedCrop);
      if (blob && !signal?.aborted) urls.set(frame, URL.createObjectURL(blob));
    }),
  );
  if (signal?.aborted) release();
  else signal?.addEventListener("abort", release, { once: true });

  return {
    size: urls.size,
    cropAt: (frame, tolerance = 0) => {
      if (frame === null) return null;
      for (let candidate = frame; candidate >= frame - tolerance; candidate--) {
        const url = urls.get(candidate);
        if (url) return url;
      }
      return null;
    },
    release,
  };
}
