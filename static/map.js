// "Where you spend": a bubble for each city, its area the amount spent there
// (planning.spending_by_city has the figures). The bank gives a city at best,
// so the map stops zooming before it would suggest a street.
//
// Drawn with Leaflet (vendor/leaflet.js) on OpenStreetMap's tiles. The tiles are
// the only thing fetched from outside: that service sees which part of the map is
// looked at, never a purchase. With no connection the bubbles and the list remain.
//
// The helpers used here ($, el, row, money, askable, hint, day) come from index.html.
(function () {
  const TILES = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png';
  const CREDIT = '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors';
  const SMALLEST = 7, LARGEST = 26, MAX_ZOOM = 12, LISTED = 5;
  const count = n => `${n.toLocaleString()} purchase${n === 1 ? '' : 's'}`;
  const question = c => `What did I spend in ${c.city}?`;
  let map, bubbles, drawn, bounds, data;

  function start() {
    map = L.map('map', {scrollWheelZoom: false,            // the page scrolls over it
                        dragging: !L.Browser.mobile,       // and so does a finger; two still zoom
                        maxZoom: MAX_ZOOM, minZoom: 2, worldCopyJump: true});
    map.attributionControl.setPrefix(false);
    L.tileLayer(TILES, {attribution: CREDIT, maxZoom: MAX_ZOOM}).addTo(map);
    bubbles = L.layerGroup().addTo(map);
  }

  function frame() { map.fitBounds(bounds, {padding: [34, 34], maxZoom: 9, animate: false}); }

  function bubble(c, most) {
    const mark = L.circleMarker([c.lat, c.lon], {className: 'city',
      radius: Math.max(SMALLEST, LARGEST * Math.sqrt(c.spent / most))}).addTo(bubbles);
    const node = mark.getElement();
    askable(node, question(c), true);
    hint(node, [`${c.city} · ${money(c.spent)}`, `${count(c.purchases)}, mostly ${c.top.join(', ')}`]);
    node.setAttribute('tabindex', 0); node.setAttribute('role', 'button');
    node.setAttribute('aria-label', `${c.city}: ${money(c.spent)}, ${count(c.purchases)}`);
    node.onkeydown = e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); node.onclick(); } };
  }

  // Leaflet needs a box with a size, so the map is made once its card is on screen.
  function draw() {
    if (!data || !$('map').offsetWidth || drawn === data) return;
    if (!map) start();
    drawn = data;
    bubbles.clearLayers();
    bounds = L.latLngBounds(data.cities.map(c => [c.lat, c.lon]));
    frame();
    for (const c of data.cities) bubble(c, data.cities[0].spent);   // biggest first, so small ones stay on top
  }
  const resized = new ResizeObserver(() => {
    if (map && $('map').offsetWidth) { map.invalidateSize({animate: false}); frame(); }
    draw();
  });

  window.drawMap = cities => {
    $('map-card').hidden = !cities;
    if (!cities) { data = null; return; }
    if (JSON.stringify(cities) !== JSON.stringify(data)) data = cities;   // the same figures keep the view as it is
    $('map-dates').textContent = `since ${day(cities.from)}`;
    $('map-cities').replaceChildren(...cities.cities.slice(0, LISTED).map(c =>
      askable(row(c.city, count(c.purchases), money(c.spent)), question(c))));
    const more = cities.cities.length - LISTED, left = cities.not_shown;
    $('map-note').textContent = [
      more > 0 ? `${more} more ${more === 1 ? 'city' : 'cities'} on the map.` : '',
      left.purchases ? `Left out: ${count(left.purchases)} (${money(left.spent)}) with no city, such as online orders and bills.` : '',
    ].filter(Boolean).join(' ');
    resized.observe($('map'));   // the page's own script loads after this file, so not until it calls
    draw();
  };
})();
