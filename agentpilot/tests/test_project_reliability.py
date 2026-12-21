"""Guard exploratory feedback and terminal publication without a model or Docker."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from agentpilot.domain import (
    EvaluationValidity,
    EvidenceTier,
    ImplementationAdherence,
    OutcomeAttribution,
    PairedOutcome,
    WorkerExecutionStatus,
    canonical_json,
    utc_now,
)
from agentpilot.evaluation import EffectivenessRule, classify_effectiveness
from agentpilot.project import author, checks, confirmation, environment
from agentpilot.project.models import DispatchError
from agentpilot.project.prepare import digest
from agentpilot.project.reliability import screen_feedback, sign_probability
from agentpilot.project.sandbox import ExecutionFailure
from test_project_adapter import (
    ADAPTER,
    COMPATIBLE,
    CONTRACT,
    GOAL,
    PROGRAM,
    receipt,
    run_fixture,
)

GOOD = "def solve(data): return len(set(data))"
REFERENCE = "def reference(data): return len(set(data))"


class IsolationTests(unittest.TestCase):
    def test_non_project_factory_never_enters_the_project_batch(self):
        config = SimpleNamespace(environment=SimpleNamespace(factory="other:factory"))
        with patch.object(environment, "create_dependencies") as create:
            with self.assertRaisesRegex(ValueError, "prepared Python"):
                environment.run_batch(config, run_id="r", batch_id="b", rounds=1)
            create.assert_not_called()

    def test_host_and_core_do_not_import_project_or_arena_on_startup(self):
        import subprocess
        import sys

        code = """
import sys
class Block:
    def find_spec(self, name, *args):
        if name.split('.')[0] in ('agentpilot_arena', 'rsi_arena') or name == 'agentpilot.project':
            raise ImportError(name)
sys.meta_path.insert(0, Block())
from agentpilot.app.cli import main
assert main(['doctor']) == 0
assert 'agentpilot.project' not in sys.modules
"""
        subprocess.run([sys.executable, "-c", code], capture_output=True, check=True)


class FeedbackTests(unittest.TestCase):
    def feedback(self, deltas, *, dimension=str, constraints=True):
        mean = sum(deltas) / len(deltas)
        lower = mean - 0.2
        outcome = PairedOutcome(
            outcome_id="outcome",
            action_id="action",
            evidence_tier=EvidenceTier.ADAPTIVE_B,
            evaluation_plan_record_id="plan",
            validity=EvaluationValidity.VALID,
            attribution=OutcomeAttribution.ATTRIBUTABLE,
            signed_effectiveness_statistic=lower,
            constraints_pass=constraints,
            completed_at=utc_now(),
            primary_delta_mean=mean,
            primary_delta_lower=lower,
            admission_fate="admitted" if lower >= 0 and constraints else "rejected",
        )
        parent = {
            i: {"dimension": dimension(i), "passed": d < 0}
            for i, d in enumerate(deltas)
        }
        child = {i: {"passed": d > 0} for i, d in enumerate(deltas)}
        result = screen_feedback(outcome, parent, child)
        self.assertEqual(outcome.primary_delta_lower, result.primary_delta_lower)
        self.assertEqual(outcome.primary_delta_mean, result.primary_delta_mean)
        self.assertEqual(outcome.admission_fate, result.admission_fate)
        worker = SimpleNamespace(
            action_id="action",
            status=WorkerExecutionStatus.COMPLETED,
            adherence=ImplementationAdherence.FOLLOWED,
        )
        observation = classify_effectiveness(
            worker, result, EffectivenessRule(0, "lower_bound")
        )
        return observation.label.value, result

    def test_exploration_and_directional_learning_are_separate(self):
        for changes in ([0] * 8, [1] + [0] * 6, [1] * 5, [-1] * 5, [1, -1] * 10):
            with self.subTest(changes=changes):
                label, result = self.feedback(changes)
                self.assertEqual(label, "skip")
                self.assertIsNone(result.signed_effectiveness_statistic)
                self.assertFalse(result.estimator_identity["feedback"]["resolved"])
        self.assertEqual(self.feedback([1] * 6)[0], "success")
        self.assertEqual(self.feedback([-1] * 6)[0], "failure")
        self.assertEqual(self.feedback([1] * 6, constraints=False)[0], "failure")

    def test_family_repetition_and_disagreement_cannot_multiply_evidence(self):
        label, result = self.feedback(
            [1] * 20, dimension=lambda i: " One  RULE" if i % 2 else "one rule "
        )
        self.assertEqual(label, "skip")
        self.assertEqual(result.estimator_identity["feedback"]["families"], 1)
        label, _ = self.feedback(
            [1] * 12 + [-1] * 20, dimension=lambda i: str(min(i, 12))
        )
        self.assertEqual(label, "skip")

    def test_exact_tails(self):
        self.assertEqual(sign_probability(0, 0), 1)
        self.assertEqual(sign_probability(5, 0), 1 / 32)
        self.assertEqual(sign_probability(5, 0, two_sided=True), 1 / 16)
        self.assertEqual(sign_probability(0, 5, two_sided=True), 1 / 16)
        self.assertEqual(sign_probability(7, 1), 9 / 256)
        self.assertEqual(sign_probability(5, 5, two_sided=True), 1)


class ConfirmationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.object(checks, "invoke", run_fixture))
        contract, suite, controls = checks.design("image", GOAL, ADAPTER)
        self.project = SimpleNamespace(
            snapshot={"image": "image", "contract": contract, "controls": controls},
            binding=ADAPTER,
            suite=suite,
        )
        self.client = Mock()

    def compare(
        self,
        a,
        b,
        *,
        initial=PROGRAM,
        candidate=GOOD,
        oracle=REFERENCE,
        reconstruction=None,
        assessment=None,
        invariant="",
        exposed=(),
        supplement="",
    ):
        primary = iter(
            [
                receipt(COMPATIBLE),
                receipt({"source": "def generate(seed): return " + a}),
                receipt({"source": "def generate(seed): return " + b}),
                receipt({"source": oracle}),
                receipt({"source": reconstruction or oracle}),
            ]
        )

        def complete(request):
            data = json.loads(request.prompt)
            if "public_differences" in data:
                return receipt({"source": supplement})
            if "cases" in data:
                if "invariant" in request.response_schema["properties"]:
                    return receipt({
                        "requirement": "unique words",
                        "finding": "Count the distinct input words.",
                        "invariant": invariant,
                    })
                if isinstance(assessment, Exception):
                    raise assessment
                return receipt({
                    "witness": '["z","z"]',
                    "requirement": "unique words",
                    "finding": "The repeated word contributes exactly once.",
                    "verified_output": "1",
                    **assessment,
                })
            return next(primary)

        self.client.complete.side_effect = complete
        return confirmation.confirm(
            self.client,
            "model",
            self.root / "confirmation",
            self.project,
            initial,
            candidate,
            set(exposed),
        )

    def test_comparison_repeats_are_stability_checks_only_in_open_projects(self):
        runner = SimpleNamespace(
            suite=self.project.suite, snapshot=self.project.snapshot
        )
        unstable = "seen = 0\ndef solve(data):\n    global seen\n    seen += 1\n    return seen"
        with patch.object(environment, "measure", wraps=checks.measure) as measure:
            environment.Runner._comparison(runner, unstable)
            self.assertEqual(measure.call_count, 1)
            runner.snapshot["screen_feedback"] = True
            stable = environment.Runner._comparison(runner, GOOD)
            self.assertEqual(len(stable), len(self.project.suite.validation))
            self.assertEqual(measure.call_count, 3)
            with self.assertRaisesRegex(ExecutionFailure, "unstable"):
                environment.Runner._comparison(runner, unstable)

    def test_only_proven_input_violations_can_be_excluded(self):
        spec = {
            **COMPATIBLE,
            "input_check": (
                "def violation(data):\n"
                "    if not data: raise ValueError('unknown')\n"
                "    return 'a list' if data == ['exclude'] else 'invented assumption'"
            ),
        }
        issues = list(
            author.input_issues("image", spec, GOAL, [["exclude"], ["ok"]], strict=True)
        )
        self.assertIn("a list", issues[0])
        self.assertIsNone(issues[1])
        with self.assertRaisesRegex(ValueError, "could not evaluate"):
            list(author.input_issues("image", spec, GOAL, [[]], strict=True))

    def test_only_fresh_deduplicated_inputs_can_supply_independent_support(self):
        result = self.compare(
            "['one','one']",
            "['pilot' if seed < 16 else 'q'] * 2",
        )
        self.assertEqual(result["reason"], "insufficient_fresh_cases")
        self.assertEqual(result["sizes"], {"ordinary": 0, "stress": 1})
        self.assertEqual(self.client.complete.call_count, 3)

    def test_control_comparison_and_trial_reuse_is_excluded(self):
        for i, value in enumerate((["x", "x"], ["private"], ["trial", "trial"])):
            with self.subTest(value=value):
                self.root = self.root / str(i)
                self.root.mkdir()
                result = self.compare(
                    "['pilot'] * 2 if seed < 16 else " + repr(value),
                    "['z'] * 2",
                    exposed=[canonical_json(["trial", "trial"])],
                )
                self.assertEqual(result["sizes"]["ordinary"], 0)
                self.assertEqual(result["outcome"], "held")

    def test_uninformative_pilot_can_only_add_a_blind_workload(self):
        result = self.compare(
            "['u'+str(seed)]",
            "['v'+str(seed)] * 2",
            supplement="def generate(seed): return ['extra'+str(seed)] * 3",
        )
        self.assertEqual(result["outcome"], "confirmed")
        self.assertEqual(result["supplemented"], ["ordinary"])
        self.assertEqual(
            result["sizes"],
            {"ordinary": confirmation.DRAWS * 2, "stress": confirmation.DRAWS},
        )
        self.assertEqual(result["gains"]["ordinary"], confirmation.DRAWS)
        prompts = [
            json.loads(c.args[0].prompt) for c in self.client.complete.call_args_list
        ]
        (contrast,) = [p for p in prompts if "public_differences" in p]
        self.assertEqual(
            contrast,
            {
                "goal": GOAL,
                "contract": CONTRACT,
                "public_differences": [["one", "one"]],
            },
        )

    def test_tied_programs_can_use_public_trials_but_never_hidden_contrasts(self):
        trial = ["rare", "rare"]
        result = self.compare(
            "['u'+str(seed)]",
            "['v'+str(seed)] * 2",
            initial="def solve(data): return len(set(data)) if 'one' in data else len(data)",
            exposed=map(canonical_json, [trial, ["x", "x"], ["b", "a", "b"]]),
            supplement="def generate(seed): return ['extra'+str(seed)] * 3",
        )
        self.assertEqual(result["outcome"], "confirmed")
        prompts = [json.loads(call.args[0].prompt) for call in self.client.complete.call_args_list]
        self.assertEqual([p["public_differences"] for p in prompts if "public_differences" in p], [[trial]])
        self.assertEqual(set(prompts[-1]), {"goal", "unlabeled_inputs", "input_type", "output_type"})

    def test_oracle_can_repair_a_crash_only_on_excluded_pilots(self):
        broken = "def reference(data): return 1/0 if data and data[0][0]=='p' else len(set(data))"
        self.client.complete.side_effect = [
            receipt(COMPATIBLE),
            receipt({"source": "def generate(seed): return ['pilot' if seed < 16 else str(seed)] * 2"}),
            receipt({"source": "def generate(seed): return ['v'+str(seed)] * 3"}),
            receipt({"source": broken}),
            receipt({"source": REFERENCE}),
        ]
        result = confirmation.confirm(
            self.client, "model", self.root / "preflight", self.project, PROGRAM, GOOD, set()
        )
        self.assertEqual(result["outcome"], "confirmed")
        repair = json.loads(self.client.complete.call_args.args[0].prompt)
        self.assertIn("interface check", repair["preparation_error"])
        self.assertNotIn("pilot", str(repair))
        self.assertNotIn("private", str(repair))
        self.assertEqual(result["fresh"], 2 * confirmation.DRAWS)

    def test_dead_input_checker_can_be_repaired_before_sampling(self):
        self.client.complete.side_effect = [
            receipt({
                **COMPATIBLE, "preconditions": "words",
                "input_check": "def violation(x):\n    if x: return None\n    return",
            }),
            receipt({
                "preconditions": "words",
                "input_check": (
                    "def violation(x): return 'words' if any(type(t)!=str for t in x) else None"
                ),
            }),
        ]
        spec = confirmation._domain(self.client, "model", self.root, GOAL)
        self.assertEqual(json.loads(self.client.complete.call_args.args[0].prompt), {"goal": GOAL})
        good, bad = author.input_issues("image", spec, GOAL, [["one"], [1]], strict=True)
        self.assertIsNone(good)
        self.assertIn("words", bad)

    def test_repeated_dead_checker_cannot_supply_out_of_domain_gains(self):
        self.client.complete.side_effect = [
            receipt({**COMPATIBLE, "preconditions": "words"}),
            receipt({"preconditions": "words", "input_check": "def violation(x): return None"}),
        ]
        result = confirmation.confirm(
            self.client, "model", self.root / "broken", self.project, PROGRAM, GOOD, set()
        )
        self.assertEqual(result["reason"], "invalid_input_check")
        self.assertEqual(result["outcome"], "held")
        self.assertEqual(self.client.complete.call_count, 2)

    def test_preflight_reports_a_cited_constraint_for_a_broken_sampler(self):
        self.client.complete.side_effect = [
            receipt({**COMPATIBLE, "input_check": (
                "def violation(x): return 'unique words' if x and not isinstance(x[0], str) else None"
            )}),
            receipt({"source": "def generate(seed): return [42] if seed%2 else ['fallback']"}),
            receipt({"source": "def generate(seed): return ['u'+str(seed)] * 2"}),
            receipt({"source": "def generate(seed): return ['v'+str(seed)] * 3"}),
            receipt({"source": REFERENCE}),
        ]
        result = confirmation.confirm(
            self.client, "model", self.root / "repair", self.project, PROGRAM, GOOD, set()
        )
        self.assertEqual(result["outcome"], "confirmed")
        self.assertEqual(result["fresh"], 2 * confirmation.DRAWS)
        repair = json.loads(self.client.complete.call_args_list[2].args[0].prompt)
        self.assertIn("unique words", repair["preparation_error"])
        self.assertNotIn("fallback", repair["preparation_error"])
        self.assertNotIn("private", str(repair))

    def test_blocked_execution_checks_every_item_and_rejects_instability(self):
        values = list(range(2 * confirmation.BLOCK + 1))
        with patch.object(confirmation, "answers", wraps=checks.answers) as calls:
            rows = confirmation._stable("image", "def solve(x): return x", "solve", values)
            self.assertEqual([r["answer"] for r in rows], values)
            self.assertEqual(calls.call_count, 6)
            self.assertTrue(all(len(c.args[-1]) <= confirmation.BLOCK for c in calls.call_args_list))
        bad = "i=0\ndef solve(x):\n    global i\n    i+=1\n    return i"
        with self.assertRaisesRegex(ValueError, "unstable_solve"):
            confirmation._stable("image", bad, "solve", values)

    def test_pilot_repeats_do_not_count_and_invalid_generations_consume_draws(self):
        result = self.compare(
            "['unchanged'] * 2", "['pilot'] * 2 if seed < 16 else 1 / 0"
        )
        self.assertEqual(
            result["invalid_inputs"], {"ordinary": 0, "stress": confirmation.DRAWS}
        )
        self.assertEqual(result["sizes"], {"ordinary": 0, "stress": 0})
        self.assertEqual(result["reason"], "insufficient_fresh_cases")
        self.assertEqual(result["outcome"], "held")

    def test_a_small_gain_and_a_gain_on_one_workload_are_unconfirmed(self):
        result = self.compare(
            "['pilot' if seed < 16 else 'a'] * 2",
            "['pilot' if seed < 16 else 'b'] * 2",
        )
        self.assertEqual(result["p"], 0.25)
        self.assertEqual(result["reason"], "insufficient_support")
        self.root = self.root / "second"
        self.root.mkdir()
        result = self.compare("['n'+str(seed)] * 2", "['x'+str(seed)]")
        self.assertLess(result["p"], 0.05)
        self.assertEqual(result["reason"], "insufficient_support")

    def test_a_regression_blocks_even_a_large_gain(self):
        code = "def solve(data): return 0 if data == ['exception'] else len(set(data))"
        result = self.compare(
            "['n'+str(seed)] * 2",
            "['pilot'] * 2 if seed < 16 else ['exception']",
            candidate=code,
        )
        self.assertLess(result["p"], 0.05)
        self.assertEqual(result["regressions"], 1)
        self.assertEqual(result["reason"], "observed_regression")

    def test_reversed_execution_detects_order_dependence(self):
        source = "seen = 0\ndef solve(data):\n    global seen\n    seen += 1\n    return seen"
        result = self.compare(
            "['x'+str(seed)] * 2", "['y'+str(seed)] * 2", candidate=source
        )
        self.assertEqual(result["reason"], "unreliable_execution")
        self.assertEqual(result["outcome"], "held")

    def test_unrelated_oracle_conflict_cannot_supply_credit(self):
        oracle = "def reference(data): return 42 if 'z' in data else len(set(data))"
        result = self.compare(
            "['z',str(seed)] * 2", "['y'+str(seed)] * 2", oracle=oracle
        )
        self.assertEqual(result["conflicts"], confirmation.DRAWS)
        self.assertEqual(result["reason"], "insufficient_support")

    def test_only_blind_evidence_can_replace_a_faulty_independent_reference(self):
        mistaken = "def reference(data): return len(data) if 'z' in data else len(set(data))"
        result = self.compare(
            "(['private'] if seed == 0 else ['x','x'] if seed == 1 else "
            "['z'] * 2 if seed < 16 else ['z',str(seed)] * 2)",
            "['y'+str(seed)] * 2",
            oracle=mistaken,
            reconstruction=REFERENCE,
            assessment={},
        )
        self.assertEqual(result["outcome"], "confirmed")
        info = result["reference"]
        self.assertEqual(info["status"], "replaced")
        self.assertEqual(info["conflicts"], 1)
        self.assertEqual(info["frozen"], digest(REFERENCE))
        folder = self.root / "confirmation"
        self.assertEqual(json.loads((folder / "reference.json").read_text()), info)
        blind, review = [json.loads(c.args[0].prompt) for c in self.client.complete.call_args_list[-2:]]
        self.assertEqual(blind, {
            "goal": GOAL, "input_type": "array", "output_type": "any",
            "unlabeled_inputs": [["z", "z"]],
        })
        self.assertEqual(set(review), {"goal", "sources", "cases"})
        self.assertEqual(set(review["sources"]), {mistaken, REFERENCE})
        self.assertEqual(review["cases"], [["z", "z"]])
        for secret in (PROGRAM, GOOD, "private", ADAPTER, CONTRACT):
            self.assertNotIn(secret, str(review))
        cases = json.loads((folder / "cases.json").read_text())
        self.assertEqual(cases["oracle"], cases["expected"])

    def test_cannot_choose_an_echo_of_the_grader_without_a_verified_witness(self):
        self.project.binding = ADAPTER.replace(
            "return len(set(data))", "return len(data) if 'z' in data else len(set(data))"
        )
        echo = "def reference(data): return len(data) if 'z' in data else len(set(data))"
        for index, response in enumerate((
            {}, {"verified_output": ""}, {"verified_output": "3"}, {"verified_output": "true"},
            {"verified_output": "2", "requirement": "invented"},
            {"verified_output": "2", "witness": "not supplied"},
        )):
            with self.subTest(response=response):
                self.root = self.root / str(index)
                self.root.mkdir()
                result = self.compare(
                    "['z'] * 2 if seed < 16 else ['z',str(seed)] * 2",
                    "['y'+str(seed)] * 2",
                    initial=GOOD,
                    candidate=PROGRAM,
                    reconstruction=echo,
                    assessment=response,
                )
                audit = result["reference"]
                self.assertEqual(audit["status"], "unresolved" if response else "retained")
                self.assertEqual(audit["frozen"], digest(REFERENCE))
                self.assertEqual(result["reason"], "oracle_conflict")

    def test_invalid_reconstruction_gets_no_retries_or_control_hints(self):
        result = self.compare(
            "['z',str(seed)] * 2", "['y'+str(seed)] * 2",
            oracle="def reference(data): return 42 if 'z' in data else len(set(data))",
            reconstruction="def reference(data): return 42",
        )
        self.assertEqual(result["reference"]["status"], "invalid_reconstruction")
        self.assertEqual(self.client.complete.call_count, 5)
        self.assertEqual(result["reason"], "insufficient_support")

    def test_inconclusive_prediction_can_use_an_independent_executable_check(self):
        result = self.compare(
            "['z',str(seed)] * 2", "['y'+str(seed)] * 2",
            oracle="def reference(data): return 42 if 'z' in data else len(set(data))",
            reconstruction=REFERENCE,
            assessment={"witness": '["same"]'},
            invariant=(
                "def violation(pair):\n"
                "    if pair[1] > len(pair[0]): return 'more words than inputs'"
            ),
        )
        audit = result["reference"]
        self.assertEqual(result["outcome"], "confirmed")
        self.assertEqual(audit["status"], "replaced")
        self.assertEqual(len(audit["violations"]), 16)
        prompt, check = [c.args[0] for c in self.client.complete.call_args_list[-2:]]
        self.assertEqual(prompt.prompt, check.prompt)
        self.assertNotIn("same", check.prompt)
        self.assertNotIn("private", check.prompt)

    def test_invariant_cannot_change_reference_by_role_or_rejecting_both(self):
        for i, invariant in enumerate((
            "def violation(pair): return 'reject all'",
            (
                "seen = 0\ndef violation(pair):\n    global seen\n    seen += 1\n"
                "    if seen % 2: return 'position'"
            ),
            "def violation(pair): raise ValueError('no evidence')",
        )):
            with self.subTest(invariant=invariant):
                self.root = self.root / str(i)
                self.root.mkdir()
                result = self.compare(
                    "['z',str(seed)] * 2", "['y'+str(seed)] * 2",
                    oracle="def reference(data): return 42 if 'z' in data else len(set(data))",
                    reconstruction=REFERENCE,
                    assessment={"verified_output": "7"},
                    invariant=invariant,
                )
                self.assertEqual(result["reference"]["status"], "unresolved")
                self.assertEqual(result["outcome"], "held")

    def test_reconstruction_cannot_trade_a_known_disagreement_for_a_new_one(self):
        result = self.compare(
            "['z',str(seed)] * 2", "['y',str(seed)] * 2",
            oracle="def reference(data): return 42 if 'z' in data else len(set(data))",
            reconstruction="def reference(data): return 42 if 'y' in data else len(set(data))",
        )
        self.assertEqual(result["reference"]["status"], "new_conflict")
        self.assertEqual(self.client.complete.call_count, 5)
        self.assertEqual(result["outcome"], "held")

    def test_even_a_rejected_witness_is_excluded_from_formal_credit(self):
        result = self.compare(
            "['z',str(seed)] * 2",
            "['pilot'] if seed < 16 else ['coincidence'] * 2",
            oracle="def reference(data): return 42 if 'z' in data else len(set(data))",
            reconstruction=REFERENCE,
            assessment={"witness": '["coincidence","coincidence"]'},
        )
        self.assertEqual(result["reference"]["status"], "unresolved")
        self.assertEqual(result["sizes"]["stress"], 0)
        self.assertEqual(result["reason"], "insufficient_fresh_cases")
        self.assertFalse((self.root / "confirmation" / "cases.json").exists())

    def test_only_protected_or_exposed_disagreements_never_trigger_investigation(self):
        result = self.compare(
            "['b','a','b'] if seed < 16 else ['a'+str(seed)] * 2",
            "['trial'] * 2 if seed < 16 else ['b'+str(seed)] * 2",
            exposed=[canonical_json(["trial", "trial"])],
            oracle=(
                "def reference(data): "
                "return 42 if data in (['b','a','b'], ['trial','trial']) else len(set(data))"
            ),
        )
        self.assertEqual(result["reference"]["pilots"], 0)
        self.assertEqual(result["reference"]["status"], "unchallenged")
        self.assertEqual(self.client.complete.call_count, 4)
        self.assertEqual(result["outcome"], "confirmed")

    def test_formal_conflict_never_reopens_reference_selection(self):
        result = self.compare(
            "['a' if seed < 16 else 'z',str(seed)] * 2", "['y'+str(seed)] * 2",
            oracle="def reference(data): return len(data) if 'z' in data else len(set(data))",
        )
        self.assertEqual(result["reason"], "oracle_conflict")
        self.assertEqual(result["reference"]["status"], "unchallenged")
        self.assertEqual(self.client.complete.call_count, 4)

    def test_uncertain_assessment_charge_stops_before_scoring(self):
        with self.assertRaises(DispatchError):
            self.compare(
                "['z',str(seed)] * 2", "['y'+str(seed)] * 2",
                oracle="def reference(data): return 42 if 'z' in data else len(set(data))",
                reconstruction=REFERENCE, assessment=DispatchError("pending"),
            )
        self.assertFalse((self.root / "confirmation" / "cases.json").exists())

    def test_single_frozen_comparison_exposes_no_candidate_or_private_example(self):
        result = self.compare("['u'+str(seed)] * 2", "['v'+str(seed)] * 2")
        self.assertEqual(result["outcome"], "confirmed")
        path = self.root / "confirmation"
        plan = json.loads((path / "plan.json").read_text())
        self.assertEqual(result["plan"], digest(canonical_json(plan)))
        self.assertEqual(plan["initial"], digest(PROGRAM))
        self.assertEqual(plan["candidate"], digest(GOOD))
        prompts = [call.args[0].prompt for call in self.client.complete.call_args_list]
        first = json.loads((path / "cases.json").read_text())["groups"]["ordinary"][0]
        for secret in (
            "private",
            digest(GOOD),
            PROGRAM,
            GOOD,
            first[0],
            str(plan["seed"]),
        ):
            self.assertNotIn(secret, str(prompts))
        with self.assertRaises(FileExistsError):
            self.compare("[]", "[]")
        self.assertEqual(len(prompts), 4)

    def test_preflight_errors_do_not_leak_private_details_or_retry_ambiguous_calls(
        self,
    ):
        self.client.complete.side_effect = [
            receipt(COMPATIBLE),
            receipt({"source": "def generate(seed): raise ValueError('sensitive')"}),
            DispatchError("pending"),
        ]
        with self.assertRaises(DispatchError):
            confirmation.confirm(
                self.client,
                "model",
                self.root / "blocked",
                self.project,
                PROGRAM,
                GOOD,
                set(),
            )
        request = json.loads(self.client.complete.call_args.args[0].prompt)
        self.assertNotIn("sensitive", request["preparation_error"])
        self.assertEqual(self.client.complete.call_count, 3)


class PreparationTests(unittest.TestCase):
    def test_string_controls_do_not_decode_twice_and_can_detect_stale_answers(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(checks, "invoke", run_fixture),
        ):
            client = Mock()
            client.complete.return_value = receipt(
                {
                    "correct_0": "null",
                    "wrong_0": "null",
                    "correct_1": "123",
                    "wrong_1": "123",
                }
            )
            _, controls = author.independent_controls(
                "image",
                "Return the input",
                "def reference(data): return data",
                "text",
                [["one", "null"], ["two", "123"]],
                [{"answer": "null"}, {"answer": "123"}],
                Path(tmp),
                "model",
                client,
            )
            self.assertEqual(
                controls, [["null", "null", "123"], ["123", "123", "null"]]
            )
            self.assertEqual(
                len(
                    json.loads(client.complete.call_args.args[0].prompt)["text_fields"]
                ),
                4,
            )
