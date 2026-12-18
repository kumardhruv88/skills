// chat-demo.js: wiring for chat.html. Plain DOM, text-only rendering (see safe-llm-output-rendering for Markdown).
import { streamChat, withRetry, HttpError } from './stream-client.js';

const $ = (id) => document.getElementById(id);
const log = $('log'), form = $('composer'), input = $('prompt');
const sendBtn = $('send'), stopBtn = $('stop'), regenBtn = $('regen'), jump = $('jump'), announcer = $('announcer');
const endpoint = new URLSearchParams(location.search).get('endpoint'); // same-origin path, e.g. /api/chat
const history = [];
let ctrl = null;

// ---- auto-scroll that respects the reader: follow only while they are at the bottom
let stick = true;
log.addEventListener('scroll', () => {
  stick = log.scrollHeight - log.scrollTop - log.clientHeight < 48;
  jump.hidden = stick || !ctrl;
});
jump.addEventListener('click', () => { stick = true; log.scrollTop = log.scrollHeight; jump.hidden = true; });

// ---- batched rendering: tokens are buffered and flushed once per animation frame
function renderer(node) {
  const text = document.createTextNode('');
  node.append(text);
  let pending = '', scheduled = false, spoken = 0;
  const flush = () => {
    scheduled = false;
    text.appendData(pending); // text only: no innerHTML, no re-parse of the whole message
    pending = '';
    if (stick) log.scrollTop = log.scrollHeight;
    else jump.hidden = false;
  };
  return {
    push(t) { pending += t; if (!scheduled) { scheduled = true; requestAnimationFrame(flush); } },
    finish(note) {
      flush();
      const full = text.data;
      announcer.textContent = note ?? full.slice(spoken).slice(0, 500); // one polite announcement
      spoken = full.length;
    },
  };
}

function bubble(role, content = '') {
  const el = document.createElement('div');
  el.className = 'msg';
  el.dataset.role = role;
  el.textContent = content;
  log.append(el);
  if (stick) log.scrollTop = log.scrollHeight;
  return el;
}

function setBusy(busy) {
  sendBtn.hidden = busy;
  stopBtn.hidden = !busy;
  regenBtn.hidden = busy || history.length === 0;
  input.disabled = busy;
  if (!busy) jump.hidden = true;
}

async function run() {
  ctrl = new AbortController();
  setBusy(true);
  const el = bubble('assistant');
  el.dataset.state = 'streaming';
  const out = renderer(el);
  let answer = '', gotToken = false;
  try {
    const events = await withRetry(async () => {
      const it = streamChat(endpoint || '/mock', { messages: history }, {
        signal: ctrl.signal, fetchImpl: endpoint ? undefined : mockFetch,
      });
      const first = await it.next(); // retry only covers connecting, never after text is shown
      return { first, it };
    }, { signal: ctrl.signal, started: () => gotToken });
    for (let r = events.first; !r.done; r = await events.it.next()) {
      const ev = r.value;
      const delta = ev.json?.choices?.[0]?.delta?.content ?? (ev.type === 'delta' ? ev.json?.text : undefined);
      if (typeof delta === 'string') { gotToken = true; answer += delta; out.push(delta); }
      else if (ev.type === 'tool_call') toolCall(el, ev.json);
      else if (ev.type === 'usage' || ev.json?.usage) usage(el, ev.json?.usage ?? ev.json);
      else if (ev.parseError) errorNote(el, 'Received a malformed chunk; the answer may be incomplete.');
    }
    out.finish();
  } catch (err) {
    if (err?.name === 'AbortError') out.finish('Stopped.');
    else {
      out.finish('Error.');
      const msg = err instanceof HttpError && err.status === 429 ? 'Rate limited. Try again shortly.'
        : err instanceof HttpError ? `Server error (${err.status}).` : 'Connection failed.';
      errorNote(el, msg);
    }
  } finally {
    el.dataset.state = 'done';
    if (answer) history.push({ role: 'assistant', content: answer });
    ctrl = null;
    setBusy(false);
  }
}

function toolCall(el, call) {
  const d = document.createElement('details');
  d.className = 'tool';
  const s = document.createElement('summary');
  s.textContent = `Tool call: ${String(call?.name ?? 'unknown')}`;
  const pre = document.createElement('pre');
  pre.textContent = JSON.stringify(call?.arguments ?? {}, null, 2);
  d.append(s, pre);
  el.append(d);
}

function usage(el, u) {
  const p = document.createElement('p');
  p.className = 'usage';
  p.textContent = `Tokens: ${Number(u?.input_tokens ?? u?.prompt_tokens ?? 0)} in, ` +
    `${Number(u?.output_tokens ?? u?.completion_tokens ?? 0)} out`;
  el.after(p);
}

function errorNote(el, text) {
  const p = document.createElement('p');
  p.className = 'error';
  p.setAttribute('role', 'alert'); // errors are the one thing worth interrupting for
  p.textContent = text;
  el.after(p);
}

form.addEventListener('submit', (e) => {
  e.preventDefault();
  const text = input.value.trim();
  if (!text || ctrl) return;
  history.push({ role: 'user', content: text });
  bubble('user', text);
  input.value = '';
  stick = true;
  run();
});
input.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.requestSubmit(); }
});
stopBtn.addEventListener('click', () => ctrl?.abort());
regenBtn.addEventListener('click', () => {
  if (history.at(-1)?.role === 'assistant') history.pop();
  run();
});

// ---- offline mock: a real Response with a chunked text/event-stream body (CRLF split across chunks)
function mockFetch(_url, { signal }) {
  const reply = 'Streaming works: tokens arrive in small chunks, are batched per frame, and Stop aborts the request.';
  const frames = [': connected\r', '\n\r\n'];
  for (const word of reply.split(/(?<= )/)) {
    frames.push(`data: ${JSON.stringify({ choices: [{ delta: { content: word } }] })}\r\n\r\n`);
  }
  frames.push('event: usage\r\ndata: {"input_tokens": 12, "output_tokens": 18}\r\n\r\n', 'data: [DONE]\r\n\r\n');
  const enc = new TextEncoder();
  const body = new ReadableStream({
    async pull(c) {
      if (!frames.length) return c.close();
      await new Promise((r) => setTimeout(r, 60));
      if (signal?.aborted) return c.error(signal.reason);
      c.enqueue(enc.encode(frames.shift()));
    },
  });
  return Promise.resolve(new Response(body, { headers: { 'Content-Type': 'text/event-stream' } }));
}
