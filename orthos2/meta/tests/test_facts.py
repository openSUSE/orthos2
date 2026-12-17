"""Tests for the custom Ansible facts shipped with Orthos."""

import ast
import json
import subprocess
import sys
from pathlib import Path
from typing import List

from django.test import SimpleTestCase

FACTS_DIR = (
    Path(__file__).resolve().parents[1]
    / "data"
    / "ansible"
    / "roles"
    / "add_custom_facts"
    / "files"
    / "facts.d"
)

# Added to the subprocess functions in Python 3.7, but facts run with the system python3 of the
# managed machine, which is 3.6 on SLE 15 and Leap 15.
PYTHON37_SUBPROCESS_KEYWORDS = {"capture_output", "text"}
SUBPROCESS_FUNCTIONS = {"run", "Popen", "check_output", "call", "check_call"}


def _python37_only_constructs(source: str) -> List[str]:
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.NamedExpr):
            found.append("assignment expression at line %d" % node.lineno)
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
        if name not in SUBPROCESS_FUNCTIONS:
            continue
        for keyword in node.keywords:
            if keyword.arg in PYTHON37_SUBPROCESS_KEYWORDS:
                found.append("%s(%s=...) at line %d" % (name, keyword.arg, node.lineno))
    return found


class FactsPython36CompatibilityTest(SimpleTestCase):
    def test_facts_do_not_use_python37_only_constructs(self) -> None:
        # Arrange
        facts = sorted(FACTS_DIR.glob("*.fact"))

        # Act & Assert
        self.assertTrue(facts)
        for fact in facts:
            with self.subTest(fact=fact.name):
                self.assertEqual(
                    _python37_only_constructs(fact.read_text(encoding="utf-8")), []
                )

    def test_checker_detects_capture_output(self) -> None:
        # Arrange
        source = "import subprocess\nsubprocess.run(['true'], capture_output=True)\n"

        # Act
        found = _python37_only_constructs(source)

        # Assert
        self.assertEqual(found, ["run(capture_output=...) at line 2"])


class IpmiFactTest(SimpleTestCase):
    def test_ipmi_fact_prints_json_boolean(self) -> None:
        # Act
        completed = subprocess.run(
            [sys.executable, str(FACTS_DIR / "ipmi.fact")],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
            timeout=60,
            check=False,
        )

        # Assert
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIsInstance(json.loads(completed.stdout)["ipmi"], bool)
