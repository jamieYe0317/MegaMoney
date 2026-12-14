// The opening report: the stepper shown once after a bank is connected.
//
// Every number here was computed by src/report.py; this file only lays it out.
// The reader sets the pace, so nothing advances on a timer and the whole
// contents is listed in the rail from the first step. The helpers it uses
// ($, el, api, money, drawChart, notice, run, ask, showDashboard) come from
// the main script in index.html and are only called once the page is running.

const Report = (() => {
  let steps = [];          // {id, label, draw()}
  let at = 0;
  let plans = [];          // suggestions, in the order currently shown
  const chosen = new Set();
  let replaying = false;
  let asking = false;      // only the questions, opened from Settings

  const KIND = {budget: 'Monthly budget', goal: 'Savings goal', question: 'Ask MegaMoney'};

  // ---- Pieces of a step ----

  // A few of the rows a figure was added up from, shown rather than hidden
  // behind a disclosure: a figure with its charges under it is read in one go,
  // and nobody opens the drawer to check.
  function evidenceNode(evidence) {
    const box = el('div', 'evidence');
    box.appendChild(el('p', 'evidence-label', evidence.caption));
    const table = box.appendChild(el('table'));
    for (const r of evidence.rows) {
      const tr = table.appendChild(el('tr'));
      tr.appendChild(el('td', '', r.label));
      tr.appendChild(el('td', 'detail', r.detail || ''));
      tr.appendChild(el('td', 'amount', money(r.amount)));
    }
    if (evidence.more) {
      const tr = table.appendChild(el('tr', 'rest'));
      tr.appendChild(el('td', '', `and ${evidence.more} more`));
      tr.appendChild(el('td', 'detail', ''));
      tr.appendChild(el('td', 'amount', evidence.more_total == null ? '' : money(evidence.more_total)));
    }
    return box;
  }

  function chartNode(spec) {
    const box = el('div', `step-chart chart-${spec.type}`);
    const viz = box.appendChild(drawChart(spec));
    viz.querySelector('.title')?.remove();   // the card is already titled
    // Each bar starts growing a little after the one before it.
    box.querySelectorAll('.mark').forEach((mark, i) => {
      mark.style.animationDelay = `${220 + i * 40}ms`;
    });
    return box;
  }

  // A second figure that belongs with the first but does not deserve a card
  // of its own: a price rise beside the subscriptions it is hiding in.
  function asideNode(aside) {
    const box = el('div', 'step-aside');
    box.appendChild(el('h3', 'aside-title', aside.title));
    const line = box.appendChild(el('p', 'aside-line'));
    line.appendChild(el('span', `aside-figure ${aside.tone}`, money(aside.figure)));
    line.appendChild(el('span', 'aside-label', aside.figure_label));
    box.appendChild(el('p', 'aside-detail', aside.detail));
    if (aside.evidence?.rows?.length) box.appendChild(evidenceNode(aside.evidence));
    return box;
  }

  function findingStep(finding) {
    const card = el('div', 'step-card');
    card.appendChild(el('h2', 'step-title', finding.title));
    card.appendChild(el('p', `step-figure ${finding.tone}`, money(finding.figure)));
    card.appendChild(el('p', 'step-figure-label', finding.figure_label));
    card.appendChild(el('p', 'step-detail', finding.detail));
    if (finding.chart) card.appendChild(chartNode(finding.chart));
    if (finding.evidence?.rows?.length) card.appendChild(evidenceNode(finding.evidence));
    if (finding.aside) card.appendChild(asideNode(finding.aside));
    return card;
  }

  function planCard(plan) {
    const card = el('button', 'plan-card');
    card.type = 'button';
    card.setAttribute('aria-pressed', chosen.has(plan.id));
    card.dataset.id = plan.id;
    card.appendChild(el('span', 'tick', '✓'));
    const body = card.appendChild(el('span', 'body'));
    body.appendChild(el('span', 'kind', KIND[plan.kind] || plan.kind));
    const head = body.appendChild(el('span', 'head'));
    head.appendChild(el('span', 'name', plan.name));
    const figure = head.appendChild(el('span', 'figure', money(plan.figure)));
    figure.appendChild(el('small', '', plan.figure_label));
    body.appendChild(el('p', 'reason', plan.reason || plan.why));
    card.onclick = () => {
      chosen.has(plan.id) ? chosen.delete(plan.id) : chosen.add(plan.id);
      card.setAttribute('aria-pressed', chosen.has(plan.id));
      nextLabel();
    };
    return card;
  }

  function plansStep() {
    const body = el('div', 'step-card');
    body.appendChild(el('h2', 'step-title', 'Pick what you want to work on'));
    body.appendChild(el('p', 'step-detail',
      'Pick any, or none. You can change them later in the chat.'));
    const list = body.appendChild(el('ul', 'plans'));
    list.id = 'report-plans';
    for (const plan of plans) list.appendChild(el('li')).appendChild(planCard(plan));
    body.appendChild(el('p', 'plans-note',
      'MegaMoney can only read your bank: it cannot cancel, move or claim anything for you.'));
    return body;
  }

  // A few questions the bank cannot answer. Saved on the way out of the step,
  // whichever way the reader leaves it.
  let questions = [], about = null;

  function aboutStep() {
    const body = el('div', 'step-card');
    body.appendChild(el('h2', 'step-title', 'A little about you'));
    body.appendChild(el('p', 'step-detail',
      "Your bank can't tell us this, and it makes the advice fit you. Answer any, or none. Press an answer again to clear it. You can change them in Settings."));
    about = AboutForm(questions);
    body.appendChild(about.node);
    return body;
  }

  async function saveAbout() {
    const answers = about?.changed() || {};
    if (Object.keys(answers).length) {
      const d = await api('/api/about', {answers});
      questions = d.about;
      showDashboard(d);
    }
    about = null;
  }

  // Once the ranking lands the cards move to their new places rather than
  // being redrawn, so the reader can see what changed.
  function reorderPlans() {
    const list = $('report-plans');
    if (!list) return;
    const cards = [...list.querySelectorAll('.plan-card')];
    const before = new Map(cards.map(c => [c.dataset.id, c.getBoundingClientRect().top]));
    for (const plan of plans) {
      const card = cards.find(c => c.dataset.id === plan.id);
      if (card) list.appendChild(card.parentElement);
    }
    for (const card of cards) {
      const shift = before.get(card.dataset.id) - card.getBoundingClientRect().top;
      if (!shift) continue;
      card.style.transform = `translateY(${shift}px)`;
      requestAnimationFrame(() => {
        card.style.transition = 'transform var(--dur-3) var(--ease)';
        card.style.transform = '';
      });
    }
    for (const plan of plans) {
      const card = cards.find(c => c.dataset.id === plan.id);
      if (card) card.querySelector('.reason').textContent = plan.reason || plan.why;
    }
  }

  // ---- The stepper ----

  function drawRail() {
    $('report-rail').replaceChildren(...steps.map((step, i) => {
      const li = el('li', i < at ? 'done' : '');
      const button = li.appendChild(el('button'));
      if (i === at) button.setAttribute('aria-current', 'step');
      button.appendChild(el('span', 'n')).appendChild(el('span', '', String(i + 1)));
      button.appendChild(el('span', '', step.label));
      button.onclick = () => move(i);
      return li;
    }));
  }

  function nextLabel() {
    const last = at === steps.length - 1;
    const picked = chosen.size;
    $('report-next').textContent = asking ? 'Save' : !last ? 'Next'
      : picked ? `Start with ${picked === 1 ? 'this' : `these ${picked}`}`
      : replaying ? 'Back to chat' : 'Start chatting';
  }

  function go(n) {
    at = Math.max(0, Math.min(n, steps.length - 1));
    $('report-stage').replaceChildren(steps[at].draw());
    $('report-stage').scrollTop = 0;
    $('report-count').textContent = asking ? '' : `Step ${at + 1} of ${steps.length}`;
    $('report-back').disabled = at === 0;
    $('report-live').textContent = `Step ${at + 1} of ${steps.length}. ${steps[at].label}.`;
    nextLabel();
    drawRail();
  }

  // Leaving the questions saves them first; if that fails the reader stays there.
  async function move(n) {
    if (!Object.keys(about?.changed() || {}).length) { about = null; return go(n); }
    await run($('report-next'), async () => { await saveAbout(); go(n); });
    nextLabel();
  }

  // ---- Opening and closing ----

  async function finish() {
    await run($('report-next'), async () => {
      await saveAbout();
      if (asking) return close();
      const done = await api('/api/report/accept', {ids: [...chosen]});
      showDashboard(done);
      close();
      $('question').focus();
      // The chat box is left empty. A picked "Ask MegaMoney" suggestion is asked.
      if (done.question) ask(done.question);
      if (chosen.size) notice('Saved. They are in the overview on the right.', true);
    });
  }

  function close() {
    $('report').hidden = true;
    $('chat').hidden = false;
    document.removeEventListener('keydown', onKey);
  }

  function onKey(event) {
    if ($('report').hidden || event.target.closest('input, select')) return;   // typing an answer
    if (event.key === 'ArrowRight') { event.preventDefault(); step(1); }
    else if (event.key === 'ArrowLeft') { event.preventDefault(); step(-1); }
    else if (event.key === 'Escape') { event.preventDefault(); skip(); }
  }

  function step(by) {
    if (by > 0 && at === steps.length - 1) return finish();
    if (at + by >= 0) move(at + by);
  }

  // Skipping still closes the report for good: it is an opening, not a nag.
  function skip() {
    if (asking) { about = null; return close(); }   // cancelled: nothing is saved
    run($('report-skip'), async () => {
      await saveAbout().catch(() => { about = null; });   // a half-given answer must not hold them here
      chosen.clear();
      await api('/api/report/accept', {ids: []});
      close();
      $('question').focus();
    });
  }

  async function open(options = {}) {
    replaying = !!options.replay;
    asking = !!options.questions;
    chosen.clear();
    let data;
    try {
      data = await api('/api/report');
    } catch (error) {
      notice(error.message);
      return close();
    }
    plans = asking ? [] : data.suggestions || [];
    const findings = asking ? [] : data.findings || [];
    if (!asking && !findings.length && !plans.length) {
      // Too little history to say anything yet: do not make the user page
      // through an empty report to reach the chat.
      if (!replaying) api('/api/report/accept', {ids: []}).catch(() => {});
      return close();
    }
    steps = findings.map(f => ({id: f.id, label: f.title, draw: () => findingStep(f)}));
    questions = data.about || []; about = null;
    if (questions.length) steps.push({id: 'about', label: 'A little about you', draw: aboutStep});
    if (plans.length) steps.push({id: 'plans', label: 'Where to start', draw: plansStep});

    const c = data.coverage;
    $('report-meta').textContent = c.transactions
      ? `${data.institution} · ${c.transactions.toLocaleString()} transactions · ${day(c.from)} to ${day(c.to)}`
      : data.institution;
    $('report-partial').hidden = !!data.complete;
    $('report').classList.toggle('asking', asking);
    $('report-skip').textContent = asking ? 'Cancel' : 'Skip to chat';
    $('report').hidden = false;
    $('chat').hidden = true;
    document.addEventListener('keydown', onKey);
    go(0);
    $('report-stage').focus();

    // The ranking is a model call, so it runs beside the reading rather than
    // in front of it. The computed order stands until it answers, and if it
    // never does, the computed order is what the user sees.
    if (plans.length > 1) {
      api('/api/report/recommend', {model: $('model').value || ''})
        .then(ranked => {
          if ($('report').hidden || !ranked.suggestions?.length) return;
          plans = ranked.suggestions;
          reorderPlans();
        })
        .catch(() => {});
    }
  }

  return {open, close, step, skip};
})();
