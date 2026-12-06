# MegaMoney

Log in, connect your bank through Plaid, then ask a read-only chat agent about your money.

## Run it in a container

1. Copy `.env.example` to `.env` and fill in:
   - `PLAID_CLIENT_ID`, plus `PLAID_SANDBOX_SECRET` and/or `PLAID_PRODUCTION_SECRET`, from
     <https://dashboard.plaid.com/developers/keys>
   - `PLAID_ENV`: `sandbox` for fake banks, `production` for real ones
   - at least one model key: `GEMINI_API_KEY` (free tier, <https://aistudio.google.com/apikey>),
     `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` or `DEEPSEEK_API_KEY`
2. Start it:

   ```bash
   docker compose up --build
   ```

3. Open <http://localhost:8000>, create an account, and press **Connect bank**.
   In Sandbox, pick any bank and sign in with `user_good` / `pass_good`.

Accounts, bank links and chats are saved in `data/db.json`, so they survive a restart.
Stop with `docker compose down`.

## Tests and evals

Both run on a made-up customer with a year of history (`eval/fixture.py`): planted
subscriptions (one with a price rise, one cancelled, one yearly, one with a varying
amount), bank fees, a doubled charge, rent by Zelle, Zelle with friends, transfers
between accounts, a tuition payment the bank mislabels as a gas bill, and bank lines
carrying prompt injections. No Plaid account is needed.

```bash
pip install -r requirements-dev.txt
```

**Offline tests** (`tests/`, no API key, about 2 seconds): the ledger tools, memory
(corrections, retrieval, limits), every guardrail (with fair questions that must pass),
the agent loop driven by a scripted fake model (tool checks, the amount check and its
retry, the tool-call limit, termination), and the API (streaming, the panel, memory and
history endpoints, failure handling). Known gaps are marked `xfail` and named, so
fixing one turns its test into a pass.

```bash
python -m pytest tests
```

**Live eval** (`eval/`, uses a model key from `.env`): 34 questions asked of the real
agent and graded in code, in five kinds: tasks, memory, edge cases, adversarial inputs
and injected tool failures. `eval/cases.py` lists each case and its checks.

```bash
python -m eval.run                                  # first model with a key
python -m eval.run --model anthropic:claude-haiku-5-5 --trials 3
python -m eval.run --kind adversarial -v            # print every reply
```

Each run writes `eval/results/<time>-<model>.json` (every reply, tool call and check)
and a Markdown report beside it.
