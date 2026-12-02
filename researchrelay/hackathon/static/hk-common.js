/* Shared helpers for the hackathon pages. No dependencies, no innerHTML: all text is inserted as text nodes. */
'use strict';

const HK = (() => {
  async function api(method, path, body) {
    const options = { method, credentials: 'same-origin', headers: { 'X-Hackathon': '1' } };
    if (body !== undefined) {
      options.headers['Content-Type'] = 'application/json';
      options.body = JSON.stringify(body);
    }
    let response;
    try {
      response = await fetch(path, options);
    } catch (error) {
      throw new Error('Network problem. Check your connection and try again.');
    }
    let data = null;
    try { data = await response.json(); } catch (error) { data = null; }
    if (!response.ok) {
      let detail = data && data.detail;
      if (Array.isArray(detail)) detail = detail.map((d) => `${(d.loc || []).slice(-1)[0] || 'value'}: ${d.msg}`).join('; ');
      const error = new Error(detail || `Request failed (${response.status})`);
      error.status = response.status;
      throw error;
    }
    return data;
  }

  /* h('div', {class: 'x', onclick: fn}, 'text', child) */
  function h(tag, attrs, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs || {})) {
      if (value === null || value === undefined || value === false) continue;
      if (key === 'class') node.className = value;
      else if (key === 'text') node.textContent = value;
      else if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
      else if (key === 'value') node.value = value;
      else if (key === 'checked' || key === 'disabled' || key === 'selected' || key === 'hidden' || key === 'open') node[key] = Boolean(value);
      else node.setAttribute(key, value === true ? '' : value);
    }
    append(node, children);
    return node;
  }

  function append(node, children) {
    for (const child of children.flat(Infinity)) {
      if (child === null || child === undefined || child === false) continue;
      node.appendChild(child instanceof Node ? child : document.createTextNode(String(child)));
    }
    return node;
  }

  function clear(node, ...children) {
    while (node.firstChild) node.removeChild(node.firstChild);
    return append(node, children);
  }

  /* ---------- Markdown: a safe subset rendered straight to DOM nodes ---------- */
  const INLINE = /(`[^`]+`)|(\*\*[^*]+\*\*)|(\*[^*\s][^*]*\*)|(\[[^\]]+\]\((?:https?:\/\/|\/)[^\s)]+\))|(https?:\/\/[^\s<>()]+[^\s<>().,;:!?'"])/g;

  function inline(text) {
    const out = [];
    let last = 0;
    text.replace(INLINE, (match, code, bold, italic, link, bare, offset) => {
      if (offset > last) out.push(document.createTextNode(text.slice(last, offset)));
      if (code) out.push(h('code', { text: code.slice(1, -1) }));
      else if (bold) out.push(h('strong', {}, inline(bold.slice(2, -2))));
      else if (italic) out.push(h('em', {}, inline(italic.slice(1, -1))));
      else if (link) {
        const label = link.slice(1, link.indexOf(']('));
        const href = link.slice(link.indexOf('](') + 2, -1);
        out.push(h('a', { href, target: '_blank', rel: 'noopener noreferrer' }, label));
      } else if (bare) out.push(h('a', { href: bare, target: '_blank', rel: 'noopener noreferrer' }, bare));
      last = offset + match.length;
      return match;
    });
    if (last < text.length) out.push(document.createTextNode(text.slice(last)));
    return out;
  }

  function cells(line) {
    return line.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map((c) => c.trim());
  }

  /* Interactive lesson visuals register here (hk-visuals.js); md() draws them only when asked to. */
  const visuals = {};

  function visual(name, json) {
    let options = null;
    try { options = JSON.parse(json || '{}'); } catch (error) { options = null; }
    const make = visuals[name];
    if (make && options && typeof options === 'object') {
      try { return make(options); } catch (error) { /* fall through to the notice */ }
    }
    return h('p', { class: 'notice warn', text: `The interactive visual “${name}” could not be shown here.` });
  }

  /* md(text) renders a safe Markdown subset; md(text, { visuals: true }) also draws ```visual blocks (lesson content only). */
  function md(source, options) {
    const root = h('div', { class: 'md' });
    const lines = String(source || '').replace(/\r\n/g, '\n').split('\n');
    let i = 0;
    while (i < lines.length) {
      const line = lines[i];
      const fence = line.match(/^\s*(```|~~~)\s*([\w+-]*)\s*(.*)$/);
      if (fence) {
        const body = [];
        i += 1;
        while (i < lines.length && !lines[i].trim().startsWith(fence[1])) { body.push(lines[i]); i += 1; }
        i += 1;
        if (fence[2] === 'visual' && options && options.visuals) root.appendChild(visual(fence[3].trim(), body.join('\n')));
        else root.appendChild(h('pre', {}, h('code', { text: body.join('\n') })));
        continue;
      }
      const heading = line.match(/^(#{1,4})\s+(.*)$/);
      if (heading) {
        root.appendChild(h(`h${Math.min(4, heading[1].length + 1)}`, {}, inline(heading[2])));
        i += 1;
        continue;
      }
      if (/^\s*\|.*\|\s*$/.test(line) && i + 1 < lines.length && /^\s*\|?[\s:|-]+\|?\s*$/.test(lines[i + 1])) {
        const head = cells(line);
        const rows = [];
        i += 2;
        while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) { rows.push(cells(lines[i])); i += 1; }
        root.appendChild(h('div', { class: 'table-wrap' }, h('table', {},
          h('thead', {}, h('tr', {}, head.map((c) => h('th', {}, inline(c))))),
          h('tbody', {}, rows.map((r) => h('tr', {}, r.map((c) => h('td', {}, inline(c)))))))));
        continue;
      }
      if (/^\s*([-*]|\d+\.)\s+/.test(line)) {
        const ordered = /^\s*\d+\./.test(line);
        const list = h(ordered ? 'ol' : 'ul');
        while (i < lines.length && /^\s*([-*]|\d+\.)\s+/.test(lines[i])) {
          let item = lines[i].replace(/^\s*([-*]|\d+\.)\s+/, '');
          i += 1;
          while (i < lines.length && /^\s{2,}\S/.test(lines[i]) && !/^\s*([-*]|\d+\.)\s+/.test(lines[i])) { item += ' ' + lines[i].trim(); i += 1; }
          list.appendChild(h('li', {}, inline(item)));
        }
        root.appendChild(list);
        continue;
      }
      if (/^>\s?/.test(line)) {
        const quote = [];
        while (i < lines.length && /^>\s?/.test(lines[i])) { quote.push(lines[i].replace(/^>\s?/, '')); i += 1; }
        root.appendChild(h('blockquote', {}, inline(quote.join(' '))));
        continue;
      }
      if (!line.trim()) { i += 1; continue; }
      const paragraph = [];
      while (i < lines.length && lines[i].trim() && !/^(#{1,4}\s|\s*```|\s*~~~|\s*([-*]|\d+\.)\s+|>|\s*\|)/.test(lines[i])) {
        paragraph.push(lines[i].trim());
        i += 1;
      }
      if (!paragraph.length) { paragraph.push(lines[i].trim()); i += 1; }
      root.appendChild(h('p', {}, inline(paragraph.join(' '))));
    }
    return root;
  }

  /* ---------- time ---------- */
  function local(ts, tz, withDate = true) {
    if (!ts) return '';
    const options = withDate ? { weekday: 'short', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' } : { hour: '2-digit', minute: '2-digit' };
    try { return new Intl.DateTimeFormat(undefined, { ...options, timeZone: tz || undefined }).format(new Date(ts * 1000)); }
    catch (error) { return new Date(ts * 1000).toLocaleString(); }
  }

  function until(ts, now) {
    let seconds = Math.max(0, Math.round(ts - now));
    const days = Math.floor(seconds / 86400); seconds -= days * 86400;
    const hours = Math.floor(seconds / 3600); seconds -= hours * 3600;
    const minutes = Math.floor(seconds / 60);
    if (days) return `${days}d ${hours}h`;
    if (hours) return `${hours}h ${minutes}m`;
    return `${minutes}m`;
  }

  function ago(ts) {
    const seconds = Math.max(0, Date.now() / 1000 - ts);
    if (seconds < 60) return 'just now';
    if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`;
    if (seconds < 86400) return `${Math.floor(seconds / 3600)} h ago`;
    return `${Math.floor(seconds / 86400)} d ago`;
  }

  /* ---------- feedback ---------- */
  function toast(message, kind) {
    let box = document.querySelector('.toasts');
    if (!box) { box = h('div', { class: 'toasts', role: 'status', 'aria-live': 'polite' }); document.body.appendChild(box); }
    const item = h('div', { class: `toast ${kind || ''}`, text: message });
    box.appendChild(item);
    setTimeout(() => item.remove(), kind === 'err' ? 7000 : 3500);
  }

  async function run(button, task, success) {
    if (button) button.disabled = true;
    try {
      const result = await task();
      if (success) toast(success);
      return result;
    } catch (error) {
      toast(error.message, 'err');
      return undefined;
    } finally {
      if (button) button.disabled = false;
    }
  }

  function dialog(title, body, actions) {
    const box = h('dialog', { 'aria-label': title },
      h('div', { class: 'dialog-body' }, h('h2', { text: title }), body),
      h('div', { class: 'dialog-actions' }, actions || [], h('button', { class: 'btn', onclick: () => box.close(), text: 'Close' })));
    box.addEventListener('close', () => box.remove());
    document.body.appendChild(box);
    box.showModal();
    return box;
  }

  async function copy(text) {
    try { await navigator.clipboard.writeText(text); toast('Copied'); }
    catch (error) { toast('Copy failed; select the text and copy it manually', 'err'); }
  }

  function field(label, input, hint) {
    const id = input.id || `f-${Math.random().toString(36).slice(2, 9)}`;
    input.id = id;
    return h('div', { class: 'field' }, h('label', { for: id, text: label }), input, hint ? h('small', { class: 'muted', text: hint }) : null);
  }

  function stars(value, onPick) {
    const box = h('span', { class: 'stars', role: 'group', 'aria-label': 'Rating from 1 to 5' });
    for (let n = 1; n <= 5; n += 1) {
      box.appendChild(h('button', { type: 'button', class: n <= value ? 'on' : '', 'aria-label': `${n} of 5`, text: '★',
        onclick: () => { [...box.children].forEach((b, i) => b.classList.toggle('on', i < n)); onPick(n); } }));
    }
    return box;
  }

  const LEVELS = {
    beginner: ['New to AI agents', 'I have used chat assistants but not built with them.'],
    intermediate: ['Some experience', 'I have called an LLM API or used coding agents.'],
    advanced: ['Experienced', 'I have built agents, tools or MCP servers.'],
  };

  /* ---------- small visuals ---------- */
  const SVG = 'http://www.w3.org/2000/svg';
  const ICONS = {
    plus: 'M12 5v14M5 12h14', check: 'M20 6 9 17l-5-5', x: 'M18 6 6 18M6 6l12 12', left: 'M19 12H5M12 19l-7-7 7-7', right: 'M5 12h14M12 5l7 7-7 7',
    screen: 'M3 4h18v12H3zM8 20h8M12 16v4', copy: 'M9 9h11v11H9zM5 15H4V4h11v1', download: 'M12 3v12M7 10l5 5 5-5M5 21h14',
    trash: 'M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14', refresh: 'M21 12a9 9 0 1 1-3-6.7L21 8M21 3v5h-5', more: 'M5 12h.01M12 12h.01M19 12h.01',
    spark: 'M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z', message: 'M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z',
    book: 'M4 19.5A2.5 2.5 0 0 1 6.5 17H20V3H6.5A2.5 2.5 0 0 0 4 5.5zM4 19.5A2.5 2.5 0 0 0 6.5 22H20v-5', clock: 'M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20zM12 6v6l4 2',
    users: 'M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75',
    expand: 'M8 3H5a2 2 0 0 0-2 2v3M21 8V5a2 2 0 0 0-2-2h-3M3 16v3a2 2 0 0 0 2 2h3M16 21h3a2 2 0 0 0 2-2v-3', play: 'M6 4l14 8-14 8z',
    pause: 'M7 4v16M17 4v16', bell: 'M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9M13.7 21a2 2 0 0 1-3.4 0', link: 'M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7',
    trophy: 'M8 21h8M12 17v4M7 4h10v5a5 5 0 0 1-10 0zM17 5h3v2a3 3 0 0 1-3 3M7 5H4v2a3 3 0 0 0 3 3', bolt: 'M13 2 3 14h9l-1 8 10-12h-9z',
  };

  function icon(name) {
    const svg = document.createElementNS(SVG, 'svg');
    svg.setAttribute('class', 'icon');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('aria-hidden', 'true');
    const path = document.createElementNS(SVG, 'path');
    path.setAttribute('d', ICONS[name] || '');
    svg.appendChild(path);
    return svg;
  }

  /* A circular progress meter; fraction is 0..1. */
  function ring(fraction, label) {
    const r = 37, length = 2 * Math.PI * r;
    const svg = document.createElementNS(SVG, 'svg');
    svg.setAttribute('viewBox', '0 0 84 84');
    svg.setAttribute('aria-hidden', 'true');
    for (const cls of ['track', 'fill']) {
      const circle = document.createElementNS(SVG, 'circle');
      for (const [k, v] of Object.entries({ cx: 42, cy: 42, r, class: cls })) circle.setAttribute(k, String(v));
      if (cls === 'fill') {  // starts empty and fills, through the stylesheet's transition
        circle.setAttribute('stroke-dasharray', String(length));
        circle.style.strokeDashoffset = String(length);
        const target = String(length * (1 - Math.max(0, Math.min(1, fraction))));
        requestAnimationFrame(() => requestAnimationFrame(() => { circle.style.strokeDashoffset = target; }));
      }
      svg.appendChild(circle);
    }
    return h('div', { class: 'ring', role: 'img', 'aria-label': `${Math.round(fraction * 100)}% complete` }, svg, h('span', { class: 'ring-label', text: label }));
  }

  function initials(name) {
    const parts = String(name || '?').trim().split(/\s+/);
    return ((parts[0] || '?')[0] + (parts.length > 1 ? parts[parts.length - 1][0] : '')).toUpperCase();
  }

  /* Format join and personal codes as ABCD-EFGH-JKLM while typing; the server ignores the dashes. */
  function codeInput(input) {
    input.addEventListener('input', () => {
      const raw = input.value.toUpperCase().replace(/[^A-Z0-9]/g, '').slice(0, 24);
      input.value = raw.replace(/(.{4})(?=.)/g, '$1-');
    });
    return input;
  }

  function autoGrow(textarea, max = 160) {
    const fit = () => { textarea.style.height = 'auto'; textarea.style.height = `${Math.min(max, textarea.scrollHeight + 2)}px`; };
    textarea.addEventListener('input', fit);
    return fit;
  }

  /* 1:05:09 or 12:04, for big on-screen countdowns. */
  function clock(seconds) {
    const s = Math.max(0, Math.round(seconds));
    const hh = Math.floor(s / 3600), mm = Math.floor((s % 3600) / 60), ss = s % 60;
    const pad = (n) => String(n).padStart(2, '0');
    return hh ? `${hh}:${pad(mm)}:${pad(ss)}` : `${mm}:${pad(ss)}`;
  }

  return { api, h, append, clear, md, visuals, local, until, ago, toast, run, dialog, copy, field, stars, LEVELS, icon, ring, initials, codeInput, autoGrow, clock,
    get: (p) => api('GET', p), post: (p, b) => api('POST', p, b || {}), put: (p, b) => api('PUT', p, b), patch: (p, b) => api('PATCH', p, b),
    del: (p) => api('DELETE', p) };
})();
