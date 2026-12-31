"""v0.2 request boundaries and provider counters; no external HTTP access."""

import json
import unittest
from unittest.mock import patch

import fixture
import model_adapter as adapter
from test_model_adapter import ALLOWED, INITIAL, reply


REVIEW = ["propose_boundary_fix", "propose_cap_fix", "finish"]


def row(amount, expected):
    return dict(input=amount, expected=expected, actual=expected, ok=True)


class WireTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(adapter, "environ", {"TASKPROOF_MODEL": "mock"}))
        self.post = self.enterContext(patch.object(adapter, "_post"))

    def test_public_observations_and_both_proposals(self):
        for scenario, action in (("bug", "propose_cap_fix"), ("clean", "finish"),
                                 ("cap", "propose_boundary_fix")):
            with self.subTest(scenario=scenario):
                source = fixture.SOURCES[scenario]
                result = fixture.check(source)
                before = {k: result[k] for k in ("exit_code", "cases")}
                observation = dict(INITIAL, source=source, before=before,
                                   history=["inspect_source", "run_tests"])
                self.post.return_value = json.dumps(reply(action)).encode()
                self.assertEqual(adapter.choose(observation, REVIEW), action)
                payload = json.loads(self.post.call_args.args[0])
                system, user = payload["messages"]
                self.assertEqual(json.loads(user["content"]), observation)
                self.assertEqual(system["role"], "system")
                self.assertEqual([t["function"]["name"] for t in payload["tools"]], REVIEW)
                self.assertEqual([(c["input"], c["expected"]) for c in before["cases"]],
                                 list(fixture.PUBLIC_CASES))

    def test_reject_nonpublic_or_inconsistent_records_before_post(self):
        case = row(0, 800)
        for cases in (
            [], [case, case], [dict(case, note="private")], [dict(case, input=False)],
            [dict(case, expected=0, actual=0)], [dict(case, actual=800.0)],
            [dict(case, ok=1)], [dict(case, ok=False)], [row(12345, 0)],
            *([case, row(i, expected)] for i, expected in fixture.HOLDOUT_CASES),
        ):
            with self.subTest(cases=cases), self.assertRaises(ValueError):
                adapter.decide(dict(INITIAL, before=dict(exit_code=0, cases=cases)), ALLOWED)
        for before in (
            dict(exit_code=1, cases=[dict(case, actual=799, ok=False)]),
            dict(exit_code=1, cases=[case]), dict(exit_code=False, cases=[case]),
            dict(exit_code=0, cases=[case], stdout="private"),
        ):
            with self.subTest(before=before), self.assertRaises(ValueError):
                adapter.decide(dict(INITIAL, before=before), ALLOWED)
        for extra in (dict(holdout=[]), dict(history=["private"]),
                      dict(source=fixture.CAPPED + " ")):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                adapter.decide(dict(INITIAL, **extra), ALLOWED)
        self.post.assert_not_called()

    def test_cap_proposal_is_not_an_approval_or_unrestricted_action(self):
        for name in ("propose_cap_fix", "approve"):
            self.post.return_value = json.dumps(reply(name)).encode()
            with self.subTest(name=name), self.assertRaises(ValueError):
                adapter.decide(INITIAL, ALLOWED)

    def test_decide_returns_only_reported_counters(self):
        usage = dict(prompt_tokens=210, completion_tokens=0, total_tokens=210,
                     prompt_tokens_details={"cached_tokens": 12}, private="ignored")
        self.post.return_value = json.dumps(dict(reply(), usage=usage, id="ignored")).encode()
        self.assertEqual(adapter.decide(INITIAL, ALLOWED),
                         ("inspect_source", {"prompt_tokens": 210, "completion_tokens": 0}))
        self.post.assert_called_once()

    def test_missing_and_invalid_usage_is_not_estimated(self):
        for fields, prompt, completion in (
            ({}, None, None), ({"usage": []}, None, None),
            ({"usage": {"completion_tokens": 5, "total_tokens": 99}}, None, 5),
            ({"usage": {"prompt_tokens": 8, "completion_tokens": False}}, 8, None),
            ({"usage": {"prompt_tokens": "8", "completion_tokens": -1}}, None, None),
            ({"usage": {"prompt_tokens": True, "completion_tokens": 3.0}}, None, None),
        ):
            with self.subTest(fields=fields):
                self.post.return_value = json.dumps(dict(reply(), **fields)).encode()
                self.assertEqual(adapter.decide(INITIAL, ALLOWED),
                                 ("inspect_source", {"prompt_tokens": prompt,
                                                     "completion_tokens": completion}))


if __name__ == "__main__":
    unittest.main()
