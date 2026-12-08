"""The advice graph and the advice tool. The graph is written twice, once in
each topic's header (what code reads) and once in advisor.md (what the model
reads): these tests keep the two the same."""
import re

from src import advisor, agent, guardrails, planning, prompts


def test_every_prompt_file_says_what_it_is_for():
    for folder in ("agent", "advisor", "checks", "illustrate", "report"):
        for name in prompts.names(folder):
            header, text = prompts.read(name)
            assert header.get("purpose"), name
            assert text and "---" not in text.splitlines()[0], name


def test_topics_need_only_topics_that_exist_and_never_each_other():
    topics = advisor.topics()
    assert len(topics) == 15
    for name, topic in topics.items():
        assert set(topic["needs"]) <= set(topics), name

    def reaches(start, seen=()):
        assert start not in seen, f"{start} needs itself through {seen}"
        for need in topics[start]["needs"]:
            reaches(need, seen + (start,))

    for name in topics:
        reaches(name)


def test_the_graph_the_model_reads_matches_the_topic_headers():
    _, text = prompts.read("advisor/advisor")
    drawn = {}
    for name, link, needs in re.findall(r"^- \[([^\]]+)\]\(([^)]+)\.md\) needs ([^.]+)\.", text, re.M):
        assert name == link
        drawn[name] = [] if needs == "nothing" else needs.split(" and ")
    assert drawn == {name: topic["needs"] for name, topic in advisor.topics().items()}


def test_advice_returns_the_brief_and_figures_from_the_ledger(user):
    result = advisor.advice(user, "short-term/emergency-fund")
    assert [step["topic"] for step in result["check_in_this_order"]] == [
        "facts/cash-flow", "short-term/starter-buffer", "short-term/high-interest-debt", "short-term/emergency-fund"]
    assert result["check_in_this_order"][-1]["brief"].startswith("Topic: the emergency fund")
    figures = result["figures"]
    start, end = figures["period"].split(" to ")
    flow = planning.cash_flow(user, start, end)
    assert figures["months_counted"] == len(flow["months"]) == 3
    assert figures["monthly_spending"] == round(flow["total_spending"] / 3, 2)
    assert figures["months_of_spending"]["6"] == round(figures["monthly_spending"] * 6, 2)
    split = figures["split"]
    assert round(split["needs"] + split["wants"], 2) == figures["monthly_spending"]
    # What the tool returns is what the amount check lets the answer say.
    known = guardrails.known_numbers(result)
    assert figures["months_of_spending"]["3"] in known and 1000 in guardrails.known_numbers(
        advisor.advice(user, "short-term/starter-buffer"))


def test_an_unknown_topic_is_an_error_the_model_can_read(user):
    assert "short-term/emergency-fund" in advisor.advice(user, "retire-early")["error"]


def test_the_agent_offers_the_tool_and_the_prompt_draws_the_graph(user):
    assert agent.TOOLS["advice"][2]["topic"]["enum"] == list(advisor.topics())
    assert "[long-term/retirement](long-term/retirement.md)" in agent.SYSTEM
    assert agent._run(user, "advice", {"topic": "facts/cash-flow"})["figures"]["monthly_income"] > 0
