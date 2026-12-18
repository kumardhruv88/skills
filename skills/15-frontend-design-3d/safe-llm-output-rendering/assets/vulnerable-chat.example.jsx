// DELIBERATELY VULNERABLE fixture for render_audit.py: every pattern here is a bug. Do not copy.
import { marked } from 'marked';
import MarkdownIt from 'markdown-it';

const md = new MarkdownIt({ html: true, linkify: true });

export function Message({ text }) {
  return <div className="msg" dangerouslySetInnerHTML={{ __html: marked.parse(text) }} />;
}

export function appendReply(el, reply) {
  el.innerHTML += md.render(reply);
}

export function Source({ url, title }) {
  return <a href={url} target="_blank">{title}</a>;
}

export const helpLink = '<a href="javascript:openHelp()">help</a>';
