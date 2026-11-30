import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { loadCropStrip } from "./cropStrip";

const crops = [
  { frame: 10, time_s: 0.4, url: "/api/passes/P1/crops/10" },
  { frame: 14, time_s: 0.56, url: "/api/passes/P1/crops/14" },
];

let created: string[];
let revoked: string[];

beforeEach(() => {
  created = [];
  revoked = [];
  vi.stubGlobal("URL", {
    createObjectURL: (blob: Blob) => {
      const url = `blob:${created.length}-${blob.size}`;
      created.push(url);
      return url;
    },
    revokeObjectURL: (url: string) => revoked.push(url),
  });
});

afterEach(() => vi.unstubAllGlobals());

const blobFor = (url: string) => new Blob([url]);

it("fetches every crop once when the strip opens", async () => {
  const fetchCrop = vi.fn(async (url: string) => blobFor(url));

  const strip = await loadCropStrip(crops, fetchCrop);

  expect(fetchCrop.mock.calls.map(([url]) => url)).toEqual(crops.map(({ url }) => url));
  expect(strip.size).toBe(2);
});

it("finds a crop by frame without further requests", async () => {
  const fetchCrop = vi.fn(async (url: string) => blobFor(url));
  const strip = await loadCropStrip(crops, fetchCrop);
  fetchCrop.mockClear();

  expect(strip.cropAt(10)).toBe(created[0]);
  expect(strip.cropAt(14)).toBe(created[1]);
  expect(strip.cropAt(11)).toBeNull();
  expect(strip.cropAt(null)).toBeNull();
  expect(fetchCrop).not.toHaveBeenCalled();
});

it("keeps the previous crop within the tolerance", async () => {
  const strip = await loadCropStrip(crops, async (url) => blobFor(url));

  expect(strip.cropAt(12, 2)).toBe(created[0]);
  expect(strip.cropAt(13, 2)).toBeNull();
  expect(strip.cropAt(9, 2)).toBeNull();
});

it("treats a crop that failed to load as having no crop", async () => {
  const strip = await loadCropStrip(crops, async (url) => {
    if (url.endsWith("/14")) throw new Error("boom");
    return blobFor(url);
  });

  expect(strip.cropAt(10)).toBe(created[0]);
  expect(strip.cropAt(14)).toBeNull();
});

it("releases the object URLs on release", async () => {
  const strip = await loadCropStrip(crops, async (url) => blobFor(url));

  strip.release();

  expect(revoked.sort()).toEqual([...created].sort());
  expect(strip.cropAt(10)).toBeNull();
});

it("aborts open requests and revokes everything when closed while loading", async () => {
  const controller = new AbortController();
  const signals: (AbortSignal | undefined)[] = [];
  const resolvers = new Map<string, (blob: Blob) => void>();
  const loading = loadCropStrip(
    crops,
    (url, signal) => {
      signals.push(signal);
      return new Promise<Blob>((resolve) => resolvers.set(url, resolve));
    },
    controller.signal,
  );

  resolvers.get(crops[0].url)?.(blobFor("early"));
  await Promise.resolve();
  await Promise.resolve();
  controller.abort();
  resolvers.get(crops[1].url)?.(blobFor("late"));
  const strip = await loading;

  expect(signals.every((signal) => signal?.aborted)).toBe(true);
  expect(strip.cropAt(10)).toBeNull();
  expect(strip.cropAt(14)).toBeNull();
  expect(revoked).toEqual(created);
  expect(created.length).toBeLessThanOrEqual(1);
});

it("revokes everything when the signal aborts after the strip finished loading", async () => {
  const controller = new AbortController();
  const strip = await loadCropStrip(crops, async (url) => blobFor(url), controller.signal);
  expect(created).toHaveLength(2);

  controller.abort();

  expect(revoked.sort()).toEqual([...created].sort());
  expect(strip.cropAt(10)).toBeNull();
});
