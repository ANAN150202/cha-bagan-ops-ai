import unittest

from app.settings import load_config
from core.lifecycle.transitions import check_transition
from core.model.errors import DomainError, ErrorCode
from core.model.incident import Status


class ConfigTest(unittest.TestCase):
    def test_loads_platform_toml(self):
        cfg = load_config()
        self.assertEqual(cfg.default_objective.objective, 0.999)
        self.assertEqual([t.threshold for t in cfg.burn_ladder], [14.4, 6.0, 3.0, 1.0])
        self.assertEqual(len(cfg.services), 8)
        self.assertIsNone(cfg.service("fx-rates"))  # unknown ids are never near-matched
        self.assertFalse(cfg.service("fx-rates-cache").on_edge_path)


class TransitionTest(unittest.TestCase):
    def test_forward_path_allowed(self):
        path = [Status.DETECTED, Status.ATTRIBUTING, Status.ATTRIBUTED, Status.PLANNING,
                Status.AWAITING_APPROVAL, Status.EXECUTING, Status.VERIFYING, Status.RESOLVED]
        for a, b in zip(path, path[1:]):
            check_transition(a, b)

    def test_cannot_resolve_without_verifying(self):
        with self.assertRaises(DomainError) as ctx:
            check_transition(Status.EXECUTING, Status.RESOLVED)
        self.assertEqual(ctx.exception.code, ErrorCode.INVALID_TRANSITION)
        self.assertIn("EXECUTING", ctx.exception.detail)


if __name__ == "__main__":
    unittest.main()
