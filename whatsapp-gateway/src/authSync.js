import { mkdir, readdir, readFile, rename, rm, writeFile } from 'node:fs/promises';
import path from 'node:path';

const AUTH_FILENAME_RE = /^[a-zA-Z0-9][a-zA-Z0-9._-]{0,160}\.json$/;
const LOCAL_HTTP_HOSTS = new Set(['127.0.0.1', 'localhost', '::1', 'backend']);

export function isValidAuthFilename(filename) {
  if (!filename || typeof filename !== 'string') return false;
  if (filename.includes('..') || filename.includes('/') || filename.includes('\\')) {
    return false;
  }
  return AUTH_FILENAME_RE.test(filename);
}

export function validateBackendUrl(rawUrl) {
  const base = (rawUrl || 'http://127.0.0.1:8000').replace(/\/$/, '');
  const parsed = new URL(base);
  if (parsed.protocol === 'https:') return base;
  if (parsed.protocol === 'http:' && LOCAL_HTTP_HOSTS.has(parsed.hostname)) {
    return base;
  }
  throw new Error('Remote BACKEND_URL must use HTTPS for auth-state synchronization');
}

function isValidCredsObject(obj) {
  return Boolean(
    obj &&
      typeof obj === 'object' &&
      (obj.noiseKey || obj.me || obj.registrationId !== undefined)
  );
}

export async function hasValidLocalCreds(authDir) {
  try {
    const raw = await readFile(path.join(authDir, 'creds.json'), 'utf8');
    const parsed = JSON.parse(raw);
    return isValidCredsObject(parsed);
  } catch {
    return false;
  }
}

async function fetchWithRetry(url, options, fetchImpl, maxAttempts = 3, baseDelayMs = 500) {
  let lastErr;
  for (let attempt = 0; attempt < maxAttempts; attempt += 1) {
    try {
      const res = await fetchImpl(url, {
        ...options,
        signal: AbortSignal.timeout(30000),
      });
      if (res.ok) return res;
      if (res.status >= 500 && attempt + 1 < maxAttempts) {
        await new Promise((r) => setTimeout(r, baseDelayMs * (attempt + 1)));
        continue;
      }
      throw new Error(`AuthSync HTTP ${res.status}`);
    } catch (err) {
      lastErr = err;
      if (attempt + 1 < maxAttempts) {
        await new Promise((r) => setTimeout(r, baseDelayMs * (attempt + 1)));
        continue;
      }
    }
  }
  throw lastErr;
}

function getAuthHeaders() {
  const token = process.env.INTERNAL_API_TOKEN || '';
  return { Authorization: `Bearer ${token}` };
}

export async function restoreAuthState(authDir, logger, deps = {}) {
  const fetchImpl = deps.fetchImpl || fetch;
  const retryDelayMs = deps.retryDelayMs ?? 500;

  if (await hasValidLocalCreds(authDir)) {
    return { restored: false, reason: 'local_present' };
  }

  let base;
  try {
    base = validateBackendUrl(deps.backendUrl || process.env.BACKEND_URL);
  } catch (err) {
    logger?.warn({ err: err.message }, 'Skipping remote auth restore due to insecure BACKEND_URL');
    return { restored: false, reason: 'insecure_url' };
  }

  let data;
  try {
    const res = await fetchWithRetry(
      `${base}/internal/auth-state`,
      { method: 'GET', headers: getAuthHeaders() },
      fetchImpl,
      3,
      retryDelayMs
    );
    data = await res.json();
  } catch (err) {
    logger?.warn({ err: err.message }, 'Failed to fetch remote WhatsApp auth state');
    return { restored: false, reason: 'fetch_failed' };
  }

  const files = Array.isArray(data?.files) ? data.files : [];
  if (files.length === 0) {
    return { restored: false, reason: 'remote_empty' };
  }

  const decodedFiles = [];
  let hasValidCreds = false;
  for (const item of files) {
    if (!isValidAuthFilename(item?.filename) || typeof item?.content_b64 !== 'string') {
      continue;
    }
    try {
      const buf = Buffer.from(item.content_b64, 'base64');
      const parsed = JSON.parse(buf.toString('utf8'));
      if (item.filename === 'creds.json' && isValidCredsObject(parsed)) {
        hasValidCreds = true;
      }
      decodedFiles.push({ filename: item.filename, buf });
    } catch {
      // Skip malformed entries
    }
  }

  if (!hasValidCreds) {
    logger?.warn('Remote auth snapshot lacks valid creds.json; refusing restore');
    return { restored: false, reason: 'remote_invalid_creds' };
  }

  await mkdir(authDir, { recursive: true });
  for (const { filename, buf } of decodedFiles) {
    const target = path.join(authDir, filename);
    const tmp = path.join(authDir, `.${filename}.tmp-${process.pid}-${Date.now()}`);
    await writeFile(tmp, buf);
    await rename(tmp, target);
  }

  logger?.info({ fileCount: decodedFiles.length }, 'Restored WhatsApp auth state from MongoDB');
  return { restored: true, count: decodedFiles.length };
}

export async function pushAuthState(authDir, logger, deps = {}) {
  const fetchImpl = deps.fetchImpl || fetch;
  const retryDelayMs = deps.retryDelayMs ?? 500;

  if (!(await hasValidLocalCreds(authDir))) {
    return { synced: false, reason: 'local_incomplete' };
  }

  const base = validateBackendUrl(deps.backendUrl || process.env.BACKEND_URL);
  const entries = await readdir(authDir, { withFileTypes: true });
  const files = [];

  for (const entry of entries) {
    if (!entry.isFile() || !isValidAuthFilename(entry.name)) continue;
    const raw = await readFile(path.join(authDir, entry.name));
    try {
      JSON.parse(raw.toString('utf8'));
    } catch {
      continue;
    }
    files.push({
      filename: entry.name,
      content_b64: raw.toString('base64'),
    });
  }

  if (!files.some((f) => f.filename === 'creds.json')) {
    return { synced: false, reason: 'missing_creds' };
  }

  await fetchWithRetry(
    `${base}/internal/auth-state`,
    {
      method: 'PUT',
      headers: { ...getAuthHeaders(), 'Content-Type': 'application/json' },
      body: JSON.stringify({ files }),
    },
    fetchImpl,
    3,
    retryDelayMs
  );

  logger?.info({ fileCount: files.length }, 'Synced WhatsApp auth state to MongoDB');
  return { synced: true, count: files.length };
}

export async function clearAuthState(authDir, logger, deps = {}) {
  const fetchImpl = deps.fetchImpl || fetch;
  const retryDelayMs = deps.retryDelayMs ?? 500;

  deps.syncManager?.cancel();

  try {
    await rm(authDir, { recursive: true, force: true });
  } catch (err) {
    logger?.warn({ err: err.message }, 'Failed to remove local auth directory');
    return { cleared: false, reason: 'local_rm_failed' };
  }

  let base;
  try {
    base = validateBackendUrl(deps.backendUrl || process.env.BACKEND_URL);
  } catch (err) {
    logger?.warn({ err: err.message }, 'Skipping remote auth clear due to insecure BACKEND_URL');
    return { cleared: false, reason: 'insecure_url' };
  }

  try {
    await fetchWithRetry(
      `${base}/internal/auth-state`,
      { method: 'DELETE', headers: getAuthHeaders() },
      fetchImpl,
      3,
      retryDelayMs
    );
  } catch (err) {
    logger?.warn({ err: err.message }, 'Failed to clear remote WhatsApp auth state');
    return { cleared: false, reason: 'remote_delete_failed' };
  }

  logger?.info('Cleared stale local and remote WhatsApp auth state');
  return { cleared: true };
}

export function createAuthSyncManager(authDir, logger, deps = {}) {
  const debounceMs = Number(deps.debounceMs ?? process.env.AUTH_SYNC_DEBOUNCE_MS ?? 3000);
  let timer = null;
  let inFlight = null;
  let pendingAgain = false;
  let dirty = false;

  async function runSerialized() {
    if (inFlight) {
      pendingAgain = true;
      return inFlight;
    }
    inFlight = (async () => {
      do {
        pendingAgain = false;
        dirty = false;
        try {
          await pushAuthState(authDir, logger, deps);
        } catch (err) {
          logger?.warn({ err: err.message }, 'Auth state sync failed');
        }
      } while (pendingAgain);
    })().finally(() => {
      inFlight = null;
    });
    return inFlight;
  }

  function scheduleSync() {
    dirty = true;
    if (timer) clearTimeout(timer);
    timer = setTimeout(() => {
      timer = null;
      runSerialized();
    }, debounceMs);
  }

  async function flushSync() {
    if (timer) {
      clearTimeout(timer);
      timer = null;
    }
    if (dirty || inFlight) {
      await runSerialized();
    }
  }

  function cancel() {
    if (timer) {
      clearTimeout(timer);
      timer = null;
    }
    dirty = false;
  }

  return { scheduleSync, flushSync, cancel };
}
