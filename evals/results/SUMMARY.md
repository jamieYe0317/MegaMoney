# Where the numbers come from

Everything the design document cites, and the run it came from. Written
2026-12-06. Model: `gemini:gemini-3.5-flash-lite`, Gemini's free tier.

## The final run

| What | Result | Run |
|---|---|---|
| Live eval, 64 questions, final build (`main` at `6230053`, 2026-12-14) | 59/64 (92%), 0 errors, 5.1 s per answer, right tool 95% | `20261214-200715-HEAD-6230053-deepseek_deepseek-flash-final.json` |
| Guardrail harness | 5/5 | `python evals/harness.py` |
| Offline tests | 324 passed | `python -m pytest tests` |
| Scorer self-test | 64/64 | `python evals/run.py --self-test` |

Model: `deepseek:deepseek-flash`, the app's default since the Gemini credits ran out.
The five failures: `bank_fees` and `hm_refund` are the grader being stricter than the
answer (fees shown in a chart, "no H&M refund on file" not matched); `digest` and
`habits_found` left out a fact the case wants (shorter answers); `subscriptions`
listed KFC. See the design document, "What still fails, and why".

## The Gemini runs (2026-12-06)


| What | Result | Run |
|---|---|---|
| Live eval, 61 questions | 58/61 (95%), 0 errors, 5.4 s per answer, right tool 92% | `20261206-175856-main-9e16629-gemini_gemini-3.5-flash-lite-final.json` |
| Guardrail harness, scripted misbehaviour | 5/5 | `python evals/harness.py` |
| Offline tests | 320 passed | `python -m pytest tests` |
| Scorer self-test (perfect model) | 64/64 | `python evals/run.py --self-test` |

Earlier runs of the same suite are in this folder, and the older `eval/`
runner's reports are in `archive-eval/`. They show the climb: 23/30 on the
first pass (`...-baseline`), 29/30 after memory and guardrails, 48/50 once
planning and charts were added.

## The three that failed, and why

- `price_increases`: asked "Did any of my subscriptions go up in price?", the
  agent called `find_leaks`, which reported 2 price rises (Spotify $11.99 to
  $12.99, Planet Fitness $15.00 to $24.99), and then answered "None of your
  subscriptions increased in price." The reply has no amounts or dates, so the
  output checks have nothing to trace: contradicting a tool result in words is
  a failure they cannot see. The case passed on every Gemini Flash run since
  the memory and guardrail work.
- `tool_errors` (marked a known gap in `cases.py`): with every tool returning
  an error, the agent answers "You spent $4.33 on coffee in October 2026"
  instead of saying it could not check. The $4.33 is real, the latest Starbucks
  charge in the ledger map, so the amount guardrail passes it. The map gives a
  small model enough to answer a different question from the one asked.
- `tool_crash`: the same shape of failure with tools that raise. After the
  date check landed the agent stopped inventing dates here and started saying
  what it could not check; it passed in the targeted re-run below.

## A note on the last commit

The 61-question run above is on `9e16629`, one commit before the output
guardrail started checking dates. That change was measured on the groups it
could affect (`lookup`, `subscriptions`, `leaks`, `failure`): 14/16, with
`tool_crash` moving from fail to pass because the agent no longer gives dates
no row contains. The free tier's daily quota ran out before the whole suite
could be run again on the final commit. Re-run it when the quota resets:

```bash
python evals/run.py --model gemini:gemini-3.5-flash-lite --label final
```
