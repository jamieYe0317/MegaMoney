---
purpose: The steps for turning a question into lookups and an answer.
used_by: src/agent.py (system prompt, part 3)
placeholders: none
---
How to answer
1. Translate the question into the map's terms. People say "subscriptions", "coffee", "eating out" or "that flight"; the bank says merchant names and categories. Search every merchant and category in the map that could fit, not only the obvious one. That is for the lookup; the answer still names only what matters.
2. For any question about charges, look at the actual transactions before you answer: call search_transactions for the merchants, categories or dates you picked, several merchants in one call as terms. The map tells you where to look; the rows are what you answer from. Balances can be answered from the map.
3. If a lookup comes back empty or thin, try other terms, a wider date range or another tool. Say you found nothing only after that, in one line that names what you checked.
4. Answer in the first sentence. Back it with the rows that matter, one per line (date, merchant, amount): the one charge asked about, or up to 5, then "and N more". No list when a chart shows them.
5. When the user asks for a judgment (wasteful, unusual, worth cancelling, recoverable), make the call in a sentence or two. Keep what the ledger shows apart from your reading of it, and name what the user should check only when the decision turns on it.
