"""Typed platform configuration.

The core only sees these dataclasses. Reading the TOML file is done outside the
core (see app/settings.py), so the core stays free of file and framework code.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Objective:
    objective: float
    window_days: int


@dataclass(frozen=True)
class LadderTier:
    tier: int
    long_window_minutes: int
    short_window_minutes: int
    threshold: float


@dataclass(frozen=True)
class ServiceInfo:
    id: str
    owner: str
    on_edge_path: bool


@dataclass(frozen=True)
class SafetyConfig:
    human_recency_minutes: int
    emergency_pattern: str
    default_autonomy: int
    approval_timeout_minutes: int
    # Authors matching any of these (case-insensitive substring) are automation, not humans.
    automation_principals: tuple[str, ...] = ("bot", "argocd", "flux", "ci@", "system:", "serviceaccount")
    # Actions that may run without approval at L3, and the widest blast scope allowed for them.
    auto_allowlist: tuple[str, ...] = ("retry_with_backoff", "refresh", "circuit_break", "roll_back")
    auto_max_blast_scope: str = "route"


@dataclass(frozen=True)
class AgentBudget:
    max_steps: int
    max_tool_calls: int
    max_tokens: int
    max_seconds: int
    max_actions_per_hour: int


@dataclass(frozen=True)
class PlatformConfig:
    fixtures_dir: str
    default_objective: Objective
    overrides: dict[str, Objective]
    edge_service: str
    exclusions: dict[str, bool]
    burn_ladder: list[LadderTier]
    safety: SafetyConfig
    agent_budget: AgentBudget
    services: list[ServiceInfo] = field(default_factory=list)
    burn_assumption: str = "sustained"  # how to treat windows longer than the data

    def objective_for(self, service: str) -> Objective:
        return self.overrides.get(service, self.default_objective)

    def service(self, service_id: str) -> ServiceInfo | None:
        """Exact match only. An unknown id is never mapped to a similar name."""
        return next((s for s in self.services if s.id == service_id), None)

    @staticmethod
    def from_dict(raw: dict[str, Any]) -> "PlatformConfig":
        slo = raw["slo"]
        default = Objective(float(slo["objective"]), int(slo["window_days"]))
        overrides = {
            name: Objective(float(v.get("objective", default.objective)),
                            int(v.get("window_days", default.window_days)))
            for name, v in slo.get("overrides", {}).items()
        }
        ladder = sorted((LadderTier(**t) for t in raw["burn_ladder"]), key=lambda t: t.tier)
        return PlatformConfig(
            fixtures_dir=raw["fixtures"]["dir"],
            default_objective=default,
            overrides=overrides,
            edge_service=slo["edge_service"],
            exclusions={k: bool(v) for k, v in raw["exclusions"].items()},
            burn_ladder=ladder,
            safety=SafetyConfig(**raw["safety"]),
            agent_budget=AgentBudget(**raw["agent_budget"]),
            services=[ServiceInfo(**s) for s in raw.get("services", [])],
            burn_assumption=str(raw.get("burn", {}).get("long_window_assumption", "sustained")),
        )
