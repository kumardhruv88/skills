// stream-client.js: framework-free streaming client for LLM chat UIs (ES module, no dependencies).
//
//   import { streamChat, SSEParser, withRetry } from './stream-client.js';
//   const ctrl = new AbortController();
//   for await (const ev of streamChat('/api/chat', { messages }, { signal: ctrl.signal })) { ... }
//   ctrl.abort(); // Stop button
//
// SSE framing follows the WHATWG HTML "Server-sent events" parsing rules: CRLF / LF / CR line endings
// (also split across network chunks), comments, multi-line data joined with "\n", one leading space
// stripped from values, id without NUL, numeric retry, unknown fields ignored, and an unterminated final
// event discarded. Use it instead of EventSource when you need POST bodies, headers or AbortController.

/** Incremental SSE parser. feed() text chunks; it returns the events completed by that chunk. */
export class SSEParser {
  constructor() {
    this.buf = '';
    this.data = '';
    this.type = '';
    this.lastEventId = '';
    this.retry = null;
  }

  feed(chunk) {
    this.buf += chunk;
    const events = [];
    let start = 0;
    for (let i = 0; i < this.buf.length; i++) {
      const c = this.buf[i];
      if (c !== '\n' && c !== '\r') continue;
      if (c === '\r' && i + 1 === this.buf.length) break; // maybe CRLF split across chunks: wait
      const line = this.buf.slice(start, i);
      if (c === '\r' && this.buf[i + 1] === '\n') i++;
      start = i + 1;
      const ev = this.#line(line);
      if (ev) events.push(ev);
    }
    this.buf = this.buf.slice(start);
    return events;
  }

  /** End of stream: a lone trailing CR still ends a line; an event without its blank line is discarded. */
  end() {
    const events = this.buf.endsWith('\r') ? this.feed('\n') : [];
    this.buf = '';
    this.data = '';
    this.type = '';
    return events;
  }

  #line(line) {
    if (line === '') return this.#dispatch();
    if (line[0] === ':') return null; // comment / keep-alive
    const colon = line.indexOf(':');
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? '' : line.slice(colon + 1);
    if (value[0] === ' ') value = value.slice(1);
    if (field === 'data') this.data += value + '\n';
    else if (field === 'event') this.type = value;
    else if (field === 'id') { if (!value.includes('\0')) this.lastEventId = value; }
    else if (field === 'retry') { if (/^[0-9]+$/.test(value)) this.retry = Number(value); }
    return null; // other fields are ignored
  }

  #dispatch() {
    if (this.data === '') { this.type = ''; return null; }
    const ev = { type: this.type || 'message', data: this.data.slice(0, -1), id: this.lastEventId };
    this.data = '';
    this.type = '';
    return ev;
  }
}

export class HttpError extends Error {
  constructor(status, retryAfterMs, body) {
    super(`HTTP ${status}`);
    this.name = 'HttpError';
    this.status = status;
    this.retryAfterMs = retryAfterMs;
    this.body = body;
  }
}

/** Yield SSE events from a fetch Response body (ReadableStream + TextDecoder with stream: true). */
export async function* readSSE(response) {
  const reader = response.body.getReader();
  const decoder = new TextDecoder('utf-8'); // strips one leading BOM, like the spec
  const parser = new SSEParser();
  let finished = false;
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      // stream: true keeps a multi-byte UTF-8 character that is split across chunks intact
      yield* parser.feed(decoder.decode(value, { stream: true }));
    }
    finished = true;
    yield* parser.feed(decoder.decode());
    yield* parser.end();
  } finally {
    // consumer stopped early ([DONE], break, abort): cancel so the connection is not left open
    if (!finished) await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}

function retryAfterMs(res) {
  const h = res.headers.get('retry-after');
  if (!h) return null;
  const secs = Number(h);
  if (Number.isFinite(secs)) return secs * 1000;
  const at = Date.parse(h);
  return Number.isNaN(at) ? null : Math.max(0, at - Date.now());
}

/**
 * POST a chat request and yield parsed events. Raises HttpError for non-2xx, and DOMException
 * 'AbortError' when the signal aborts (treat that as "stopped by user", not as a failure).
 * OpenAI-style "data: [DONE]" ends the iteration. fetchImpl lets tests and demos pass a mock fetch.
 */
export async function* streamChat(url, body, { signal, headers = {}, parseJSON = true, fetchImpl } = {}) {
  const res = await (fetchImpl ?? globalThis.fetch)(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream', ...headers },
    body: JSON.stringify(body),
    signal,
  });
  if (!res.ok) throw new HttpError(res.status, retryAfterMs(res), await res.text().catch(() => ''));
  const ctype = res.headers.get('content-type') || '';
  if (!ctype.includes('text/event-stream')) throw new Error(`expected text/event-stream, got ${ctype || 'none'}`);
  for await (const ev of readSSE(res)) {
    if (ev.data === '[DONE]') return;
    if (!parseJSON) { yield ev; continue; }
    try {
      yield { ...ev, json: JSON.parse(ev.data) };
    } catch {
      yield { ...ev, json: null, parseError: true }; // show it; do not drop silently
    }
  }
}

const sleep = (ms, signal) => new Promise((resolve, reject) => {
  if (signal?.aborted) return reject(signal.reason);
  const t = setTimeout(resolve, ms);
  signal?.addEventListener('abort', () => { clearTimeout(t); reject(signal.reason); }, { once: true });
});

/**
 * Retry `attempt()` on network errors, 408/429 and 5xx with exponential backoff + full jitter, honouring
 * Retry-After. Never retries after abort, and the caller must not retry once tokens were shown (that
 * would duplicate or contradict visible text): pass started() returning true after the first token.
 */
export async function withRetry(attempt, { retries = 3, baseMs = 500, maxMs = 8000, signal, started = () => false } = {}) {
  for (let n = 0; ; n++) {
    try {
      return await attempt();
    } catch (err) {
      const aborted = err?.name === 'AbortError' || signal?.aborted;
      const status = err instanceof HttpError ? err.status : 0;
      const transient = status === 0 ? err instanceof TypeError : status === 408 || status === 429 || status >= 500;
      if (aborted || !transient || started() || n >= retries) throw err;
      const backoff = Math.random() * Math.min(maxMs, baseMs * 2 ** n);
      await sleep(Math.max(backoff, err?.retryAfterMs ?? 0), signal);
    }
  }
}
