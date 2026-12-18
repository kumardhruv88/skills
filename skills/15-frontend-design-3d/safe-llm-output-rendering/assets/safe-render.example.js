// Reference: render untrusted model Markdown safely in the browser.
// markdown-it with raw HTML off -> DOMPurify allowlist -> link/image policy hook -> Trusted Types sink.
import MarkdownIt from 'markdown-it';
import DOMPurify from 'dompurify';

const md = new MarkdownIt({ html: false, linkify: true }); // html: false is the default; keep it explicit
const IMAGE_HOSTS = new Set(['cdn.myapp.example']); // images auto-load: only hosts you control
const LINK_PROTOCOLS = new Set(['https:']); // add 'mailto:' only if you need it

function policyHook(node) {
  if (node.tagName === 'A' && node.hasAttribute('href')) {
    let url;
    try { url = new URL(node.getAttribute('href'), location.href); } catch { url = null; }
    if (!url || !LINK_PROTOCOLS.has(url.protocol)) { node.removeAttribute('href'); return; }
    node.setAttribute('target', '_blank');
    node.setAttribute('rel', 'noopener noreferrer nofollow');
  }
  if (node.tagName === 'IMG') {
    let url;
    try { url = new URL(node.getAttribute('src') || '', location.href); } catch { url = null; }
    if (!url || url.protocol !== 'https:' || !IMAGE_HOSTS.has(url.hostname)) {
      node.replaceWith(document.createTextNode(`[image removed: ${node.getAttribute('alt') || 'untrusted host'}]`));
    }
  }
}

export function renderModelMarkdown(text, el) {
  // Hooks are global to the DOMPurify instance: add, sanitise, remove, so other callers are unaffected.
  DOMPurify.addHook('afterSanitizeAttributes', policyHook);
  try {
    const clean = DOMPurify.sanitize(md.render(text), {
      USE_PROFILES: { html: true }, // no SVG/MathML
      FORBID_TAGS: ['style', 'form', 'input', 'button', 'textarea', 'select'],
      FORBID_ATTR: ['style'],
      RETURN_TRUSTED_TYPE: true, // TrustedHTML where the browser supports Trusted Types
    });
    el.innerHTML = clean; // sanitised on the line above: the only HTML sink in the app
  } finally {
    DOMPurify.removeHook('afterSanitizeAttributes');
  }
}

export function renderStreamingText(text, el) {
  el.textContent = text; // while tokens stream: plain text; render Markdown on completion or per block
}
