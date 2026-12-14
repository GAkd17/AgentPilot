"""Offline contracts for counterexample-driven evaluation calibration."""

import unittest
from dataclasses import replace
from unittest.mock import Mock, call

from agentpilot.evaluation.open_ended import (
    Case,
    Outcome,
    Suite,
    Task,
    calibrate_evaluation,
)

GOAL = "Help readers understand a chart"
BASE = Task("plot", "values", "plot March", "plot June")
EXTRA = Task("unit", "labels", "read kilograms", "read metres")
PUBLIC = (Case(BASE.task_id, BASE.dimension, BASE.development),)
GAP = "Readers cannot tell which unit the chart uses."


class CalibrationTests(unittest.TestCase):
    def setUp(self):
        self.original = Suite(GOAL, (BASE,))
        self.adapter = Mock(spec=["design", "challenge", "review", "evaluate"])
        self.adapter.design.side_effect = [(BASE,), (EXTRA,)]
        self.adapter.challenge.return_value = "missing-units"
        self.adapter.review.return_value = GAP
        self.grade = lambda version, case: version == "good" or case.task_id == "plot"
        self.adapter.evaluate.side_effect = lambda version, cases: {
            case.task_id: self.grade(version, case) for case in cases
        }

    def calibrate(self, **kwargs):
        return calibrate_evaluation(GOAL, "good", self.adapter, **kwargs)

    def test_goal_only_and_private_validation(self):
        result = self.calibrate()
        self.assertTrue(result.saturated)
        self.assertEqual(result.suite.tasks, (BASE, EXTRA))
        self.assertNotEqual(result.suite.suite_id, self.original.suite_id)
        self.assertEqual(result.attempts[0].outcome, Outcome.EXTENDED)
        self.assertEqual(result.attempts[0].added, ("unit",))
        self.adapter.challenge.assert_called_once_with(GOAL, "good", PUBLIC)
        self.adapter.review.assert_called_once_with(GOAL, "good", "missing-units")
        self.assertEqual(
            self.adapter.design.call_args_list,
            [call(GOAL, (), None), call(GOAL, PUBLIC, GAP)],
        )
        for version in ("good", "missing-units"):
            for side in ("development", "validation"):
                cases = tuple(
                    Case(t.task_id, t.dimension, getattr(t, side))
                    for t in (BASE, EXTRA)
                )
                self.adapter.evaluate.assert_any_call(version, cases)

    def test_suite_identity_commits_to_goal_and_both_splits(self):
        identity = self.original.suite_id
        self.assertEqual(identity, Suite(GOAL, (replace(BASE),)).suite_id)
        self.assertNotEqual(identity, Suite("Another goal", (BASE,)).suite_id)
        for field in ("dimension", "development", "validation"):
            changed = replace(BASE, **{field: "updated"})
            self.assertNotEqual(identity, Suite(GOAL, (changed,)).suite_id)

    def test_one_failing_split_prevents_challenge(self):
        for spec in (BASE.development, BASE.validation):
            with self.subTest(spec=spec):
                self.grade = lambda version, case, spec=spec: case.specification != spec
                result = self.calibrate(suite=self.original)
                self.assertFalse(result.saturated)
                self.assertEqual(result.attempts, ())
        self.adapter.challenge.assert_not_called()
        self.adapter.design.assert_not_called()

    def test_updated_suite_reaches_followup_challenges_and_duplicates_cost_budget(self):
        self.adapter.challenge.side_effect = ["good", "variant", "variant"]
        result = self.calibrate(max_challenges=3)
        self.assertEqual(
            [a.outcome for a in result.attempts],
            [Outcome.DUPLICATE, Outcome.EXTENDED, Outcome.DUPLICATE],
        )
        self.adapter.challenge.assert_called_with(
            GOAL, "good", result.suite.development
        )
        self.adapter.review.assert_called_once()

    def test_existing_evaluation_already_detects_regression(self):
        self.grade = lambda v, c: v == "good"
        self.adapter.challenge.side_effect = ["first", "second", "over budget"]
        result = self.calibrate(suite=self.original, max_challenges=2)
        self.assertEqual(result.suite, self.original)
        self.assertEqual(self.adapter.challenge.call_count, 2)
        self.assertEqual([a.outcome for a in result.attempts], [Outcome.COVERED] * 2)
        self.adapter.review.assert_not_called()
        self.adapter.design.assert_not_called()

    def test_one_sided_coverage_does_not_suppress_a_new_check(self):
        self.grade = lambda v, c: v == "good" or c.specification == BASE.development
        self.assertEqual(self.calibrate().attempts[0].outcome, Outcome.EXTENDED)

    def test_equivalent_positive_must_pass_both_sides(self):
        self.grade = lambda v, c: (
            v == "good"
            or c.task_id == "plot"
            or (v == "equivalent" and c.specification == EXTRA.development)
        )
        result = self.calibrate(positive_controls=("equivalent",))
        self.assertTrue(result.saturated)
        self.assertTrue(result.has_unresolved_gaps)
        self.assertEqual(result.suite, self.original)

    def test_invalid_control_cannot_supply_a_new_oracle(self):
        with self.assertRaisesRegex(ValueError, "positive control failed"):
            self.grade = lambda v, c: v == "good"
            self.calibrate(positive_controls=("weak",))
        self.adapter.challenge.assert_not_called()

    def test_only_development_can_trigger_a_revision(self):
        invalid = Task("bad", "layout", "wrong development", "private validation")
        self.grade = lambda v, c: (
            c.task_id == "plot" or (v == "good" and c.task_id == "unit")
        )
        self.adapter.design.side_effect = [(invalid,), (EXTRA,)]
        result = self.calibrate(suite=self.original, max_revisions=1)
        self.assertEqual(result.attempts[0].drafts, 2)
        self.assertEqual(result.suite.tasks, (BASE, EXTRA))
        self.assertFalse(result.has_unresolved_gaps)
        self.assertNotIn("private validation", str(self.adapter.mock_calls))
        self.assertNotIn("wrong development", str(self.adapter.design.call_args))
        self.assertIn("Development feedback", self.adapter.design.call_args.args[-1])

    def test_validation_never_triggers_redesign(self):
        self.grade = lambda v, c: (
            v == "good" or c.task_id == "plot" or c.specification == EXTRA.validation
        )
        self.adapter.design.side_effect = [(EXTRA,)]
        result = self.calibrate(suite=self.original, max_revisions=3)
        self.assertTrue(result.has_unresolved_gaps)
        self.adapter.design.assert_called_once()
        self.assertEqual(result.suite, self.original)

    def test_no_independent_evidence_of_a_regression(self):
        self.adapter.review.return_value = None
        result = self.calibrate(suite=self.original)
        self.assertEqual(result.suite, self.original)
        self.assertEqual(result.attempts[0].outcome, Outcome.UNCONFIRMED)
        self.adapter.review.assert_called_once()
        self.adapter.design.assert_not_called()

    def test_no_challenger(self):
        self.adapter.challenge.return_value = None
        result = self.calibrate(suite=self.original, max_challenges=3)
        self.assertEqual([a.outcome for a in result.attempts], [Outcome.ABSTAINED])
        self.adapter.challenge.assert_called_once()
        self.adapter.review.assert_not_called()
        self.adapter.design.assert_not_called()

    def test_neither_indiscriminate_nor_one_sided_changes_are_accepted(self):
        specs = {EXTRA.development, EXTRA.validation}
        for good, weak in (
            (set(), set()),
            (specs, specs),
            (specs, {EXTRA.development}),
            (specs, {EXTRA.validation}),
            ({EXTRA.development}, set()),
        ):
            with self.subTest(good=good, weak=weak):
                self.adapter.design.side_effect = [(EXTRA,)]
                self.grade = lambda v, c, good=good, weak=weak: (
                    c.task_id == BASE.task_id
                    or c.specification in (good if v == "good" else weak)
                )
                result = self.calibrate(suite=self.original)
                self.assertEqual(result.suite, self.original)
                self.assertEqual(result.attempts[0].outcome, Outcome.REJECTED)

    def test_splits_must_agree_on_which_task_exposes_the_gap(self):
        other = Task("scale", "axis", "read tick A", "read tick B")
        self.adapter.design.side_effect = [(EXTRA, other)]
        self.grade = lambda v, c: (
            v == "good" or c.specification not in (EXTRA.development, other.validation)
        )
        self.assertEqual(self.calibrate(suite=self.original).suite, self.original)

    def test_cannot_replace_an_existing_task(self):
        self.adapter.design.side_effect = [(replace(EXTRA, task_id=BASE.task_id),)]
        with self.assertRaises(ValueError):
            self.calibrate(suite=self.original)

    def test_old_task_drift_is_detected_on_cumulative_remeasurement(self):
        self.adapter.evaluate.side_effect = lambda v, cases: {
            c.task_id: self.grade(v, c) and not (len(cases) > 1 and c.task_id == "plot")
            for c in cases
        }
        with self.assertRaises(ValueError):
            self.calibrate()

    def test_malformed_verdict_is_never_a_task_failure(self):
        invalid = ({}, {"plot": True, "unknown": False}, {"plot": 1}, {"plot": None})
        for verdict in invalid:
            with self.subTest(verdict=verdict), self.assertRaises(ValueError):
                self.adapter.evaluate.side_effect = None
                self.adapter.evaluate.return_value = verdict
                self.calibrate(suite=self.original)

    def test_reject_bad_inputs_before_dispatch(self):
        for limit in (-1, True, 1.5):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                self.calibrate(max_challenges=limit)
        with self.assertRaises(ValueError):
            self.calibrate(suite=Suite("unrelated", (BASE,)))
        with self.assertRaises(ValueError):
            self.calibrate(max_revisions=-1)
        with self.assertRaises(ValueError):
            self.calibrate(positive_controls=("good",))
        with self.assertRaises(ValueError):
            Suite(GOAL, (replace(BASE, validation=BASE.development),))
        self.assertFalse(self.adapter.mock_calls)


if __name__ == "__main__":
    unittest.main()
