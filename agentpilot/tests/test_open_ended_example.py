"""Exercise the shipped example without a network or a model SDK."""

import json
import sys
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import Mock, patch

from agentpilot.evaluation.open_ended import Outcome, calibrate_evaluation
from agentpilot.examples.open_ended import TextAdapter, main
from agentpilot.providers import ProviderReceipt


class RecordedProvider:
    def __init__(self, *answers):
        self.requests = []
        self.answers = iter(answers)

    def complete(self, request):
        self.requests.append(json.loads(request.prompt))
        return ProviderReceipt(
            provider="test",
            model="test",
            text=json.dumps(next(self.answers)),
            attestation_id="receipt",
            input_tokens=1,
            output_tokens=1,
        )


class TextExampleTests(unittest.TestCase):
    def test_calibrate_text_from_a_goal(self):
        original = "Bake for ten minutes at 180 degrees Celsius."
        incomplete = "Bake for ten minutes."
        yes = {"passed": True, "evidence": "The text provides the requested value."}
        no = {"passed": False, "evidence": "No temperature specified."}
        provider = RecordedProvider(
            {"text": original},
            {
                "task_id": "time",
                "dimension": "duration",
                "development": "how long",
                "validation": "set timer",
            },
            yes,
            yes,
            {"abstain": False, "text": incomplete},
            yes,
            yes,
            {"regression": True, "gap": "No oven temperature"},
            {
                "task_id": "heat",
                "dimension": "temperature",
                "development": "preheat",
                "validation": "set oven",
            },
            yes,
            no,
            yes,
            no,
        )
        adapter = TextAdapter(provider, "test")
        goal = "Write baking instructions"
        version = adapter.bootstrap(goal)
        result = calibrate_evaluation(goal, version, adapter)
        self.assertEqual(result.attempts[0].outcome, Outcome.EXTENDED)
        self.assertEqual(len(provider.requests), 13)
        self.assertEqual(len(adapter.verdicts), 8)
        for request in provider.requests:
            if "case" in request:
                self.assertEqual(request.keys(), {"text", "case"})
            else:
                self.assertNotIn("set timer", str(request))
                self.assertNotIn("set oven", str(request))
        designer = provider.requests[8]
        self.assertNotIn(incomplete, str(designer))
        self.assertEqual(designer["gap"], "No oven temperature")

    def test_cli_handles_usage_without_provider_prices(self):
        sdk = Mock()
        answers = [
            {"text": "Hello"},
            {
                "task_id": "t",
                "dimension": "d",
                "development": "public",
                "validation": "private",
            },
            {"evidence": "A greeting", "passed": True},
            {"evidence": "A greeting", "passed": True},
            {"abstain": True, "text": ""},
        ]
        sdk.OpenAI.return_value.chat.completions.create.side_effect = [
            {
                "id": f"receipt-{n}",
                "model": "test",
                "usage": {"prompt_tokens": 1, "completion_tokens": 2},
                "choices": [
                    {
                        "message": {"content": json.dumps(answer)},
                        "finish_reason": "stop",
                    }
                ],
            }
            for n, answer in enumerate(answers)
        ]
        output = StringIO()
        args = [
            "example",
            "Greet the reader",
            "--model",
            "test",
            "--usd-per-million",
            "2",
            "3",
        ]
        with (
            patch.dict(sys.modules, openai=sdk),
            patch.object(sys, "argv", args),
            redirect_stdout(output),
        ):
            main()
        report = json.loads(output.getvalue())
        self.assertEqual(report["calls"], 5)
        self.assertAlmostEqual(report["estimated_usd"], 40e-6)
        self.assertNotIn("private", output.getvalue())

    def test_malformed_verdict_cannot_supply_negative_evidence(self):
        for value in ("false", 0, None):
            with self.subTest(value=value):
                adapter = TextAdapter(
                    RecordedProvider(
                        {"text": "Sample"},
                        {
                            "task_id": "t",
                            "dimension": "x",
                            "development": "a",
                            "validation": "b",
                        },
                        {"evidence": "Explanation", "passed": value},
                    ),
                    "test",
                )
                with self.assertRaisesRegex(ValueError, "invalid passed field"):
                    calibrate_evaluation("goal", adapter.bootstrap("goal"), adapter)
                self.assertFalse(adapter.verdicts)
