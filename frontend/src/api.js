/**
 * api.js — BLU+ Cloud AI API client
 * Typed fetch wrappers for the FastAPI backend (routed via Vite proxy).
 */

const DEFAULT_TIMEOUT_MS = 15_000   // 15s for health / status calls
const GENERATE_TIMEOUT_MS = 30_000  // 30s — cloud API target latency is ≤8s

/* ─── helpers ────────────────────────────────────────────────── */

async function fetchWithTimeout(url, options = {}, timeoutMs = DEFAULT_TIMEOUT_MS) {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeoutMs)
  try {
    const res = await fetch(url, { ...options, signal: controller.signal })
    return res
  } catch (err) {
    if (err.name === 'AbortError') {
      throw new Error(`Request timed out after ${Math.round(timeoutMs / 1000)}s.`)
    }
    if (err.message === 'Failed to fetch' || err.message.includes('NetworkError')) {
      throw new Error('Cannot reach the BLU+ backend. Make sure uvicorn is running on port 8000.')
    }
    throw err
  } finally {
    clearTimeout(timer)
  }
}

async function extractErrorMessage(res) {
  try {
    const body = await res.json()
    return (
      body?.detail?.message ||
      body?.detail ||
      body?.message ||
      `HTTP ${res.status} ${res.statusText}`
    )
  } catch {
    return `HTTP ${res.status} ${res.statusText}`
  }
}

export function fileToBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload  = () => resolve(reader.result.split(',')[1])
    reader.onerror = () => reject(new Error(`Failed to read file: ${file.name}`))
    reader.readAsDataURL(file)
  })
}

/* ─── API calls ──────────────────────────────────────────────── */

/**
 * GET /jobs — list all saved jobs
 */
export async function getJobs(limit = 50) {
  try {
    const res = await fetchWithTimeout(`/jobs?limit=${limit}`, {}, DEFAULT_TIMEOUT_MS)
    if (!res.ok) return { jobs: [], total: 0 }
    return res.json()
  } catch {
    return { jobs: [], total: 0 }
  }
}

/**
 * GET /jobs/:id — load a full saved result
 */
export async function getJobById(jobId) {
  const res = await fetchWithTimeout(`/jobs/${jobId}`, {}, DEFAULT_TIMEOUT_MS)
  if (!res.ok) throw new Error(await extractErrorMessage(res))
  return res.json()
}

/**
 * DELETE /jobs/:id
 */
export async function deleteJob(jobId) {
  const res = await fetchWithTimeout(`/jobs/${jobId}`, { method: 'DELETE' }, DEFAULT_TIMEOUT_MS)
  if (!res.ok) throw new Error(await extractErrorMessage(res))
  return res.json()
}

/**
 * POST /generate
 * Sends documents to the cloud discharge summary pipeline.
 */
export async function generateSummary(documents, providerOverride = null) {
  const body = {
    documents,
    provider_override: providerOverride,
  }

  const res = await fetchWithTimeout(
    '/generate',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    },
    GENERATE_TIMEOUT_MS
  )

  if (!res.ok) {
    const msg = await extractErrorMessage(res)
    if (res.status === 403) throw new Error(`COMPLIANCE_GATE_UNSIGNED: ${msg}`)
    if (res.status === 503) throw new Error(`Service unavailable (circuit breaker open): ${msg}`)
    if (res.status === 502) throw new Error(`Cloud model failure: ${msg}`)
    if (res.status === 429) throw new Error(`Rate limited: ${msg}`)
    throw new Error(msg)
  }

  return res.json()
}

/**
 * GET /health
 */
export async function getHealth() {
  try {
    const res = await fetchWithTimeout('/health', {}, DEFAULT_TIMEOUT_MS)
    if (!res.ok) return null
    return res.json()
  } catch {
    return null
  }
}

/**
 * GET /status — Circuit breaker + compliance gate status
 */
export async function getSystemStatus() {
  try {
    const res = await fetchWithTimeout('/status', {}, DEFAULT_TIMEOUT_MS)
    if (!res.ok) return null
    return res.json()
  } catch {
    return null
  }
}
