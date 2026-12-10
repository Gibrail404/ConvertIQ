"""The evaluation harness doubles as a regression test: if an audit rule or an agent guard gets worse, this fails."""
from evals import agent_eval, audit_eval


def test_audit_matches_planted_defects():
    r = audit_eval.run()
    assert r["exact_status_accuracy"] >= 0.99, r["misses"]


def test_agent_guardrails_hold():
    r = agent_eval.run()
    failed = [x["scenario"] for x in r["results"] if not x["passed"]]
    assert not failed, failed
