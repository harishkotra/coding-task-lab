"""Run the packaged verifier locally against Click source with upstream tests."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib

from factory import verify_checkout


def check(dataset, tree, report, mode, expected_commit=None):
    tasks = sorted(dataset.glob("pallets__click-*/task.toml"))
    if not tasks or not (tree / "tests/conftest.py").is_file():
        raise SystemExit("Generated tasks and the upstream Click test suite are required")
    report = report.resolve()
    log_root = report.parent / (report.stem + "-logs")
    rows = []
    for path in tasks:
        task = path.parent.resolve()
        commit = tomllib.loads(path.read_text())["metadata"]["base_commit"]
        if expected_commit is not None and commit != expected_commit:
            raise SystemExit(f"{task.name} expects {commit}, not {expected_commit}")
        for agent, expected in (("oracle", 1.0), ("nop", 0.0)):
            logs = log_root / task.name / agent
            with tempfile.TemporaryDirectory() as temporary:
                worktree = Path(temporary)
                for entry in ("src", "tests"):
                    shutil.copytree(tree / entry, worktree / entry, ignore=shutil.ignore_patterns("__pycache__"))
                shutil.copyfile(tree / "pyproject.toml", worktree / "pyproject.toml")
                if agent == "oracle":
                    subprocess.run(["git", "apply", str(task / "solution/patch.diff")], cwd=worktree, check=True)
                subprocess.run(
                    [sys.executable, str(task / "tests/grade.py")],
                    cwd=worktree,
                    env={**os.environ, "FACTORY_LOGS": str(logs)},
                    check=True,
                )
            reward = json.loads((logs / "reward.json").read_text())["reward"]
            details = json.loads((logs / "grading_details.json").read_text())
            upstream = json.loads((logs / "test_outcomes.json").read_text())
            expected_feature_passes = details["f2p_total"] if agent == "oracle" else 0
            valid = (
                reward == expected
                and details["f2p_passed"] == expected_feature_passes
                and details["p2p_passed"] == details["p2p_total"]
                and not details["upstream_failures"]
                and all(s in {"PASSED", "SKIPPED"} for n, s in upstream.items()
                        if not n.startswith("tests/test_counterexample_contract.py::"))
            )
            rows.append({
                "task": task.name, "base_commit": commit, "agent": agent,
                "reward": reward, "expected": valid, **details,
                "suite_log": str((logs / "stdout.log").relative_to(report.parent)),
            })
            print(f"{task.name:48} {agent:6} reward={reward:.1f}  "
                  f"F2P={details['f2p_passed']}/{details['f2p_total']}  "
                  f"P2P={details['p2p_passed']}/{details['p2p_total']}", flush=True)
    report.write_text(json.dumps({"mode": mode, "results": rows}, indent=2) + "\n")
    return 0 if all(row["expected"] for row in rows) else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=Path("generated_tasks"))
    parser.add_argument("--checkout", type=Path, default=Path(".upstream/click"))
    parser.add_argument("--report", type=Path, default=Path("evidence/checkout-verifier.json"))
    args = parser.parse_args()
    commit = subprocess.check_output(["git", "-C", str(args.checkout), "rev-parse", "HEAD"], text=True).strip()
    verify_checkout(args.checkout, commit)
    return check(args.dataset, args.checkout, args.report, "local-verified-git-checkout", commit)


if __name__ == "__main__":
    raise SystemExit(main())
