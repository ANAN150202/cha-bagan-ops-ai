"""Section 19: the core must not import adapters, the app, frameworks or I/O libraries."""

import ast
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CORE = ROOT / "core"

# Standard-library modules that still count as I/O or drivers, so the core may not use them.
FORBIDDEN_STDLIB = {"sqlite3", "socket", "http", "urllib", "subprocess", "tomllib", "json", "os", "pathlib"}


def imported_modules(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.append(node.module)
    return names


class CoreBoundaryTest(unittest.TestCase):
    def test_core_imports_only_stdlib_and_core(self):
        problems = []
        for path in sorted(CORE.rglob("*.py")):
            for name in imported_modules(path):
                top = name.split(".")[0]
                if top == "core" or top == "__future__":
                    continue
                if top in FORBIDDEN_STDLIB or top not in sys.stdlib_module_names:
                    problems.append(f"{path.relative_to(ROOT)} imports {name}")
        self.assertEqual(problems, [], "core boundary broken:\n" + "\n".join(problems))


if __name__ == "__main__":
    unittest.main()
