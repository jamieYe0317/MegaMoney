"""Prompt variants (src/routing.py) and the readability score (evals/style.py)."""

from evals import routes, style
from evals.cases import CASES
from src import agent, prompts, routing
from tests.fixture import make_user


def test_current_is_the_whole_system_prompt():
    assert routing.system("current") == agent.SYSTEM
    assert routing.system("A") == agent.SYSTEM   # A with every section routed in


def test_a_routed_prompt_keeps_the_core_and_only_the_sections_picked():
    lookup = routing.system("A", ["questions"])
    for core in ("agent/role", "agent/answering", "agent/layout", "agent/rules", "agent/questions"):
        assert prompts.load(core).format_map(_Blank()) in lookup.format_map(_Blank()), core
    for left_out in ("agent/memory", "agent/planning", "advisor/advisor"):
        assert prompts.load(left_out)[:80] not in lookup, left_out
    assert len(lookup.split()) < len(agent.SYSTEM.split()) * 0.6


def test_ab_moves_presentation_into_tool_guides():
    ab = routing.system("AB")
    assert "Report every recurring bill" not in ab
    assert "Report every recurring bill" in routing.GUIDES["recurring_charges"]
    assert "How to give advice" not in ab and "How to give advice" in routing.GUIDES["advice"]
    assert routing.guide("AB", "find_leaks") and not routing.guide("A", "find_leaks")
    assert routing.guide("AB", "net_worth") is None


def test_router_replies_are_read_safely():
    assert routing.parse("questions, planning") == ["questions", "planning"]
    assert routing.parse("Memory") == ["memory"]
    assert routing.parse("all") is None and routing.parse("") is None and routing.parse("not sure") is None


def test_a_router_that_fails_or_hesitates_sends_everything():
    def broken(system, prompt):
        raise RuntimeError("down")
    sections, why = routing.route("hi", [], broken)
    assert sections == list(routing.ROUTED) and "failed" in why
    sections, why = routing.route("hi", [], lambda s, p: "all")
    assert sections == list(routing.ROUTED)
    seen = {}
    sections, why = routing.route("And at McDonald's?", [{"role": "user", "content": "Starbucks in 2026?"}],
                                  lambda s, p: seen.setdefault("prompt", p) and "questions")
    assert sections == ["questions"] and "Starbucks" in seen["prompt"]


def test_only_ab_adds_a_guide_to_tool_results(monkeypatch):
    user = make_user()
    monkeypatch.setattr(agent, "VARIANT", "current")
    assert "how_to_answer" not in agent._run(user, "find_leaks", {})
    monkeypatch.setattr(agent, "VARIANT", "AB")
    assert "Check each lead" in agent._run(user, "find_leaks", {})["how_to_answer"]


def test_every_case_group_has_a_route_expectation():
    for case in CASES:
        assert case["group"] in routes.BY_GROUP or case["id"] in routes.BY_CASE, case["id"]


def test_messiness_rises_with_length_lists_repeats_and_hedges():
    clean = style.measure("You spent $47.63 at Starbucks in 2026.", "totals", answers_first=True)
    messy = style.measure(
        "### Summary\n\nNote that this may not include everything. However, roughly:\n\n"
        + "\n".join(f"- **Starbucks** on day {i}: **$4.33**" for i in range(12))
        + "\n\n---\n\nIn total you spent $47.63, which is approximately $47.63.", "totals", answers_first=False)
    assert clean["messiness"] == 0
    assert messy["messiness"] > 60
    assert messy["bullets"] == 12 and messy["headings"] == 1 and messy["dividers"] == 1
    assert messy["repeated_amounts"] >= 11 and messy["caveats"] >= 3


def test_unbulleted_rows_count_as_list_items_and_chart_values_as_echo():
    reply = "You spent $8.66 on coffee.\n\n2026-01-11, Starbucks, $4.33\n2026-02-10, Starbucks, $4.33"
    m = style.measure(reply, "totals", charts=[{"series": [{"values": [4.33, 4.33]}]}])
    assert m["bullets"] == 2 and m["chart_echo"] == 1


class _Blank(dict):
    def __missing__(self, key):
        return ""


def test_the_live_page_asks_every_variant_and_keeps_each_column_apart():
    from fastapi.testclient import TestClient
    from evals import live
    live.use_fake_model()
    client = TestClient(live.app)
    assert "Ask every prompt at once" in client.get("/").text
    sizes = {}
    for variant in routing.VARIANTS:
        r = client.post("/api/ask", json={"question": "What are my red flags?", "variant": variant,
                                          "model": "fake:stand-in", "who": "fixture", "conversation": "t"}).json()
        assert "stand-in model" in r["reply"] and r["style"]["words"] > 0
        assert (r["route"] is None) == (variant == "current")
        sizes[variant] = r["system_words"]
    assert sizes["current"] > sizes["A"] > sizes["AB"]
    again = client.post("/api/ask", json={"question": "And coffee?", "variant": "A", "model": "fake:stand-in",
                                          "who": "fixture", "conversation": "t"}).json()
    assert "2 earlier messages" in again["reply"]
    assert client.post("/api/ask", json={"question": "hi", "variant": "Z", "model": "fake:stand-in"}).status_code == 400
