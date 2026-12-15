# MegaMoney

Log in, connect your bank through Plaid, then ask a read-only chat agent about your money.

The first thing you see after connecting is an opening report: five cards, read at your
own pace, covering what came in against what went out, where it went, what repeats every
month and what your costliest habit is, each with a few of the charges behind it. It ends
with budgets and goals worked out from those figures; picking one saves a real budget or
goal; the "Ask MegaMoney" plan sends its question as the first chat message. Every figure in the report
is computed in `src/report.py` from the same tools the agent calls. The model is asked one
thing only, in the background, and can be skipped entirely: which of the plans to put
first, and a sentence on why. Anything it writes is checked against the figures it was
shown, and anything that fails falls back to the wording in the code.

Then it answers questions ("what am I paying for every month?", "is there any money I could
get back?"), keeps what you tell it between chats, plans ahead with budgets, goals,
upcoming bills, what-ifs, cash flow, net worth and loan payoff, and draws charts. It
cannot move money: no tool can act at the bank, and the only tools that write save
the user's own memories, budgets and goals inside MegaMoney.

## Settings

Copy `.env.example` to `.env` and fill in:

- `PLAID_CLIENT_ID`, plus `PLAID_SANDBOX_SECRET` and/or `PLAID_PRODUCTION_SECRET`, from
  <https://dashboard.plaid.com/developers/keys>
- `PLAID_ENV`: `sandbox` for fake banks, `production` for real ones
- at least one model key: `DEEPSEEK_API_KEY` (the default, <https://platform.deepseek.com/api_keys>),
  `GEMINI_API_KEY`, `OPENAI_API_KEY` or `ANTHROPIC_API_KEY`
- optional: the `SMTP_…` settings, to send email alerts (without them, alerts are only
  listed in Settings). `.env.example` explains each one.

Every key you fill in adds that provider's models to the picker in the chat.

## Run it in a container

```bash
docker compose up --build
```

Open <http://localhost:8000>, create an account, and press **Connect bank**.
In Sandbox, pick any bank and sign in with `user_good` / `pass_good`.

To look around without a bank, press **Log in** with the username and password left empty:
that opens the demo account, which holds sample data (a made-up year of a New York college student, `src/demo_data.py`) and needs no Plaid keys.
Each demo login starts fresh: its chat is kept in memory for that login only and never saved.

For a heavier spender, register any account and load "Jordan", a made-up year of chaotic
spending, into it: `python evals/persona.py <username>`. Do not press Sync on that account.

Accounts, bank links and chats are saved in `data/db.json`, so they survive a restart.
Stop with `docker compose down`.

## Run it without Docker

Python 3.13, and the same `.env`:

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn server:app --port 8000
```

`data/db.json` is written next to the code, so the app keeps its state between runs
the same way. Add `--reload` while working on it.

## Which model to pick

`deepseek-flash` is the default: the first model in the picker when `DEEPSEEK_API_KEY`
is set. A full eval run costs a few cents and a two- or three-tool answer comes back in
a few seconds. Most of the project was built on `gemini-3.5-flash-lite` on Gemini's free
tier, and its results are kept in `evals/results/`; we moved to DeepSeek when the Gemini
credits ran out. The agent does not depend on any one provider: the loop in
`src/agent.py` is the same for all of them, and each provider is one small module in
`src/llm/`. Any key you add puts that provider's models in the picker.

On Gemini's free tier, plan around the rate limit: a full eval run uses about 70 model
calls and will be throttled partway through. The runner waits it out rather than
failing, but it takes longer than the question count suggests.

## Tests and evals

```bash
pip install -r requirements-dev.txt
```

**Offline tests** (`tests/`, no API key, about 10 seconds): the ledger tools, memory
(corrections, retrieval, limits), every guardrail (with fair questions that must pass),
the agent loop driven by a scripted fake model (tool checks, the amount and date checks
and their retry, the tool-call limit, termination), and the API (streaming, the panel,
memory and history endpoints, failure handling). They run against a made-up customer
with a year of history, `tests/fixture.py`: planted subscriptions (one with a price
rise, one cancelled, one yearly, one with a varying amount), bank fees, a doubled
charge, rent by Zelle, Zelle with friends, transfers between accounts, a tuition
payment the bank mislabels as a gas bill, and bank lines carrying prompt injections.

```bash
python -m pytest tests
```

**Live eval** (`evals/`, uses a model key from `.env`): 64 questions asked of the real
agent and graded in code, covering lookups, totals, subscriptions, recoverable money,
refunds, what the data does and does not cover, safety, prompt injection, broken
tools, memory, planning, charts, spending habits and follow-ups. Every expected number is worked out
from the frozen fixture without `src/ledger.py`, so a bug in our own arithmetic fails
a case rather than hiding in it.

```bash
python evals/run.py --model deepseek:deepseek-flash
python evals/run.py --list                      # the questions and expected answers
python evals/run.py --self-test                 # check the scorer, no key needed
python evals/compare.py --latest 2              # two runs side by side
```

Each run writes `evals/results/<time>-<branch>-<commit>-<model>.json` with every reply,
tool call and check. `evals/README.md` explains the case format, the score and how to
add a case. Runs from the older `eval/` suite, which `evals/` replaced, are kept in
`evals/results/archive-eval/`.

**Guardrail harness** (`python evals/harness.py`, no API key): some guards only fire
when the model misbehaves, such as an empty reply or a false "I saved that". The
harness scripts those replies with a fake model and checks what the agent does.

## Layout

| Path | What it is |
|---|---|
| `server.py` | FastAPI: login, Plaid binding, chat (streaming), memory, plans, the panel |
| `src/agent.py` | The system prompt, the tools the model may call, and the turn loop |
| `src/ledger.py` | The transaction store and the read-only lookups over it |
| `src/planning.py` | Budgets, goals, upcoming bills, what-ifs, cash flow, net worth, payoff, charts |
| `src/memory.py` | Corrections and notes, and how they are retrieved |
| `src/guardrails.py` | The checks on input, tool calls and output |
| `src/report.py` | The opening report: its findings, the plans it offers, and the one call that orders them |
| `src/plaid.py`, `src/llm/` | The two outside services: the bank and the model |
| `static/index.html` | The page: chat, the side panel and the charts |
| `static/style.css` | The design tokens (type, colour, depth, motion) and everything built on them |
| `static/report.js`, `static/report.css` | The opening report's stepper |
| `static/vendor/rough.js` | The only front-end dependency: 27KB of hand-drawn SVG strokes (MIT), vendored so the app still works offline |
| `design/` | The design document, its diagrams and the demo script |

The design document is `design/design-doc.tex`, with `design/design-doc.pdf` committed
beside it. It needs a XeTeX engine, since it uses `fontspec`:

```bash
tectonic -X compile design/design-doc.tex --outdir design
```

`design/make_diagrams.py` redraws both diagrams from the standard library alone, so
they can be regenerated when the code changes.
