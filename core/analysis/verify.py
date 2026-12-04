"""R6/R12: after a fix, did the indicator recover? Records cause removed and
symptom resolved separately.

Recovery is verified, not assumed: an action that "succeeded" proves nothing until the
user-visible error rate is back within the objective's allowance.

Owner: Jamil.
"""

from __future__ import annotations

from core.model.incident import Verification


def check(before_rate: float, after_rate: float, objective: float,
          cause_removed: bool, cause_note: str) -> Verification:
    allowed = 1 - objective
    resolved = after_rate <= allowed
    if resolved and cause_removed:
        note = (f"recovered: user-visible error rate {before_rate:.2%} -> {after_rate:.2%}, "
                f"within the {allowed:.2%} the {objective:.2%} objective allows; {cause_note}")
    elif resolved:
        note = (f"symptom gone ({after_rate:.2%}) but the cause is still in place: {cause_note}. "
                f"Not closed on the symptom alone")
    else:
        note = (f"not recovered: user-visible error rate still {after_rate:.2%} "
                f"(allowed {allowed:.2%}); {cause_note}")
    return Verification(cause_removed=cause_removed, symptom_resolved=resolved,
                        sli_after=1 - after_rate, note=note)
