// Shared API Client: Sessions, CSRF, version conflicts, and idempotent retries all preserve backend semantics.
export class ApiError extends Error {
  constructor(message, { status = 0, code = 'REQUEST_FAILED', uncertain = false, retryAfter = null } = {}) {
    super(message);
    this.name = 'ApiError';
    Object.assign(this, { status, code, uncertain, retryAfter });
  }
}

const pause = (milliseconds) => new Promise((resolve) => setTimeout(resolve, milliseconds));
const canonical = (value) => JSON.stringify(value, (_key, item) => {
  if (item && typeof item === 'object' && !Array.isArray(item)) {
    return Object.fromEntries(Object.keys(item).sort().map((key) => [key, item[key]]));
  }
  return item;
});

function newKey() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  if (!globalThis.crypto?.getRandomValues) throw new ApiError('A secure browser connection is required. Open this site over HTTPS or localhost.');
  return Array.from(globalThis.crypto.getRandomValues(new Uint8Array(24)), (n) => n.toString(16).padStart(2, '0')).join('');
}

export class ApiClient {
  constructor({ fetchImpl = (...args) => globalThis.fetch(...args), sleep = pause, retries = 2, timeoutMs = 15000 } = {}) {
    this.csrf = '';
    this.pending = new Map();
    this.sessionEpoch = 0;
    this.onUnauthorized = null;
    this.fetchImpl = fetchImpl;
    this.sleep = sleep;
    this.retries = retries;
    this.timeoutMs = timeoutMs;
  }

  setSession(token) {
    // Switching identities invalidates existing requests; retries for an old account must not use the session associated with a new account.
    this.sessionEpoch++;
    this.csrf = token || '';
    this.pending.clear();
  }

  resetSession() { this.setSession(''); }

  async initialize() {
    this.csrf = (await this.get('/api/auth/csrf')).csrf_token;
    return this.csrf;
  }

  async get(path, params = {}) {
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries(params)) {
      if (value !== null && value !== undefined && value !== '') query.set(key, String(value));
    }
    return this._request(path + (query.size ? `${path.includes('?') ? '&' : '?'}${query}` : ''), { method: 'GET' });
  }

  write(path, { method = 'POST', body = {}, idempotent = true } = {}) {
    method = method.toUpperCase();
    const writeEpoch = this.sessionEpoch;
    const useKey = idempotent && !['/api/auth/login', '/api/auth/logout'].includes(path);
    const payload = canonical(body);
    const fingerprint = `${method} ${path}\n${payload}`;
    // If a blur event fails, the original key is retained for the same submission; concurrent double-clicks share the same Promise.
    let entry = useKey ? this.pending.get(fingerprint) : null;
    if (entry?.promise) return entry.promise;
    if (!entry) entry = { key: useKey ? newKey() : null, payload, promise: null };
    if (useKey) this.pending.set(fingerprint, entry);
    entry.promise = (async () => {
      try {
        if (!this.csrf) await this.initialize();
        if (writeEpoch !== this.sessionEpoch) throw new ApiError('Your session changed. Refresh this page before continuing.', { code: 'SESSION_CHANGED' });
        const result = await this._request(path, { method, body: entry.payload, key: entry.key });
        if (result?.csrf_token) this.csrf = result.csrf_token;
        if (useKey && this.pending.get(fingerprint) === entry) this.pending.delete(fingerprint);
        if (path === '/api/auth/logout') this.resetSession();
        return result;
      } catch (error) {
        if (useKey && !error.uncertain && this.pending.get(fingerprint) === entry) this.pending.delete(fingerprint);
        throw error;
      } finally {
        entry.promise = null;
      }
    })();
    return entry.promise;
  }

  async _request(path, { method, body, key } = {}) {
    // Only use this site’s own API; avoid sending session operations or CSRF tokens to third parties.
    if (!/^\/api\/[a-zA-Z0-9/?&=._%+\-]*$/.test(path) || path.includes('://')) {
      throw new ApiError('Invalid API address.');
    }
    let attempt = 0;
    let csrfRefreshed = false;
    const requestEpoch = this.sessionEpoch;
    const requireCurrentSession = () => {
      if (requestEpoch !== this.sessionEpoch) throw new ApiError('Your session changed. Refresh this page before continuing.', {
        code: 'SESSION_CHANGED', uncertain: method !== 'GET',
      });
    };
    while (true) {
      requireCurrentSession();
      const headers = { Accept: 'application/json' };
      if (method !== 'GET') {
        headers['Content-Type'] = 'application/json';
        headers['X-CSRF-Token'] = this.csrf;
        if (key) headers['Idempotency-Key'] = key;
      }
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), this.timeoutMs);
      let response;
      let data;
      try {
        response = await this.fetchImpl(path, { method, headers, body, credentials: 'same-origin', cache: 'no-store', signal: controller.signal });
        data = await response.json();
      } catch (_error) {
        clearTimeout(timer);
        requireCurrentSession();
        if ((key || method === 'GET') && attempt < this.retries) {
          await this.sleep(350 * (2 ** attempt++));
          continue;
        }
        throw new ApiError(method === 'GET'
          ? 'Unable to load data. Check your connection and try again.'
          : key ? 'The result could not be confirmed. Retry this unchanged request to check it safely. Avoid making a separate submission.'
            : 'The result could not be confirmed. Refresh the page to check your session before trying again.',
        { code: 'CONNECTION_ERROR', uncertain: method !== 'GET' });
      } finally {
        clearTimeout(timer);
      }
      requireCurrentSession();
      if (response.ok) {
        if (!data || !Object.prototype.hasOwnProperty.call(data, 'data')) {
          throw new ApiError('The server returned an unexpected response. Refresh the page and try again.', { uncertain: method !== 'GET' });
        }
        return data.data;
      }
      const code = data?.error?.code || 'REQUEST_FAILED';
      if (response.status === 403 && code === 'CSRF_FAILED' && !csrfRefreshed && method !== 'GET') {
        csrfRefreshed = true;
        await this.initialize();
        continue;
      }
      if (response.status === 503 && (key || method === 'GET') && attempt < this.retries) {
        await this.sleep(350 * (2 ** attempt++));
        continue;
      }
      if (response.status === 401 && code !== 'INVALID_CREDENTIALS') this.onUnauthorized?.();
      const retryAfter = Number(response.headers?.get('Retry-After')) || null;
      let message = data?.error?.message || 'The request could not be completed.';
      if (response.status >= 500) message = 'The service is temporarily unavailable. Retry this unchanged request in a moment.';
      if (response.status === 429 && retryAfter) message += ` Try again in ${retryAfter} seconds.`;
      if (code === 'STALE_VERSION') message = 'This record has changed. Close this form, refresh the list, and review the latest details before trying again.';
      throw new ApiError(message, { status: response.status, code, retryAfter, uncertain: response.status >= 500 && method !== 'GET' });
    }
  }
}

// All business-related text is rendered via text nodes; HTML is not interpreted.
export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === null || value === undefined) continue;
    // ARIA uses the strings "true" and "false"—unlike HTML’s boolean attributes, such as `checked` or `hidden`.
    if (key.startsWith('aria-')) node.setAttribute(key, String(value));
    else if (value === false) continue;
    else if (/^on/i.test(key)) {
      if (typeof value === 'function') node.addEventListener(key.slice(2).toLowerCase(), value);
    } else if (key === 'class' || key === 'className') node.className = value;
    else if (key === 'dataset') Object.assign(node.dataset, value);
    else if (['innerHTML', 'outerHTML', 'style'].includes(key)) throw new Error(`Unsafe element property: ${key}`);
    else if (key === 'textContent') node.textContent = value;
    else if (['value', 'checked', 'disabled', 'required', 'readOnly', 'multiple', 'selected', 'hidden', 'open'].includes(key)) node[key] = value;
    else node.setAttribute(key, value === true ? '' : String(value));
  }
  for (const child of children.flat(Infinity)) {
    if (child !== null && child !== undefined && child !== false) node.append(child?.nodeType ? child : document.createTextNode(String(child)));
  }
  return node;
}

export function button(text, onClick, className = 'btn') {
  return el('button', { type: 'button', className, onClick }, text);
}

let fieldSequence = 0;
export function field(text, control) {
  // Explicitly associated labels. A wrapper container may include a "show password" button, but that button must not be a descendant of the `<label>` element.
  const selector = 'input:not([type="hidden"]), select, textarea, meter, progress, output';
  const target = control.matches(selector) ? control : control.querySelector(selector);
  if (!target) throw new Error('A form field requires a labelable control.');
  if (!target.id) {
    let identifier;
    do { identifier = `campus-field-${++fieldSequence}`; } while (document.getElementById(identifier));
    target.id = identifier;
  }
  return el('div', { className: 'field' }, el('label', { className: 'field-label', for: target.id }, text), control);
}

export function input(name, value = '', type = 'text', extra = {}) {
  return el('input', { name, type, value: value ?? '', ...extra });
}

export function select(name, options, value = '') {
  const control = el('select', { name }, options.map((option) => el('option', { value: String(option.value) }, option.label)));
  control.value = String(value ?? '');
  return control;
}

export function label(code) {
  return String(code ?? '').replaceAll('_', ' ').toLowerCase().replace(/\b\w/g, (character) => character.toUpperCase());
}

export function badge(status) {
  const safeStatus = String(status ?? '').toLowerCase().replace(/[^a-z0-9-]/g, '-');
  return el('span', { className: `badge badge-${safeStatus} status-${safeStatus}` }, label(status));
}

function dateValue(seconds) {
  if (seconds === null || seconds === undefined || seconds === '') return null;
  const date = new Date(Number(seconds) * 1000);
  return Number.isFinite(date.getTime()) ? date : null;
}

export function formatDate(seconds) {
  const date = dateValue(seconds);
  return date ? new Intl.DateTimeFormat('en-GB', { timeZone: 'UTC', day: 'numeric', month: 'short', year: 'numeric' }).format(date) : '—';
}

export function formatTime(seconds) {
  const date = dateValue(seconds);
  return date ? new Intl.DateTimeFormat('en-GB', { timeZone: 'UTC', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }).format(date) : '—';
}

export function formatDateTime(seconds) {
  return dateValue(seconds) ? `${formatDate(seconds)}, ${formatTime(seconds)} UTC` : '—';
}
