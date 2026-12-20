export class AuthLockError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "AuthLockError";
  }
}

export async function apiFetch<T>(
  path: string,
  apiKey: string,
  options: RequestInit = {},
  onUnauthorized?: (reason: string) => void
): Promise<T> {
  const headers = new Headers(options.headers);
  headers.set("X-API-Key", apiKey);

  const resp = await fetch(path, { ...options, headers });
  const data = (await resp.json().catch(() => ({}))) as { detail?: string };

  if (resp.status === 401) {
    const msg = data.detail || "Invalid passcode or API key.";
    onUnauthorized?.(msg);
    throw new AuthLockError(msg);
  }
  if (resp.status === 429) {
    const msg = data.detail || "Too many failed attempts. Try again later.";
    onUnauthorized?.(msg);
    throw new AuthLockError(msg);
  }
  if (!resp.ok) {
    throw new Error(data.detail || `Request failed (${resp.status})`);
  }
  return data as T;
}

interface ThumbJob {
  rawUrl: string;
  apiKey: string;
  resolve: (objUrl: string) => void;
  reject: (err: unknown) => void;
}

const thumbCache = new Map<string, string>();
const thumbInflight = new Map<string, Promise<string>>();
const thumbQueue: ThumbJob[] = [];
let activeWorkers = 0;
const MAX_THUMB_WORKERS = 4;

function pumpQueue() {
  while (activeWorkers < MAX_THUMB_WORKERS && thumbQueue.length > 0) {
    const job = thumbQueue.shift()!;
    activeWorkers++;
    fetch(`/media-thumb?url=${encodeURIComponent(job.rawUrl)}`, {
      headers: { "X-API-Key": job.apiKey },
    })
      .then((r) => (r.ok ? r.blob() : Promise.reject(new Error("Thumbnail failed"))))
      .then((blob) => {
        const objUrl = URL.createObjectURL(blob);
        thumbCache.set(job.rawUrl, objUrl);
        job.resolve(objUrl);
      })
      .catch((err) => {
        job.reject(err);
      })
      .finally(() => {
        thumbInflight.delete(job.rawUrl);
        activeWorkers--;
        pumpQueue();
      });
  }
}

export function fetchThumbnailObjectUrl(rawUrl: string, apiKey: string): Promise<string> {
  const cached = thumbCache.get(rawUrl);
  if (cached) {
    return Promise.resolve(cached);
  }
  const existing = thumbInflight.get(rawUrl);
  if (existing) {
    return existing;
  }
  const promise = new Promise<string>((resolve, reject) => {
    thumbQueue.push({ rawUrl, apiKey, resolve, reject });
    pumpQueue();
  });
  thumbInflight.set(rawUrl, promise);
  return promise;
}

export function clearThumbnailCache(): void {
  for (const objUrl of thumbCache.values()) {
    URL.revokeObjectURL(objUrl);
  }
  thumbCache.clear();
  thumbInflight.clear();
  thumbQueue.length = 0;
}
