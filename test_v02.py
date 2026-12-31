"""End-to-end state transitions with real fixture processes, never a live model."""

import unittest
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import fixture
import taskproof as tp


class StateMachineV02(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = tp.Store(temp.name)
        self.addCleanup(self.store.close)
        offline = patch.object(tp.model_adapter, "decide", side_effect=AssertionError("live model"))
        offline.start()
        self.addCleanup(offline.stop)

    def scripted(self, case, final):
        state = self.store.create(case, "model", case)
        choose = Mock(side_effect=["inspect_source", "run_tests", final])
        return tp.proceed(self.store, state, choose)

    def test_clean_is_verified_without_an_edit_or_approval(self):
        state = tp.proceed(self.store, self.store.create("clean", "rules", "clean"))
        self.assertEqual(state["status"], "unchanged")
        self.assertTrue(state["no_change"])
        self.assertFalse(state["approved"] or state["diff"])
        self.assertIsNone(state["after"])
        self.assertEqual(state["holdout"]["passed"], 5)
        self.assertTrue(tp.verified(self.store.load("clean")))

    def test_cap_public_pass_is_not_enough_to_finish(self):
        state = tp.proceed(self.store, self.store.create("cap", "rules", "cap"))
        self.assertEqual(state["before"]["passed"], 5)
        self.assertTrue(state["no_change"])
        self.assertEqual(state["status"], "failed")
        self.assertEqual([c["input"] for c in state["holdout"]["cases"] if not c["ok"]], [50001])
        self.assertFalse(tp.verified(state))

    def test_approved_cap_patch_passes_public_but_fails_holdout(self):
        state = self.scripted("bug", "propose_cap_fix")
        self.assertEqual(state["status"], "awaiting_approval")
        self.assertIsNone(state["holdout"])
        result = tp.decide(self.store, state, True)
        self.assertTrue(result["approved"])
        self.assertEqual([result[k]["passed"] for k in ("before", "after", "holdout")], [4, 5, 4])
        self.assertEqual(result["status"], "failed")
        self.assertFalse(tp.verified(result))

    def test_correcting_cap_is_allowed_despite_green_public_baseline(self):
        state = self.scripted("cap", "propose_boundary_fix")
        self.assertEqual(state["diff"], tp.patch_text("cap", "clean"))
        result = tp.decide(self.store, state, True)
        self.assertEqual(result["status"], "passed")
        self.assertEqual([result[k]["passed"] for k in ("before", "after", "holdout")], [5, 5, 5])
        self.assertTrue(tp.verified(result))

    def test_planner_has_only_public_data_and_the_same_final_menu(self):
        for case, source in fixture.SOURCES.items():
            with self.subTest(case=case):
                planner = Mock(side_effect=["inspect_source", "run_tests", "finish"])
                tp.proceed(self.store, self.store.create(case, "model", case), planner)
                self.assertEqual(planner.call_count, 3)
                for index, call in enumerate(planner.call_args_list):
                    obs, menu = call.args
                    self.assertEqual(set(obs), {"spec", "source", "before", "history"})
                    self.assertEqual(obs["spec"], fixture.SPEC)
                    self.assertEqual(obs["source"], source if index else None)
                    self.assertEqual(obs["history"], ["inspect_source", "run_tests"][:index])
                    if index < 2:
                        self.assertIsNone(obs["before"])
                self.assertEqual(set(obs["before"]), {"exit_code", "cases"})
                amounts = [row["input"] for row in obs["before"]["cases"]]
                self.assertEqual(amounts, list(dict(fixture.PUBLIC_CASES)))
                self.assertTrue(set(amounts).isdisjoint(dict(fixture.HOLDOUT_CASES)))
                self.assertEqual(menu, ["propose_boundary_fix", "propose_cap_fix", "finish"])

    def test_identical_candidate_is_not_a_repair(self):
        for case, proposal in (("clean", "propose_boundary_fix"), ("cap", "propose_cap_fix")):
            with self.subTest(case=case):
                state = self.scripted(case, proposal)
                self.assertEqual(state["status"], "failed")
                self.assertFalse(state["diff"] or state["approved"])
                self.assertIsNone(state["holdout"])
                with self.assertRaises(ValueError):
                    tp.decide(self.store, state, True)

    def test_resume_after_public_retest_runs_only_holdout_without_replanning(self):
        state = self.scripted("bug", "propose_boundary_fix")
        outcomes = [fixture.check(fixture.FIXED), RuntimeError("interrupted")]
        with patch.object(fixture, "check", side_effect=outcomes), self.assertRaises(RuntimeError):
            tp.decide(self.store, state, True)
        saved = self.store.load("bug")
        self.assertTrue(saved["approved"])
        self.assertEqual(saved["after"]["passed"], 5)
        self.assertIsNone(saved["holdout"])
        planner = Mock(side_effect=AssertionError("unexpected replan"))
        with patch.object(fixture, "check", wraps=fixture.check) as check:
            result = tp.proceed(self.store, saved, planner)
            check.assert_called_once_with(fixture.FIXED, hidden=True)
        planner.assert_not_called()
        self.assertEqual(result["status"], "passed")

    def test_resume_no_change_also_skips_planner(self):
        outcomes = [fixture.check(fixture.FIXED), RuntimeError("interrupted")]
        with patch.object(fixture, "check", side_effect=outcomes), self.assertRaises(RuntimeError):
            self.scripted("clean", "finish")
        saved = self.store.load("clean")
        self.assertTrue(saved["no_change"])
        planner = Mock(side_effect=AssertionError("unexpected replan"))
        self.assertEqual(tp.proceed(self.store, saved, planner)["status"], "unchanged")
        planner.assert_not_called()

    def test_public_evidence_cannot_be_reused_as_holdout(self):
        public = fixture.check(fixture.FIXED)
        with patch.object(fixture, "check", return_value=public):
            state = self.scripted("clean", "finish")
        self.assertEqual(state["status"], "failed")
        self.assertFalse(tp.verified(state))


if __name__ == "__main__":
    unittest.main()
