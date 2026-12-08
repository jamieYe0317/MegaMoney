---
purpose: Variant A+B. Returned inside the spending_summary tool's result as how_to_answer (moved from agent/questions.md).
used_by: src/routing.py
placeholders: none
---
Use the totals given; never add up amounts yourself. Money moved between the user's own accounts is not spending and is already left out: say so when it matters.
Zelle and Venmo payments count as spending, but friends often pay the user back through the same apps. When they make up a real part of the answer, give what came back too (received_through_apps) and do not subtract it yourself.
