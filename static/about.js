// About you: the questions in src/about.py, shown as a step of the opening
// report. Every question is optional, and pressing a picked answer again
// clears it. Uses el() from the main script, only when called.

window.AboutForm = questions => {
  const box = el('div', 'about');
  const readers = {}, before = {}, jobOnly = [];
  let work = questions.find(q => q.id === 'work')?.answer?.choice || '';
  // The questions about a job are there only for someone who has one.
  const showJob = () => jobOnly.forEach(({card, q}) => { card.hidden = !q.if_work.includes(work); });

  function choices(q, card, reveal) {
    let picked = q.answer?.choice || '';
    const group = card.appendChild(el('div', 'about-choices'));
    group.setAttribute('role', 'group'); group.setAttribute('aria-label', q.ask);
    const buttons = q.choices.map(choice => {
      const button = group.appendChild(el('button', '', choice));
      button.type = 'button';
      button.onclick = () => { picked = picked === choice ? '' : choice; show(); };
      return button;
    });
    const show = () => {
      buttons.forEach(b => b.setAttribute('aria-pressed', b.textContent === picked));
      reveal?.(picked);
    };
    show();
    return () => picked;
  }

  // "Yes" to being paid back opens what for, and how much if they know.
  function paidBack(q, card) {
    const more = el('div', 'about-more');
    const choice = choices(q, card, picked => { more.hidden = picked !== 'Yes'; });
    card.appendChild(more);
    const field = (node, label, value) => {
      node.setAttribute('aria-label', label);
      if (value != null) node.value = value;
      node.oninput = () => { other.hidden = what.value !== 'Something else'; };
      return more.appendChild(node);
    };
    const select = options => { const s = el('select'); s.append(...options.map(o => new Option(...o))); return s; };
    const other = el('input');
    const what = field(select([['For what?', ''], ...q.paid_back.map(p => [p, p])]), 'What they pay back', q.answer?.what || '');
    other.placeholder = 'Like phone bill'; other.maxLength = 60;
    field(other, 'What else they pay back', q.answer?.other);
    const amount = el('input', 'about-amount');
    amount.type = 'number'; amount.min = '0'; amount.step = 'any'; amount.placeholder = 'Up to';
    field(amount, 'How much they pay back, if you know', q.answer?.amount);
    const unit = field(select(Object.entries(q.units).map(([id, name]) => [name, id])), 'Counted in', q.answer?.unit || 'per_week');
    other.hidden = what.value !== 'Something else';
    more.appendChild(el('p', 'about-hint', "MegaMoney won't count that part as a spending habit. Leave the number empty if you don't know it."));
    return () => choice() === 'Yes'
      ? {choice: 'Yes', what: what.value, other: other.value, amount: amount.value, unit: unit.value}
      : choice() ? {choice: choice()} : null;
  }

  for (const q of questions) {
    const card = box.appendChild(el('div', 'about-q'));
    card.appendChild(el('p', 'about-ask', q.ask));
    if (q.id === 'paid_back') readers[q.id] = paidBack(q, card);
    else if (q.choices.length) {
      const choice = choices(q, card, q.id === 'work' ? picked => { work = picked; showJob(); } : null);
      readers[q.id] = () => choice() ? {choice: choice()} : null;
    } else {
      const text = card.appendChild(el('input'));
      text.maxLength = 300; text.placeholder = 'Optional'; text.setAttribute('aria-label', q.ask);
      text.value = q.answer?.text || '';
      readers[q.id] = () => text.value.trim() ? {text: text.value} : null;
    }
    if (q.if_work) {
      const read = readers[q.id];
      jobOnly.push({card, q});
      readers[q.id] = () => q.if_work.includes(work) ? read() : null;
    }
    before[q.id] = JSON.stringify(readers[q.id]());
  }
  showJob();

  // Only the answers that are not what they were when the form was drawn.
  const changed = () => Object.fromEntries(Object.entries(readers).map(([id, read]) => [id, read()])
    .filter(([id, answer]) => JSON.stringify(answer) !== before[id]));
  return {node: box, changed};
};
