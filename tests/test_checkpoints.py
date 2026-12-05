"""Section 20 human checkpoints: a timed-out approval escalates (never auto-approves), the hourly action
budget refuses further fixes, a person can take over a running agent, and an escalated incident returns
to planning when a person takes ownership."""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from dataclasses import replace
from datetime import timedelta

_TMP = tempfile.mkdtemp()
os.environ["OPS_DB"] = os.path.join(_TMP, "checkpoints.sqlite3")
os.environ["OPS_UPLOADS"] = os.path.join(_TMP, "uploads")
os.environ["LLM_API_KEY"] = ""

from app.api import main  # noqa: E402,F401
from app.api import agent, incidents, operator  # noqa: E402
from core.model.errors import DomainError  # noqa: E402


def replay(sid):
    w = operator.replay(operator.ReplayBody(scenario=sid, planner="rules", seconds_per_minute=0))
    end = time.time() + 60
    while operator._WATCHES[w["id"]]["status"] in ("watching", "detected") and time.time() < end:
        time.sleep(0.05)
    w = operator._WATCHES[w["id"]]
    run = agent.get_run_or_none(w.get("run_id", ""))
    while run is not None and run.status == "running" and time.time() < end:
        time.sleep(0.05)
    return w, run


class Later:
    """Move the platform clock forward without sleeping."""

    def __init__(self, minutes):
        self.minutes, self.real = minutes, incidents.SERVICE.clock

    def __enter__(self):
        real = self.real
        incidents.SERVICE.clock = lambda: real() + timedelta(minutes=self.minutes)

    def __exit__(self, *a):
        incidents.SERVICE.clock = self.real


def events(entity):
    return [(e.event_type.value, e.actor, e.note) for e in incidents.STORE.history(entity)]


class ApprovalTimeout(unittest.TestCase):
    def test_baseline_plan_escalates_then_a_person_resumes(self):
        w, _ = replay("X1")
        inc = w["incident"]
        self.assertEqual(incidents.STORE.get_record(inc)["status"], "PLANNING")
        self.assertIsNotNone(operator.incident(inc)["approval"])
        with Later(5):
            operator._expire_approvals(force=True)
        self.assertEqual(incidents.STORE.get_record(inc)["status"], "PLANNING")  # not yet
        with Later(operator._timeout_minutes() + 1):
            operator._expire_approvals(force=True)
        self.assertEqual(incidents.STORE.get_record(inc)["status"], "ESCALATED")
        kinds = [k for k, _, _ in events(inc)]
        self.assertEqual(kinds[-1], "incident_escalated")
        self.assertNotIn("action_executed", kinds)  # never auto-approved
        self.assertIsNone(operator.incident(inc)["approval"])
        with self.assertRaises(DomainError):  # nothing runs while escalated
            incidents.execute(inc, "ACT-1", incidents.ActBody(actor="tester", approved_by="tester"))
        out = incidents.resume(inc, incidents.ResumeBody(actor="tester", note="I have it"))
        self.assertEqual(out["status"], "PLANNING")
        last = incidents.STORE.history(inc)[-1]
        self.assertEqual(last.event_type.value, "ownership_taken")
        self.assertIn("approval timed out", last.data["escalation_reason"])

    def test_advanced_plan_escalates(self):
        w, run = replay("I")
        self.assertTrue(run.plan)
        with Later(operator._timeout_minutes() + 1):
            operator._expire_approvals(force=True)
        item = next(i for i in operator.inbox() if i["id"] == w["incident"])
        self.assertEqual(item["status"], "ESCALATED")
        self.assertEqual(item["handling"], "escalated to a person")


class HourlyActionBudget(unittest.TestCase):
    def test_fix_refused_when_the_hour_is_used_up(self):
        w, _ = replay("X2")
        inc = w["incident"]
        real = incidents.CONFIG
        incidents.CONFIG = replace(real, agent_budget=replace(real.agent_budget, max_actions_per_hour=0))
        try:
            plan = incidents._plan(incidents._case(inc))
            first = next(a for a in plan if a["action"] != "escalate")
            out = incidents.execute(inc, first["id"], incidents.ActBody(actor="tester", approved_by="tester"))
            self.assertEqual(out["result"], "refused")
            self.assertIn("hourly action budget", out["reason"])
            self.assertEqual(incidents.STORE.get_record(inc)["status"], "PLANNING")  # state kept
            self.assertEqual(events(inc)[-1][0], "action_refused")
            self.assertEqual(agent._controls_view()["actions"]["limit"], 0)
        finally:
            incidents.CONFIG = real


class ObserveOnly(unittest.TestCase):
    def test_explicit_l0_refuses_an_approved_advanced_action(self):
        w, run = replay("O")
        inc = w["incident"]
        self.assertTrue(run.plan)
        default = agent._config().safety.default_autonomy
        agent.set_controls(agent.ControlsBody(actor="tester", autonomy=0, reason="observe only"))
        try:
            with self.assertRaises(DomainError) as e:
                operator.decide(inc, operator.Decision(actor="tester", decision="approve"))
            self.assertIn("L0", e.exception.message)
            item = next(i for i in operator.inbox() if i["id"] == inc)
            self.assertNotEqual(item["status"], "ACTION_RECORDED")
        finally:
            agent.set_controls(agent.ControlsBody(actor="tester", autonomy=default, reason="test cleanup"))


class TakeOver(unittest.TestCase):
    def test_a_person_stops_a_running_agent(self):
        run = agent.start_agent("A", "rules", step_delay=0.4, incident="INC-TAKEOVER")
        time.sleep(0.5)
        self.assertEqual(run.status, "running")
        out = agent.take_over(run.run_id, agent.TakeOverBody(actor="tester", role="On-call SRE"))
        self.assertEqual(out["status"], "escalated")
        self.assertIn("tester (On-call SRE) took over at step", out["stop_reason"])
        n = len(run.steps)
        time.sleep(1.0)
        self.assertEqual(run.status, "escalated")
        self.assertEqual(len(run.steps), n)  # nothing more from the agent
        self.assertEqual(events("INC-TAKEOVER")[-1][0], "ownership_taken")
        with self.assertRaises(DomainError):
            agent.take_over(run.run_id, agent.TakeOverBody(actor="tester"))


if __name__ == "__main__":
    unittest.main()
