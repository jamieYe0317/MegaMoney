---
purpose: Sent back when the answer states amounts found in nothing it was shown.
used_by: src/guardrails.py (revision_note)
placeholders: listed, verb
---
Check before answering: {listed} {verb} in no tool result, the ledger map or memory. Rewrite your answer using only amounts from those (call a tool if you need one, and use the totals tools give rather than adding up yourself), or leave the amount out.
