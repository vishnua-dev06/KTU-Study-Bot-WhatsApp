function getConfig() {
  const base = (process.env.BACKEND_URL || 'http://127.0.0.1:8000').replace(/\/$/, '');
  const token = process.env.INTERNAL_API_TOKEN || '';
  const timeoutMs = Number(process.env.BACKEND_TIMEOUT_MS || 65000);
  const retryDelayMs = Number(process.env.BACKEND_RETRY_DELAY_MS || 3000);
  return {
    base,
    headers: { Authorization: `Bearer ${token}` },
    timeoutMs,
    retryDelayMs,
  };
}

function isTransientStatus(status) {
  return status === 502 || status === 503 || status === 504;
}

async function fetchWithColdStartRetry(url, buildOptions, fetchImpl, timeoutMs, retryDelayMs) {
  for (let attempt = 0; attempt < 2; attempt += 1) {
    try {
      const response = await fetchImpl(url, {
        ...buildOptions(),
        signal: AbortSignal.timeout(timeoutMs),
      });
      if (response.ok) return response;
      const body = await response.text();
      if (attempt === 0 && isTransientStatus(response.status)) {
        await new Promise((r) => setTimeout(r, retryDelayMs));
        continue;
      }
      throw new Error(`Backend HTTP ${response.status}: ${body}`);
    } catch (err) {
      const isAbortOrNetwork =
        err?.name === 'TimeoutError' ||
        err?.name === 'AbortError' ||
        err?.code === 'ECONNREFUSED' ||
        err?.cause?.code === 'ECONNREFUSED' ||
        err?.message?.includes('fetch failed');
      if (attempt === 0 && isAbortOrNetwork) {
        await new Promise((r) => setTimeout(r, retryDelayMs));
        continue;
      }
      throw err;
    }
  }
  throw new Error('Backend request failed after retry');
}

export async function sendTextToBackend(payload, fetchImpl = fetch) {
  const { base, headers, timeoutMs, retryDelayMs } = getConfig();
  const response = await fetchWithColdStartRetry(
    `${base}/internal/message`,
    () => ({
      method: 'POST',
      headers: { ...headers, 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
    fetchImpl,
    timeoutMs,
    retryDelayMs
  );
  return response.json();
}

export async function uploadDocumentToBackend(
  jid,
  adminIdentity,
  buffer,
  filename,
  mimetype = 'application/pdf',
  fetchImpl = fetch
) {
  const { base, headers, timeoutMs } = getConfig();
  const uploadTimeout = Math.max(timeoutMs, 90000);
  const form = new FormData();
  form.append('platform_user_id', jid);
  form.append('admin_identity', adminIdentity || '');
  form.append('file', new Blob([buffer], { type: mimetype }), filename);
  const response = await fetchImpl(`${base}/internal/upload`, {
    method: 'POST',
    headers,
    body: form,
    signal: AbortSignal.timeout(uploadTimeout),
  });
  if (!response.ok) {
    throw new Error(`Upload HTTP ${response.status}: ${await response.text()}`);
  }
  return response.json();
}

export async function fetchResourceFile(resourceId, fetchImpl = fetch) {
  const { base, headers, timeoutMs, retryDelayMs } = getConfig();
  const downloadTimeout = Math.max(timeoutMs, 90000);
  const response = await fetchWithColdStartRetry(
    `${base}/internal/files/${resourceId}`,
    () => ({
      method: 'GET',
      headers,
    }),
    fetchImpl,
    downloadTimeout,
    retryDelayMs
  );
  const arrayBuf = await response.arrayBuffer();
  return Buffer.from(arrayBuf);
}
