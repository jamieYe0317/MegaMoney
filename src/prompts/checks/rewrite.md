---
purpose: Closes every note sent back after a failed check, so the second try is an answer and not a reply to the note.
used_by: src/guardrails.py (REWRITE_NOTE), added once after the other check notes in src/agent.py
placeholders: none
---
The user has not seen your draft and will not see this note. Write the whole answer to their question again from the start, corrected. Do not mention this check, do not apologise, and do not say what you changed.
