"""Phase 6 tests: question ids, answer values in the log, feedback buttons and feedback lines."""
import json
import threading

import pandas as pd
import pytest

from slackbot import event_log, orchestrator, reasoning
from slackbot.reasoning import ReasoningResult
from slackbot.slack_app import confirmation_blocks, feedback_blocks, parse_feedback_value, process_feedback

SQL = 'execute_sql_query("SELECT 1")'
ALL = {"kind": "all_time", "n": None, "month": None, "start": None, "end": None}


def matcher(action, candidates=()):
    return lambda q, p: {"action": action, "candidates": list(candidates), "period": ALL, "breakdown": None}


@pytest.fixture
def run(monkeypatch, tmp_path):
    monkeypatch.setattr(orchestrator.data_window, "get_window", lambda mid: ("2024-01-02", "2026-08-20"))

    def set_result(result):
        monkeypatch.setattr(reasoning, "run", lambda r, p=None: result)

    def ask(m, pending=None):
        plain, answers = [], []
        new = orchestrator.handle("q", plain.append, pending, m, user_id="U1", thread_id="T1",
                                  post_answer=lambda text, qid: answers.append((text, qid)))
        return plain, answers, new

    def lines():
        f = tmp_path / "questions.jsonl"
        return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []

    return ask, set_result, lines


# ---- question_id and logged answer ---------------------------------------

def test_each_question_gets_its_own_id_and_the_button_carries_it(run):
    ask, set_result, lines = run
    set_result(ReasoningResult(True, 50.03, SQL))
    _, a1, _ = ask(matcher("trial_conversion_rate"))
    _, a2, _ = ask(matcher("trial_conversion_rate"))  # same thread, second question (cache hit)
    ids = [l["question_id"] for l in lines()]
    assert len(set(ids)) == 2 and [qid for _, qid in a1 + a2] == ids
    assert all(len(i) == 32 for i in ids)


def test_number_answer_value_logged_on_miss_and_hit(run):
    ask, set_result, lines = run
    set_result(ReasoningResult(True, 50.03, SQL))
    ask(matcher("trial_conversion_rate"))
    ask(matcher("trial_conversion_rate"))
    assert [l["answer"] for l in lines()] == [50.03, 50.03]


def test_grouped_totals_logged_as_small_dict_no_rows(run):
    ask, set_result, lines = run
    set_result(ReasoningResult(True, pd.DataFrame({"plan": ["annual", "monthly"], "revenue_usd": [622900.0, 1453128.0]}), SQL))
    ask(matcher("revenue_by_plan"))
    (line,) = lines()
    assert line["answer"] == {"annual": 622900.0, "monthly": 1453128.0}
    assert "user_id" not in json.dumps(line["answer"]) and len(line["answer"]) == 2


def test_month_table_logged_with_yyyy_mm_labels(run):
    ask, set_result, lines = run
    df = pd.DataFrame({"month": pd.to_datetime(["2026-01-01", "2026-02-01"]), "trials": [10, 12]})
    set_result(ReasoningResult(True, df, SQL))
    ask(matcher("trials_started"))
    assert lines()[0]["answer"] == {"2026-01": 10.0, "2026-02": 12.0}


def test_no_answer_value_for_non_answers(run):
    ask, set_result, lines = run
    set_result(ReasoningResult(True, 250.0, SQL))  # fails the range check
    ask(matcher("trial_conversion_rate"))
    ask(matcher("decline"))
    assert [l["answer"] for l in lines()] == [None, None]


# ---- buttons only on answers ---------------------------------------------

def test_only_answers_get_buttons(run):
    ask, set_result, _ = run
    set_result(ReasoningResult(True, 50.03, SQL))
    plain, answers, _ = ask(matcher("trial_conversion_rate"))
    assert len(answers) == 1 and plain == ["Working on it..."]
    plain, answers, _ = ask(matcher("clarify", ["trial_conversion_rate", "trials_started"]))
    assert answers == [] and len(plain) == 1
    plain, answers, _ = ask(matcher("decline"))
    assert answers == []
    set_result(ReasoningResult(False, None, SQL, "boom"))
    orchestrator_cache_clear()
    plain, answers, _ = ask(matcher("trial_conversion_rate"))
    assert answers == [] and plain[-1] == "I couldn't get a reliable answer to that."


def orchestrator_cache_clear():
    from slackbot import cache

    cache.clear()


def test_list_as_count_answer_gets_buttons(run):
    ask, set_result, _ = run
    set_result(ReasoningResult(True, 87, SQL))
    plain, answers, _ = ask(matcher("list_as_count", ["users_canceled"]))
    assert len(answers) == 1 and "not lists" in plain[0]


def test_without_post_answer_the_answer_is_plain_text(run):
    _, set_result, _ = run
    set_result(ReasoningResult(True, 50.03, SQL))
    out = []
    orchestrator.handle("q", out.append, None, matcher("trial_conversion_rate"))
    assert "Trial conversion rate" in out[-1]


# ---- feedback lines ------------------------------------------------------

def test_feedback_is_a_separate_line_linked_by_question_id(run, tmp_path):
    ask, set_result, lines = run
    set_result(ReasoningResult(True, 50.03, SQL))
    _, answers, _ = ask(matcher("trial_conversion_rate"))
    qid = answers[0][1]
    orchestrator.record_feedback(qid, "U9", "down", thread_id="T1")
    q, fb = lines()
    assert q["event"] == "question" and q["question_id"] == qid
    assert fb["event"] == "feedback" and (fb["question_id"], fb["user_id"], fb["rating"], fb["thread_id"]) == (qid, "U9", "down", "T1")
    assert "answer" not in fb and "question" not in fb


def test_bad_rating_rejected(tmp_path):
    with pytest.raises(ValueError):
        event_log.log_feedback("a" * 32, "U1", "meh", log_dir=tmp_path)


# ---- Slack button handling -----------------------------------------------

QID = "ab" * 16


def click(rating="up", user="U2", value=None):
    blocks = feedback_blocks("*Answer*", QID)
    return {
        "user": {"id": user},
        "actions": [{"action_id": f"feedback_{rating}", "value": value or f"{QID}:{rating}"}],
        "message": {"ts": "111.2", "thread_ts": "111.0", "text": "*Answer*", "blocks": blocks},
    }


class Respond:
    def __init__(self):
        self.calls = []

    def __call__(self, **kw):
        self.calls.append(kw)


def test_button_values_and_blocks():
    blocks = feedback_blocks("hello", QID)
    assert blocks[0]["text"]["text"] == "hello"
    buttons = blocks[1]["elements"]
    assert [b["value"] for b in buttons] == [f"{QID}:up", f"{QID}:down"]
    assert parse_feedback_value(f"{QID}:down") == (QID, "down")
    assert parse_feedback_value("garbage") is None and parse_feedback_value(f"{QID}:sideways") is None


def test_click_logs_once_and_replaces_buttons_with_thanks():
    got, respond, seen = [], Respond(), set()
    process_feedback(click("up"), respond, lambda *a, **k: got.append((a, k)), seen, threading.Lock())
    assert got == [((QID, "U2", "up"), {"thread_id": "111.0"})]
    (call,) = respond.calls
    assert call["replace_original"] is True
    assert [b["type"] for b in call["blocks"]] == ["section", "context"]
    assert "Thanks for the feedback" in call["blocks"][-1]["elements"][0]["text"]


def test_repeat_click_is_not_logged_twice_and_gets_a_quiet_note():
    got, respond, seen = [], Respond(), set()
    sink = lambda *a, **k: got.append(a)  # noqa: E731
    process_feedback(click("up"), respond, sink, seen, threading.Lock())
    process_feedback(click("down"), respond, sink, seen, threading.Lock())
    assert len(got) == 1
    assert respond.calls[1]["response_type"] == "ephemeral" and respond.calls[1]["replace_original"] is False


def test_different_users_can_each_give_feedback():
    got, seen = [], set()
    sink = lambda *a, **k: got.append(a)  # noqa: E731
    for user in ("U1", "U2"):
        process_feedback(click(user=user), Respond(), sink, seen, threading.Lock())
    assert [g[1] for g in got] == ["U1", "U2"]


def test_malformed_button_value_is_ignored():
    got, respond = [], Respond()
    process_feedback(click(value="nonsense"), respond, lambda *a, **k: got.append(a), set(), threading.Lock())
    assert got == [] and respond.calls == []


def test_confirmation_blocks_keep_the_answer():
    out = confirmation_blocks(feedback_blocks("x", QID), "down")
    assert out[0]["text"]["text"] == "x" and "👎" in out[-1]["elements"][0]["text"]
