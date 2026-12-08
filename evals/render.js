// Draws one saved or live answer the way the app does: Markdown (headings,
// dividers, lists, bold), charts between paragraphs at their offset, and the
// readability counts under it. Inlined into the review page (evals/ab.py) and
// the live page (evals/live.py).
const $ = id => document.getElementById(id);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const money = v => '$' + Number(v).toLocaleString('en-US', {minimumFractionDigits: 2, maximumFractionDigits: 2});
const COLORS = {current: 'var(--c0)', A: 'var(--c1)', AB: 'var(--c2)'};
const SHORT = {current: 'Current', A: 'A', AB: 'A+B'};

// ---- Markdown, the way the app draws replies (headings, dividers, lists, bold) ----
function inline(text, into) {
  const parts = text.split(/(\*\*[^*]+\*\*)/);
  for (const p of parts) {
    if (/^\*\*[^*]+\*\*$/.test(p)) into.appendChild(el('strong', null, p.slice(2, -2)));
    else if (p) into.appendChild(document.createTextNode(p));
  }
}
function markdown(text, into) {
  const lines = text.split('\n');
  let list = null, para = null;
  const close = () => { list = null; para = null; };
  for (const raw of lines) {
    const line = raw.replace(/\s+$/, '');
    if (!line.trim()) { close(); continue; }
    let m;
    if ((m = line.match(/^\s*#{1,6}\s+(.*)/))) { close(); const h = el('h3'); inline(m[1], h); into.appendChild(h); continue; }
    if (/^\s*-{3,}\s*$/.test(line)) { close(); into.appendChild(el('hr')); continue; }
    if ((m = line.match(/^\s*([-*]|\d+\.)\s+(.*)/))) {
      const tag = /\d/.test(m[1]) ? 'ol' : 'ul';
      if (!list || list.tagName.toLowerCase() !== tag) { para = null; list = el(tag); into.appendChild(list); }
      const li = el('li'); inline(m[2], li); list.appendChild(li); continue;
    }
    list = null;
    if (!para) { para = el('p'); into.appendChild(para); } else para.appendChild(el('br'));
    inline(line, para);
  }
}
function chart(spec) {
  const box = el('div', 'chart');
  box.appendChild(el('div', 't', spec.title || 'Chart'));
  const labels = spec.labels || [], values = ((spec.series || [])[0] || {}).values || [];
  const items = labels.map((l, i) => [l, values[i]]).filter(x => typeof x[1] === 'number');
  if (spec.share && spec.total) items.push(['Everything else', spec.total - (items[0] || [0, 0])[1]]);
  const max = Math.max(...items.map(x => Math.abs(x[1])), 1);
  items.slice(0, 12).forEach(([label, v]) => {
    const r = el('div', 'r'); r.appendChild(el('span', null, label));
    const track = el('div'); const fill = el('div', 'fill'); fill.style.width = (Math.abs(v) / max * 100) + '%';
    track.appendChild(fill); r.appendChild(track); r.appendChild(el('span', null, money(v))); box.appendChild(r);
  });
  if (items.length > 12) box.appendChild(el('div', 'more', `and ${items.length - 12} more`));
  return box;
}
function render(answer, into) {
  const text = answer.reply || '(no answer)';
  const placed = (answer.charts || []).map(c => ({c, at: Math.min(c.after ?? text.length, text.length)})).sort((a, b) => a.at - b.at);
  let from = 0;
  const body = el('div', 'md');
  for (const p of placed) { markdown(text.slice(from, p.at), body); body.appendChild(chart(p.c)); from = p.at; }
  markdown(text.slice(from), body);
  into.appendChild(body);
}
function metrics(a) {
  const s = a.style || {}, box = el('div', 'metrics');
  const row = (k, v, cls) => { box.appendChild(el('span', null, k)); box.appendChild(el('span', cls, v)); };
  if (a.passed != null) row('Fact checks', a.passed ? 'pass' : 'FAIL' + ((a.missing || []).length ? ` (missing ${a.missing.join(', ')})` : ''), a.passed ? 'good' : 'bad');
  row('Messiness', String(s.messiness ?? '-'), s.messiness >= 30 ? 'bad' : s.messiness <= 10 ? 'good' : '');
  row('Words', `${s.words ?? '-'} (budget ${s.budget ?? '-'})`, s.over_budget ? 'bad' : '');
  row('Answer first', s.answers_first == null ? '-' : s.answers_first ? 'yes' : 'no', s.answers_first === false ? 'bad' : '');
  row('Lists / bold / headings', `${s.bullets ?? 0} / ${s.bold ?? 0} / ${s.headings ?? 0}`);
  row('Repeated amounts', String((s.repeated_amounts || 0) + (s.chart_echo || 0)));
  row('Caveats', String(s.caveats ?? 0));
  if (a.route) row('Sections sent', a.route.join(', '), a.route_ok === false ? 'bad' : '');
  row('Tools', (a.tools || []).join(', ') || '-');
  if (a.seconds != null) row('Seconds', String(a.seconds));
  return box;
}
