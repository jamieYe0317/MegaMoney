// Spending by merchant as bubbles: one circle a merchant, its area the amount
// spent, the merchant's logo inside where the bank gives one and its name where
// it does not (src/illustrate.py builds the spec). A logo is the whole bubble,
// with nothing behind it and the amount on a tag at its foot; a merchant with
// no logo is drawn by hand with rough.js, in a fill pattern picked at random. Numbers come from the spec and are only drawn.
//
//   bubbleChart(spec, how) -> <svg>     spec: {title, labels, series: [{values}], logos: [url or '']}
//   how (all optional): bare    no title above the bubbles
//                       float   the bubbles are scattered loosely, differently on every load,
//                               and each drifts a little on its own path
//                       fill    draw only as many bubbles, biggest first, as fill the picture
(function () {
  const NS = 'http://www.w3.org/2000/svg';
  const COLORS = ['#ff8fab', '#ffb561', '#f4cf4b', '#86d39a', '#74c0fc', '#b197fc'];
  const W = 600, MAX_R = 80, MIN_R = 17, FILL_MIN_R = 24, GAP = 5, MAX_HEIGHT = 300;
  // Floating bubbles are scattered: each keeps its own distance, about 1 to 2.5 times the
  // floating gap, and may settle up to half again as far out as the nearest free spot.
  // At this height the scatter covers about 1.3 times the ground a tight cluster does,
  // with the bubbles the same size.
  const FLOAT_HEIGHT = 290, LOOSE = {near: 1.05, far: 2.45, stray: 1.5};
  const INK = '#2b2a26', HAND = '"Chalkboard SE", "Bradley Hand", "Comic Sans MS", "Segoe Print", cursive';
  // Every rough.js fill pattern, each with the spacing and line weight that suit it.
  const PATTERNS = [{fillStyle: 'solid'},
                    {fillStyle: 'hachure', hachureGap: 4.6, fillWeight: 2.1},
                    {fillStyle: 'cross-hatch', hachureGap: 6.5, fillWeight: 1.3},
                    {fillStyle: 'zigzag', hachureGap: 6, fillWeight: 1.6},
                    {fillStyle: 'zigzag-line', hachureGap: 7, fillWeight: 1.3},
                    {fillStyle: 'dashed', hachureGap: 5.5, fillWeight: 1.9},
                    {fillStyle: 'dots', hachureGap: 8, fillWeight: 2.2}];

  const css = document.createElement('style');
  css.textContent = `
    .bubble-svg { display: block; width: 100%; height: auto; overflow: visible; }
    .bubble-svg text { font-family: system-ui, -apple-system, "Segoe UI", sans-serif; fill: var(--ink, #14130f);
                       font-variant-numeric: tabular-nums; }
    .bubble-svg .name { fill: var(--ink-2, #3b3932); }
    .bubble-svg .tag { fill: #fff; stroke: #2b2a26; stroke-opacity: .16; }
    .bubble-svg .hand text { font-family: ${HAND}; fill: ${INK}; paint-order: stroke; stroke: #fff;
                             stroke-width: 3.5px; stroke-linejoin: round; }
    .bubble-svg .bubble { transform-box: fill-box; transform-origin: center; opacity: 0;
                          animation: bubble-in .45s cubic-bezier(.2, .9, .3, 1.2) forwards; animation-delay: var(--d, 0s); }
    @keyframes bubble-in { from { opacity: 0; transform: scale(.6); } to { opacity: 1; transform: scale(1); } }
    .bubble-svg .drift { animation: bubble-drift var(--t, 5s) ease-in-out var(--at, 0s) infinite alternate; }
    @keyframes bubble-drift { from { transform: translate(calc(-1 * var(--dx, 3px)), var(--dy, 5px)); }
                              to { transform: translate(var(--dx, 3px), calc(-1 * var(--dy, 5px))); } }
    @media (prefers-reduced-motion: reduce) { .bubble-svg .bubble { animation: none; opacity: 1; }
                                              .bubble-svg .drift { animation: none; } }`;
  document.head.appendChild(css);

  function node(tag, attrs, text) {
    const n = document.createElementNS(NS, tag);
    for (const k in attrs) n.setAttribute(k, attrs[k]);
    if (text !== undefined) n.textContent = text;
    return n;
  }
  const exact = n => n.toLocaleString('en-US', {style: 'currency', currency: 'USD'});
  const usd = n => n.toLocaleString('en-US', {style: 'currency', currency: 'USD',
    maximumFractionDigits: n >= 100 ? 0 : 2, minimumFractionDigits: n >= 100 ? 0 : 2});
  const cut = (text, n) => text.length > n ? text.slice(0, n - 1) + '…' : text;

  // Biggest first; each next bubble is set against one already down, in the free
  // spot nearest the middle. The cluster is kept wider than tall to suit the page.
  // With `loose`, the distance each bubble keeps and how near the middle it settles
  // are drawn at random, so the cluster has an uneven edge and no two loads match.
  function pack(radii, gap, loose) {
    const placed = [], between = (a, b) => a + Math.random() * (b - a);
    for (const r of radii) {
      const apart = loose ? gap * between(loose.near, loose.far) : gap;
      let best = placed.length ? null : {x: 0, y: 0, r};
      for (const p of placed)
        for (let a = 0; a < 360; a += 5) {
          const d = p.r + r + apart, x = p.x + d * Math.cos(a * Math.PI / 180), y = p.y + d * Math.sin(a * Math.PI / 180);
          if (placed.some(q => Math.hypot(q.x - x, q.y - y) < q.r + r + apart - 0.01)) continue;
          const far = (0.4 * x * x + y * y) * (loose ? between(1, loose.stray) : 1);
          if (!best || far < best.far) best = {x, y, r, far};
        }
      placed.push(best);
    }
    return placed;
  }

  // The patterns in a random order: bubbles take them in turn, so no two
  // neighbours match until every pattern has been used.
  function shuffled() {
    const list = PATTERNS.slice();
    for (let i = list.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [list[i], list[j]] = [list[j], list[i]];
    }
    return list;
  }

  let clips = 0;
  window.bubbleChart = (spec, how = {}) => {
    const pen = window.rough?.svg(node('svg', {})), patterns = shuffled();
    let drawn = 0;
    const values = spec.series[0].values.map(v => Math.abs(v)), max = Math.max(1, ...values);
    const order = values.map((_, i) => i).sort((a, b) => values[b] - values[a]);
    // Floating bubbles stand twice as far apart, plus the room two neighbours
    // take when they drift toward each other.
    const spots = pack(order.map(i => Math.max(how.fill ? 0 : MIN_R, MAX_R * Math.sqrt(values[i] / max))),
                       how.float ? 2 * GAP + 8 : GAP, how.float && LOOSE);
    // The cluster is drawn as large as the picture allows (fill the width, within reason).
    const fitted = n => {
      const part = spots.slice(0, n);
      const x0 = Math.min(...part.map(p => p.x - p.r)), x1 = Math.max(...part.map(p => p.x + p.r));
      const y0 = Math.min(...part.map(p => p.y - p.r)), y1 = Math.max(...part.map(p => p.y + p.r));
      return {x0, x1, y0, y1, k: Math.min(1.4, (W - 16) / (x1 - x0), (how.float ? FLOAT_HEIGHT : MAX_HEIGHT) / (y1 - y0))};
    };
    // Filling the picture: every bubble added shrinks the rest to make room, so
    // bubbles are added, biggest first, until the next one would be too small to read.
    let shown = spots.length;
    if (how.fill)
      for (shown = 1; shown < spots.length; shown++)
        if (spots[shown].r * fitted(shown + 1).k < FILL_MIN_R) break;
    order.length = spots.length = shown;
    const {x0, x1, y0, y1, k} = fitted(shown);
    const top = how.bare ? 8 : 38;
    const left = (W - (x1 - x0) * k) / 2;
    const svg = node('svg', {viewBox: `0 0 ${W} ${top + (y1 - y0) * k + 8}`, class: 'bubble-svg', role: 'img',
                             'aria-label': spec.title});
    if (!how.bare) svg.appendChild(node('text', {x: 2, y: 18, 'font-size': 15, 'font-weight': 600}, cut(spec.title, 70)));
    const between = (a, b) => a + Math.random() * (b - a), side = () => Math.random() < .5 ? -1 : 1;
    order.forEach((i, at) => {
      const p = spots[at], r = p.r * k, cx = left + (p.x - x0) * k, cy = top + (p.y - y0) * k;
      const label = spec.labels[i], color = COLORS[i % COLORS.length], logo = (spec.logos || [])[i];
      const amount = r >= 32;
      // A floating bubble drifts inside a group of its own, at its own pace and
      // along its own slant, starting part-way so no two move together.
      const drift = how.float ? svg.appendChild(node('g', {class: 'drift'})) : svg;
      if (how.float) {
        drift.style.setProperty('--t', `${between(3.2, 5.6).toFixed(1)}s`);
        drift.style.setProperty('--at', `${(-between(0, 6)).toFixed(1)}s`);
        const reach = Math.min(1, k);   // a cluster drawn smaller drifts less, so neighbours stay apart
        drift.style.setProperty('--dx', `${(side() * reach * between(1.6, 3.2)).toFixed(1)}px`);
        drift.style.setProperty('--dy', `${(side() * reach * between(3.2, 4.8)).toFixed(1)}px`);
      }
      const g = drift.appendChild(node('g', {class: 'bubble'}));
      g.style.setProperty('--d', `${(0.05 * at).toFixed(2)}s`);
      g.appendChild(node('title', {}, `${label}: ${exact(values[i])}`));
      // No logo (or one that fails to load): a circle drawn by hand in the next
      // pattern, with the name and the amount written inside.
      const byHand = () => {
        if (pen) {
          const pattern = patterns[drawn++ % patterns.length];
          g.appendChild(pen.circle(cx, cy, 2 * r, {roughness: 1.3, bowing: 1.1, stroke: INK, strokeWidth: 1.5,
            fill: color, hachureAngle: Math.round(Math.random() * 150 - 75), ...pattern,
            hachureGap: Math.min(pattern.hachureGap, Math.max(3.5, r / 5))}));   // small bubbles need a tighter fill
          g.classList.add('hand');
        } else g.appendChild(node('circle', {cx, cy, r, fill: color, 'fill-opacity': .3, stroke: color, 'stroke-width': 1.5}));
        if (r >= 20) g.appendChild(node('text', {class: 'name', x: cx, y: cy + (amount ? -2 : 4), 'text-anchor': 'middle',
          'font-size': r >= 44 ? 13 : 11}, cut(label, Math.max(3, Math.floor(r / 3.3)))));
        if (amount) g.appendChild(node('text', {x: cx, y: cy + 15, 'text-anchor': 'middle',
          'font-size': r >= 56 ? 14.5 : 12, 'font-weight': 600}, usd(values[i])));
      };
      if (!logo) { byHand(); return; }
      // A logo is the bubble itself: nothing behind it, the amount on a tag at its foot.
      const id = `bubble-logo-${++clips}`, parts = [];
      const add = n => parts[parts.push(g.appendChild(n)) - 1];
      add(node('clipPath', {id})).appendChild(node('circle', {cx, cy, r}));
      add(node('circle', {cx, cy, r, fill: '#fff'}));
      const image = add(node('image', {href: logo, x: cx - r, y: cy - r, width: 2 * r, height: 2 * r,
        'clip-path': `url(#${id})`, preserveAspectRatio: 'xMidYMid slice'}));
      add(node('circle', {cx, cy, r, fill: 'none', stroke: INK, 'stroke-opacity': .14}));
      if (amount) {
        const text = usd(values[i]), size = r >= 56 ? 13.5 : 11.5, w = text.length * size * 0.62 + 14, h = size + 8;
        add(node('rect', {class: 'tag', x: cx - w / 2, y: cy + r - h / 2 - 3, width: w, height: h, rx: h / 2}));
        add(node('text', {x: cx, y: cy + r - 3 + size * 0.36, 'text-anchor': 'middle', 'font-size': size,
          'font-weight': 600}, text));
      }
      image.addEventListener('error', () => { parts.forEach(n => n.remove()); byHand(); });
    });
    return svg;
  };
})();
