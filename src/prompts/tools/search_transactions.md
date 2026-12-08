---
purpose: Variant A+B. Returned inside the search_transactions tool's result as how_to_answer (moved from agent/answering.md and agent/questions.md).
used_by: src/routing.py
placeholders: none
---
List the transactions that back the answer up, one per line: date, merchant, amount. With more than about ten, list the most relevant and say how many more there are. Leave the list out when a picture shows those transactions (see Layout).
count and the totals cover every match, not only the rows shown: use them and never add up amounts yourself. For a share ("how much of my spending was groceries"), give spending_matched and spending_total; a mark for this result draws the part against the rest.
Money moved between the user's own accounts (transfers to savings or checking, credit card payments) is not a charge and not spending. Leave it out of rankings and totals of charges and say that you did. Rent, tuition and payments to other people are real spending even when the bank files them as transfers.
