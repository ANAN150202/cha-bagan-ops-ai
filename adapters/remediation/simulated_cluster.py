"""Remediation adapter: pretend mesh. Holds current settings, applies actions once per
idempotency key, produces after-fix numbers, simulates the self-heal controller (G)
and a broken prior revision (H).

No real cluster is touched. The after-fix indicator is the scenario's window replayed
with the attributed mechanism removed, or unchanged when the live value is still broken.

Owner: Shihab.
"""

from __future__ import annotations

from typing import Any

from core.model.incident import ProposedAction


class SimulatedCluster:
    def __init__(self, live: dict[str, str], broken: dict[str, set[str]], self_heal: dict[str, str],
                 before_rate: float, residual_rate: float = 0.0):
        self.live = dict(live)  # "Kind/name field" -> current value
        self.broken = broken  # values known to fail, per setting
        self.self_heal = self_heal  # "Kind/name" -> controller that reverts out-of-band changes
        self.before_rate = before_rate
        self.residual_rate = residual_rate  # errors the attributed mechanism does not explain
        self._applied: dict[str, dict[str, Any]] = {}

    def apply(self, action: ProposedAction, idempotency_key: str, dry_run: bool = False) -> dict[str, Any]:
        if idempotency_key in self._applied:
            return {**self._applied[idempotency_key], "replayed": True}
        if action.action == "escalate":
            out = {"applied": True, "effect": f"paged {action.target}; nothing in the mesh changed"}
        elif action.action == "roll_back":
            key = f"{action.target} {action.params.get('field')}"
            before = self.live.get(key)
            to = str(action.params.get("to"))
            if dry_run:
                return {"applied": False, "effect": f"would set {key} {before} -> {to}"}
            self.live[key] = to
            out = {"applied": True, "setting": key, "before": before, "after": to,
                   "effect": f"set {key} {before} -> {to}"}
            controller = self.self_heal.get(action.target)
            if controller:
                self.live[key] = before
                out["after"] = before
                out["effect"] += f"; {controller} reverted it to {before} within 30 s"
        else:
            out = {"applied": False, "effect": f"{action.action} is not simulated"}
        self._applied[idempotency_key] = out
        return out

    def undo(self, action: ProposedAction, idempotency_key: str) -> dict[str, Any]:
        done = self._applied.get(idempotency_key)
        if not done or "setting" not in done:
            return {"applied": False, "effect": "nothing to undo"}
        self.live[done["setting"]] = done["before"]
        return {"applied": True, "effect": f"restored {done['setting']} to {done['before']}"}

    def indicator(self, setting: str | None) -> tuple[float, bool, str]:
        """(user-visible error rate after, cause removed?, note)."""
        if setting is None:
            return self.before_rate, False, "no setting was changed, so nothing in the window changes"
        value = self.live.get(setting)
        if value in self.broken.get(setting, set()):
            return self.before_rate, False, f"{setting} is {value}, a value known to fail"
        return self.residual_rate, True, f"{setting} is {value}; the attributed mechanism no longer applies"
