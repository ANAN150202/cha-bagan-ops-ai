"""R3: SEV-1, SEV-2, SEV-3 or UNATTRIBUTED from measured impact and burn rate, with the reason.

Rules, checked in this order (Section 3 table; the statement sets no numeric formula):
1. SEV-1: the user-visible burn crosses a page threshold of the R1 ladder.
   All four tiers page (Section 4 note), so the reason names the tier and its threshold.
2. SEV-2: the degradation stays inside a subset: one pod, a canary, one route.
3. UNATTRIBUTED: something is failing, but the evidence does not support a cause.
4. SEV-3: an anomaly with no measured user-visible impact.

Report counts never raise severity: a loud internal counter with no user-visible burn
stays below SEV-1.

Owner: Shihab.
"""

from __future__ import annotations

from core.model.incident import Attribution, BlastRadius, BurnResult, Severity


def assess(burn: BurnResult, radius: BlastRadius, attribution: Attribution) -> tuple[Severity, str]:
    measured = burn.single_window_burn
    firing = [t for t in burn.tiers if t.firing]

    if firing:
        t = min(firing, key=lambda x: x.tier)
        shown = t.short_burn if t.short_burn is not None else measured
        thresholds = ", ".join(f"tier {x.tier} {x.threshold:g}x" for x in firing)
        return Severity.SEV_1, (
            f"user-visible failures burn the error budget at {shown:.1f}x, above the page threshold "
            f"of tier {t.tier} ({t.threshold:g}x over {t.long_window_minutes} min and "
            f"{t.short_window_minutes} min); firing: {thresholds}. "
            f"{radius.user_visible_errors:,} of {radius.user_visible_requests:,} user requests failed "
            f"({radius.user_visible_error_rate:.2%})")

    below = _below(burn, measured)
    if radius.pod:
        return Severity.SEV_2, (
            f"degradation confined to one replica, {radius.pod}; user-visible error rate "
            f"{radius.user_visible_error_rate:.2%}, {below}. Not a page")
    if radius.subset:
        return Severity.SEV_2, (
            f"degradation confined to the {radius.subset} subset; user-visible error rate "
            f"{radius.user_visible_error_rate:.2%}, {below}. Not a page")
    if radius.scope == "route" and radius.user_visible_errors:
        route = radius.routes[0] if radius.routes else "one route"
        return Severity.SEV_2, (
            f"degradation confined to {route}; user-visible error rate "
            f"{radius.user_visible_error_rate:.2%}, {below}")

    if attribution.declined and (radius.user_visible_errors or radius.internal_error_rate):
        return Severity.UNATTRIBUTED, (
            f"an anomaly is measured (internal error rate {radius.internal_error_rate:.2%}) but the "
            f"evidence does not support a specific cause; {below}. Review requested")
    return Severity.SEV_3, (
        f"no measured user-visible impact ({radius.user_visible_error_rate:.2%}, {below})")


def _below(burn: BurnResult, measured: float) -> str:
    if not burn.tiers:
        return f"burn {measured:.1f}x"
    lowest = min(t.threshold for t in burn.tiers)
    return f"burn {measured:.1f}x, below every page threshold (lowest {lowest:g}x)"
