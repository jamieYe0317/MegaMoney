// Hand-drawn charts for the picture under an answer (src/illustrate.py picks
// what goes in them). Everything is drawn with rough.js (vendor/rough.js):
// scribbled fills over a wash of colour, wobbly outlines, handwriting, and a
// pen stroke that draws itself in. Numbers come from the spec and are only
// drawn here, never computed.
//
//   sketchChart(spec) -> <svg>     spec: {type, title, labels, series: [{name, values}]}
//   types: hbar (a ranking), bar (months or dates), line (months), donut (parts of a whole)
(function () {
  const NS = 'http://www.w3.org/2000/svg';
  const INK = '#2b2a26', FAINT = '#8a8578', GRID = '#ebe5d6', ACCENT = '#e8590c';
  const COLORS = ['#ff8fab', '#ffb561', '#f4cf4b', '#86d39a', '#74c0fc', '#b197fc'];
  const SERIES = ['#74c0fc', '#ffb561', '#86d39a', '#b197fc'];
  const OTHER = '#cfcabd';
  const FONT = '"Chalkboard SE", "Bradley Hand", "Comic Sans MS", "Segoe Print", cursive';
  const W = 600;

  // Every rough.js fill pattern, each with the spacing and line weight that suit it.
  const PATTERNS = [{fillStyle: 'solid'},
                    {fillStyle: 'hachure', hachureGap: 4.6, fillWeight: 2.1},
                    {fillStyle: 'cross-hatch', hachureGap: 6.5, fillWeight: 1.3},
                    {fillStyle: 'zigzag', hachureGap: 6, fillWeight: 1.6},
                    {fillStyle: 'zigzag-line', hachureGap: 7, fillWeight: 1.3},
                    {fillStyle: 'dashed', hachureGap: 5.5, fillWeight: 1.9},
                    {fillStyle: 'dots', hachureGap: 8, fillWeight: 2.2}];

  const tighter = (pattern, gap) => pattern.hachureGap ? {...pattern, hachureGap: Math.min(pattern.hachureGap, gap)} : pattern;
  // The fills of one drawing, here and in static/bubbles.js: roughFills() gives a
  // picker, and each call to it gives the next fill. The patterns come in a random
  // order and are taken in turn, so no two neighbours match until every pattern has
  // been used, each at a slant of its own. `gap` caps the spacing, for a small mark.
  window.roughFills = () => {
    const list = PATTERNS.slice();
    for (let i = list.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [list[i], list[j]] = [list[j], list[i]];
    }
    let taken = 0;
    return (gap = Infinity) => ({hachureAngle: Math.round(Math.random() * 150 - 75),
                                 ...tighter(list[taken++ % list.length], gap)});
  };

  const css = document.createElement('style');
  css.textContent = `
    .viz.sketch { background: none; border: 0; padding: 0; }
    .sketch-svg text { font-family: ${FONT}; fill: ${INK}; }
    .sketch-svg .draw path { stroke-dasharray: 1; stroke-dashoffset: 1;
                             animation: sketch-draw .7s ease-out forwards; animation-delay: var(--d, 0s); }
    .sketch-svg .wash, .sketch-svg .late { opacity: 0; animation: sketch-fade .5s ease-out forwards;
                                           animation-delay: var(--d, 0s); }
    @keyframes sketch-draw { to { stroke-dashoffset: 0; } }
    @keyframes sketch-fade { to { opacity: 1; } }
    @media (prefers-reduced-motion: reduce) {
      .sketch-svg .draw path { animation: none; stroke-dashoffset: 0; }
      .sketch-svg .wash, .sketch-svg .late { animation: none; opacity: 1; }
    }`;
  document.head.appendChild(css);

  function node(tag, attrs, text) {
    const n = document.createElementNS(NS, tag);
    for (const k in attrs) n.setAttribute(k, attrs[k]);
    if (text !== undefined) n.textContent = text;
    return n;
  }
  const usd = n => n.toLocaleString('en-US', {style: 'currency', currency: 'USD',
    maximumFractionDigits: Math.abs(n) >= 100 ? 0 : 2, minimumFractionDigits: Math.abs(n) >= 100 ? 0 : 2});
  const exact = n => n.toLocaleString('en-US', {style: 'currency', currency: 'USD'});
  const short = n => n >= 1e6 ? `$${+(n / 1e6).toFixed(1)}M` : n >= 1e3 ? `$${+(n / 1e3).toFixed(n >= 1e4 ? 0 : 1)}k` : `$${Math.round(n)}`;
  const isMonth = l => /^\d{4}-\d{2}$/.test(l);
  const monthName = (l, long) => new Date(l + '-01T00:00').toLocaleDateString(undefined,
    long ? {month: 'long', year: 'numeric'} : {month: 'short'});
  const name = l => isMonth(l) ? monthName(l)
    : l.includes('_') || (l === l.toUpperCase() && /[A-Z]/.test(l))
      ? l.toLowerCase().replaceAll('_', ' ').replace(/^./, c => c.toUpperCase()) : l;
  const cut = (text, n) => text.length > n ? text.slice(0, n - 1) + '…' : text;
  const colorOf = (label, i) => label === 'Other' ? OTHER : COLORS[i % COLORS.length];
  function niceMax(top) {
    const pow = 10 ** Math.floor(Math.log10(top || 1));
    return [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10].map(m => m * pow).find(v => v >= top);
  }

  // One drawing: the svg, a rough.js pen for it, and helpers that add marks in
  // the order they should appear.
  function sheet(spec, height) {
    const svg = node('svg', {viewBox: `0 0 ${W} ${height}`, class: 'sketch-svg', role: 'img', 'aria-label': spec.title});
    svg.style.cssText = 'display:block;width:100%;height:auto;overflow:visible';
    const pen = window.rough.svg(svg);
    let order = 0;
    const delay = () => `${(0.06 * order++).toFixed(2)}s`;
    // A mark made of pen strokes, drawn in after the ones before it.
    const draw = (shape, tip) => {
      const g = svg.appendChild(node('g', {class: 'draw'}));
      g.style.setProperty('--d', delay());
      for (const path of shape.querySelectorAll('path')) path.setAttribute('pathLength', 1);
      g.appendChild(shape);
      if (tip) g.appendChild(node('title', {}, tip));
      return g;
    };
    // A soft wash of colour under a scribbled fill.
    const wash = (shape, tip) => {
      shape.setAttribute('class', 'wash');
      shape.style.setProperty('--d', `${(0.06 * order).toFixed(2)}s`);
      if (tip) shape.appendChild(node('title', {}, tip));
      return svg.appendChild(shape);
    };
    const write = (x, y, text, attrs = {}) => svg.appendChild(node('text', {x, y, 'font-size': 13, ...attrs}, text));
    const late = n => { n.setAttribute('class', 'late'); n.style.setProperty('--d', `${(0.06 * order + 0.3).toFixed(2)}s`); return n; };
    // A mark's pen settings: `fill` is one of this drawing's fills (see roughFills).
    const fill = window.roughFills();
    const scribble = (color, seed, fill, more = {}) => ({roughness: 1.3, bowing: 1.1, stroke: INK, strokeWidth: 1.5,
      fill: color, ...fill, seed, ...more});
    // The title, underlined by hand.
    write(2, 20, cut(spec.title, 62), {'font-size': 17, 'font-weight': 700});
    draw(pen.line(2, 28, Math.min(W - 4, 16 + 9.2 * Math.min(62, spec.title.length)), 29,
                  {roughness: 1.6, stroke: ACCENT, strokeWidth: 2.2, seed: 7}));
    return {svg, pen, draw, wash, write, late, scribble, fill};
  }

  // A row of little squares saying which colour is which, each in its series' fill.
  function legend(s, names, colors, y, fills) {
    let x = 4;
    names.forEach((label, j) => {
      s.draw(s.pen.rectangle(x, y - 11, 12, 12, s.scribble(colors[j], 40 + j, tighter(fills[j], 3), {roughness: 1})));
      s.write(x + 18, y, label, {'font-size': 12.5});
      x += 34 + 7.4 * label.length;
    });
  }

  // ---- A ranking: one bar a name, the biggest circled ---------------------------
  function ranking(spec) {
    const values = spec.series[0].values.map(v => Math.abs(v)), n = values.length;
    const row = 34, top = 44, left = 176, right = 500;
    const s = sheet(spec, top + n * row + 6);
    const max = Math.max(1, ...values), biggest = values.indexOf(Math.max(...values));
    spec.labels.forEach((label, i) => {
      const v = values[i], y = top + i * row, h = 20, w = Math.max(3, (right - left) * v / max);
      const color = colorOf(label, i), tip = `${name(label)}: ${exact(v)}`;
      s.write(left - 12, y + 15, cut(name(label), 24), {'text-anchor': 'end', 'font-size': 13.5});
      s.wash(node('rect', {x: left, y, width: w, height: h, rx: 3, fill: color, 'fill-opacity': .32}), tip);
      s.draw(s.pen.rectangle(left, y, w, h, s.scribble(color, i + 1, s.fill(4.6))), tip);
      const text = usd(v), tx = left + w + 12;
      s.svg.appendChild(s.late(node('text', {x: tx, y: y + 15, 'font-size': 14, 'font-weight': 700}, text)));
      if (i === biggest && n > 2)
        s.draw(s.pen.ellipse(tx + 4.1 * text.length, y + 10, 9.5 * text.length + 16, 27,
                             {roughness: 1.9, stroke: ACCENT, strokeWidth: 1.6, seed: 11}));
    });
    return s.svg;
  }

  // ---- Months: columns or lines over shared axes --------------------------------
  function axes(spec, s, top, bottom, left) {
    const max = niceMax(Math.max(1, ...spec.series.flatMap(x => x.values)));
    const y = v => bottom - (bottom - top) * Math.max(0, v) / max;
    for (const v of [max / 2, max]) {
      s.svg.appendChild(node('line', {x1: left, x2: W, y1: y(v), y2: y(v), stroke: GRID, 'stroke-dasharray': '2 5'}));
      s.write(left - 8, y(v) + 4, short(v), {'text-anchor': 'end', 'font-size': 12, fill: FAINT});
    }
    const n = spec.labels.length, band = (W - left - 4) / n, every = Math.ceil(n / 12);
    spec.labels.forEach((label, i) => {
      if (i % every === 0 || i === n - 1)
        s.write(left + band * (i + .5), bottom + 18, name(label), {'text-anchor': 'middle', 'font-size': 12.5});
    });
    return {y, band, x: i => left + band * (i + .5)};
  }
  const tipFor = (spec, i) => `${isMonth(spec.labels[i]) ? monthName(spec.labels[i], true) : name(spec.labels[i])}\n`
    + spec.series.map(x => `${x.name}: ${exact(x.values[i])}`).join('\n');

  function columns(spec) {
    const k = spec.series.length, many = k > 1;
    const top = many ? 74 : 52, bottom = top + 168, left = 50;
    const s = sheet(spec, bottom + 28);
    const fills = spec.series.map(() => s.fill(4.6));   // months of one series share a fill
    if (many) legend(s, spec.series.map(x => x.name), SERIES, 50, fills);
    const {y, band} = axes(spec, s, top, bottom, left);
    const gap = 3, w = Math.max(4, Math.min(30, (band * 0.74 - gap * (k - 1)) / k));
    const first = spec.series[0].values, peak = first.indexOf(Math.max(...first));
    spec.labels.forEach((label, i) => {
      const x0 = left + band * i + (band - (w * k + gap * (k - 1))) / 2;
      spec.series.forEach((series, j) => {
        const v = Math.max(0, series.values[i]), h = Math.max(2, bottom - y(v)), x = x0 + j * (w + gap);
        const color = many ? SERIES[j % SERIES.length] : (i === peak ? COLORS[0] : COLORS[4]);
        s.wash(node('rect', {x, y: bottom - h, width: w, height: h, rx: 2, fill: color, 'fill-opacity': .32}), tipFor(spec, i));
        s.draw(s.pen.rectangle(x, bottom - h, w, h, s.scribble(color, i * k + j + 1, fills[j])), tipFor(spec, i));
      });
    });
    s.draw(s.pen.line(left - 4, bottom, W, bottom + 1, {roughness: 1.4, stroke: INK, strokeWidth: 1.6, seed: 3}));
    if (!many) {   // the tallest month, named
      const cx = left + band * (peak + .5);
      s.svg.appendChild(s.late(node('text', {x: cx, y: y(first[peak]) - 8, 'text-anchor': 'middle',
                                              'font-size': 13.5, 'font-weight': 700, fill: ACCENT}, usd(first[peak]))));
    }
    return s.svg;
  }

  function lines(spec) {
    const top = 74, bottom = top + 168, left = 50;
    const s = sheet(spec, bottom + 28);
    legend(s, spec.series.map(x => x.name), SERIES, 50, spec.series.map(() => ({fillStyle: 'solid'})));
    const {y, x} = axes(spec, s, top, bottom, left);
    s.draw(s.pen.line(left - 4, bottom, W, bottom + 1, {roughness: 1.4, stroke: INK, strokeWidth: 1.6, seed: 3}));
    spec.series.forEach((series, j) => {
      const color = SERIES[j % SERIES.length], points = series.values.map((v, i) => [x(i), y(v)]);
      // Tight enough that the line does not swing below zero between two months.
      s.draw(s.pen.curve(points, {roughness: 1.1, curveTightness: 0.75, stroke: color, strokeWidth: 3, seed: j + 1}));
      points.forEach(([px, py], i) => s.draw(s.pen.circle(px, py, 9, {roughness: .9, stroke: INK, strokeWidth: 1.2,
        fill: color, fillStyle: 'solid', seed: i + 1}), tipFor(spec, i)));
    });
    return s.svg;
  }

  // ---- Parts of a whole: a donut, with the parts written out beside it ----------
  function donut(spec) {
    const values = spec.series[0].values.map(v => Math.max(0, v)), n = values.length;
    const total = values.reduce((a, b) => a + b, 0) || 1;
    const R = 88, cx = R + 12, top = 44, row = 27;
    const height = top + Math.max(2 * R + 14, n * row + 6), cy = top + (height - top) / 2;
    const s = sheet(spec, height);
    const at = (angle, r) => [cx + r * Math.cos(angle), cy + r * Math.sin(angle)];
    let from = -Math.PI / 2;
    spec.labels.forEach((label, i) => {
      const v = values[i], to = from + 2 * Math.PI * v / total, color = colorOf(label, i);
      const tip = `${name(label)}: ${exact(v)}`, fill = s.fill(6);
      const [x1, y1] = at(from, R), [x2, y2] = at(to, R);
      s.wash(node('path', {fill: color, 'fill-opacity': .34,
        d: `M${cx},${cy}L${x1},${y1}A${R},${R} 0 ${to - from > Math.PI ? 1 : 0} 1 ${x2},${y2}Z`}), tip);
      s.draw(s.pen.arc(cx, cy, 2 * R, 2 * R, from, to, true,
                       s.scribble(color, i + 1, fill)), tip);
      // The same part in words: a swatch, the name, the amount and its share.
      const y = cy - n * row / 2 + i * row + 18, x = 2 * R + 52;
      s.draw(s.pen.rectangle(x, y - 12, 13, 13, s.scribble(color, i + 1, tighter(fill, 3), {roughness: 1})));
      s.write(x + 22, y, cut(name(label), 26), {'font-size': 13.5});
      s.write(W - 50, y, usd(v), {'text-anchor': 'end', 'font-size': 14, 'font-weight': 700});
      s.write(W, y, `${Math.round(100 * v / total)}%`, {'text-anchor': 'end', 'font-size': 12.5, fill: FAINT});
      from = to;
    });
    s.svg.appendChild(s.late(node('circle', {cx, cy, r: R * 0.52, fill: '#fffdf6'})));
    s.draw(s.pen.circle(cx, cy, R * 1.04, {roughness: 1.3, stroke: INK, strokeWidth: 1.5, seed: 99}));
    s.svg.appendChild(s.late(node('text', {x: cx, y: cy + 1, 'text-anchor': 'middle', 'font-size': 19,
                                            'font-weight': 700}, short(total))));
    s.svg.appendChild(s.late(node('text', {x: cx, y: cy + 17, 'text-anchor': 'middle', 'font-size': 11.5,
                                            fill: FAINT}, 'in all')));
    return s.svg;
  }

  const KINDS = {hbar: ranking, bar: columns, line: lines, donut};
  window.sketchChart = spec => window.rough && KINDS[spec.type] ? KINDS[spec.type](spec) : null;
})();
