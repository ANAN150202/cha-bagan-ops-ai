"""R1: multi-window multi-burn-rate ladder and error budget.

burn rate = observed error rate / (1 - objective)     (Appendix C)
A tier fires only when its long AND short windows both burn above its threshold.

The organizers' fixtures cover 5 minutes, but the ladder's windows run from 5 minutes
to 3 days. For a window longer than the data, config [burn] long_window_assumption says
what to assume, and the result states it:
  "sustained"   the observed rate held for the whole window (Part I, Appendix C)
  "clean-prior" no errors before the data, same traffic rate (Section 17, item 5)
  "no-data"     the window cannot be evaluated, so its tier cannot fire

Owner: Arafat.
"""

from __future__ import annotations

from datetime import timedelta

from core.analysis.sli import compute_sli
from core.model.config import PlatformConfig
from core.model.errors import DomainError, ErrorCode
from core.model.incident import BurnResult, BurnTier, SliResult, Window
from core.model.records import RequestObservation

ASSUMPTIONS = ("sustained", "clean-prior", "no-data")


def burn_rate(error_rate: float, objective: float) -> float:
    return error_rate / (1 - objective)


def _errors(sli: SliResult) -> int:
    return sli.total - sli.good


def _window_burn(requests: list[RequestObservation], service: str, data: Window,
                 minutes: int, objective: float, assumption: str,
                 config: PlatformConfig, full: SliResult) -> float | None:
    """Burn rate over the last `minutes` of the data window, or None if it cannot be evaluated."""
    span = (data.end - data.start).total_seconds()
    wanted = minutes * 60
    if wanted <= span:
        start = data.end - timedelta(seconds=wanted)
        part = [r for r in requests if start <= r.timestamp < data.end]
        sli = compute_sli(part, service, Window(start, data.end), config)
        return burn_rate(1 - sli.sli, objective) if sli.total else None
    if not full.total:
        return None
    if assumption == "sustained":
        return burn_rate(1 - full.sli, objective)
    if assumption == "clean-prior":
        total_in_window = full.total * (wanted / span)  # same traffic rate, no errors before the data
        return burn_rate(_errors(full) / total_in_window, objective)
    return None  # no-data


def burn_ladder(requests: list[RequestObservation], service: str, window: Window,
                config: PlatformConfig) -> BurnResult:
    """Evaluate every tier at the end of the data window."""
    assumption = config.burn_assumption
    if assumption not in ASSUMPTIONS:
        raise DomainError(ErrorCode.INVALID_INPUT,
                          f"Unknown long_window_assumption {assumption!r} in config.",
                          f"Use one of: {', '.join(ASSUMPTIONS)}.")
    objective = config.objective_for(service).objective
    full = compute_sli(requests, service, window, config)

    tiers = []
    for t in config.burn_ladder:
        long_burn = _window_burn(requests, service, window, t.long_window_minutes,
                                 objective, assumption, config, full)
        short_burn = _window_burn(requests, service, window, t.short_window_minutes,
                                  objective, assumption, config, full)
        firing = (long_burn is not None and short_burn is not None
                  and long_burn >= t.threshold and short_burn >= t.threshold)
        tiers.append(BurnTier(t.tier, t.long_window_minutes, t.short_window_minutes,
                              t.threshold, long_burn, short_burn, firing))

    consumed, remaining = _budget(full, window, config.objective_for(service))
    span_min = (window.end - window.start).total_seconds() / 60
    notes = [f"Data covers {span_min:g} minutes; longer windows use the '{assumption}' assumption."]
    if assumption != "clean-prior" and full.total:
        hour = _window_burn(requests, service, window, 60, objective, "clean-prior", config, full)
        if hour is not None and span_min < 60:
            notes.append(f"Under the 'clean-prior' reading the 1-hour burn would be {hour:.1f}x.")

    return BurnResult(
        service=service,
        objective=objective,
        single_window_burn=burn_rate(1 - full.sli, objective) if full.total else 0.0,
        tiers=tiers,
        budget_remaining=remaining,
        budget_consumed=consumed,
        assumptions=notes,
    )


def _budget(full: SliResult, window: Window, objective) -> tuple[float, float]:
    """(fraction of the budget this data consumed, fraction remaining), per Appendix C.

    Budget = allowed failures over the objective's window at the observed traffic rate.
    """
    span = (window.end - window.start).total_seconds()
    if not full.total or span <= 0:
        return 0.0, 1.0
    requests_in_budget_window = full.total / span * objective.window_days * 86400
    allowed_failures = requests_in_budget_window * (1 - objective.objective)
    consumed = _errors(full) / allowed_failures if allowed_failures else 0.0
    return consumed, max(0.0, 1 - consumed)
