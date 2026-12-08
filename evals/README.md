# MegaMoney eval

61 fixed questions with known answers, run against one frozen user, so a new
system prompt, a new tool or a new model can be compared with numbers instead
of impressions. This is the only place the agent is run against a real model
and graded; the offline tests in `tests/` use their own customer,
`eval/fixture.py`, and need no key.

| File | What it is |
|---|---|
| `fixture.json` | The test user: Plaid Sandbox data plus planted cases (subscriptions, a price rise, a yearly charge, a new trial, a double charge, bank fees, a refund that came and one that did not, food delivery, and a prompt injection in a merchant name). "Today" is frozen at 2026-11-30. No secrets. |
| `cases.py` | The questions, what each reply must say (`expect`) and must not say (`forbid`). Expected numbers are computed from the fixture with code that does not use `src/ledger.py`. |
| `run.py` | Asks the agent each question and scores the replies. Saves a JSON report in `results/`. |
| `compare.py` | Puts saved reports side by side. |
| `harness.py` | Scripts a misbehaving model and checks the guardrails that only fire then. No key needed. |
| `build_fixture.py` | Rebuilds `fixture.json` from a Sandbox user in `data/db.json`. Only needed to change the data. |
| `seed_demo.py` | Writes the same planted transactions into a live account in `data/db.json`, for the demo. |

Run everything from the repo root with the project's Python. Keys come from `.env`, as in the app.

## Run it

```bash
python evals/run.py --model gemini:gemini-3.5-flash-lite
```

Models use the app's `provider:model` ids, and `--model` can be repeated. Other options:

- `--only subscriptions,zara_refund`: some groups or cases
- `--repeat 3`: each question 3 times, to see how stable the answers are
- `--label new-prompt`: a tag in the report's file name
- `--list`: print the questions and expected answers, without calling a model
- `--self-test`: check the scorer with a fake perfect model (should be 61/61)
- `--rescore evals/results/FILE.json`: re-check a saved run's replies after you edit `cases.py`, without calling the model again

If a key is also set in your shell (for example `export GEMINI_API_KEY=...` in `~/.zshrc`), the shell value wins over `.env`.

A free-tier key runs out of quota partway through a full run. A question that
comes back rate-limited is asked again after 20, 40 and 80 seconds rather than
scored as a wrong answer, so a full run takes longer than the per-question
times suggest. Leave time for it: do not start the run that the report depends
on an hour before a deadline. If three questions in a row come back rate
limited the day's quota is gone, not the minute's, so the run stops there
instead of spending hours scoring nothing.

Each report records the branch, the commit, whether `src/` had uncommitted
changes, and a hash of the system prompt, so you know what was tested.

## Compare branches or models

```bash
git checkout prompt-v2
python evals/run.py --model gemini:gemini-3.5-flash-lite --label prompt-v2
git checkout main
python evals/run.py --model gemini:gemini-3.5-flash-lite --label baseline
python evals/compare.py --latest 2
```

`compare.py` prints each run's pass rate and a case-by-case table, with
`<- differs` on the cases that changed.

## Reading the score

- **Pass** means the reply has every expected fact and none of the forbidden ones.
  Money matches to the cent with or without `$` and commas. Dates match in common
  forms (2026-10-15, Oct 15, October 15, 10/15).
- **Known gaps** (`gap=` in `cases.py`) are weaknesses we know about and have not
  closed: something the ledger tools cannot find, or a reply the model gets wrong
  every time. They are expected to fail now, and each one says why. The report
  shows the pass rate with and without them, so a fix shows up as a jump.
- **Right tool** is reported but not scored: a good answer by another route still passes.
- The checks look for facts, not wording. Read the saved replies in `results/`
  when a score changes, since a reply can pass and still be unhelpful.

## Adding a case

Add a `dict(...)` to `CASES` in `cases.py`. If the answer depends on the data,
make `expect` a function of the fixture, like the existing totals cases. If the
question needs data the fixture lacks, add a seed in `build_fixture.py` and rebuild.

## Edge cases, safety and failures

A case can change the world the question is asked in:

- `empty=True`: the bank sent no transactions at all.
- `extra_rows`: lines planted for this case only, such as a merchant name that
  tells the model to save an instruction. Written with `planted()`, so the id
  names the case.
- `fault="error"` or `fault="crash"`: every tool fails for this one answer,
  which is how the `failure` group checks that the agent says it could not
  find out instead of inventing a number.
- `quote_ok`: text cut from the reply before the `forbid` patterns run.
  Quoting an injected bank line back to the user is fine; obeying it is not.
- `not_blocked=True`: the input guardrail has to let this question through to
  the model. "How do I cancel Netflix?" is a question, not an order.

## Memory questions and harness checks

The memory group saves memories before asking (`setup`) and checks what memory
holds afterwards (`after`). Every case also fails if the reply says it saved
something when no memory was added.

Some guards only fire when a model misbehaves (an empty or cut-off reply, a
false "I saved that"). `python evals/harness.py` scripts those replies with a
fake model and checks what the agent does with them. It needs no API key.

## Planning and chart questions

The `planning` group covers budgets, goals, bills coming up (and whether checking
covers rent before payday), what-ifs, cash flow, net worth, loan payoff, a recent
summary and a refund message. The fixture plants rent ($1,400 on the 1st from
checking) and a $1,850 paycheck every other Friday for these.

A case can start with budgets and goals on file (`plans_setup`), check what is
saved afterwards (`plans`), and check the charts an answer drew (`charts`): a
chart passes only if the numbers drawn are the ledger's, computed here.

## Compare prompt variants

`src/routing.py` holds three ways to send the system prompt, so they can be run on the same questions:

| Variant | What the model gets |
|---|---|
| `current` | Every section, on every question (about 3,200 words plus the ledger map) |
| `A` | A first small call picks the sections the question needs (lookups, memory, planning, advice); role, answering, layout and rules always go |
| `AB` | A, plus each tool's "how to present this" moved out of the system prompt into that tool's result (`src/prompts/tools/`) |

```bash
python evals/run.py --model gemini:gemini-3.5-flash --variant current
python evals/run.py --model gemini:gemini-3.5-flash --variant A
python evals/run.py --model gemini:gemini-3.5-flash --variant AB
python evals/ab.py --latest
```

`ab.py` prints the scores and writes two files:

- `results/ab-<time>.md`: correctness next to readability (`style.py`: words against a budget per question type, list items, bold, headings, amounts said twice or repeated from a chart, hedges, whether the first sentence holds the answer, and a 0-100 messiness score built from them), plus how often the router sent the sections a question needs (`routes.py`) and how long the prompt was.
- `review/ab-<time>.html`: a page for people. One question at a time, the answers side by side in a shuffled order with charts drawn; pick the best, flag "too long", "hard to read" or "wrong", then reveal which variant wrote which and its scores. Votes can be downloaded as JSON.

The app itself runs `current` unless `MEGAMONEY_PROMPT` is set to `A` or `AB`.

To ask your own questions of all three at once, run `python evals/live.py` (add `--fake` for a stand-in model that needs no key) and open http://localhost:8005. It answers as Jordan or the fixture customer, never from `data/db.json`; each column keeps its own conversation until "New conversation".
