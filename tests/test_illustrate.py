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


def test_one_data_set_needs_no_model_call(user):
    looked = looked_at(user, ("recurring_charges", {}))
    _, reply = recurring_reply(looked[0][2])
    calls = []
    drawn = illustrate.illustrate("q", reply, looked, lambda *a: calls.append(a) or "{}")
    assert drawn["charts"] and not calls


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
    assert marks == [(len("You pay for three."), "recurring_charges"), (len(text), "")]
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
    assert not asked                                            # the marks decide, no extra model call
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
