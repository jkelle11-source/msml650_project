"""Tests for the M8-3 Lambda's logic, with every AWS call faked. No AWS.

Run from AnomalyPulse/:  python3 -m pytest incidents/test_core.py -q
"""
import copy
import json
from datetime import datetime, timedelta, timezone

import pytest

from genai import contract
from incidents import builder, core, record

MODEL = {"task": "incident_type", "estimator": "logistic_regression", "job": "job-1", "version_id": "v1"}
REPLY = {"diagnosis": {"severity": "HIGH", "summary": "s", "root_cause": "r", "evidence": ["e"],
                       "recommended_actions": ["a"]},
         "evidence_metrics": [], "self_check": {"passed": True}, "runbook": ["x"], "latency_ms": 8200}


NUMBER = "summary: the number 4.8 is not in or derivable from the input"
WORDING = "evidence[0]: orders symptoms without saying 'observed sequence': 'Order failed after Payment slowed.'"
SEVERITY = "severity: MEDIUM, but the rubric gives HIGH"


def flagged(*findings, summary="s", cites="order-service.error_rate_5xx"):
    return {**REPLY, "diagnosis": {**REPLY["diagnosis"], "summary": summary}, "evidence_metrics": [[cites]],
            "self_check": {"passed": not findings, "findings": list(findings)}}


def answer(summary):
    """What a retry sends back as the flagged answer, for flagged(summary=summary)."""
    return {"severity": "HIGH", "summary": summary, "root_cause": "r",
            "evidence": [{"statement": "e", "metrics": ["order-service.error_rate_5xx"]}], "recommended_actions": ["a"]}


def ws(m):
    return f"2026-11-06T14:{m:02d}:00.000Z"


def diagnosed(m):
    return f"2026-11-06T14:{m + 3:02d}:47.250Z"


def key(m):
    return f"pipeline/windows/dt=2026-11-06/minute=14-{m:02d}.json"


def window(start, order_p95=100.0, order_errors=0.0, payment_p95=110.0, payment_errors=0.0):
    return {"window_start": start,
            "product_request_rate": 15.0, "product_p95_latency_ms": 20.0, "product_error_rate_5xx": 0.0,
            "cart_request_rate": 2.0, "cart_p95_latency_ms": 20.0, "cart_error_rate_5xx": 0.0,
            "order_request_rate": 3.0, "order_p95_latency_ms": order_p95, "order_error_rate_5xx": order_errors,
            "payment_request_rate": 1.0, "payment_p95_latency_ms": payment_p95,
            "payment_error_rate_5xx": payment_errors}


def failing(m):
    return window(ws(m), order_p95=2950.0, order_errors=0.167, payment_p95=2900.0, payment_errors=0.5)


def event(m, typ=None, win=None, request=True, as_string=False, flagged=None):
    """flagged: the detector's verdict when it differs from the classifier's (default: flagged
    exactly when typ is set)."""
    anomalous = bool(typ) if flagged is None else flagged
    prediction = {"window_start": ws(m), "anomalous": anomalous, "label": typ or "NORMAL",
                  "incident_type": typ, "confidence": 0.9 if typ else None,
                  "latency": {"window_end": ws(m + 1), "announced_at": diagnosed(m), "diagnosed_at": diagnosed(m),
                              "since_window_end_s": 167.25, "since_announced_s": 1.25}}
    payload = {"model": MODEL, "key": key(m), "predictions": [prediction]}
    detail = {"responsePayload": json.dumps(payload) if as_string else payload}
    if request:
        detail["requestPayload"] = {"detail": {"windows": [win or window(ws(m))], "key": key(m)}}
    return {"detail": detail}


class FakeDeps:
    def __init__(self):
        self.state, self.records, self.windows, self.lock = None, {}, {}, None
        self.fail, self.explain_calls, self.revisions, self.lines, self.ops = None, [], [], [], []
        self.reply = REPLY
        self.t = datetime(2026, 11, 6, 14, 5, 0, tzinfo=timezone.utc)

    def now(self):
        value = self.t
        self.t = self.t + timedelta(seconds=12)
        return value

    def get_state(self):
        return copy.deepcopy(self.state)

    def put_state(self, state):
        self.ops.append(("put_state",))
        self.state = copy.deepcopy(state)

    def get_record(self, started_at):
        return copy.deepcopy(self.records.get(started_at))

    def put_record(self, rec):
        self.ops.append(("put_record", rec["diagnosis"] is not None))
        self.records[rec["sk"]] = copy.deepcopy(rec)

    def read_window(self, k):
        return self.windows[k]

    def read_lock(self):
        return self.lock

    def explain(self, evidence, revise=None):
        self.explain_calls.append(evidence)
        self.revisions.append(copy.deepcopy(revise))
        if self.fail:
            raise self.fail
        return self.reply

    def emit(self, line):
        self.lines.append(line)


def feed(deps, m, typ=None, win=None, **kw):
    deps.t = datetime(2026, 11, 6, 14, m + 3, 48, tzinfo=timezone.utc)
    return core.process(event(m, typ, win, **kw), deps)


def opened(deps, typ="DEPENDENCY_FAILURE"):
    feed(deps, 0)
    feed(deps, 1)
    feed(deps, 2, typ, failing(2))


def test_the_first_counted_minute_opens_an_incident_and_stores_the_diagnosis():
    deps = FakeDeps()
    opened(deps)
    rec = deps.records[ws(2)]
    assert rec["status"] == "OPEN" and rec["diagnosis"] == REPLY["diagnosis"]
    assert rec["bedrock_calls"] == 1 and rec["diagnosis_for_type"] == "DEPENDENCY_FAILURE"
    assert rec["prediction"]["detected_at"] == diagnosed(2)
    assert len(deps.explain_calls) == 1 and deps.state["incident"]["status"] == "OPEN"


def test_the_baseline_is_the_mean_of_the_normal_windows_before_the_incident():
    deps = FakeDeps()
    feed(deps, 0, win=window(ws(0), order_p95=100.0))
    feed(deps, 1, win=window(ws(1), order_p95=120.0))
    feed(deps, 2, "DEPENDENCY_FAILURE", failing(2))
    entry = next(m for m in deps.explain_calls[0]["metrics"]
                 if m["service"] == "order-service" and m["metric"] == "p95_latency_ms")
    assert entry["baseline"] == 110.0 and entry["current"] == 2950.0
    assert deps.state["baseline"]["order_p95_latency_ms"] == 110.0


def test_only_the_last_five_normal_windows_are_kept():
    deps = FakeDeps()
    for m in range(7):
        feed(deps, m)
    assert [w["window_start"] for w in deps.state["recent_normal"]] == [ws(m) for m in range(2, 7)]


def test_the_incidents_own_minutes_never_enter_the_baseline_memory():
    deps = FakeDeps()
    opened(deps)
    assert [w["window_start"] for w in deps.state["recent_normal"]] == [ws(0), ws(1)]


def test_a_later_minute_of_the_same_type_refreshes_the_record_without_a_second_call():
    deps = FakeDeps()
    opened(deps)
    before = len(deps.ops)
    feed(deps, 3, "DEPENDENCY_FAILURE", failing(3))
    assert len(deps.explain_calls) == 1 and deps.records[ws(2)]["bedrock_calls"] == 1
    assert deps.ops[before:] == [("put_record", True), ("put_state",)]


def test_a_type_change_calls_bedrock_again_for_the_new_type():
    deps = FakeDeps()
    feed(deps, 0)
    feed(deps, 1, "TRAFFIC_SPIKE", failing(1))
    result = feed(deps, 2, "CASCADING_FAILURE", failing(2))
    assert result["changes"] == ["type_changed"]
    rec = deps.records[ws(1)]
    assert len(deps.explain_calls) == 2 and rec["bedrock_calls"] == 2
    assert rec["diagnosis_for_type"] == "CASCADING_FAILURE"
    assert rec["prediction"]["incident_type"] == "CASCADING_FAILURE"


def test_the_call_cap_is_respected(monkeypatch):
    monkeypatch.setattr(record, "MAX_CALLS", 1)
    deps = FakeDeps()
    feed(deps, 0)
    feed(deps, 1, "TRAFFIC_SPIKE", failing(1))
    feed(deps, 2, "CASCADING_FAILURE", failing(2))
    assert len(deps.explain_calls) == 1


def test_two_quiet_minutes_close_the_incident_at_its_last_counted_minute():
    deps = FakeDeps()
    opened(deps)
    feed(deps, 3)
    assert deps.records[ws(2)]["status"] == "OPEN"
    feed(deps, 4)
    rec = deps.records[ws(2)]
    assert rec["status"] == "CLOSED" and rec["ended_at"] == ws(3)
    assert deps.state["incident"]["status"] == "CLOSED" and len(deps.explain_calls) == 1


def test_a_gap_closes_the_old_incident_and_opens_the_next_in_one_step():
    deps = FakeDeps()
    feed(deps, 0)
    feed(deps, 1, "DEPENDENCY_FAILURE", failing(1))
    result = feed(deps, 9, "TRAFFIC_SPIKE", failing(9))
    assert result["changes"] == ["closed", "opened"]
    assert deps.records[ws(1)]["status"] == "CLOSED" and deps.records[ws(1)]["ended_at"] == ws(2)
    assert deps.records[ws(9)]["status"] == "OPEN" and len(deps.explain_calls) == 2


def test_a_repeated_event_changes_nothing():
    deps = FakeDeps()
    opened(deps)
    before = len(deps.ops)
    assert feed(deps, 2, "DEPENDENCY_FAILURE", failing(2))["action"] == "ignored"
    assert len(deps.ops) == before and len(deps.explain_calls) == 1


def test_a_straggler_is_ignored():
    deps = FakeDeps()
    feed(deps, 0)
    feed(deps, 5, "DEPENDENCY_FAILURE", failing(5))
    before = len(deps.ops)
    assert feed(deps, 3, "DEPENDENCY_FAILURE", failing(3))["action"] == "ignored"
    assert len(deps.ops) == before


def test_a_failed_explanation_is_stored_as_an_error_and_the_state_still_advances():
    deps = FakeDeps()
    deps.fail = core.ExplainError("DiagnosisFailed", "refused")
    opened(deps)
    rec = deps.records[ws(2)]
    assert rec["diagnosis"] is None and rec["bedrock_calls"] == 1
    assert rec["diagnosis_error"]["type"] == "DiagnosisFailed"
    assert deps.state["incident"]["status"] == "OPEN" and deps.lines == []


def test_an_input_the_contract_refuses_is_stored_as_an_error_and_never_sent(monkeypatch):
    monkeypatch.setattr(builder, "build_input", lambda *args: {"incident_id": "x"})
    deps = FakeDeps()
    opened(deps)
    assert deps.explain_calls == []
    assert deps.records[ws(2)]["diagnosis_error"]["type"] == "BadInput"


def test_a_running_experiment_is_stored_as_the_ground_truth_reference():
    deps = FakeDeps()
    deps.lock = {"experiment_id": "exp-1",
                 "expires_at": int(datetime(2026, 11, 6, 14, 5, 48, tzinfo=timezone.utc).timestamp()) + 3600}
    opened(deps)
    rec = deps.records[ws(2)]
    assert rec["experiment_id"] == "exp-1" and "experiment_id" not in rec["prediction"]


def test_a_lock_a_crashed_run_left_behind_is_not_a_reference():
    deps = FakeDeps()
    deps.lock = {"experiment_id": "exp-dead",
                 "expires_at": int(datetime(2026, 11, 6, 14, 5, 48, tzinfo=timezone.utc).timestamp()) - 3600}
    opened(deps)
    assert "experiment_id" not in deps.records[ws(2)]


def test_no_lock_means_a_real_incident_with_no_reference():
    deps = FakeDeps()
    opened(deps)
    assert "experiment_id" not in deps.records[ws(2)]


def test_the_reference_never_reaches_bedrocks_input():
    deps = FakeDeps()
    deps.lock = {"experiment_id": "exp-1",
                 "expires_at": int(datetime(2026, 11, 6, 14, 5, 48, tzinfo=timezone.utc).timestamp()) + 3600}
    opened(deps)
    text = json.dumps(deps.explain_calls[0])
    assert "experiment_id" not in text and "exp-1" not in text
    assert contract.FORBIDDEN_KEYS.isdisjoint(set(deps.explain_calls[0]))


def test_the_record_is_written_before_bedrock_and_again_after_and_the_state_last():
    deps = FakeDeps()
    feed(deps, 0)
    feed(deps, 1)
    before = len(deps.ops)
    feed(deps, 2, "DEPENDENCY_FAILURE", failing(2))
    assert deps.ops[before:] == [("put_record", False), ("put_record", True), ("put_state",)]


def test_a_stored_diagnosis_logs_its_round_trip_latency():
    deps = FakeDeps()
    opened(deps)
    line = deps.lines[0]
    assert line["event"] == "incident_diagnosis" and line["Function"] == core.FUNCTION
    assert line["DiagnosisToStoredSeconds"] == 12.75 and line["RoundTripSeconds"] == 180.0
    assert line["SinceWindowEndSeconds"] == 167.25 and line["BedrockMs"] == 8200
    assert {m["Name"] for m in line["_aws"]["CloudWatchMetrics"][0]["Metrics"]} == {
        "SinceWindowEndSeconds", "DiagnosisToStoredSeconds", "RoundTripSeconds", "BedrockMs"}


def test_the_window_is_read_from_s3_when_the_event_does_not_carry_it():
    deps = FakeDeps()
    deps.windows[key(2)] = failing(2)
    feed(deps, 0)
    feed(deps, 1)
    deps.t = datetime(2026, 11, 6, 14, 5, 48, tzinfo=timezone.utc)
    result = core.process(event(2, "DEPENDENCY_FAILURE", request=False), deps)
    assert deps.records[ws(2)]["status"] == "OPEN" and result["window_from"] == "s3"


def test_a_reply_payload_that_is_a_json_string_is_accepted():
    deps = FakeDeps()
    feed(deps, 0)
    feed(deps, 1, "DEPENDENCY_FAILURE", failing(1), as_string=True)
    assert deps.records[ws(1)]["status"] == "OPEN"


def test_a_window_that_is_not_the_predictions_is_refused():
    deps = FakeDeps()
    with pytest.raises(ValueError):
        feed(deps, 1, win=window(ws(5)))


def test_the_summary_says_the_window_came_from_the_event():
    deps = FakeDeps()
    assert feed(deps, 0)["window_from"] == "event"


# ---- Added in review (PR #98) -------------------------------------------------------------------

def test_a_failed_first_call_is_retried_on_the_next_counted_minute():
    deps = FakeDeps()
    deps.fail = core.ExplainError("ThrottlingException", "slow down")
    opened(deps)
    deps.fail = None
    feed(deps, 3, "DEPENDENCY_FAILURE", failing(3))
    rec = deps.records[ws(2)]
    assert len(deps.explain_calls) == 2 and rec["bedrock_calls"] == 2
    assert rec["diagnosis"] == REPLY["diagnosis"] and rec["diagnosis_error"] is None
    assert rec["diagnosis_for_type"] == "DEPENDENCY_FAILURE"
    # The record's latency runs from detected_at (minute 2's diagnosis, 14:05:47.25) to the stored
    # retry (now() at minute 3's step: 14:06:48, then 14:07:00).
    assert rec["latency"]["diagnosis_to_stored_s"] == 72.75
    # The log line is the retry's own: from minute 3's diagnosis (14:06:47.25).
    assert deps.lines[-1]["DiagnosisToStoredSeconds"] == 12.75


def test_no_retry_once_a_diagnosis_for_the_current_type_is_stored():
    deps = FakeDeps()
    opened(deps)
    for m in (3, 4, 5):
        feed(deps, m, "DEPENDENCY_FAILURE", failing(m))
    assert len(deps.explain_calls) == 1


def test_a_failing_explanation_stops_at_the_cap():
    deps = FakeDeps()
    deps.fail = core.ExplainError("DiagnosisFailed", "refused")
    opened(deps)
    for m in range(3, 10):
        feed(deps, m, "DEPENDENCY_FAILURE", failing(m))
    assert len(deps.explain_calls) == record.MAX_CALLS
    assert deps.records[ws(2)]["bedrock_calls"] == record.MAX_CALLS


def test_a_failed_call_after_a_type_change_is_retried_for_the_new_type():
    deps = FakeDeps()
    feed(deps, 0)
    feed(deps, 1, "TRAFFIC_SPIKE", failing(1))
    deps.fail = core.ExplainError("Timeout", "t")
    feed(deps, 2, "CASCADING_FAILURE", failing(2))
    assert deps.records[ws(1)]["diagnosis_for_type"] == "TRAFFIC_SPIKE"
    deps.fail = None
    feed(deps, 3, "CASCADING_FAILURE", failing(3))
    rec = deps.records[ws(1)]
    assert len(deps.explain_calls) == 3 and rec["diagnosis_for_type"] == "CASCADING_FAILURE"


def test_a_minute_the_detector_flagged_never_enters_the_baseline():
    deps = FakeDeps()
    feed(deps, 0, win=window(ws(0), order_p95=100.0))
    feed(deps, 1, win=window(ws(1), order_p95=900.0), flagged=True)    # NORMAL, but flagged
    feed(deps, 2, win=window(ws(2), order_p95=120.0))
    assert [w["window_start"] for w in deps.state["recent_normal"]] == [ws(0), ws(2)]
    feed(deps, 3, "DEPENDENCY_FAILURE", failing(3))
    assert deps.state["baseline"]["order_p95_latency_ms"] == 110.0


def test_quiet_minutes_of_an_open_incident_neither_enter_the_baseline_nor_rewrite_the_record():
    deps = FakeDeps()
    opened(deps)
    before = len(deps.ops)
    feed(deps, 3)
    assert [w["window_start"] for w in deps.state["recent_normal"]] == [ws(0), ws(1)]
    assert deps.ops[before:] == [("put_state",)]


def test_the_baseline_is_the_mean_of_the_last_five_normal_windows():
    deps = FakeDeps()
    for m, p95 in enumerate((1000.0, 100.0, 110.0, 120.0, 130.0, 140.0)):
        feed(deps, m, win=window(ws(m), order_p95=p95))
    feed(deps, 6, "DEPENDENCY_FAILURE", failing(6))
    assert deps.state["baseline"]["order_p95_latency_ms"] == 120.0


def test_a_counted_minute_refreshes_the_affected_services():
    deps = FakeDeps()
    opened(deps)
    assert deps.records[ws(2)]["prediction"]["affected_services"] == ["order-service", "payment-service"]
    spread = {**failing(3), "product_error_rate_5xx": 0.3}
    feed(deps, 3, "DEPENDENCY_FAILURE", spread)
    assert deps.records[ws(2)]["prediction"]["affected_services"] == [
        "product-service", "order-service", "payment-service"]

def test_each_calls_log_line_has_its_own_numbers_and_the_record_keeps_the_first():
    deps = FakeDeps()
    feed(deps, 0)
    feed(deps, 1, "TRAFFIC_SPIKE", failing(1))
    deps.reply = {**REPLY, "latency_ms": 31000}
    feed(deps, 2, "CASCADING_FAILURE", failing(2))
    assert [line["BedrockMs"] for line in deps.lines] == [8200, 31000]
    assert deps.records[ws(1)]["latency"]["bedrock_ms"] == 8200


def test_a_counted_minute_where_nothing_crosses_keeps_the_affected_services():
    # The first live spike's case: the last counted minute is the first one after the fault, the
    # classifier still names the incident, and no service crosses the line any more.
    deps = FakeDeps()
    opened(deps)
    feed(deps, 3, "DEPENDENCY_FAILURE", window(ws(3)))
    assert deps.records[ws(2)]["prediction"]["affected_services"] == ["order-service", "payment-service"]


def test_the_input_sent_is_stored_with_its_diagnosis():
    deps = FakeDeps()
    opened(deps)
    rec = deps.records[ws(2)]
    assert rec["diagnosis_input"] == deps.explain_calls[0] and rec["diagnosis_input"]["window_start"] == ws(2)
    assert rec["retried_for"] == []


def test_a_diagnosis_flagged_for_a_wrong_number_is_asked_for_again_on_the_next_counted_minute():
    deps = FakeDeps()
    deps.reply = flagged(NUMBER, summary="first")
    opened(deps)
    deps.reply = flagged(summary="second")
    feed(deps, 3, "DEPENDENCY_FAILURE", failing(3))
    rec = deps.records[ws(2)]
    assert len(deps.explain_calls) == 2 and rec["bedrock_calls"] == 2
    assert rec["diagnosis"]["summary"] == "second" and rec["self_check"]["passed"] is True
    # The retry resent the flagged diagnosis's own input (minute 2's), with the answer and its findings.
    assert deps.explain_calls[1] == deps.explain_calls[0] and deps.explain_calls[1]["window_start"] == ws(2)
    assert deps.revisions == [None, {"answer": answer("first"), "findings": [NUMBER]}]
    assert rec["diagnosis_input"] == deps.explain_calls[0]
    assert rec["retried_for"] == ["DEPENDENCY_FAILURE"]
    assert rec["latency"]["diagnosis_to_stored_s"] == 12.75          # still the first diagnosis's
    retry = [line for line in deps.lines if line["event"] == "incident_retry"]
    assert retry == [{"event": "incident_retry", "incident_id": rec["incident_id"], "for_type": "DEPENDENCY_FAILURE",
                      "flagged": ["number"], "kept": True, "found": []}]
    assert sum(line["event"] == "incident_diagnosis" for line in deps.lines) == 2   # both were stored
    feed(deps, 4, "DEPENDENCY_FAILURE", failing(4))
    assert len(deps.explain_calls) == 2                                  # once per type


def test_a_retry_flagged_too_keeps_the_first_diagnosis_and_its_input():
    deps = FakeDeps()
    deps.reply = flagged(NUMBER, summary="first")
    opened(deps)
    deps.reply = flagged(WORDING, summary="second")
    feed(deps, 3, "DEPENDENCY_FAILURE", failing(3))
    rec = deps.records[ws(2)]
    assert rec["diagnosis"]["summary"] == "first" and rec["diagnosis_input"] == deps.explain_calls[0]
    assert rec["bedrock_calls"] == 2 and rec["retried_for"] == ["DEPENDENCY_FAILURE"]
    assert [line.get("kept") for line in deps.lines if line["event"] == "incident_retry"] == [False]
    assert deps.lines[-1]["found"] == ["wording"]
    assert sum(line["event"] == "incident_diagnosis" for line in deps.lines) == 1   # nothing new stored
    feed(deps, 4, "DEPENDENCY_FAILURE", failing(4))
    assert len(deps.explain_calls) == 2


def test_a_retry_that_fixes_held_wording_is_kept_and_logged_as_kept_though_it_has_a_number_finding():
    # M8-4: the first answer is held back for its wording; the retry fixes that but rounds a number too far,
    # which the feed shows. It replaces the held one, so the console isn't left on "Severity pending".
    deps = FakeDeps()
    deps.reply = flagged(WORDING, summary="first")
    opened(deps)
    assert record.to_incident(deps.records[ws(2)])["diagnosis"] is None
    deps.reply = flagged(NUMBER, summary="second")
    feed(deps, 3, "DEPENDENCY_FAILURE", failing(3))
    rec = deps.records[ws(2)]
    assert rec["diagnosis"]["summary"] == "second" and record.to_incident(rec)["diagnosis"] == rec["diagnosis"]
    assert rec["self_check"]["findings"] == [NUMBER] and rec["retried_for"] == ["DEPENDENCY_FAILURE"]
    assert deps.lines[-1] == {"event": "incident_retry", "incident_id": rec["incident_id"],
                              "for_type": "DEPENDENCY_FAILURE", "flagged": ["wording"], "kept": True,
                              "found": ["number"]}
    assert sum(line["event"] == "incident_diagnosis" for line in deps.lines) == 2   # both were stored
    feed(deps, 4, "DEPENDENCY_FAILURE", failing(4))
    assert len(deps.explain_calls) == 2                                  # the type's one retry is used


def test_while_the_type_changes_the_dashboard_shows_no_diagnosis():
    # M8-4: the record is written with the new type before Bedrock is called, so until the new type's
    # diagnosis is stored the earlier type's would sit under the new prediction; to_incident hides it.
    class Spy(FakeDeps):
        def explain(self, evidence, revise=None):
            self.during = record.to_incident(self.records[ws(1)])      # what the dashboard reads meanwhile
            return super().explain(evidence, revise)

    deps = Spy()
    deps.reply = flagged(summary="spike")
    feed(deps, 0)
    feed(deps, 1, "TRAFFIC_SPIKE", failing(1))
    assert record.to_incident(deps.records[ws(1)])["diagnosis"]["summary"] == "spike"
    deps.fail = core.ExplainError("ThrottlingException", "slow down")
    feed(deps, 2, "CASCADING_FAILURE", failing(2))
    assert deps.during["prediction"]["incident_type"] == "CASCADING_FAILURE" and deps.during["diagnosis"] is None
    rec = deps.records[ws(1)]
    assert rec["diagnosis"]["summary"] == "spike" and rec["diagnosis_for_type"] == "TRAFFIC_SPIKE"   # kept
    assert record.to_incident(rec)["diagnosis"] is None                  # but not shown after the failed call
    deps.fail, deps.reply = None, flagged(summary="cascade")
    feed(deps, 3, "CASCADING_FAILURE", failing(3))
    assert record.to_incident(deps.records[ws(1)])["diagnosis"]["summary"] == "cascade"


def test_a_failed_retry_keeps_the_flagged_diagnosis_and_uses_the_retry():
    deps = FakeDeps()
    deps.reply = flagged(WORDING)
    opened(deps)
    deps.fail = core.ExplainError("ThrottlingException", "slow down")
    feed(deps, 3, "DEPENDENCY_FAILURE", failing(3))
    rec = deps.records[ws(2)]
    assert rec["diagnosis"] is not None and rec["diagnosis_error"]["type"] == "ThrottlingException"
    assert rec["retried_for"] == ["DEPENDENCY_FAILURE"] and rec["diagnosis_input"] == deps.explain_calls[0]
    assert deps.lines[-1] == {"event": "incident_retry", "incident_id": rec["incident_id"],
                              "for_type": "DEPENDENCY_FAILURE", "flagged": ["wording"], "kept": False,
                              "error": "ThrottlingException"}
    deps.fail = None
    feed(deps, 4, "DEPENDENCY_FAILURE", failing(4))
    assert len(deps.explain_calls) == 2


def test_a_diagnosis_flagged_only_for_bedrocks_own_severity_is_not_asked_for_again():
    deps = FakeDeps()
    deps.reply = flagged(SEVERITY)
    opened(deps)
    feed(deps, 3, "DEPENDENCY_FAILURE", failing(3))
    assert len(deps.explain_calls) == 1 and not any(line["event"] == "incident_retry" for line in deps.lines)


def test_a_type_change_on_the_retrys_minute_is_called_for_the_new_type_which_has_its_own_retry():
    deps = FakeDeps()
    deps.reply = flagged(NUMBER)
    feed(deps, 0)
    feed(deps, 1, "TRAFFIC_SPIKE", failing(1))
    feed(deps, 2, "CASCADING_FAILURE", failing(2))                       # type change, not a retry
    rec = deps.records[ws(1)]
    assert rec["bedrock_calls"] == 2 and rec["diagnosis_for_type"] == "CASCADING_FAILURE" and rec["retried_for"] == []
    feed(deps, 3, "CASCADING_FAILURE", failing(3))                       # the cascade's retry
    feed(deps, 4, "CASCADING_FAILURE", failing(4))
    rec = deps.records[ws(1)]
    assert len(deps.explain_calls) == 3 and rec["retried_for"] == ["CASCADING_FAILURE"]


def test_a_retry_counts_toward_the_cap(monkeypatch):
    monkeypatch.setattr(record, "MAX_CALLS", 2)
    deps = FakeDeps()
    deps.reply = flagged(NUMBER)
    feed(deps, 0)
    feed(deps, 1, "TRAFFIC_SPIKE", failing(1))
    feed(deps, 2, "TRAFFIC_SPIKE", failing(2))                           # the retry
    feed(deps, 3, "CASCADING_FAILURE", failing(3))
    assert feed(deps, 4, "CASCADING_FAILURE", failing(4))["changes"] == ["type_changed"]   # capped: no call
    rec = deps.records[ws(1)]
    assert len(deps.explain_calls) == 2 and rec["diagnosis_for_type"] == "TRAFFIC_SPIKE"
    assert rec["prediction"]["incident_type"] == "CASCADING_FAILURE"


def test_a_retry_leaves_a_severity_disagreement_out_of_the_findings_it_sends():
    deps = FakeDeps()
    deps.reply = flagged(SEVERITY, WORDING, summary="first")
    opened(deps)
    feed(deps, 3, "DEPENDENCY_FAILURE", failing(3))
    assert deps.revisions[1] == {"answer": answer("first"), "findings": [WORDING]}


def test_a_revision_the_contract_refuses_is_stored_as_an_error_and_never_sent():
    deps = FakeDeps()
    deps.reply = flagged(NUMBER, cites="cart-service.lambda_duration_ms_p95")     # not in the input
    opened(deps)
    feed(deps, 3, "DEPENDENCY_FAILURE", failing(3))
    rec = deps.records[ws(2)]
    assert len(deps.explain_calls) == 1 and rec["diagnosis_error"]["type"] == "BadInput"
    assert rec["diagnosis"] is not None and rec["retried_for"] == ["DEPENDENCY_FAILURE"]


# Re-asking Bedrock when the type's own signals show after the incident opened (call_reason "evidence").
# The shape of 2026-12-01's throttling incident: its first counted minute held 29 s of fault, before the
# injector had spent DynamoDB's banked capacity, so Products had no throttled reads yet. Live, nothing crossed
# a line and affected_services fell back to the biggest rise (Cart's request rate, 2.25 against 2.0); since
# M10-4 a throttling incident also counts a table whose read capacity jumped (genai.affected.TYPE_RISES), so
# the first input names Products, with its read capacity up but no throttled reads. The next minute had
# 5,484 throttled reads.
THROTTLING = "DATABASE_THROTTLING"


def db_window(start, consumed=450.0, throttled=0.0, read_throttles=0.0, write_throttles=0.0,
              product_p95=20.0, db_p95=5.0, cart_rate=2.0):
    w = window(start)
    w.update({"product_p95_latency_ms": product_p95, "product_db_latency_ms_p95": db_p95,
              "product_db_consumed_read_capacity": consumed, "product_throttled_requests": throttled,
              "product_read_throttle_events": read_throttles, "product_write_throttle_events": write_throttles,
              "cart_request_rate": cart_rate, "cart_db_latency_ms_p95": 5.0, "cart_db_consumed_read_capacity": 0.0,
              "cart_throttled_requests": 0.0, "cart_read_throttle_events": 0.0, "cart_write_throttle_events": 0.0})
    return w


def partial_minute(m):
    """Only the injector's own reads show (127x the read capacity); no throttled reads yet; Cart rises most."""
    return db_window(ws(m), consumed=57210.0, cart_rate=2.25)


def throttled_minute(m, write_throttles=0.0):
    return db_window(ws(m), consumed=21090.0, throttled=3615.0, read_throttles=5484.0,
                     write_throttles=write_throttles, product_p95=3199.0, db_p95=3199.0, cart_rate=1.7)


def opened_on(deps, first):
    feed(deps, 0, win=db_window(ws(0)))
    feed(deps, 1, win=db_window(ws(1)))
    feed(deps, 2, THROTTLING, first)


def given(evidence, service, metric):
    return next((m["current"] for m in evidence["metrics"] if (m["service"], m["metric"]) == (service, metric)), None)


def test_an_incident_opened_before_its_signals_showed_is_asked_again_once_they_do():
    deps = FakeDeps()
    opened_on(deps, partial_minute(2))
    first = deps.explain_calls[0]
    assert first["affected_services"] == ["product-service"]                   # M10-4's rule, not Cart
    assert builder.moved_signals(first) == {("product-service", "db_consumed_read_capacity")}
    assert given(first, "product-service", "read_throttle_events") == 0.0
    deps.reply = {**REPLY, "diagnosis": {**REPLY["diagnosis"], "summary": "Products is throttling reads"}}
    feed(deps, 3, THROTTLING, throttled_minute(3))
    assert len(deps.explain_calls) == 2 and deps.revisions[1] is None          # a new input, not a retry
    second = deps.explain_calls[1]
    assert second["affected_services"] == ["product-service"] and second["window_start"] == ws(3)
    assert given(second, "product-service", "read_throttle_events") == 5484.0
    assert given(second, "product-service", "throttled_requests") == 3615.0
    rec = deps.records[ws(2)]
    assert rec["diagnosis"]["summary"] == "Products is throttling reads" and rec["diagnosis_input"] == second
    assert rec["bedrock_calls"] == 2 and rec["reasked_for"] == [THROTTLING] and rec["retried_for"] == []
    assert rec["latency"]["diagnosis_to_stored_s"] == 12.75   # the first diagnosis's (the re-ask's: 72.75)
    assert {"event": "incident_reask", "incident_id": rec["incident_id"], "for_type": THROTTLING,
            "kept": True, "found": []} in deps.lines


def test_the_re_ask_happens_once_per_type():
    deps = FakeDeps()
    opened_on(deps, partial_minute(2))
    feed(deps, 3, THROTTLING, throttled_minute(3))
    feed(deps, 4, THROTTLING, throttled_minute(4, write_throttles=12.0))       # a signal that is new again
    assert len(deps.explain_calls) == 2 and deps.records[ws(2)]["bedrock_calls"] == 2


def test_no_re_ask_when_the_first_minute_already_had_the_signals():
    """2026-12-04's shape: Enter at :46, so the first counted minute was a full minute of throttling."""
    deps = FakeDeps()
    opened_on(deps, throttled_minute(2))
    feed(deps, 3, THROTTLING, throttled_minute(3))
    assert len(deps.explain_calls) == 1 and deps.records[ws(2)]["reasked_for"] == []


def test_a_type_with_no_signals_of_its_own_is_never_re_asked():
    deps = FakeDeps()
    feed(deps, 0, win=db_window(ws(0)))
    feed(deps, 1, win=db_window(ws(1)))
    feed(deps, 2, "TRAFFIC_SPIKE", partial_minute(2))
    feed(deps, 3, "TRAFFIC_SPIKE", throttled_minute(3))
    assert len(deps.explain_calls) == 1


def test_new_evidence_comes_before_a_retry_of_the_old_input():
    """2026-12-05's shape: the first diagnosis, from Payment's flat metrics, failed its self-check. The
    old code retried it on the same input; new evidence replaces it instead."""
    deps = FakeDeps()
    deps.reply = flagged(NUMBER)
    opened_on(deps, partial_minute(2))
    deps.reply = REPLY
    feed(deps, 3, THROTTLING, throttled_minute(3))
    assert len(deps.explain_calls) == 2 and deps.revisions[1] is None
    assert deps.explain_calls[1]["affected_services"] == ["product-service"]
    rec = deps.records[ws(2)]
    assert rec["diagnosis"] == REPLY["diagnosis"] and rec["self_check"] == {"passed": True}
    assert rec["reasked_for"] == [THROTTLING] and rec["retried_for"] == []


def test_a_re_ask_that_would_be_held_back_leaves_the_shown_diagnosis():
    deps = FakeDeps()
    opened_on(deps, partial_minute(2))
    deps.reply = flagged(WORDING, summary="held")
    feed(deps, 3, THROTTLING, throttled_minute(3))
    rec = deps.records[ws(2)]
    assert rec["diagnosis"] == REPLY["diagnosis"] and rec["diagnosis_input"] == deps.explain_calls[0]
    assert rec["bedrock_calls"] == 2 and rec["reasked_for"] == [THROTTLING]
    assert deps.lines[-1] == {"event": "incident_reask", "incident_id": rec["incident_id"],
                              "for_type": THROTTLING, "kept": False, "found": ["wording"]}


def test_a_failed_re_ask_keeps_the_diagnosis_and_is_not_repeated():
    deps = FakeDeps()
    opened_on(deps, partial_minute(2))
    deps.fail = core.ExplainError("ThrottlingException", "slow down")
    feed(deps, 3, THROTTLING, throttled_minute(3))
    deps.fail = None
    feed(deps, 4, THROTTLING, throttled_minute(4))
    rec = deps.records[ws(2)]
    assert len(deps.explain_calls) == 2 and rec["diagnosis"] == REPLY["diagnosis"]
    assert rec["diagnosis_error"]["type"] == "ThrottlingException" and rec["reasked_for"] == [THROTTLING]
    assert deps.lines[-1]["event"] != "incident_reask" or deps.lines[-1].get("error") == "ThrottlingException"
