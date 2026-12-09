// "Upcoming bills": a month at a time, with the bills and paydays expected on each
// day (planning.bill_calendar has the figures), and the list for the month or for
// the day picked. The file for other calendars comes from /api/bills.ics.
//
// The helpers used here ($, el, row, money, short, askable, hint, hideTip) come from index.html.
(function () {
  const LISTED = 5;
  let data, month, picked, all = false;   // what is shown is kept when the overview is drawn again

  const at = iso => new Date(iso + 'T00:00');
  const sum = rows => rows.reduce((total, r) => total + r.amount, 0);
  const count = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
  const named = (iso, how) => at(iso).toLocaleDateString(undefined, how);
  const longDay = iso => named(iso, {weekday: 'short', month: 'short', day: 'numeric'});
  const monthName = (m, how = 'long') => named(`${m}-01`, {month: how});
  const step = n => { const d = at(`${month}-01`); d.setMonth(d.getMonth() + n);
                      return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`; };
  // Whole dollars in a day's box, so $1,150 is not rounded to $1.1k.
  const dollars = n => n < 9999.5 ? `$${Math.round(n).toLocaleString('en-US')}` : short(n);
  const on = (rows, when) => rows.filter(r => r.date.startsWith(when));

  // A day with something on it is a button; the others are only numbers.
  function dayCell(iso) {
    const bills = on(data.bills, iso), pay = on(data.paydays, iso), low = data.short.find(s => s.date === iso);
    const busy = bills.length || pay.length;
    const cell = el(busy ? 'button' : 'div', 'day');
    cell.appendChild(el('span', 'number', String(+iso.slice(8))));
    cell.classList.toggle('past', iso < data.from);
    if (iso === data.from) { cell.classList.add('today'); cell.setAttribute('aria-current', 'date'); }
    if (!busy) return cell;
    if (bills.length) cell.appendChild(el('span', 'out', dollars(sum(bills))));
    if (pay.length) cell.appendChild(el('span', 'in', `+${dollars(sum(pay))}`));
    cell.classList.toggle('low', !!low);
    cell.type = 'button'; cell.dataset.day = iso;
    cell.setAttribute('aria-pressed', iso === picked);
    const parts = [bills.length ? `${count(bills.length, 'bill')}, ${money(sum(bills))}` : '',
                   pay.length ? `${money(sum(pay))} coming in` : ''].filter(Boolean);
    cell.setAttribute('aria-label', [longDay(iso), ...parts, low ? 'not enough to cover it' : ''].filter(Boolean).join(', '));
    hint(cell, [longDay(iso), ...[...bills.map(b => `${b.merchant} ${money(b.amount)}`),
                                  ...pay.map(p => `${p.source} +${money(p.amount)}`)].slice(0, 5)]);
    cell.onclick = () => {
      picked = picked === iso ? null : iso; draw();
      document.querySelector(`#bills-grid [data-day="${iso}"]`)?.focus({preventScroll: true});   // the grid was drawn anew
    };
    return cell;
  }

  function drawGrid() {
    const first = at(`${month}-01`), days = new Date(first.getFullYear(), first.getMonth() + 1, 0).getDate();
    const cells = ['S', 'M', 'T', 'W', 'T', 'F', 'S'].map(d => el('span', 'weekday', d));
    cells.forEach(c => c.setAttribute('aria-hidden', 'true'));
    for (let i = 0; i < first.getDay(); i++) cells.push(el('span'));
    for (let d = 1; d <= days; d++) cells.push(dayCell(`${month}-${String(d).padStart(2, '0')}`));
    $('bills-grid').replaceChildren(...cells);
  }

  function drawList() {
    const when = picked || month;
    const rows = [...on(data.bills, when).map(b => ({...b, bill: true})), ...on(data.paydays, when)]
      .sort((a, b) => a.date.localeCompare(b.date));
    const shown = all || picked ? rows : rows.slice(0, LISTED);
    $('bills-list').replaceChildren(...shown.map(r => r.bill
      ? askable(row(r.merchant, `${longDay(r.date)} · ${r.cadence}`, money(r.amount)), `Tell me about my ${r.merchant} charges.`)
      : row(r.source, `${longDay(r.date)} · payday`, `+${money(r.amount)}`)));
    shown.forEach((r, i) => { if (!r.bill) $('bills-list').children[i].querySelector('.amount').classList.add('in'); });
    if (!rows.length) $('bills-list').appendChild(el('li', 'none', `Nothing expected in ${monthName(month)}.`));
    $('bills-more').hidden = !!picked || rows.length <= LISTED;
    $('bills-more').textContent = all ? 'Show less' : `Show ${rows.length - LISTED} more`;
  }

  function draw() {
    hideTip();
    const bills = on(data.bills, month), low = data.short.filter(s => s.date.startsWith(month));
    $('bills-total').textContent = bills.length
      ? `${money(sum(bills))} ${data.from.startsWith(month) ? 'left in' : 'in'} ${monthName(month)}` : '';
    $('bills-month').textContent = named(`${month}-01`, {month: 'long', year: 'numeric'});
    $('bills-prev').disabled = month <= data.from.slice(0, 7);
    $('bills-next').disabled = month >= data.to.slice(0, 7);
    $('bills-short').hidden = !low.length;
    $('bills-short').textContent = low.map(s => s.warning).join(' ')
      .replace(/\d{4}-\d{2}-\d{2}/g, longDay);
    drawGrid(); drawList();
  }

  window.drawBills = found => {
    $('bills-card').hidden = !found;
    if (!found) { data = null; return; }
    data = found;
    if (!month || month < data.from.slice(0, 7) || month > data.to.slice(0, 7)) { month = data.from.slice(0, 7); picked = null; }
    $('bills-export').hidden = !data.bills.length;
    const go = n => () => { month = step(n); picked = null; all = false; draw(); };
    $('bills-prev').onclick = go(-1); $('bills-next').onclick = go(1);
    $('bills-more').onclick = () => { all = !all; drawList(); };
    draw();
  };
})();
