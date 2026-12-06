"""Replay both alias contracts and an alternate implementation with the packaged grader."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from factory import DEMO_BASELINE, TEST_DATA, solution_patch, verify_checkout


def apply_patch(root, patch):
    subprocess.run(["git", "apply", "-"], cwd=root, text=True, input=patch, check=True)


def compare_fixtures(tasks):
    fixtures = []
    for task in tasks.values():
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            apply_patch(root, (task / "tests/test_patch.diff").read_text())
            fixtures.append(json.loads((root / TEST_DATA).read_text()))

    priority, reject = fixtures
    collision = "canonical collision"
    if priority["cases"][collision]["expected"] != "deploy" or reject["cases"][collision]["expected"] is not None:
        raise ValueError("The two policies must disagree on the expected collision response.")
    priority["cases"][collision]["expected"] = None
    if priority != reject:
        raise ValueError("The policies must share fixtures except for the expected collision response.")


def replay(checkout, task, candidate, policy, patch, report):
    logs = report.parent / (report.stem + "-logs") / f"{candidate}_on_{policy}"
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        for entry in ("src", "tests"):
            shutil.copytree(checkout / entry, root / entry, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copyfile(checkout / "pyproject.toml", root / "pyproject.toml")
        apply_patch(root, patch)
        subprocess.run(
            [sys.executable, str(task / "tests/grade.py")], cwd=root,
            env={**os.environ, "FACTORY_LOGS": str(logs)}, check=True,
        )
    details = json.loads((logs / "grading_details.json").read_text())
    outcomes = json.loads((logs / "test_outcomes.json").read_text())
    failed = [name for name, status in outcomes.items() if status == "FAILED"]
    match = (candidate == policy or (candidate == "alternate-canonical" and policy == "canonical-wins"))
    expected = [] if match else ["tests/test_counterexample_contract.py::Feature::test_alias_canonical_collision"]
    if (details["resolved"] != match or details["p2p_passed"] != details["p2p_total"] or failed != expected):
        raise RuntimeError(f"Unexpected score or test result: {candidate} on {policy}; see {logs}")
    return {
        "candidate": candidate, "policy": policy, **details, "failed_tests": failed,
        "suite_log": str((logs / "stdout.log").relative_to(report.parent)),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, default=Path(".upstream/click"))
    parser.add_argument("--dataset", type=Path, default=Path("generated_tasks"))
    parser.add_argument("--report", type=Path, default=Path("evidence/alias-replay.json"))
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    checkout = args.checkout.resolve()
    verify_checkout(checkout, DEMO_BASELINE)
    tasks = {
        policy: args.dataset.resolve() / f"pallets__click-alias-{policy}-{args.seed}"
        for policy in ("canonical-wins", "reject-conflict")
    }
    compare_fixtures(tasks)
    candidates = {policy: (task / "solution/patch.diff").read_text() for policy, task in tasks.items()}
    source = Path(__file__).with_name("evidence") / "alternate_alias.py"
    candidates["alternate-canonical"] = solution_patch(
        "AliasChoice", source.read_text(), (checkout / "src/click/__init__.py").read_text(),
    )

    report = args.report.resolve()
    with ThreadPoolExecutor(max_workers=3) as pool:
        trials = [
            pool.submit(replay, checkout, task, candidate, policy, patch, report)
            for candidate, patch in candidates.items() for policy, task in tasks.items()
        ]
        rows = [trial.result() for trial in trials]
    report.write_text(json.dumps({
        "base_commit": DEMO_BASELINE, "seed": args.seed,
        "same_fixtures_except_collision_expectation": True, "results": rows,
    }, indent=2) + "\n")
    for row in rows:
        print(f"{row['candidate']:24} {row['policy']:17} {row['f2p_passed']}/{row['f2p_total']} "
              f"reward={row['reward']:.4f}")


if __name__ == "__main__":
    main()
