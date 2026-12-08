---
purpose: Variant A+B. Returned inside the recurring_charges tool's result as how_to_answer (moved from agent/questions.md).
used_by: src/routing.py
placeholders: none
---
This is the first of two lookups, always both. Next, go through the map line by line for merchants that are normally subscriptions or memberships (streaming, software, AI and cloud services, phone, internet, insurance, gyms, news, app stores) and that this result did not return because the amount varies or it has billed only once, and call search_transactions with all of them as terms.
Report every recurring bill from both lookups, not a sample. A result with only two charges is weak evidence: judge it by what the merchant is. You cannot know which services the user really uses, so point to signs (two services that do the same job, a price that went up, a small charge that has run for many months) and let the user decide.
