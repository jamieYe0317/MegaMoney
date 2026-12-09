---
purpose: Sent back when the answer is a tool call written out as text instead of an answer.
used_by: src/guardrails.py (TOOL_CALL_NOTE)
placeholders: none
---
Check before answering: your answer was a lookup written out as text, which the user would see as code. Do not write tool calls in your answer. Answer the user's question now, in plain words, from what you have already found, and say what you could not check.
