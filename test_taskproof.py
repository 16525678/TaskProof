import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch
from pathlib import Path
import json

import fixture
import taskproof as tp


class TaskFlow(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.store=tp.Store(self.root)
        self.addCleanup(self.store.close)

    def start(self,name="sample"):
        return tp.proceed(self.store,self.store.create(name,"rules"))

    def test_complete_across_processes(self):
        s=self.start()
        self.assertEqual(s["status"],"awaiting_approval")
        self.assertEqual(s["before"]["exit_code"],1)
        self.assertIsNone(s["after"])
        report=tp.export(self.store,s)
        self.assertFalse((report.parent/"after.py.txt").exists())
        self.assertEqual(s["diff"].count(">= 10000"),1)
        second=tp.Store(self.root)
        self.addCleanup(second.close)
        result=tp.decide(second,second.load("sample"),True)
        self.assertEqual(result["status"],"passed")
        self.assertEqual(result["after"]["passed"],5)
        self.assertTrue(tp.verified(result))
        final=tp.export(second,result)
        self.assertTrue(report.exists())
        self.assertNotEqual(report,final)
        self.assertEqual(json.loads((final.parent/"evidence.json").read_text(encoding="utf8")),result)
        self.assertIn("10000",final.read_text(encoding="utf8"))
        self.assertEqual(fixture.ORIGINAL,(final.parent/"before.py.txt").read_text(encoding="utf8"))
        with self.assertRaises(ValueError):
            tp.decide(second,result,True)

    def test_reject_never_runs_fixed(self):
        s=self.start()
        with patch.object(fixture,"check") as check:
            tp.decide(self.store,s,False)
            self.assertEqual(s["status"],"rejected")
            self.assertIsNone(s["after"])
            tp.proceed(self.store,s)
            check.assert_not_called()

    def test_early_finish_is_not_success(self):
        s=self.store.create("short","model")
        tp.proceed(self.store,s,lambda obs,tools:"finish")
        self.assertEqual(s["status"],"failed")
        self.assertFalse(tp.verified(s))

    def test_forbidden_approval_or_step(self):
        for action in ("approve","propose_boundary_fix","shell"):
            s=self.store.create(action,"model")
            tp.proceed(self.store,s,lambda obs,tools:action)
            self.assertEqual(s["status"],"failed")
            self.assertFalse(s["approved"])

    def test_interrupt_and_resume(self):
        s=self.store.create("persist","model")
        seen=[]
        def mock(obs,allowed):
            seen.append(obs)
            if len(seen)==1:return "run_tests"
            if len(seen)==2:raise RuntimeError("simulated timeout")
            if len(seen)==3:return "inspect_source"
            return "propose_boundary_fix"
        with self.assertRaises(RuntimeError):tp.proceed(self.store,s,mock)
        s=self.store.load("persist")
        self.assertEqual(s["status"],"running")
        self.assertEqual(s["decisions"],1)
        tp.proceed(self.store,s,mock)
        self.assertEqual(seen[-1]["history"],["run_tests","inspect_source"])
        self.assertEqual(s["status"],"awaiting_approval")

    def test_wrong_baseline_stops(self):
        with patch.object(fixture,"check",return_value=fixture.check(fixture.FIXED)):
            s=self.start()
            self.assertEqual(s["status"],"failed")
            self.assertFalse(s["diff"])

    def test_regression_cannot_pass_on_exit_code_alone(self):
        s=self.start()
        fake=fixture.check(fixture.FIXED)
        fake["cases"]=fake["cases"][:-1]
        with patch.object(fixture,"check",return_value=fake):
            tp.decide(self.store,s,True)
        self.assertEqual(s["status"],"failed")

    def test_wrong_patch_rejected(self):
        s=self.start()
        s["diff"] += "other edit"
        with self.assertRaises(ValueError):tp.decide(self.store,s,True)
        self.assertFalse(self.store.load("sample")["approved"])

    def test_conflicting_approvals_and_duplicate_ids(self):
        s=self.start()
        stale=self.store.load("sample")
        tp.decide(self.store,s,False)
        with self.assertRaises(ValueError):tp.decide(self.store,stale,True)
        self.assertEqual(self.store.load("sample")["status"],"rejected")
        with self.assertRaises(ValueError):self.store.create("SAMPLE","rules")
        with self.assertRaises(ValueError):self.store.create("../no","rules")

    def test_recover_after_approval(self):
        s=self.start()
        with patch.object(fixture,"check",side_effect=RuntimeError("stopped")):
            with self.assertRaises(RuntimeError):tp.decide(self.store,s,True)
        s=self.store.load("sample")
        self.assertEqual(s["status"],"running")
        self.assertTrue(s["approved"])
        tp.proceed(self.store,s)
        self.assertTrue(tp.verified(s))

if __name__=="__main__":
    unittest.main()
