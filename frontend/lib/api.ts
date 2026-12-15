export class ApiError extends Error {
  status: number;
  retryAfter: number;
  code: string;
  constructor(message: string, status: number, retryAfter = 0, code = '') {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.retryAfter = retryAfter;
    this.code = code;
  }
}

function object(value: unknown): Record<string, unknown> {
  return value !== null && typeof value === 'object' ? value as Record<string, unknown> : {};
}

export function retrySeconds(value: unknown): number {
  if (value === null || value === undefined || value === '') return 0;
  const numeric = typeof value === 'number' ? value : Number(value);
  const seconds = Number.isFinite(numeric) ? numeric
    : typeof value === 'string' ? (Date.parse(value) - Date.now()) / 1000 : 0;
  return Number.isFinite(seconds) ? Math.min(86400, Math.max(0, Math.ceil(seconds))) : 0;
}

export async function post<T>(path: string, body: object, controller: AbortController): Promise<T> {
  let timedOut = false;
  const timeout = window.setTimeout(() => { timedOut = true; controller.abort(); }, 90000);
  try {
    const response = await fetch('/api/' + path, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body), signal: controller.signal,
    });
    let raw: unknown;
    try { raw = await response.json(); } catch { raw = null; }
    const data = object(raw);
    if (!response.ok) {
      const detail = object(data.detail);
      const message = typeof data.detail === 'string' ? data.detail
        : typeof detail.message === 'string' ? detail.message
        : response.status === 401 ? 'Your session has expired. Sign in with GitHub to ask a question.'
        : response.status === 429 ? 'The service is receiving too many requests. Please wait before trying again.'
        : response.status === 503 ? 'The service is temporarily busy. Please try again shortly.'
        : response.status === 422 ? 'Check the repository and question, then try again.'
        : 'The service could not complete this request. Please try again.';
      const delay = retrySeconds(response.headers.get('Retry-After')) || retrySeconds(data.retry_after ?? detail.retry_after);
      throw new ApiError(message, response.status, delay || ([429, 503].includes(response.status) ? 3 : 0),
        response.headers.get('X-Error-Code') || String(data.code ?? detail.code ?? ''));
    }
    if (!raw || typeof raw !== 'object') throw new ApiError('The service returned an unreadable response. Please try again.', response.status);
    return raw as T;
  } catch (error) {
    if (timedOut) throw new ApiError('This request took too long. Please try again; the repository may already be cached.', 504, 3);
    if (error instanceof ApiError || controller.signal.aborted) throw error;
    throw new ApiError('Could not reach RepoMind. Check your connection and try again.', 0);
  } finally { window.clearTimeout(timeout); }
}
