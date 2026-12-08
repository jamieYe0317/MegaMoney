"""src/illustrate.py: which tool results get drawn under an answer."""

import json

from src import illustrate, ledger, memory, planning


def looked_at(user, *calls):
    """Tool calls run on the fixture, as (tool, args, result)."""
    tools = {"search_transactions": ledger.search_transactions, "spending_summary": ledger.spending_summary,
             "recurring_charges": ledger.recurring_charges, "cash_flow": planning.cash_flow}
    view = memory.view(user)
    return [(name, args, tools[name](view, **args)) for name, args in calls]


def recurring_reply(result, count=3):
    rows = result["recurring"][:count]
    return rows, "You pay for: " + "; ".join(f"{r['merchant']} ${r['amount']:,.2f} {r['cadence']}" for r in rows)


def test_only_what_the_answer_names_is_drawn(user):
    looked = looked_at(user, ("recurring_charges", {}))
    rows, reply = recurring_reply(looked[0][2])
    chart = illustrate.illustrate("what repeats?", reply, looked)["charts"][0]
    assert len(looked[0][2]["recurring"]) > len(rows)          # the tool returned more
    assert len(chart["labels"]) == len(rows)
    assert sorted(chart["series"][0]["values"]) == sorted(
        r["amount"] if r["cadence"] == "monthly" else r["monthly_cost"] for r in rows)


def test_an_answer_that_uses_no_data_gets_no_chart(user):
    looked = looked_at(user, ("recurring_charges", {}))
    assert illustrate.illustrate("q", "I can only help with your money.", looked) == {"charts": [], "summary": ""}
    assert illustrate.illustrate("q", "You spent $12.34.", []) == {"charts": [], "summary": ""}


def test_equal_values_are_not_drawn():
    same = illustrate._set("spending_summary", "Rent by month", "time", ["2026-01", "2026-02", "2026-03"],
                           [{"name": "Spent", "values": [1500.0, 1500.0, 1500.0]}], total=4500.0)
    assert illustrate.match(same, "Rent was $1,500.00 in January, February and March.") is None


def test_parts_of_a_whole_keep_adding_up(user):
    looked = looked_at(user, ("spending_summary", {"group_by": "category"}))
    result = looked[0][2]
    top = result["groups"][:3]
    reply = (f"You spent ${result['spending_total']:,.2f}: "
             + ", ".join(f"${g['total']:,.2f} on {g['group'].lower().replace('_', ' ')}" for g in top))
    chart = illustrate.illustrate("where did it go?", reply, looked)["charts"][0]
    assert chart["type"] == "donut" and chart["labels"][-1] == "Other"
    assert round(sum(chart["series"][0]["values"]), 2) == result["spending_total"]


def test_months_are_drawn_whole_as_bars(user):
    looked = looked_at(user, ("spending_summary", {"group_by": "month"}))
    result = looked[0][2]
    chart = illustrate.illustrate("by month?", f"In total you spent ${result['spending_total']:,.2f}.",
                                  looked)["charts"][0]
    assert chart["type"] == "bar" and chart["labels"] == sorted(g["group"] for g in result["groups"])


def two_options(user):
    looked = looked_at(user, ("spending_summary", {"group_by": "month"}), ("cash_flow", {"months": 6}))
    reply = (f"You spent ${looked[0][2]['spending_total']:,.2f} in all, "
             f"and ${looked[1][2]['total_spending']:,.2f} over the last six months.")
    return looked, reply


def test_one_data_set_is_not_put_to_the_model_to_choose(user):
    looked = looked_at(user, ("recurring_charges", {}))
    _, reply = recurring_reply(looked[0][2])
    calls = []
    drawn = illustrate.illustrate("q", reply, looked, lambda *a: calls.append(a) or "{}")
    assert drawn["charts"] and illustrate.CHOOSE_SYSTEM not in [system for system, _ in calls]


def test_a_chart_only_one_form_fits_needs_no_model_call():
    months = [{"month": f"{2025 + m // 12}-{m % 12 + 1:02d}", "income": 3000 + m, "spending": 2000 + 10 * m}
              for m in range(14)]                                # too many months for columns
    looked = [("cash_flow", {"months": 14}, {"months": months, "total_spending": 28910})]
    reply, marks = illustrate.layout("Over fourteen months you spent $28,910.\n\n[chart: cash_flow]")
    calls = []
    drawn = illustrate.illustrate("q", reply, looked, lambda *a: calls.append(a) or "{}", marks)
    assert drawn["charts"][0]["type"] == "line" and not calls


def categories(user):
    looked = looked_at(user, ("spending_summary", {"group_by": "category"}))
    result = looked[0][2]
    return looked, result, f"You spent ${result['spending_total']:,.2f} over the year."


def test_the_model_picks_the_form_among_those_that_fit(user):
    looked, result, reply = categories(user)
    assert len(result["groups"]) > illustrate.MAX_SLICES
    seen = []

    def ring(system, prompt):
        seen.append(prompt)
        return '{"a": "donut"}'
    drawn = illustrate.illustrate("where does my money go?", reply, looked, ring)
    chart = drawn["charts"][0]
    assert chart["type"] == "donut" and "the form by the model" in drawn["summary"]
    assert len(chart["labels"]) == illustrate.MAX_SLICES and chart["labels"][-1] == "Other"
    assert round(sum(chart["series"][0]["values"]), 2) == result["spending_total"]   # still the whole
    assert "$" not in seen[0].replace(reply, "")                # the model is shown no amounts of the data
    ranked = illustrate.illustrate("top categories?", reply, looked, lambda *a: '{"a": "hbar"}')["charts"][0]
    assert ranked["type"] == "hbar" and len(ranked["labels"]) > illustrate.MAX_SLICES


def test_a_form_that_does_not_fit_is_not_drawn(user):
    looked, _, reply = categories(user)
    default = illustrate.illustrate("q", reply, looked)["charts"][0]["type"]
    for answer in ('{"a": "bubble"}', '{"a": "bar"}', '{"a": "pie"}', '{"z": "donut"}', "not json"):
        assert illustrate.illustrate("q", reply, looked, lambda *a: answer)["charts"][0]["type"] == default

    def down(system, prompt):
        raise RuntimeError("rate limit")
    assert illustrate.illustrate("q", reply, looked, down)["charts"][0]["type"] == default


def test_what_repeats_can_be_bubbles(user):
    looked = looked_at(user, ("recurring_charges", {}))
    _, reply = recurring_reply(looked[0][2], count=4)
    assert illustrate.illustrate("q", reply, looked)["charts"][0]["type"] == "hbar"
    chart = illustrate.illustrate("what am I subscribed to?", reply, looked, lambda *a: '{"a": "bubble"}')["charts"][0]
    assert chart["type"] == "bubble" and len(chart["logos"]) == len(chart["labels"]) == 4


def test_the_model_picks_among_several_and_may_combine_months(user):
    looked, reply = two_options(user)
    drawn = illustrate.illustrate("q", reply, looked, lambda system, prompt: '{"charts": [["a", "b"]]}')
    assert len(drawn["charts"]) == 1 and len(drawn["charts"][0]["series"]) == 3
    assert "the model" in drawn["summary"]
    apart = illustrate.illustrate("q", reply, looked, lambda system, prompt: '{"charts": [["b"], ["a"]]}')
    assert len(apart["charts"]) == 2
    assert illustrate.illustrate("q", reply, looked, lambda system, prompt: '{"charts": []}')["charts"] == []


def test_a_bad_pick_falls_back_to_the_most_used_set(user):
    looked, reply = two_options(user)
    for answer in ("not json", '{"charts": "all"}', '{"charts": [["zz"]]}'):
        drawn = illustrate.illustrate("q", reply, looked, lambda system, prompt: answer)
        assert len(drawn["charts"]) <= 1

    def down(system, prompt):
        raise RuntimeError("rate limit")
    assert len(illustrate.illustrate("q", reply, looked, down)["charts"]) == 1


def test_the_model_is_never_shown_an_amount(user):
    looked, reply = two_options(user)
    seen = []
    illustrate.illustrate("q", "no figures here", looked, lambda system, prompt: seen.append(prompt) or "{}")
    options = [o for o in (illustrate.match(s, reply) for s in illustrate.collect(looked)) if o]
    prompt = illustrate._choose_prompt("q", "an answer", {"a": options[0]})
    assert "$" not in prompt and not any(str(v) in prompt for v in options[0]["series"][0]["values"])


def test_every_number_drawn_comes_from_a_tool_result(user):
    looked = looked_at(user, ("recurring_charges", {}), ("spending_summary", {"group_by": "merchant"}))
    _, reply = recurring_reply(looked[0][2], count=4)
    known = json.dumps([result for _, _, result in looked])
    for chart in illustrate.illustrate("q", reply, looked)["charts"]:
        for series in chart["series"]:
            assert all(str(v) in known for v in series["values"])


def test_marks_come_out_of_the_reply_and_keep_their_place():
    text, marks = illustrate.layout("You pay for three.\n\n[chart: recurring_charges]\n\nNetflix is the big one.\n[Chart]")
    assert text == "You pay for three.\n\nNetflix is the big one."
    assert marks == [(len("You pay for three."), "recurring_charges", ""), (len(text), "", "")]
    assert illustrate.layout("Three.\n\n[chart: recurring_charges: Netflix, Hulu]")[1] == [
        (len("Three."), "recurring_charges", "Netflix, Hulu")]
    assert illustrate.layout("No picture here.") == ("No picture here.", [])
    again = illustrate.marked(text, [{"after": marks[0][0], "source": "recurring_charges"}, {"after": marks[1][0]}])
    assert illustrate.layout(again) == (text, marks)


def test_a_chart_goes_where_the_answer_marked_it(user):
    looked = looked_at(user, ("spending_summary", {"group_by": "month"}), ("recurring_charges", {}))
    _, listed = recurring_reply(looked[1][2])
    total = looked[0][2]["spending_total"]
    reply, marks = illustrate.layout(f"{listed}\n\n[chart: recurring_charges]\n\nOver the year you spent "
                                     f"${total:,.2f}.\n\n[chart: spending_summary]\n\nThat is all.")
    asked = []
    drawn = illustrate.illustrate("q", reply, looked, lambda *a: asked.append(a) or "{}", marks)
    first, second = drawn["charts"]
    assert illustrate.CHOOSE_SYSTEM not in [system for system, _ in asked]    # the marks decide what is drawn
    assert (first["source"], first["after"]) == ("recurring_charges", len(listed))
    assert second["source"] == "spending_summary" and reply[second["after"]:].strip() == "That is all."


def test_a_mark_with_nothing_to_draw_is_dropped(user):
    looked = looked_at(user, ("recurring_charges", {}))
    reply, marks = illustrate.layout("I can only help with your money.\n\n[chart: net_worth]")
    assert illustrate.illustrate("q", reply, looked, None, marks)["charts"] == []


def test_without_marks_the_chart_follows_the_paragraph_that_uses_it(user):
    looked = looked_at(user, ("recurring_charges", {}))
    _, listed = recurring_reply(looked[0][2])
    reply = f"Here is what repeats.\n\n{listed}\n\nTell me if one of them is not a subscription."
    chart = illustrate.illustrate("q", reply, looked)["charts"][0]
    assert reply[:chart["after"]].endswith(listed)


def test_what_the_answer_says_it_left_out_is_not_drawn(user):
    looked = looked_at(user, ("recurring_charges", {}))
    rows, listed = recurring_reply(looked[0][2], count=4)
    out = rows[0]
    kept = "You pay for: " + "; ".join(f"{r['merchant']} ${r['amount']:,.2f}" for r in rows[1:])
    reply = f"{kept}.\n\nI left out {out['merchant']} (${out['amount']:,.2f}) because it is rent."
    chart = illustrate.illustrate("q", reply, looked)["charts"][0]
    assert out["merchant"] not in chart["labels"] and len(chart["labels"]) == 3


def test_merchants_are_drawn_as_bubbles_with_their_logos(user):
    looked = looked_at(user, ("spending_summary", {"group_by": "merchant"}))
    groups = looked[0][2]["groups"][:4]
    reply = "Most went to " + ", ".join(f"{g['group']} (${g['total']:,.2f})" for g in groups) + "."
    logos = {groups[0]["group"]: "https://logos.test/a.png"}
    chart = illustrate.illustrate("where did it go?", reply, looked, logos=logos)["charts"][0]
    assert chart["type"] == "bubble" and "Other" not in chart["labels"]
    totals = {g["group"]: g["total"] for g in looked[0][2]["groups"]}
    assert set(g["group"] for g in groups) <= set(chart["labels"])
    assert chart["series"][0]["values"] == [totals[label] for label in chart["labels"]]
    assert chart["logos"] == [logos.get(label, "") for label in chart["labels"]]


def test_two_merchants_are_not_enough_for_bubbles(user):
    looked = looked_at(user, ("spending_summary", {"group_by": "merchant"}))
    groups = looked[0][2]["groups"][:2]
    reply = "Most went to " + " and ".join(f"{g['group']} (${g['total']:,.2f})" for g in groups) + "."
    chart = illustrate.illustrate("where did it go?", reply, looked)["charts"][0]
    assert chart["type"] != "bubble" and "logos" not in chart


def test_a_marked_chart_draws_only_what_the_text_beside_it_names(user):
    looked = looked_at(user, ("recurring_charges", {}))
    rows, _ = recurring_reply(looked[0][2], count=4)
    aside, shown = rows[0], rows[1:]
    listed = "You pay for: " + "; ".join(f"{r['merchant']} ${r['amount']:,.2f}" for r in shown)
    reply, marks = illustrate.layout(f"{listed}.\n\n[chart: recurring_charges]\n\nThose are the steady ones.\n\n"
                                     f"A word on each.\n\n{aside['merchant']} is the other big one, at "
                                     f"${aside['amount']:,.2f}, but that is rent.")
    chart = illustrate.illustrate("q", reply, looked, None, marks)["charts"][0]
    assert aside["merchant"] not in chart["labels"] and len(chart["labels"]) == len(shown)


TRADER_JOES = ("search_transactions", {"terms": ["trader joe"]}, {
    "count": 3, "shown": 3, "total_out": 173.78, "by_merchant": [{"merchant": "Trader Joe's", "net_out": 173.78}],
    "transactions": [{"merchant": "Trader Joe's", "date": d, "amount": a, "direction": "out"}
                     for d, a in (("2026-12-02", 75.41), ("2026-11-30", 46.56), ("2026-11-13", 51.81))]})


def test_one_merchants_charges_are_columns_in_date_order():
    chart = illustrate.illustrate("q", "You went to Trader Joe's three times, $173.78 in all.", [TRADER_JOES])["charts"][0]
    assert chart["type"] == "bar" and chart["labels"] == ["Nov 13", "Nov 30", "Dec 2"]
    assert chart["series"][0]["values"] == [51.81, 46.56, 75.41]


def test_the_largest_charges_are_a_ranking_labelled_with_a_short_date():
    tool, args, result = TRADER_JOES
    chart = illustrate.illustrate("q", "You went to Trader Joe's three times, $173.78 in all.",
                                  [(tool, dict(args, sort="largest"), result)])["charts"][0]
    assert chart["type"] == "hbar"
    assert chart["labels"] == ["Trader Joe's · Dec 2", "Trader Joe's · Nov 13", "Trader Joe's · Nov 30"]


def test_a_marked_result_is_drawn_when_the_text_names_none_of_it(user):
    looked = looked_at(user, ("spending_summary", {"group_by": "category"}))
    text = "Here is where your money went this year."
    assert illustrate.illustrate("q", text, looked)["charts"] == []
    reply, marks = illustrate.layout(f"{text}\n\n[chart: spending_summary]")
    chart = illustrate.illustrate("q", reply, looked, marks=marks)["charts"][0]
    assert len(chart["labels"]) >= illustrate.MAX_SLICES


def test_an_item_the_chart_shows_is_not_listed_again(user):
    looked, result, first = categories(user)
    groups = result["groups"]
    said = lambda g: g["group"].lower().replace("_", " ").capitalize()
    listed = "\n".join(f"- {said(g)}: ${g['total']:,.2f} ({g['count']} charges)" for g in groups[:3])
    kept = f"- {said(groups[3])} (mostly the two flights in March): ${groups[3]['total']:,.2f}"
    other = "Last 30 days:\n- Rent and utilities: $1.23"
    reply, marks = illustrate.layout(f"{first}\n\n[chart: spending_summary]\n\nWhole year:\n{listed}\n{kept}"
                                     f"\n\n{other}")
    drawn = illustrate.illustrate("top categories?", reply, looked, marks=marks)
    assert drawn["reply"] == f"{first}\n\nWhole year:\n{kept}\n\n{other}"   # a line that says more stays
    assert drawn["charts"][0]["after"] == len(first)


def test_a_charge_the_chart_shows_is_not_listed_again():
    first = "You spent $173.78 at Trader Joe's over three trips."
    reply, marks = illustrate.layout(
        f"{first}\n\n[chart: search_transactions]\n\n"
        "2026-12-02 Trader Joe's $75.41\n- Nov 30: Trader Joe's, $46.56\n2026-11-13 Trader Joe's $51.81\n\n"
        "The $75.41 trip on 2026-12-02 was the biggest, about half again the other two.")
    drawn = illustrate.illustrate("q", reply, [TRADER_JOES], marks=marks)
    assert drawn["reply"] == (f"{first}\n\n"
                              "The $75.41 trip on 2026-12-02 was the biggest, about half again the other two.")
    assert drawn["charts"][0]["after"] == len(first)


def test_a_listed_charge_stays_when_no_chart_shows_it(user):
    looked = looked_at(user, ("recurring_charges", {}))
    listed = ", ".join(f"{c['merchant']} ${c['amount']:.2f}" for c in looked[0][2]["recurring"][:3])
    reply = f"You pay for {listed}.\n\n2026-12-02 Trader Joe's $75.41"
    assert illustrate.illustrate("q", reply, looked)["reply"] == reply


def test_a_date_does_not_name_its_month(user):
    looked = looked_at(user, ("spending_summary", {"group_by": "month"}), ("spending_summary", {"group_by": "category"}))
    top = looked[1][2]["groups"][0]
    reply, marks = illustrate.layout(f"From 2025-12-09 to 2026-12-08 most of it, ${top['total']:,.2f}, went to "
                                     f"{top['group'].lower().replace('_', ' ')}.\n\n[chart: spending_summary]")
    chart = illustrate.illustrate("where does it go?", reply, looked, marks=marks)["charts"][0]
    assert chart["title"].startswith("Spending by category")


def test_a_mark_names_what_goes_in_the_picture(user):
    looked = looked_at(user, ("recurring_charges", {}), ("spending_summary", {"group_by": "category"}))
    rows = looked[0][2]["recurring"]
    wanted = [r["merchant"] for r in rows[1:4]]
    reply, marks = illustrate.layout(f"You pay for {len(rows)} things, and {rows[0]['merchant']} is the largest."
                                     f"\n\n[chart: recurring_charges: {', '.join(wanted)}]")
    drawn = illustrate.illustrate("q", reply, looked, marks=marks)
    assert "[chart" not in drawn["reply"] and set(drawn["charts"][0]["labels"]) == set(wanted)


def test_a_marked_ring_shows_the_largest_parts_not_the_ones_mentioned(user):
    looked, result, first = categories(user)
    groups = result["groups"]
    said = lambda g: g["group"].lower().replace("_", " ")
    reply, marks = illustrate.layout(f"{first}\n\n[chart: spending_summary]\n\nNote {said(groups[3])} and "
                                     f"{said(groups[4])}, which are both small.")
    chart = illustrate.illustrate("where does it go?", reply, looked, lambda *a: '{"a": "donut"}', marks)["charts"][0]
    assert chart["type"] == "donut" and chart["labels"][0] == groups[0]["group"]


def test_a_share_of_spending_is_a_ring_of_the_part_and_the_rest(user):
    looked = looked_at(user, ("search_transactions", {"category": "FOOD_AND_DRINK_GROCERIES"}))
    result = looked[0][2]
    part, total = result["spending_matched"], result["spending_total"]
    assert 0 < part < total
    reply, marks = illustrate.layout(f"Groceries came to ${part:,.2f}, out of the ${total:,.2f} you spent."
                                     "\n\n[chart: search_transactions]\n\nMost of it was one shop.")
    chart = illustrate.illustrate("how much of my spending was groceries?", reply, looked, marks=marks)["charts"][0]
    assert chart["type"] == "donut" and chart["labels"] == ["Food and drink groceries", "Other"]
    assert chart["series"][0]["values"] == [part, round(total - part, 2)]


def test_no_share_is_drawn_when_the_answer_gives_no_total(user):
    looked = looked_at(user, ("search_transactions", {"category": "FOOD_AND_DRINK_GROCERIES"}))
    reply, marks = illustrate.layout(f"Groceries came to ${looked[0][2]['spending_matched']:,.2f}."
                                     "\n\n[chart: search_transactions]")
    charts = illustrate.illustrate("what did I spend on groceries?", reply, looked, marks=marks)["charts"]
    assert charts and not charts[0]["title"].startswith("Share")
