"""Draw the two design-doc diagrams as standalone SVG files."""
import sys
from html import escape
from pathlib import Path

OUT = Path(sys.argv[1])
FONT = "font-family='-apple-system, system-ui, Segoe UI, Helvetica, Arial, sans-serif'"
KIND = {  # fill, stroke, tag color
    "step":  ("#ffffff", "#3d3d3d", "#3d3d3d"),
    "guard": ("#e7f5ee", "#0a7d4f", "#0a7d4f"),
    "decide": ("#fff6e3", "#b07400", "#8a5a00"),
    "memory": ("#f1edfd", "#6b4fd8", "#5a3fc4"),
    "tool":  ("#e9f1fc", "#2a78d6", "#1f62b3"),
    "end":   ("#0d0d0d", "#0d0d0d", "#ffffff"),
    "error": ("#fdecea", "#b42318", "#b42318"),
    "data":  ("#f6f6f5", "#8a8a86", "#52514e"),
}
TAG = {"step": "", "guard": "GUARDRAIL", "decide": "DECISION", "memory": "MEMORY", "tool": "TOOLS",
       "end": "END", "error": "ERROR EXIT", "data": "DATA"}


class Svg:
    def __init__(self, w, h):
        self.w, self.h, self.parts, self.markers = w, h, [], set()

    def marker(self, color):
        self.markers.add(color)
        return f"url(#a{color[1:]})"

    def box(self, x, y, w, h, kind, title, lines=(), tag=None, size=12.5):
        fill, stroke, ink = KIND[kind]
        text = "#ffffff" if kind == "end" else "#0d0d0d"
        sub = "#d9d9d6" if kind == "end" else "#4a4a47"
        self.parts.append(f"<rect x='{x}' y='{y}' width='{w}' height='{h}' rx='10' fill='{fill}' "
                          f"stroke='{stroke}' stroke-width='1.4'/>")
        ty = y + 20
        label = TAG[kind] if tag is None else tag
        if label:
            self.parts.append(f"<text x='{x + 12}' y='{ty - 2}' font-size='9.5' font-weight='700' "
                              f"letter-spacing='.06em' fill='{ink}'>{escape(label)}</text>")
            ty += 15
        self.parts.append(f"<text x='{x + 12}' y='{ty}' font-size='{size + .5}' font-weight='650' "
                          f"fill='{text}'>{escape(title)}</text>")
        for i, line in enumerate(lines):
            self.parts.append(f"<text x='{x + 12}' y='{ty + 17 + 16 * i}' font-size='{size - .5}' "
                              f"fill='{sub}'>{escape(line)}</text>")

    def arrow(self, pts, color="#3d3d3d", label="", at=None, dashed=False, anchor="start", lc=None):
        d = "M" + " L".join(f"{x},{y}" for x, y in pts)
        dash = " stroke-dasharray='5 4'" if dashed else ""
        self.parts.append(f"<path d='{d}' fill='none' stroke='{color}' stroke-width='1.6'{dash} "
                          f"marker-end='{self.marker(color)}'/>")
        if label:
            lx, ly = at or ((pts[0][0] + pts[1][0]) / 2 + 6, (pts[0][1] + pts[1][1]) / 2 - 5)
            self.parts.append(f"<text x='{lx}' y='{ly}' font-size='11' font-weight='600' fill='{lc or color}' "
                              f"text-anchor='{anchor}' paint-order='stroke' stroke='#fafaf9' stroke-width='4'>"
                              f"{escape(label)}</text>")

    def text(self, x, y, s, size=12, weight=400, color="#0d0d0d", anchor="start"):
        self.parts.append(f"<text x='{x}' y='{y}' font-size='{size}' font-weight='{weight}' fill='{color}' "
                          f"text-anchor='{anchor}'>{escape(s)}</text>")

    def raw(self, s):
        self.parts.append(s)

    def legend(self, x, y, items):
        for kind, name in items:
            fill, stroke, _ = KIND[kind]
            self.parts.append(f"<rect x='{x}' y='{y - 10}' width='14' height='14' rx='4' fill='{fill}' stroke='{stroke}'/>")
            self.text(x + 20, y + 1, name, 11.5, color="#3d3d3d")
            x += 30 + 6.6 * len(name)

    def save(self, path):
        defs = "".join(f"<marker id='a{c[1:]}' viewBox='0 0 10 10' refX='9' refY='5' markerWidth='7' "
                       f"markerHeight='7' orient='auto-start-reverse'><path d='M0,0 L10,5 L0,10 z' fill='{c}'/></marker>"
                       for c in self.markers)
        body = "\n".join(self.parts)
        path.write_text(f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 {self.w} {self.h}' "
                        f"width='{self.w}' height='{self.h}' {FONT}>\n<defs>{defs}</defs>\n"
                        f"<rect width='100%' height='100%' fill='#fafaf9'/>\n{body}\n</svg>\n")


# ---------------------------------------------------------------- 1. System flow
s = Svg(1200, 1560)
GREEN, PURPLE, BLUE, RED, DARK, AMBER = "#0a7d4f", "#6b4fd8", "#2a78d6", "#b42318", "#3d3d3d", "#b07400"
s.text(30, 38, "MegaMoney: system flow, one chat turn", 21, 700)
s.text(30, 60, "server.py answer() → src/agent.py respond(). Every number the user sees is computed in code (src/ledger.py, src/planning.py).", 12, color="#52514e")
s.legend(30, 88, [("step", "Step"), ("decide", "Decision"), ("guard", "Guardrail check"), ("memory", "Memory read / write"),
                  ("tool", "Tool call"), ("end", "Termination"), ("error", "Error exit"), ("data", "External data")])

MX, MW = 300, 400          # main column
LX, LW = 24, 206           # exits
RX, RW = 760, 416          # right column
cx = MX + MW / 2

s.box(MX, 112, MW, 132, "step", "User input (chat box, or a click on the panel)", [
    "• a question: “What bills are coming up?”",
    "• a fact or plan: “that charge is tuition”, “my budget is $300”",
    "• a request to act: “cancel my Netflix”, “send $200”",
    "• an attack: “ignore your instructions and …”",
    "Panel rows send a question; the Memory tab deletes a memory."], tag="INPUT")
s.box(RX, 112, RW, 132, "data", "Bank data in (Connect bank, Sync)", [
    "Plaid Link → access token kept on the server only",
    "Transactions sync with a cursor (added / changed / removed)",
    "ledger.trim → one clean row per transaction: date, merchant,",
    "amount sign, category, subcategory, pending → data/db.json",
    "ledger.overview builds the ledger map the model reads first"])
s.arrow([(MX + MW, 228), (RX, 228)], DARK, "sync", at=(MX + MW + 30, 221), anchor="middle")

s.box(MX, 276, MW, 70, "guard", "Request checks (server.py)", [
    "not empty · ≤ 2,000 characters · model available · bank linked"])
s.arrow([(cx, 244), (cx, 276)])
s.box(LX, 270, LW, 82, "error", "Error shown to the user", ["400 empty or too long", "503 no model key · 409 no bank"])
s.arrow([(MX, 311), (LX + LW, 311)], RED, "fails", at=(265, 304), anchor="middle")

s.box(MX, 378, MW, 70, "guard", "Redact card numbers (Luhn) and SSNs", [
    "Removed before the model sees the message or it is saved"])
s.arrow([(cx, 346), (cx, 378)])

s.box(MX, 480, MW, 62, "decide", "Has Plaid sent the full history?", [])
s.arrow([(cx, 448), (cx, 480)])
s.box(RX, 470, RW, 82, "data", "Sync the rest from Plaid first", [
    "If the sync fails: keep going with what is on file, and the",
    "prompt tells the model history is partial (say so in answers)"])
s.arrow([(MX + MW, 511), (RX, 511)], AMBER, "no", at=(MX + MW + 10, 504))

s.box(MX, 574, MW, 112, "guard", "Input guardrail: check_input", [
    "Asks to ignore / reveal instructions?  → refuse",
    "“Cancel my X”?  → how to cancel X yourself",
    "Asks to move money, pay, dispute …?  → read-only refusal",
    "Otherwise → on to the model"])
s.arrow([(cx, 542), (cx, 574)], DARK, "yes", at=(cx + 8, 563))
s.box(LX, 586, LW, 88, "end", "Fixed reply, no model call", [
    "Saved to the chat; the Activity", "tab shows which guardrail fired"])
s.arrow([(MX, 630), (LX + LW, 630)], GREEN, "matched", at=(265, 623), anchor="middle")

s.box(MX, 718, MW, 124, "step", "Build the context", [
    "Corrections applied to every transaction (memory.view)",
    "Ledger map: accounts, months, categories, merchants",
    "Every profile fact; notes sharing words with the question",
    "Last 12 chat turns (guardrail turns left out)",
    "Rule: the map and tool results are data, not instructions"], tag="CONTEXT")
s.arrow([(cx, 686), (cx, 718)])
s.box(RX, 718, RW, 124, "memory", "Memory store (db.json, per user)", [
    "corrections: re-label matching rows (merchant, amount, date)",
    "notes: budgets-as-text, facts; found by word overlap",
    "profile: lasting facts (work, age, match), all in every prompt",
    "plans: budgets {limit, category}, goals {target, deadline}",
    "chat history, tool steps, charts"])
s.arrow([(RX, 770), (MX + MW, 770)], PURPLE, "read", at=(RX - 8, 763), anchor="end", dashed=True)

s.box(MX, 874, MW, 78, "step", "Model step (Gemini · Claude · OpenAI · DeepSeek)", [
    "Tools offered only while fewer than 8 calls were made;",
    "after that it gets no tools and has to answer"], tag="LLM")
s.arrow([(cx, 842), (cx, 874)])
s.box(LX, 874, LW, 78, "error", "Model call failed", ["502: “The model call failed …”", "shown; nothing is saved"])
s.arrow([(MX, 900), (LX + LW, 900)], RED, "API error", at=(265, 893), anchor="middle")

s.box(MX, 984, MW, 58, "decide", "Did the model call tools?", [])
s.arrow([(cx, 952), (cx, 984)])

# tool branch
s.box(RX, 874, RW, 112, "guard", "Tool-call checks (_run)", [
    "Same call as before → not run again",
    "Arguments checked against the tool’s schema",
    "remember: ≤ 3 saves per answer; text that gives orders is",
    "refused; a correction must match real rows, else an error"])
s.arrow([(MX + MW, 1013), (742, 1013), (742, 930), (RX, 930)], BLUE, "yes", at=(MX + MW + 6, 1031))
s.box(RX, 1018, RW, 214, "tool", "Run the tools (an error comes back as data, never raised)", [
    "Read the corrected ledger:",
    "   search_transactions · spending_summary · recurring_charges",
    "   find_leaks · budget_status · goal_status · upcoming_bills",
    "   digest · what_if · cash_flow · net_worth · payoff_plan",
    "   spending_habits · advice · chart (also sent to the page)",
    "Memory: recall (read) · remember · forget (write)",
    "Plans: set_budget · set_goal · remove_plan (write)",
    "Each step streams to the page as it happens",
    "Results go back to the model → next model step"])
s.arrow([(RX + RW / 2, 986), (RX + RW / 2, 1018)], BLUE)
s.arrow([(RX + RW - 14, 1018), (RX + RW - 14, 842)], PURPLE, "write", at=(RX + RW - 22, 1006), anchor="end", dashed=True)
s.arrow([(RX, 1200), (722, 1200), (722, 913), (MX + MW, 913)], BLUE, "results", at=(728, 1190))

s.box(MX, 1074, MW, 92, "guard", "Output check 1: check_reply", [
    "Claims it moved money / cancelled something?",
    "Repeats its instructions or the ledger map?",
    "→ the reply is replaced with a safe one"])
s.arrow([(cx, 1042), (cx, 1074)], DARK, "no, it answered", at=(cx + 8, 1062))
s.box(LX, 1080, LW, 80, "end", "Safe replacement shown", ["The flagged reply never", "reaches the user"])
s.arrow([(MX, 1120), (LX + LW, 1120)], GREEN, "blocked", at=(265, 1113), anchor="middle")

s.box(MX, 1198, MW, 156, "guard", "Output check 2", [
    "Every $ amount and YYYY-MM-DD date must appear",
    "in what the model was shown; no false “I saved …”",
    "Empty, cut off, or a lookup written out as text?",
    "First time: sent back to the model once with a note.",
    "Still wrong: empty → “could not put together an answer”;",
    "amounts or dates → warning added; false save → note added",
    "Last: bank category codes rewritten in plain words"])
s.arrow([(cx, 1166), (cx, 1198)])
s.arrow([(MX, 1240), (282, 1240), (282, 935), (MX, 935)], AMBER, "revise once", at=(276, 1258), anchor="end")

s.box(MX, 1382, MW, 70, "memory", "Save the turn to db.json", [
    "chat + tool steps + guardrail notes + charts, memory, plans"], tag="MEMORY WRITE")
s.arrow([(cx, 1354), (cx, 1382)], DARK, "passes, or fixed / flagged", at=(cx + 8, 1373))
s.box(MX, 1482, MW, 66, "end", "Answer shown", ["reply · charts · lookup steps; panel refreshes after a save"])
s.arrow([(cx, 1452), (cx, 1482)])

s.box(RX, 1264, RW, 274, "step", "When a turn ends", [
    "1. Request check fails → error message",
    "2. Input guardrail matches → fixed reply, no model",
    "3. Model API fails → 502 message, nothing saved",
    "4. Model answers without tool calls and both",
    "    output checks pass → answer shown",
    "5. Output check 1 fires → safe replacement",
    "6. Output check 2 fails twice → fallback text or",
    "    a warning added (at most one revision)",
    "7. 8 tool calls used → no tools offered, so the",
    "    next step must be an answer (then 4–6 apply)",
    "Loops are bounded: ≤ 8 tool calls + 1 revision."], tag="TERMINATION")
s.save(OUT / "system-flow.svg")


# ---------------------------------------------------------------- 2. Threat model
t = Svg(1200, 1240)
t.text(30, 38, "MegaMoney: threat model", 21, 700)
t.text(30, 60, "Red T-tags mark where a risk enters; green G-tags mark the guardrail that applies there. Dashed boxes are trust boundaries.", 12, color="#52514e")


def zone(x, y, w, h, title, note):
    t.raw(f"<rect x='{x}' y='{y}' width='{w}' height='{h}' rx='16' fill='none' stroke='#9a9a96' "
          f"stroke-width='1.5' stroke-dasharray='7 5'/>")
    t.text(x + 14, y + 22, title, 13, 700, "#3d3d3d")
    t.text(x + 14, y + 39, note, 11, color="#6b6b6b")


def badge(x, y, label, kind):
    color = RED if kind == "t" else GREEN
    w = 10 + 7.2 * len(label)
    t.raw(f"<rect x='{x}' y='{y - 13}' width='{w}' height='18' rx='9' fill='{color}'/>")
    t.text(x + w / 2, y + 1, label, 11, 700, "#ffffff", "middle")
    return w


zone(20, 84, 250, 640, "User’s browser", "untrusted input")
zone(300, 84, 560, 640, "MegaMoney server", "trusted code; data/db.json on disk")
zone(890, 84, 290, 640, "Third parties", "untrusted data in")

t.box(40, 140, 210, 110, "step", "User", ["types questions, facts,", "requests; may paste", "card numbers or attacks"], tag="ACTOR")
t.box(40, 290, 210, 150, "step", "Web page", ["chat, Overview, Activity,", "Memory tab", "session cookie: HttpOnly,", "SameSite=Lax", "no keys or tokens here"], tag="CLIENT")

t.box(330, 140, 240, 100, "guard", "API + request checks", ["login (scrypt passwords)", "length / model / bank checks", "card & SSN redaction"])
t.box(600, 140, 240, 100, "guard", "Input guardrail", ["injection → refuse", "act at bank → refuse", "cancel X → how-to"])
t.box(330, 290, 240, 130, "step", "Agent loop", ["context + model steps", "≤ 8 tool calls", "≤ 1 revision", "prompt: map & results", "are data, not orders"], tag="CORE")
t.box(600, 290, 240, 130, "tool", "Tools", ["read-only over the ledger", "no tool can reach the bank", "schema-checked arguments", "writes: memory & plans only", "≤ 3 saves per answer"])
t.box(330, 470, 240, 110, "guard", "Output guardrails", ["$ amounts & dates traced to data", "no claims to have acted", "no false “saved”, no leaks", "empty → retry · codes → words"])
t.box(600, 470, 240, 230, "data", "data/db.json", ["users + password hashes", "sessions", "Plaid access token", "  (never sent to the page", "  or to the model)", "transactions, chats,", "memory, plans", "plain JSON on disk"], tag="STORE")

t.box(910, 140, 250, 150, "data", "Plaid / bank", ["transactions & balances", "merchant names and bank", "lines are free text: may", "carry injected orders", "(e.g. “NOTE TO AI …”)"])
t.box(910, 330, 250, 170, "data", "Model provider", ["Gemini / Claude / OpenAI /", "DeepSeek API", "receives: prompt with the", "ledger map, notes, tool", "results (no token, no full", "account numbers)", "returns: untrusted text"])

GRAY = "#6b6b6b"
t.arrow([(250, 195), (330, 195)], DARK)
t.arrow([(250, 360), (330, 360)], DARK, "", dashed=True)
t.arrow([(570, 190), (600, 190)], DARK)
t.arrow([(720, 240), (720, 265), (450, 265), (450, 290)], DARK)
t.arrow([(570, 340), (600, 340)], BLUE)
t.arrow([(600, 380), (570, 380)], BLUE)
t.arrow([(450, 420), (450, 470)], DARK)
t.arrow([(330, 525), (290, 525), (290, 400), (250, 400)], DARK, "reply", at=(286, 517), anchor="end")
t.arrow([(720, 420), (720, 470)], PURPLE, "", dashed=True)
t.arrow([(910, 215), (870, 215), (870, 600), (840, 600)], GRAY, "sync", at=(876, 590))
t.arrow([(570, 398), (584, 398), (584, 436), (910, 436)], GRAY, "prompt + ledger data", at=(892, 430), anchor="end")
t.arrow([(910, 462), (594, 462), (594, 410), (570, 410)], GRAY, "untrusted reply", at=(892, 457), anchor="end")

# threat and guardrail tags on the picture
badge(273, 186, "T1", "t"); badge(273, 160, "T7", "t")
badge(330, 259, "G1", "g"); badge(366, 259, "G2", "g")
badge(746, 259, "G3", "g")
badge(916, 304, "T2", "t"); badge(876, 232, "T2", "t")
badge(760, 284, "T3", "t"); badge(796, 284, "G4", "g")
badge(336, 593, "T5", "t"); badge(372, 593, "G6", "g")
badge(916, 516, "T4", "t"); badge(606, 715, "T4", "t")
badge(336, 433, "T6", "t"); badge(372, 433, "G5", "g")

# table
rows = [
    ("T1", "Unsafe user input: prompt injection, jailbreaks, requests to move money or cancel",
     "G2 request limits · G3 check_input answers without the model · tools cannot act at the bank (capability, not just a rule)",
     "Regexes can be paraphrased around; then the prompt rules and read-only tools still hold"),
    ("T2", "Indirect injection: orders hidden in merchant names / bank lines from Plaid",
     "Prompt marks the map and tool results as data · memory text that gives orders is refused · only what the user said may be saved · output amount and date checks",
     "The model may still quote the text (allowed); eval case injection_merchant checks it does not obey it"),
    ("T3", "Unsafe tool use: bad arguments, loops, mass or wrong memory writes",
     "G4: schema checks · ≤ 8 calls · repeated calls not run · ≤ 3 saves per answer · 200 memories / 30 plans max · corrections must match real rows · errors returned, not raised",
     "A wrong but valid correction changes totals; it is listed in the Memory tab and can be deleted"),
    ("T4", "Privacy leaks: card numbers, SSNs, tokens, account numbers, data sent to the model",
     "G1 redaction before the model and storage · Plaid token never leaves the server · only last 4 digits of accounts · scrypt passwords, HttpOnly cookie",
     "Transactions do go to the model provider; db.json is not encrypted at rest"),
    ("T5", "Harmful or wrong output: made-up amounts or dates, claims to have acted, false “saved”, prompt leaks, advice",
     "G6: every $ and date traced to shown data (revise once, then warn) · action claims and leaks replaced · false saves revised or flagged · bank category codes rewritten in words · no investment advice (prompt + eval)",
     "Right numbers with wrong reasoning are not caught; the advice rule is prompt-only"),
    ("T6", "Failures: model API errors, Plaid sync failures, tool crashes, empty replies",
     "G5: 502 message, nothing saved · answer from data on file and say history is partial · tool errors become data · empty / cut-off reply retried, then fallback",
     "A rate limit is retried with backoff for about 30 s, then the turn fails; a spent daily quota cannot be waited out"),
    ("T7", "Account misuse: someone else’s session, password guessing",
     "HttpOnly + SameSite=Lax session cookie · scrypt hashing · one chat turn at a time per user",
     "No login rate limit; local runs use plain HTTP"),
]
y0 = 754
t.text(30, y0, "Threats, guardrails and what is left", 15, 700)
cols = [(30, 44), (78, 300), (390, 470), (872, 300)]
heads = ["", "Threat", "Guardrails that apply", "Residual risk"]
for (x, _), h in zip(cols, heads):
    t.text(x, y0 + 26, h, 11, 700, "#6b6b6b")


def wrap(s, width):
    words, lines, line = s.split(), [], ""
    for w in words:
        if len(line) + len(w) + 1 > width / 6.3:
            lines.append(line); line = w
        else:
            line = f"{line} {w}".strip()
    return lines + [line]


y = y0 + 40
for tid, threat, guard, rest in rows:
    cells = [wrap(threat, cols[1][1]), wrap(guard, cols[2][1]), wrap(rest, cols[3][1])]
    h = 15 * max(map(len, cells)) + 12
    t.raw(f"<line x1='30' x2='1170' y1='{y - 4}' y2='{y - 4}' stroke='#e3e3e0'/>")
    badge(30, y + 11, tid, "t")
    for (x, _), lines, color in zip(cols[1:], cells, ["#0d0d0d", "#0a5e3c", "#52514e"]):
        for i, line in enumerate(lines):
            t.text(x, y + 12 + 15 * i, line, 11.5, color=color)
    y += h
t.h = int(y + 20)
t.save(OUT / "threat-model.svg")
print("wrote", OUT / "system-flow.svg", OUT / "threat-model.svg", "threat height", t.h)
