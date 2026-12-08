# Prompts

Every prompt a model is sent is a `.md` file in this folder. Code holds no prompt
text: it loads these with `prompts.load("agent/rules")` (see `__init__.py`).

A file may open with a header between two `---` lines. The header says what the
prompt is for, who loads it and which `{placeholders}` the code fills. It is
never sent to the model. Placeholders are filled with `str.format`, so a literal
brace in a prompt that has placeholders must be doubled.

## Layout

| Folder | What is in it | Loaded by |
|---|---|---|
| `agent/` | The chat agent's system prompt, one file per section | `src/agent.py` |
| `advisor/` | The advice graph (`advisor.md`) and one brief per advice topic | `src/agent.py`, `src/advisor.py` |
| `checks/` | Notes sent back to the model when an answer fails a check | `src/guardrails.py` |
| `illustrate/` | The call that picks which charts go under an answer | `src/illustrate.py` |
| `report/` | The call that orders the plans in the opening report | `src/report.py` |
| `router/` | Variants A and AB: the call that picks the sections a question needs | `src/routing.py` |
| `variants/ab/` | Variant AB: sections with how-to-present moved out | `src/routing.py` |
| `tools/` | Variant AB: how to present each tool's result, sent inside it | `src/routing.py` |

Tool descriptions stay next to the tools in `src/agent.py`: they are part of each
tool's schema.

## The system prompt

Put together in `src/agent.py` in this order, joined by an empty line:

1. `agent/role.md`: who the agent is, the dates on file, the ledger map, memory
   (`agent/partial-history.md` is added while the bank is still sending history)
2. `agent/answering.md`: from question to lookups to answer
3. `agent/layout.md`: where charts go between paragraphs
4. `agent/questions.md`: how each kind of question is looked up
5. `agent/memory.md`: saving, recalling, forgetting
6. `agent/planning.md`: budgets, goals, bills, habits, charts
7. `advisor/advisor.md`: when to advise, and the graph of advice topics
8. `agent/rules.md`: what must always hold

## The advisor

`advisor/advisor.md` is in the system prompt. It lists the advice topics, what
each needs first, and how to walk from a question to the topic to advise on. The
model loads a topic with the `advice` tool, which returns that topic's brief and
the user's figures (monthly income and spending, needs and wants, cash in the
bank, and what each rule of thumb comes to in dollars). The figures are worked
out in `src/advisor.py`, so the model never multiplies anything itself.

Each topic's header carries `id`, `horizon` and `needs`. Those headers are the
graph the code reads; `tests/test_advisor.py` checks that `advisor.md` says the
same.

```mermaid
graph TD
  cf[facts/cash-flow] --> split[facts/spending-split]
  cf --> bills[daily/bills<br/>to next paycheck]
  split --> leaks[daily/leaks<br/>this month]
  split --> budget[daily/budget<br/>this month]
  bills --> purchase[daily/purchase<br/>today]
  cf --> buffer[short-term/starter-buffer<br/>1-3 months]
  buffer --> match[short-term/employer-match<br/>next paycheck]
  buffer --> debt[short-term/high-interest-debt<br/>12-24 months]
  buffer --> planned[short-term/planned-purchase<br/>up to 12 months]
  debt --> fund[short-term/emergency-fund<br/>6-12 months]
  fund --> big[medium-term/big-purchase<br/>1-5 years]
  fund --> retire[long-term/retirement<br/>10-40 years]
  match --> retire
  retire --> edu[long-term/education<br/>5-18 years]
  retire --> low[long-term/low-interest-debt<br/>10-30 years]
```

### Where the advice comes from

Five widely followed sources, distilled. Where they disagree, the brief says so
and names the default.

| Source | What was taken |
|---|---|
| Elizabeth Warren and Amelia Warren Tyagi, *All Your Worth* | 50/30/20 on take-home pay: needs, wants, saving and debt |
| Ramit Sethi, *I Will Teach You to Be Rich* | Conscious Spending Plan (fixed costs 50-60%, investing 10%, saving 5-10%, guilt-free 20-35%); limit only the categories that matter; automate |
| Dave Ramsey, the 7 Baby Steps | $1,000 starter fund, debt snowball, 3-6 months of expenses, 15% to retirement, college, mortgage |
| The Money Guy Show, Financial Order of Operations | Deductible covered, employer match, high-interest debt, emergency reserves, Roth and HSA, max the plan, 25%, prepaid future expenses, low-interest debt |
| Suze Orman | 8-12 months of emergency savings in a savings account; needs versus wants; retirement before college |

Defaults where they differ:

- Employer match before extra debt payments (Money Guy, Sethi, Orman). Ramsey pauses retirement saving until debt is gone.
- Highest rate first for debt (Money Guy). Ramsey's smallest-balance-first is offered when motivation is the problem.
- 3 to 6 months for the emergency fund (Ramsey, Money Guy). Orman's 8 to 12 for unstable or single incomes.
- Prepaying a mortgage is presented as a choice, with both views.

The agent gives no investment, tax or legal advice: `advisor.md` draws that line
under "Limits".

## Adding or changing a prompt

- Edit the `.md` file. Nothing else needs to change unless a placeholder does.
- A new advice topic: add a file under `advisor/<horizon>/` with `id`, `horizon`
  and `needs` in its header, and add its line to `advisor.md`. The test fails
  until both agree.
