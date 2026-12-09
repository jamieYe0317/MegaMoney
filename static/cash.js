// Dollar bills raining behind the start page and the login page: many of them,
// curled like real paper, small and faint far away, large and soft up close.
// It is one layer for both pages, so the bills keep falling when the visitor
// goes from one to the other. Plain DOM and CSS animation, no library.
//
// A bill is cut into STRIPS upright strips, each hinged on the one before it, so
// turning every hinge by the same angle bends the bill into an arc; the angle
// swings back and forth, which is the flutter. The front is a public-domain
// picture of a hundred-dollar bill (vendor/hundred.jpg, see vendor/hundred.SOURCE.txt).
// Only that side of the bill is pictured: the sheet shows it from both sides, and
// the real reverse is never drawn.
(function () {
  const COUNT = 36, STRIPS = 6;
  const css = document.createElement('style');
  css.textContent = `
    .cash { position: fixed; inset: 0; z-index: 0; overflow: hidden; pointer-events: none; display: none; }
    body:has(#cover:not([hidden]), #auth:not([hidden])) .cash { display: block; }
    #cover, #auth { position: relative; z-index: 1; }
    /* A soft patch of paper behind the words, so a passing bill never hides them. */
    #cover::before, #auth::before { content: ""; position: absolute; z-index: -1; left: 50%; top: 50%;
        width: min(820px, 96vw); height: 480px; transform: translate(-50%, -50%); pointer-events: none;
        background: var(--paper, #fff);     /* faded out with a mask: a gradient to "transparent" greys the edge */
        -webkit-mask-image: radial-gradient(closest-side, #000 55%, transparent);
        mask-image: radial-gradient(closest-side, #000 55%, transparent); }
    .cash .fall { position: absolute; top: 0; left: var(--x); width: var(--w); opacity: var(--o); z-index: var(--z);
                  filter: var(--blur); animation: cash-fall var(--t) linear var(--d) infinite; }
    .cash .sway { perspective: 700px; animation: cash-sway var(--st) ease-in-out var(--d) infinite alternate; }
    .cash .flip { position: relative; aspect-ratio: 400 / 168; transform-style: preserve-3d;
                  animation: cash-tumble var(--ft) linear var(--d) infinite; }
    .cash .s { position: absolute; top: 0; left: 100%; width: 100%; height: 100%; transform-origin: 0 50%;
               transform-style: preserve-3d; animation: cash-curl var(--ct) ease-in-out var(--d) infinite alternate; }
    .cash .flip > .s { left: 0; width: ${(100 / STRIPS).toFixed(3)}%; }
    .cash .s > i { position: absolute; top: 0; bottom: 0; left: 0; width: calc(100% + .6px);   /* no hairline at a hinge */
                   backface-visibility: hidden; }
    .cash .f { background: linear-gradient(rgba(20, 19, 15, var(--shade)), rgba(20, 19, 15, var(--shade))),
                           url(/static/vendor/hundred.jpg) var(--at) 0 / ${STRIPS * 100}% 100%; }
    /* Seen from behind the strips run the other way, so each back takes the opposite slice. */
    .cash .b { background: linear-gradient(rgba(20, 19, 15, var(--shade)), rgba(20, 19, 15, var(--shade))),
                           url(/static/vendor/hundred.jpg) calc(100% - var(--at)) 0 / ${STRIPS * 100}% 100%;
               transform: rotateY(180deg); }
    @keyframes cash-fall { from { transform: translate3d(0, -30vh, 0); }
                           to { transform: translate3d(var(--drift), 125vh, 0); } }
    @keyframes cash-sway { from { transform: translateX(calc(-1 * var(--s))); } to { transform: translateX(var(--s)); } }
    @keyframes cash-tumble { from { transform: rotateZ(var(--z0)) rotateX(0deg) rotateY(0deg); }
                             to { transform: rotateZ(var(--z1)) rotateX(var(--rx)) rotateY(var(--ry)); } }
    @keyframes cash-curl { from { transform: rotateY(var(--b0)); } to { transform: rotateY(var(--b1)); } }
    @media (prefers-reduced-motion: reduce) { .cash { display: none; } }`;
  document.head.appendChild(css);

  // The strips, innermost last: each holds its front, its back and the next strip.
  let BILL = '';
  for (let i = STRIPS - 1; i >= 0; i--) {
    const shade = (0.16 * Math.abs(i - (STRIPS - 1) / 2) / STRIPS).toFixed(3);   // the ends of the arc sit in shadow
    BILL = `<div class="s" style="--at:${(100 * i / (STRIPS - 1)).toFixed(2)}%;--shade:${shade}">` +
           `<i class="f"></i><i class="b"></i>${BILL}</div>`;
  }

  const between = (a, b) => a + Math.random() * (b - a);
  const either = () => Math.random() < .5 ? -1 : 1;

  const layer = document.createElement('div');
  layer.className = 'cash';
  layer.setAttribute('aria-hidden', 'true');
  for (let i = 0; i < COUNT; i++) {
    const near = Math.random() ** 1.8;          // 0 = far away (small, slow, faint), 1 = close; most are far
    const time = between(9, 12) - 4.5 * near;   // seconds to cross the screen
    const bill = document.createElement('div');
    bill.className = 'fall';
    const set = (name, value) => bill.style.setProperty(name, value);
    set('--x', `${between(-6, 98).toFixed(1)}%`);
    set('--w', `${Math.round(46 + 190 * near)}px`);
    set('--z', Math.round(100 * near));
    set('--o', (0.55 + 0.45 * near).toFixed(2));
    set('--blur', near > .8 ? 'blur(2.5px)' : 'none');   // only the few closest are out of focus
    set('--t', `${time.toFixed(1)}s`);
    set('--d', `${(-Math.random() * time).toFixed(1)}s`);              // already under way when the page opens
    set('--drift', `${Math.round(between(40, 240) * either())}px`);
    set('--s', `${Math.round(between(14, 50))}px`);
    set('--st', `${between(1.4, 2.8).toFixed(1)}s`);
    set('--ft', `${between(2.4, 5.2).toFixed(1)}s`);
    const turn = Math.round(between(-180, 180));
    set('--z0', `${turn}deg`);
    set('--z1', `${turn + (Math.random() < .5 ? 0 : 360 * either())}deg`);   // whole turns, so the loop has no jump
    set('--rx', `${360 * either()}deg`);
    set('--ry', `${Math.random() < .5 ? 0 : 360 * either()}deg`);
    const curl = either();
    set('--b0', `${(curl * between(5, 14)).toFixed(1)}deg`);
    set('--b1', `${(curl * between(20, 34)).toFixed(1)}deg`);
    set('--ct', `${between(1.1, 2.4).toFixed(1)}s`);
    bill.innerHTML = `<div class="sway"><div class="flip">${BILL}</div></div>`;
    layer.appendChild(bill);
  }
  document.body.prepend(layer);
})();
