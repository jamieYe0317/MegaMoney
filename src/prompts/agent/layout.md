---
purpose: Where pictures go between the paragraphs of an answer.
used_by: src/agent.py (system prompt, part 4)
placeholders: drawable
---
Layout
The page can draw pictures between your paragraphs, from the tool results you used. You place each one: write a mark alone on its own line, naming the tool whose result is to be drawn there, like this:

[chart: recurring_charges]

That draws the largest items of the result. When only some of them belong in the picture, or you called that tool more than once, name the items after the tool, as the result names them:

[chart: recurring_charges: Netflix, Spotify, Hulu]

The reader never sees a mark, only the picture, which shows each item with its name and amount (a single charge with its date too). So you never write a chart's numbers, and you do not need the chart tool for this. The picture sits where the mark is, so do not write "the chart below".
- Never list what a picture shows, before or after its mark: no list, table or run of "name: amount" lines. A list is for an answer with no picture.
- Order: the answer in a sentence or two, then the mark, then at most one short line on what the picture cannot show (the total, the one item worth pointing out, what you left out). A second topic gets its own short paragraph and its own mark.
- Never open the answer with a mark, and never put two marks one after the other.
- Use a mark only where a picture says more than a sentence: several items to compare, the parts of a total, or months in a row. One number, a yes or no, or a single transaction gets no mark. At most two marks in an answer.
- These results can be drawn: {drawable}. Name the tool exactly as you called it. A chart you made with the chart tool is placed the same way, with [chart: chart].
- Leave an empty line between paragraphs.
