"""Exercise real freezing, calibration, selection and rollback with offline model receipts."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from agentpilot.project import author, checks, evolution
from agentpilot.project.calibration import Calibration, Rejected, inputs
from agentpilot.project.models import DispatchError
from agentpilot.project.prepare import digest, prepare
from agentpilot.project.proposals import Proposal, propose
from agentpilot.project.repository import Repository
from test_project_adapter import ADAPTER, GOAL, PROGRAM, receipt, run_fixture

REFERENCE = "def reference(data): return len(set(data))"
GOOD = "def solve(data): return len(set(data))"
WEAK = "def solve(data): return len({v.lower() for v in data})"
FOLDED = WEAK.replace("solve", "reference")
MIXED = (
    ADAPTER.replace('["one", "one"]', '["ONE", "one"]')
    .replace('["b", "a", "b"]', '["private-b", "private-B"]')
    .replace("return len(set(data))", "return len({v.lower() for v in data})")
)


def probe(value, expected):
    return {"dimension": "case sensitivity", "input": value, "expected": expected}


def plan(action, *cases):
    return receipt(
        {
            "action": action,
            "reason": "Inspect the observed gap.",
            "requirement": "unique words",
            "probes": json.dumps(cases),
        }
    )


class EvolutionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.object(author, "invoke", run_fixture))
        self.enterContext(patch.object(checks, "invoke", run_fixture))
        self.enterContext(
            patch("agentpilot.project.prepare.resolve_image", return_value="image")
        )
        self.client = Mock()
        self.provider = self.enterContext(
            patch.object(evolution, "provider", return_value=self.client)
        )

    def context(self, program=PROGRAM, adapter=ADAPTER, mode="both"):
        contract, suite, controls = checks.design("image", GOAL, adapter)
        return Calibration(
            self.client,
            "model",
            self.root,
            "image",
            contract,
            suite,
            controls,
            adapter,
            program,
            mode,
        )

    def seed(self, program=PROGRAM, adapter=ADAPTER):
        code, grading = self.root / "code.py", self.root / "grader.py"
        code.write_text(program)
        grading.write_text(adapter)
        return Path(
            prepare(
                goal=GOAL,
                program=code,
                adapter=grading,
                model="model",
                output=self.root / "seed",
            )["config"]
        )

    def test_generated_only_auto_and_explicit_scopes(self):
        self.assertEqual(evolution.resolve_mode("auto", {}), "fixed")
        self.assertEqual(
            evolution.resolve_mode("auto", {"evaluation_origin": "supplied"}), "fixed"
        )
        self.assertEqual(
            evolution.resolve_mode("auto", {"evaluation_origin": "generated"}), "both"
        )
        self.client.complete.return_value = plan("repair_evaluator")
        with self.assertRaisesRegex(ValueError, "invalid action"):
            propose(
                self.client,
                "model",
                self.root,
                mode="tasks",
                goal=GOAL,
                contract="text",
                source=GOOD,
                development={},
                history=[],
            )

    def test_fixed_has_no_outer_calls_or_writes_to_source(self):
        config = self.seed()
        snapshot = config.parent / "evaluation/snapshot.json"
        before = snapshot.read_bytes()
        with patch.object(evolution, "run_batch", return_value=self.batch()) as run:
            out = evolution.evolve(config=config, output=self.root / "fixed", batches=2)
        self.assertEqual(run.call_count, 2)
        self.assertEqual(
            run.call_args_list[0].kwargs["run_id"],
            run.call_args_list[1].kwargs["run_id"],
        )
        self.assertEqual(out["decisions"], [])
        self.assertEqual(before, snapshot.read_bytes())
        self.provider.assert_not_called()
        with self.assertRaises(FileExistsError):
            evolution.evolve(config=config, output=self.root / "fixed", batches=1)

    def test_existing_grader_can_change_without_changing_a_single_input(self):
        ctx = self.context(GOOD, MIXED, "evaluator")
        self.client.complete.side_effect = [
            receipt({"source": REFERENCE}),
            receipt({"case_0": "accept"}),
            receipt({"source": REFERENCE}),
        ]
        revision = ctx.verify(Proposal("repair_evaluator", "investigate", ()))
        self.assertTrue(revision.evaluator_changed)
        self.assertEqual(revision.changed_answers, 2)
        self.assertEqual(inputs(ctx.suite), inputs(revision.suite))
        self.assertNotEqual(revision.suite.suite_id, ctx.suite.suite_id)
        for call in self.client.complete.call_args_list:
            self.assertNotIn("private", call.args[0].prompt)
            self.assertNotIn(GOOD, call.args[0].prompt)

    def test_grader_cannot_change_if_locked(self):
        ctx = self.context(GOOD, MIXED, "tasks")
        self.client.complete.side_effect = [
            receipt({"case_0": "accept"}),
            receipt({"source": REFERENCE}),
        ]
        with self.assertRaisesRegex(Rejected, "locked"):
            ctx.verify(Proposal("add_tasks", "investigate", (probe(["X", "x"], 2),)))

    def test_conflicting_reference_cannot_overwrite_private_answers(self):
        ctx = self.context(GOOD, MIXED, "evaluator")
        self.client.complete.side_effect = [
            receipt({"source": REFERENCE}),
            receipt({"case_0": "accept"}),
            receipt(
                {
                    "source": "def reference(data): return len({w.lower() if '-' in w else w for w in data})"
                }
            ),
        ]
        with self.assertRaisesRegex(Rejected, "verification"):
            ctx.verify(Proposal("repair_evaluator", "inspect", ()))

    def test_pair_can_reveal_a_program_bug_before_saturation(self):
        ctx = self.context()
        self.client.complete.side_effect = [
            receipt({"case_0": "accept"}),
            receipt({"source": REFERENCE}),
            receipt({"case_0": '["q","q","q"]'}),
        ]
        result = ctx.verify(
            Proposal("add_tasks", "cases", (probe(["x", "x", "x"], 1),))
        )
        self.assertEqual(result.suite.tasks[:-1], ctx.suite.tasks)
        self.assertEqual(result.evidence, "confirmed_program_gap")
        self.assertFalse(result.evaluator_changed)

    def test_real_calibrator_detects_a_regression_in_both_splits(self):
        ctx = self.context(GOOD)
        self.client.complete.side_effect = [
            receipt({"case_0": "accept"}),
            receipt({"source": REFERENCE}),
            receipt({"source": WEAK}),
            receipt({"case_0": '["PROTECTED","protected"]'}),
            receipt({"winner": "B", "reason": "Two distinct spellings."}),
        ]
        result = ctx.verify(
            Proposal("challenge_evaluation", "case", (probe(["a", "A"], 2),))
        )
        self.assertEqual(len(result.suite.tasks), 3)
        self.assertEqual(result.evidence, "confirmed_regression")
        for call in self.client.complete.call_args_list:
            self.assertNotIn("PROTECTED", call.args[0].prompt)
            self.assertNotIn("private", call.args[0].prompt)
        self.assertFalse((self.root / "program").exists())

    def test_a_comparison_that_cannot_detect_the_bug_is_discarded(self):
        ctx = self.context(WEAK)
        self.client.complete.side_effect = [
            receipt({"case_0": "accept"}),
            receipt({"source": REFERENCE}),
            receipt({"case_0": '["red","blue"]'}),
        ]
        with self.assertRaisesRegex(Rejected, "corroborating"):
            ctx.verify(Proposal("refine_tasks", "case", (probe(["a", "A"], 2),)))

    @staticmethod
    def batch(*obs):
        return SimpleNamespace(
            batch=SimpleNamespace(status=SimpleNamespace(value="policy_updated")),
            observations=obs,
        )

    def test_version_change_rescores_archive_and_restarts_only_the_new_scope(self):
        config = self.seed()
        old_run = []
        self.client.complete.side_effect = [
            plan("continue_program_rsi"),
            plan("add_tasks", probe(["a", "A"], 2)),
            receipt({"case_0": "accept"}),
            receipt({"source": REFERENCE}),
            receipt({"case_0": '["X","x"]'}),
            plan("finish"),
        ]

        def inner(cfg, *, run_id, batch_id, rounds):
            old_run.append(run_id)
            if batch_id != "batch-1":
                return self.batch()
            repo, snap, suite = evolution.load_snapshot(cfg)
            child = repo.commit(snap["revision"], WEAK, snap["measured_at"])
            folder = cfg.source_directory / "execution" / "candidate"
            folder.mkdir()
            row = {
                "suite_id": suite.suite_id,
                "child": child,
                "outcome": {"action_id": "candidate", "admission_fate": "admitted"},
                "development": checks.measure("image", WEAK, suite.development),
                "comparison": {child: checks.measure("image", WEAK, suite.validation)},
            }
            (folder / "measurements.json").write_text(json.dumps(row))
            return self.batch(
                SimpleNamespace(
                    action_id="candidate",
                    evidence_tier=SimpleNamespace(value="adaptive_b"),
                    effectiveness=SimpleNamespace(
                        label=SimpleNamespace(value="success")
                    ),
                    evaluation_validity=SimpleNamespace(value="valid"),
                )
            )

        with patch.object(evolution, "run_batch", side_effect=inner):
            report = evolution.evolve(
                config=config,
                output=self.root / "run",
                mode="both",
                batches=3,
                reviews=1,
            )
        self.assertNotEqual(old_run[0], old_run[1])
        self.assertEqual(report["batches"][0]["selected"], digest(WEAK))
        version = report["versions"][0]
        self.assertEqual(set(version["scores"]), {digest(PROGRAM), digest(WEAK)})
        self.assertEqual(version["scores"][digest(WEAK)]["development"], 2)
        self.assertEqual(report["decisions"][-1]["status"], "rejected")
        self.assertTrue(
            all(
                "private" not in call.args[0].prompt
                for call in self.client.complete.call_args_list
            )
        )
        self.assertEqual(
            Repository(config.parent / "program").git("status", "--porcelain"), ""
        )

    def test_rejected_proposal_never_changes_version_or_reveals_private_failure(self):
        config = self.seed(GOOD)
        self.client.complete.side_effect = [
            plan("add_tasks", probe(["x", "X"], 2)),
            receipt({"case_0": "accept"}),
            receipt({"source": REFERENCE}),
            receipt({"source": WEAK}),
            receipt({"case_0": '["private"]'}),
            plan("continue_program_rsi"),
        ]
        with patch.object(evolution, "run_batch", return_value=self.batch()):
            out = evolution.evolve(
                config=config, output=self.root / "test", mode="both", batches=1
            )
        self.assertEqual(out["versions"], [])
        self.assertEqual(out["suite"], out["initial_suite"])
        self.assertNotIn("private", self.client.complete.call_args.args[0].prompt)

    def test_accounting_error_never_dispatches_another_call(self):
        config = self.seed()
        self.client.complete.return_value = receipt(
            {"action": "finish", "reason": "done", "probes": "[]"},
            raw_finish_reason="stop",
        )
        with (
            patch.object(
                evolution, "propose", side_effect=DispatchError("unknown cost")
            ),
            patch.object(evolution, "run_batch") as run,
            self.assertRaises(DispatchError),
        ):
            evolution.evolve(
                config=config, output=self.root / "job", mode="both", batches=1
            )
        run.assert_not_called()

    def test_finish_boundary_and_separate_outer_model(self):
        config = self.seed(GOOD)
        self.client.complete.side_effect = [
            plan("continue_program_rsi"),
            plan("finish"),
        ]
        with patch.object(evolution, "run_batch", return_value=self.batch()) as run:
            out = evolution.evolve(
                config=config,
                output=self.root / "stop",
                mode="both",
                outer_model="review-model",
                batches=4,
                rounds=2,
            )
        self.assertEqual(out["status"], "finished")
        self.assertEqual(out["outer_model"], "review-model")
        self.assertEqual(out["program_model"], "model")
        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args.kwargs["rounds"], 2)
        self.assertEqual(run.call_args.args[0].environment.settings["model"], "model")
        self.assertEqual(self.client.complete.call_args.args[0].model, "review-model")

    def test_fenced_independent_source_and_copied_public_pair(self):
        ctx = self.context(WEAK)
        self.client.complete.side_effect = [
            receipt({"case_0": "accept"}),
            receipt({"source": "```python\n" + GOOD + "\n```"}),
            receipt({"case_0": '["A","a"]'}),
            receipt({"case_0": '["X","x"]'}),
        ]
        result = ctx.verify(Proposal("add_tasks", "case", (probe(["A", "a"], 2),)))
        self.assertEqual(result.evidence, "confirmed_program_gap")
        self.assertIn('["X","x"]', result.suite.tasks[-1].validation)

    def test_reject_changed_labels_if_confirmation_disagrees(self):
        ctx = self.context(GOOD, MIXED)
        self.client.complete.side_effect = [
            receipt({"source": REFERENCE}),
            receipt({"case_0": "accept"}),
            receipt({"source": FOLDED}),
            receipt({"source": FOLDED}),
        ]
        with self.assertRaisesRegex(Rejected, "confirmation"):
            ctx.verify(Proposal("repair_evaluator", "investigate", ()))

    def test_adjudication_gets_only_public_unlabeled_inputs(self):
        ctx = self.context(GOOD, MIXED)
        self.client.complete.side_effect = [
            receipt({"source": REFERENCE}),
            receipt({"case_0": "accept"}),
            receipt({"source": FOLDED}),
            receipt({"source": REFERENCE}),
        ]
        revision = ctx.verify(
            Proposal("repair_evaluator", "do not share", (), "unique words")
        )
        self.assertEqual(revision.changed_answers, 2)
        last = json.loads(self.client.complete.call_args.args[0].prompt)
        self.assertEqual(
            set(last), {"goal", "contract", "highlighted_clause", "unlabeled_inputs"}
        )
        self.assertEqual(last["unlabeled_inputs"], [["ONE", "one"]])
        self.assertEqual(last["highlighted_clause"], "unique words")

    def test_quote_must_be_in_the_original_goal(self):
        self.client.complete.return_value = receipt(
            {
                "action": "repair_evaluator",
                "requirement": "invent a new criterion",
                "probes": "[]",
                "reason": "Check these targets.",
            }
        )
        draft = propose(
            self.client,
            "model",
            self.root,
            mode="both",
            goal=GOAL,
            contract="json",
            source=GOOD,
            development={},
            history=[],
        )
        self.assertEqual(draft.requirement, "")

    def test_different_environment_not_loaded_by_research(self):
        config = self.seed()
        config.write_text(
            config.read_text().replace(
                "agentpilot.project.environment:create_dependencies",
                "other.adapter:make",
            )
        )
        with (
            patch.object(evolution, "run_batch") as run,
            self.assertRaisesRegex(ValueError, "prepared Python"),
        ):
            evolution.evolve(config=config, output=self.root / "other", batches=2)
        run.assert_not_called()
        self.provider.assert_not_called()
        self.assertFalse((self.root / "other").exists())

    def test_evaluation_cannot_earn_admission_or_publish_rejected_code(self):
        config = self.seed()

        def attempt(cfg, **kwargs):
            repo, snap, suite = evolution.load_snapshot(cfg)
            child = repo.commit(snap["revision"], GOOD, snap["measured_at"])
            folder = cfg.source_directory / "execution" / "candidate"
            folder.mkdir()
            data = {
                "suite_id": suite.suite_id,
                "child": child,
                "outcome": {"action_id": "candidate", "admission_fate": "rejected"},
                "development": checks.measure("image", GOOD, suite.development),
                "comparison": {child: checks.measure("image", GOOD, suite.validation)},
            }
            (folder / "measurements.json").write_text(json.dumps(data))
            return self.batch(
                SimpleNamespace(
                    action_id="candidate",
                    evidence_tier=SimpleNamespace(value="adaptive_b"),
                    effectiveness=SimpleNamespace(
                        label=SimpleNamespace(value="failure")
                    ),
                    evaluation_validity=SimpleNamespace(value="valid"),
                )
            )

        with patch.object(evolution, "run_batch", side_effect=attempt):
            out = evolution.evolve(config=config, output=self.root / "fixed", batches=1)
        self.assertEqual(out["initial"], out["selected"])
        self.assertEqual(Path(out["program"]).read_text(), PROGRAM)
        self.assertNotIn(digest(GOOD), out["scores"])
