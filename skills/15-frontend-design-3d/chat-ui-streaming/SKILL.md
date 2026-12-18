---
name: chat-ui-streaming
description: Build a streaming LLM chat UI that parses SSE and fetch streams correctly (ReadableStream + TextDecoder stream:true, CRLF and multi-line data, [DONE]), stops with AbortController, renders tokens incrementally without layout thrash, auto-scrolls only while the user is at the bottom, announces politely to screen readers, retries with backoff only before the first token, and shows tool calls, errors, stop/regenerate and token usage. Includes a framework-free ES module client, a demo page and a stdlib SSE stream validator. Use when building or fixing a chat interface, token streaming, a Stop button, text/event-stream parsing, or when streamed text arrives garbled, duplicated, cut off, or the page jumps while streaming.
license: MIT
compatibility: Python 3.10+ (stdlib only) for scripts/sse_check.py. assets/*.js run in current evergreen browsers (ES2022 modules, no dependencies, no CDN).
metadata:
  domain: 15-frontend-design-3d
  type: playbook
  tier: bronze
  hardware: cpu
  tags: frontend,chat,streaming,sse,llm,accessibility,ai-ui
  verified: "2026-12-19"
  version: "0.1.0"
---

# Chat UI Streaming

Streaming chat looks simple and fails in the details. A multi-byte character split between network chunks
turns into `�`. A CRLF split between chunks produces a phantom blank line. Retrying after tokens were
already shown duplicates text. A screen reader reads every token aloud. Auto-scroll yanks the reader back
down. This playbook builds the client in the right order and checks each part.

## When to use
- Building a chat or assistant UI that streams model output (OpenAI-compatible, Anthropic-style or your
  own SSE endpoint).
- Streamed text shows `�`, merged or duplicated chunks, a missing final sentence, or JSON parse errors.
- Adding Stop, Regenerate, retry, tool-call display, error states or token usage.

## When not to use
- Rendering the model's Markdown or HTML safely (XSS, exfiltration through image URLs):
  [safe-llm-output-rendering](../safe-llm-output-rendering/SKILL.md). Do that before you ship any Markdown.
- General accessibility audit of the page: [accessibility-audit](../accessibility-audit/SKILL.md).
- Server-side model serving and throughput: domain 10 (LLMOps) skills.

## Inputs to gather first
1. The wire format: SSE with named events (`event: delta`), OpenAI-style `data: {json}` ending in
   `data: [DONE]`, or NDJSON. Capture one real response: `curl -N <endpoint> -d '{...}' > capture.sse`.
2. Whether requests need POST bodies or auth headers. If they do, use `fetch` streaming, not `EventSource`
   (which is GET-only and cannot set headers).
3. Whether the UI renders Markdown (then also apply safe-llm-output-rendering).

## Procedure
1. **Validate the stream format first.** Most "UI bugs" are framing bugs on the server or in a proxy:
   ```bash
   python scripts/sse_check.py capture.sse              # events, comments, retry, id, problems
   python scripts/sse_check.py capture.sse --openai     # also: JSON per event, [DONE] last, nothing after it
   ```
   It applies the WHATWG parsing rules. Fix any `ERROR` before writing UI code: a missing final blank line
   means the browser discards the last event; `retry: 3s` is ignored because retry must be digits; a field
   called `DATA` or ` data` (case or leading space) is ignored.
   Also check that the response has `Content-Type: text/event-stream`, and that proxies don't buffer it
   (nginx: `X-Accel-Buffering: no`; turn compression off for the stream).
2. **Parse incrementally** with `assets/stream-client.js` (`streamChat`, `SSEParser`, `readSSE`) or the
   same rules:
   - Read `response.body.getReader()` and decode with `new TextDecoder()` and
     `decoder.decode(chunk, { stream: true })`, then call `decoder.decode()` once at the end. Never decode
     each chunk on its own.
   - Split lines on CRLF, LF or lone CR. Keep a trailing `\r` until the next chunk shows whether `\n`
     follows it.
   - Lines starting with `:` are comments (keep-alives). Split `field: value` on the first colon and drop
     one leading space. Join multiple `data:` lines with `\n`. A blank line dispatches the event. An
     empty data buffer dispatches nothing.
   - Handle `data: [DONE]` as end of stream, not as JSON. If a `data` payload fails `JSON.parse`, show an
     error marker; don't drop the chunk silently.
3. **Cancel with AbortController.** Create one controller per request, pass its `signal` to `fetch`, and
   have the Stop button call `abort()`. Treat `AbortError` as "stopped by user": keep the partial text and
   mark it stopped, but don't show it as a failure. When you stop reading early, cancel the reader so the
   connection closes. Abort on unmount and route change, and before you send a new message.
4. **Render without layout thrash.**
   - Append tokens to a buffer and flush once per `requestAnimationFrame`, not once per token.
   - While streaming, append to a text node (`text.appendData(...)`) or re-render only the last Markdown
     block. Don't re-parse and replace the whole message on every token.
   - Reserve space for the composer and status line with a fixed layout, so the page doesn't move. Use
     `overflow-wrap: anywhere` for long URLs and code.
5. **Auto-scroll only while the reader is at the bottom.** On `scroll`, set
   `stick = scrollHeight - scrollTop - clientHeight < ~48px`. Scroll on flush only while `stick` is true.
   When it is false, show a "Jump to latest" button. Sending a message re-enables `stick`.
6. **Accessibility.**
   - Don't make the streaming message itself a live region. Use one visually hidden
     `aria-live="polite"` region and update it in batches: on completion, or per sentence or paragraph for
     long answers. Never update it per token, and never use `assertive` for content.
   - Use `role="alert"` only for errors.
   - The Stop button must be keyboard reachable while streaming. Keep focus in the composer, and use
     `isComposing` so Enter doesn't send mid-IME.
7. **Retry with backoff, only before the first token.** Retry network errors, 408, 429 and 5xx with
   exponential backoff and full jitter, honour `Retry-After`, and cap the attempts (3). Once any token is
   shown, don't retry automatically; show the error with a Retry or Regenerate action instead. Never retry
   after an abort.
8. **Show the rest of the turn.** Render tool calls as collapsible blocks (name plus arguments as text),
   with a running/done/error state. Put errors inline under the message with a human message (rate limit,
   server error, connection). Regenerate replaces the last assistant turn. Show token usage when the API
   sends it (`usage` event, or the final chunk's `usage`).
9. **Try the demo.** Serve the folder (`python -m http.server` inside `assets/`) and open `chat.html`. By
   default it streams from an in-page mock through the real parser, with a CRLF split across chunks. Add
   `?endpoint=/api/chat` to stream from your own same-origin endpoint.

## Verification
- `python scripts/sse_check.py capture.sse [--openai]` exits 0 on real captures from your server and
  through your production proxy.
- Throttle the network to "Slow 3G" in DevTools: text with emoji or CJK has no `�`, and the last sentence
  is present.
- Press Stop mid-stream: the request shows as cancelled in the Network panel, the partial text stays, and
  there is no error banner.
- Scroll up mid-stream: the view stays put, and "Jump to latest" appears.
- Screen reader (NVDA/VoiceOver): the answer is announced once, politely. It is not spoken token by token.
- Kill the server mid-stream: an inline error appears, and no duplicate text appears.

## Common mistakes
- `decoder.decode(chunk)` without `{ stream: true }`: multi-byte characters break at chunk boundaries.
- Splitting on `\n\n` only: CRLF streams, lone CR and comments break the parser.
- Treating each network chunk as one event. Chunks and events are unrelated.
- Using `EventSource` for POST with auth headers (it can't), or forgetting that `EventSource` auto-reconnects
  and re-runs the prompt.
- `innerHTML += token`: it re-parses the whole message on every token (slow), and it is an XSS sink.
- An `aria-live="assertive"` region on the message: the reader interrupts itself on every token.
- Automatic retry after partial output: the answer appears twice or contradicts itself.

## Security notes
- Model output is untrusted. Insert it as text (`textContent` / text nodes). If you render Markdown, follow
  [safe-llm-output-rendering](../safe-llm-output-rendering/SKILL.md) (sanitiser, link and image policy, CSP).
- `chat.html` ships with a strict CSP (`script-src 'self'`, no inline script, `connect-src 'self'`, no CDN).
  Keep it that way, and keep API keys on the server: the browser talks only to your own endpoint, which
  holds the provider key.
- Tool-call arguments shown to users can contain injected content: render them as text, never as HTML.
- `sse_check.py` reads a local capture only; it does not connect anywhere.

## References
- WHATWG HTML, Server-sent events (event stream format and interpretation):
  https://html.spec.whatwg.org/multipage/server-sent-events.html
- MDN: Using readable streams; TextDecoder `decode(..., { stream: true })`; AbortController.
- WAI-ARIA live regions (`aria-live="polite"`): https://www.w3.org/WAI/ARIA/apg/
- `assets/stream-client.js` (parser, fetch streaming, abort, retry), `assets/chat.html` + `assets/chat-demo.js`
  (wiring), `assets/*.example.sse` (valid, OpenAI-style and broken captures).
