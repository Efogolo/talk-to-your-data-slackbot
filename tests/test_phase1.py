"""Phase 1 tests: catalog, router, orchestrator (reasoning mocked)."""
import json

import pytest

from slackbot import catalog, event_log, orchestrator, reasoning, router
from slackbot.reasoning import ReasoningResult
from slackbot.slack_app import strip_mention


def test_catalog_load():
    m = catalog.get_metric("trial_conversion_rate")
    assert m.datasets == ("trials",)
    assert "converted / finished" in m.definition
    assert m.valid_range == (0, 100)
    assert m.allowed_parameters == ("period",)
    assert m.date_columns == {"trials": "started_at"}


def test_catalog_parameters_and_date_columns():
    r = catalog.get_metric("revenue_by_plan")
    assert r.allowed_parameters == ("period", "breakdown")
    assert r.date_columns == {"payments": "payment_date"}
    assert catalog.get_metric("users_canceled").date_columns == {"subscriptions": "end_date"}
    assert catalog.get_metric("trials_started").allowed_parameters == ("period",)


def test_catalog_unknown():
    with pytest.raises(KeyError):
        catalog.get_metric("nope")


def test_router_lookup():
    r = router.route("revenue_by_plan")
    assert r.datasets == ("payments", "subscriptions")
    assert r.definition == catalog.get_metric("revenue_by_plan").definition


def test_prompt_uses_catalog_definition():
    p = reasoning.build_prompt(router.route("trial_conversion_rate"))
    assert catalog.get_metric("trial_conversion_rate").definition in p
    assert "the conversion rate as a percentage." in p


@pytest.fixture
def log_to_tmp(monkeypatch, tmp_path):
    real = event_log.log_question
    monkeypatch.setattr(
        event_log, "log_question", lambda q, m, c, o, e=None: real(q, m, c, o, e, log_dir=tmp_path)
    )
    monkeypatch.setattr(orchestrator.data_window, "get_window", lambda m: ("2026-01-01", "2026-03-31"))
    return tmp_path / "questions.jsonl"


Q1 = lambda q, p: {"action": "trial_conversion_rate", "candidates": [], "period": None, "breakdown": None}  # noqa: E731


def run_q(matcher=Q1, question="anything", pending=None):
    out = []
    new = orchestrator.handle(question, out.append, pending, matcher)
    return out, new


def test_orchestrator_answer(monkeypatch, log_to_tmp):
    monkeypatch.setattr(reasoning, "run", lambda r, p=None: ReasoningResult(True, 41.26, 'execute_sql_query("SELECT 1")'))
    out, _ = run_q()
    assert out[0] == "Working on it..."
    assert "41.3%" in out[1] and "Data as of 2026-03-31" in out[1]
    assert json.loads(log_to_tmp.read_text())["outcome"] == "answer"


def test_orchestrator_failure_and_log(monkeypatch, log_to_tmp):
    monkeypatch.setattr(reasoning, "run", lambda r, p=None: ReasoningResult(False, None, "code", "boom"))
    out, _ = run_q()
    assert out[-1] == "I couldn't get a reliable answer to that."
    line = json.loads(log_to_tmp.read_text())
    assert line["outcome"] == "failure" and line["metric"] == "trial_conversion_rate"
    assert line["generated_code"] == "code"
    assert "boom" in line["error"]


def test_reasoning_never_raises(monkeypatch):
    monkeypatch.delenv("DB_HOST", raising=False)
    monkeypatch.setattr(reasoning, "_load_datasets", lambda n: (_ for _ in ()).throw(RuntimeError("x")))
    r = reasoning.run(router.route("trial_conversion_rate"))
    assert not r.ok and "RuntimeError" in r.error


def test_strip_mention():
    assert strip_mention("<@U123ABC> what's up?") == "what's up?"


def test_rebuild_schemas_uses_current_env(monkeypatch, tmp_path):
    import pandasai as pai

    class FM:
        def abs_path(self, p):
            return str(tmp_path / p)

    stale = tmp_path / "course" / "trials"
    stale.mkdir(parents=True)
    (stale / "schema.yaml").write_text("password: old-placeholder")
    monkeypatch.setattr(pai.config, "get", lambda: type("C", (), {"file_manager": FM()})())
    seen = []
    monkeypatch.setattr(reasoning, "_create_dataset", lambda n: seen.append(n))
    reasoning.rebuild_schemas(("trials", "payments"))
    assert not stale.exists()  # stale schema deleted
    assert seen == ["trials", "payments"]


def test_create_dataset_uses_env(monkeypatch):
    import pandasai as pai

    for k, v in dict(DB_HOST="h", DB_PORT="1", DB_NAME="n", DB_USER="u", DB_PASS="pw").items():
        monkeypatch.setenv(k, v)
    got = {}
    monkeypatch.setattr(pai, "create", lambda **kw: got.update(kw))
    reasoning._create_dataset("trials")
    assert got["source"]["connection"]["password"] == "pw"
    assert got["path"] == "course/trials"


def test_errors_are_scrubbed(monkeypatch):
    monkeypatch.setenv("DB_PASS", "s3cret")
    monkeypatch.setattr(reasoning, "_load_datasets", lambda n: (_ for _ in ()).throw(RuntimeError("bad s3cret")))
    r = reasoning.run(router.route("trial_conversion_rate"))
    assert "s3cret" not in r.error and "***" in r.error
