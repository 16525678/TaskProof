"""Identical, network-free cross-release behavior probe. Run from a release root."""
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
sys.path.insert(0, str(Path.cwd()))
import repair04 as r
from lab import all08, service08

def run():
    raw = {x['id']: x for x in service08.rows_view()}
    with TemporaryDirectory() as temp:
        root = Path(temp)
        for key in ("04-source-page", "04-spec-page", "05-page-clean"):
            answer = raw[key]
            assert (answer["text"], answer["model"], answer["reason"]) == ("0 <= n <= 50", "deepseek-flash", "stop")
            case = "clean" if key.startswith("05-") else "bug"
            result = all08.repair(root, key, "page", case, answer, "approve")
            print(key,answer["text"],"=>",result["status"],"diff="+str(int(bool(result.get("diff")))))
        for name,task,expr in (("free","shipping","9999 < n <= 50001"), ("zero","page","1 <= n <= 50"), ("ok","shipping","n >= 10000")):
            record = r.create(root,name,task,"bug",expr)
            assert record["status"]=="awaiting_approval" and record["after"] is None
            result = r.decide(root,name,True,record["rev"])
            assert r.load(root,name)==result
            gate = result.get("gate") or {}
            w = gate.get("witness")
            print(name,expr,"=>",result["status"],"public="+str(result["after"]["passed"]),
                  "holdout="+str(result["holdout"]["passed"]),"first="+str(w["n"] if w else None))
        for label in ("06-pixel-both-3", "06-pixel-tests-1", "08-feedback-06-pixel-tests-1"):
            record=raw[label]
            try:
                result=all08.repair(root,label,"pixel","bug",record,"approve")
                verdict=result["status"]
            except ValueError as exc:
                if "未知业务题" not in str(exc):
                    raise
                verdict="unsupported"
            print(label,record["text"],"=>",verdict)

if __name__ == "__main__":
    run()
