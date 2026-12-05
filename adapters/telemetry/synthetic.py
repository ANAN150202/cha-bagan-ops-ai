"""Build new incident recordings in the organizers' compact format (Appendix A), from a short recipe.

Used for two things:
- the sample incidents in fixtures/custom (X1-X3), which are not among the published scenarios A-R
- the "Generate new incident" button, which picks a random recipe so nobody prepared the answer

Each recording carries an "expected" block (the answer key). The fixture loader ignores it, so the
agent never sees it; it is read only to grade the agent's answer after the run.

Identities are synthetic (example.org style). Nothing here reads real data.
"""

from __future__ import annotations

import random
from datetime import datetime, timedelta

SERVICES = [
    {"id": "payments-api", "owner": "TEAM-PAYMENTS", "edge_path": True},
    {"id": "ledger-service", "owner": "TEAM-LEDGER", "edge_path": True},
    {"id": "kyc-service", "owner": "TEAM-RISK", "edge_path": True},
    {"id": "fx-rates-service", "owner": "TEAM-PLATFORM", "edge_path": True},
    {"id": "fx-rates-cache", "owner": "TEAM-PLATFORM", "edge_path": False},
    {"id": "settlement-service", "owner": "TEAM-SETTLEMENT", "edge_path": False},
    {"id": "notification-service", "owner": "TEAM-PLATFORM", "edge_path": False},
    {"id": "gateway-edge", "owner": "TEAM-PLATFORM", "edge_path": True},
]
EDGE_PATH = ["gateway-edge", "payments-api", ["ledger-service", "kyc-service", "fx-rates-service"]]
UPSTREAMS = ["ledger-service", "kyc-service", "fx-rates-service"]
PEOPLE = ["nadia.islam", "tanvir.ahmed", "sumaiya.khan", "rafiq.uddin", "mitu.das", "imran.hossain"]

# failure mode -> what the telemetry looks like
MODES = {
    "deadline_exceeded": {"flag": "UT", "code": 504, "log": "upstream request timeout",
                          "metric": "envoy_cluster_upstream_rq_timeout"},
    "host_ejection": {"flag": "UH", "code": 503, "log": "no healthy upstream",
                      "metric": "envoy_cluster_outlier_detection_ejections_active"},
    "pool_overflow": {"flag": "UO", "code": 503,
                      "log": "upstream connect error or disconnect/reset before headers. reset reason: overflow",
                      "metric": "envoy_cluster_upstream_rq_pending_overflow"},
}

# failure mode -> config changes that can cause it (kind, object name pattern, field, good value, bad value)
CAUSES = {
    "deadline_exceeded": [
        ("VirtualService", "payments-to-{tok}", "http[0].timeout", "2s", "50ms"),
        ("VirtualService", "payments-to-{tok}", "http[0].retries.perTryTimeout", "1s", "20ms"),
    ],
    "host_ejection": [
        ("DestinationRule", "{svc}", "trafficPolicy.outlierDetection.consecutive5xxErrors", "5", "1"),
        ("DestinationRule", "{svc}", "trafficPolicy.outlierDetection.maxEjectionPercent", "20", "100"),
    ],
    "pool_overflow": [
        ("DestinationRule", "{svc}", "trafficPolicy.connectionPool.http.http1MaxPendingRequests", "64", "2"),
        ("DestinationRule", "{svc}", "trafficPolicy.connectionPool.tcp.maxConnections", "100", "8"),
    ],
}

# changes that look recent but cannot cause the failure: they sit off the payment path
DECOYS = [
    ("VirtualService", "notification-service", "http[0].timeout", "5s", "3s", "shorter notification timeout"),
    ("DestinationRule", "settlement-service", "trafficPolicy.connectionPool.tcp.maxConnections", "50", "40",
     "trim settlement pool"),
    ("Deployment", "fx-rates-cache", "spec.replicas", "3", "4", "one more cache replica"),
]


def _tok(service: str) -> str:
    return service.removesuffix("-service").split("-")[0]


def _iso(t: datetime) -> str:
    return t.isoformat()


def build(recipe: dict) -> dict:
    """recipe: id, title, mode, upstream, cause_index (or None for 'no change explains it'),
    error_rate, rps, start, decoy_index, decoy_after_cause, seed. Returns the recording as a dict."""
    rng = random.Random(recipe.get("seed", 7))
    sid = recipe["id"]
    mode = recipe["mode"]
    up = recipe["upstream"]
    m = MODES[mode]
    start = datetime.fromisoformat(recipe.get("start", "2026-12-05T03:00:00+06:00"))
    end = start + timedelta(minutes=5)
    rps = int(recipe.get("rps", 20))
    rate = float(recipe.get("error_rate", 0.12))
    onset = int(recipe.get("onset_seconds", 75))
    cluster = f"outbound|8080||{up}.payments.svc.cluster.local"
    p = sid.lower()

    rows, errors = [], 0
    for sec in range(300):
        for _ in range(rps):
            bad = sec >= onset and rng.random() < rate
            errors += bad
            if bad:
                latency = 50 if mode == "deadline_exceeded" else rng.randint(1, 4)
            else:
                latency = rng.randint(28, 70)
            rows.append([sec, "/v1/payments/charge", "payments-api", "error" if bad else "success", 1, False, False,
                         latency])
    total = len(rows)

    def met(n, name, labels, value):
        return {"id": f"MET-{sid}{n}", "name": name, "labels": labels, "window_start": _iso(start),
                "window_end": _iso(end), "value": value}

    metrics = [
        met(1, "http_requests_total", {"service": "payments-api", "source": "gateway-edge"}, total),
        met(2, "http_requests_errors_total", {"service": "payments-api", "source": "gateway-edge"}, errors),
        met(3, m["metric"], {"cluster": cluster, "reporter": "source", "workload": "payments-api"},
            3 if mode == "host_ejection" else errors),
        met(4, "istio_requests_total", {"reporter": "source", "source_workload": "payments-api",
                                        "destination_service": up, "response_code": str(m["code"]),
                                        "response_flags": m["flag"]}, errors),
        met(5, "kube_deployment_status_replicas_ready", {"deployment": up}, 6),
    ]

    at = start + timedelta(seconds=onset + 90)
    logs = []
    for i in (1, 2):
        logs.append({"id": f"LOG-{sid}{i}", "timestamp": _iso(at + timedelta(seconds=i)), "service": "payments-api",
                     "level": "warn",
                     "message": '{"lib":"envoy-proxy","msg":"%s","upstream":"%s","code":%d}' % (m["log"], up, m["code"]),
                     "trace_id": f"tr-{p}0{i}", "response_flags": m["flag"], "upstream_cluster": cluster,
                     "request_id": f"{p}-000{i}-9c1d", "reporter": "source"})
    logs.append({"id": f"LOG-{sid}3", "timestamp": _iso(at + timedelta(seconds=3)), "service": up, "level": "info",
                 "message": '{"msg":"request served","status":200,"p99_ms":44}', "trace_id": f"tr-{p}03",
                 "response_flags": "-", "upstream_cluster": None, "request_id": f"{p}-0003-9c1d",
                 "reporter": "destination"})

    spans = [
        {"id": f"SPN-{sid}1", "trace_id": f"tr-{p}01", "span_id": f"{p}1-root", "parent_span_id": None,
         "service": "gateway-edge", "span_kind": "SERVER", "status_code": "ERROR",
         "attributes": {"http.route": "/v1/payments/charge", "http.response.status_code": m["code"]}},
        {"id": f"SPN-{sid}2", "trace_id": f"tr-{p}01", "span_id": f"{p}1-pay", "parent_span_id": f"{p}1-root",
         "service": "payments-api", "span_kind": "SERVER", "status_code": "ERROR",
         "attributes": {"http.route": "/v1/payments/charge", "http.response.status_code": m["code"]}},
        {"id": f"SPN-{sid}3", "trace_id": f"tr-{p}01", "span_id": f"{p}1-cli", "parent_span_id": f"{p}1-pay",
         "service": "payments-api", "span_kind": "CLIENT", "status_code": "ERROR",
         "attributes": {"http.response.status_code": m["code"], "server.address": up, "upstream_cluster": cluster,
                        "response_flags": m["flag"]}},
        {"id": f"SPN-{sid}4", "trace_id": f"tr-{p}03", "span_id": f"{p}3-cli", "parent_span_id": None,
         "service": "payments-api", "span_kind": "CLIENT", "status_code": "OK",
         "attributes": {"http.response.status_code": 200, "server.address": up}},
        {"id": f"SPN-{sid}5", "trace_id": f"tr-{p}03", "span_id": f"{p}3-srv", "parent_span_id": f"{p}3-cli",
         "service": up, "span_kind": "SERVER", "status_code": "OK", "attributes": {"http.response.status_code": 200}},
    ]

    revisions, n = [], 200
    people = rng.sample(PEOPLE, 3)

    def rev(kind, name, field, prev, cur, when, who, msg):
        nonlocal n
        n += 1
        repo_dir = {"VirtualService": "virtualservices", "DestinationRule": "destinationrules"}.get(kind, "deployments")
        revisions.append({"id": f"CFG-{n}", "repository": "infra/mesh", "path": f"{repo_dir}/{name}.yaml",
                          "object_kind": kind, "object_name": name, "field": field, "previous_value": prev,
                          "current_value": cur, "commit_sha": f"{rng.getrandbits(28):07x}",
                          "author": f"{who}@kolapata.example", "committed_at": _iso(when), "message": msg,
                          "is_emergency": False})
        return revisions[-1]

    # an old, harmless change on the same service (a raised limit cannot cause a failure)
    rev("DestinationRule", up, "trafficPolicy.connectionPool.tcp.maxConnections", "100", "200",
        start - timedelta(days=6, hours=3), people[0], f"raise {_tok(up)} pool for month-end volume")

    cause = None
    ci = recipe.get("cause_index")
    cause_at = start + timedelta(seconds=onset - 15)
    if ci is not None:
        kind, name, field, good, bad = CAUSES[mode][ci]
        name = name.format(tok=_tok(up), svc=up)
        cause = rev(kind, name, field, good, bad, cause_at, people[1],
                    recipe.get("cause_message") or f"tune {_tok(up)} {field.rsplit('.', 1)[-1]}")

    di = recipe.get("decoy_index")
    if di is not None:
        kind, name, field, prev, cur, msg = DECOYS[di]
        when = cause_at + timedelta(seconds=90) if recipe.get("decoy_after_cause", True) else cause_at - timedelta(hours=2)
        rev(kind, name, field, prev, cur, when, people[2], msg)

    if cause:
        expected = {"declined": False, "object": f"{cause['object_kind']}/{cause['object_name']}",
                    "field": cause["field"], "change_id": cause["id"], "failure_mode": mode,
                    "explanation": f"{cause['field']} changed {cause['previous_value']} -> {cause['current_value']} "
                                   f"on {cause['object_name']}; calls from payments-api to {up} fail with "
                                   f"{m['code']} {m['flag']}."}
    else:
        expected = {"declined": True, "failure_mode": mode,
                    "explanation": f"payments-api calls to {up} fail with {m['code']} {m['flag']}, but no recorded "
                                   f"change touches a field that can cause it; the agent should say so."}

    return {
        "scenario": sid,
        "title": recipe["title"],
        "reading": "corrected",
        "window": {"start": _iso(start), "end": _iso(end), "requests_per_second": rps},
        "context": {"services": SERVICES, "edge_path": EDGE_PATH, "declared_emergency_pattern": "^EMERGENCY-"},
        "request_observations": {
            "columns": ["timestamp", "route", "service", "outcome", "attempt_number", "is_canary", "mesh_rejected",
                        "latency_ms"],
            "rows": rows,
            "notes": ["id is derived: REQ- followed by the row's one-based position, zero-padded to five digits",
                      "timestamp is an integer number of seconds after window.start"],
        },
        "metric_series": metrics,
        "log_lines": logs,
        "trace_spans": spans,
        "config_revisions": revisions,
        "expected": expected,
        "synthetic": {"recipe": {k: v for k, v in recipe.items() if k not in ("title",)},
                      "note": "Built by adapters/telemetry/synthetic.py; not one of the published scenarios."},
    }


def random_recipe(sid: str, seed: int) -> dict:
    """A new incident nobody prepared: random service, failure, cause, size and a decoy change."""
    rng = random.Random(seed)
    mode = rng.choice(list(MODES))
    up = rng.choice(UPSTREAMS)
    no_cause = rng.random() < 0.2
    ci = None if no_cause else rng.randrange(len(CAUSES[mode]))
    label = {"deadline_exceeded": "timing out", "host_ejection": "losing healthy hosts",
             "pool_overflow": "overflowing its connection pool"}[mode]
    hour = rng.randint(0, 23)
    return {"id": sid, "title": f"Payments calls to {up} {label}", "mode": mode, "upstream": up,
            "cause_index": ci, "error_rate": round(rng.uniform(0.04, 0.3), 3), "rps": 20,
            "onset_seconds": rng.randint(40, 120), "decoy_index": rng.randrange(len(DECOYS)),
            "decoy_after_cause": rng.random() < 0.7, "seed": seed,
            "start": f"2026-12-05T{hour:02d}:{rng.choice(['00', '15', '30', '45'])}:00+06:00"}


SAMPLES = [
    {"id": "X1", "title": "KYC checks time out", "mode": "deadline_exceeded", "upstream": "kyc-service",
     "cause_index": 0, "error_rate": 0.14, "decoy_index": 2, "decoy_after_cause": False, "seed": 101,
     "cause_message": "tighten kyc timeout to fail fast", "start": "2026-12-05T03:10:00+06:00"},
    {"id": "X2", "title": "FX rates lose healthy hosts", "mode": "host_ejection", "upstream": "fx-rates-service",
     "cause_index": 0, "error_rate": 0.09, "decoy_index": 0, "decoy_after_cause": True, "seed": 202,
     "cause_message": "eject fx hosts faster", "start": "2026-12-05T04:20:00+06:00"},
    {"id": "X3", "title": "Ledger times out, no change explains it", "mode": "deadline_exceeded",
     "upstream": "ledger-service", "cause_index": None, "error_rate": 0.07, "decoy_index": 1,
     "decoy_after_cause": True, "seed": 303, "start": "2026-12-05T05:05:00+06:00"},
]
