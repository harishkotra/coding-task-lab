"""Apply the task tests, run pytest and compute the Harbor reward."""

import json
import os
import sys
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

TESTS = Path(__file__).resolve().parent
LOGS = Path(os.environ.get("FACTORY_LOGS", "/logs/verifier"))
GENERATED_TESTS = Path("tests/test_counterexample_contract.py")


def write_json(name, value):
    (LOGS / name).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def main():
    LOGS.mkdir(parents=True, exist_ok=True)
    if GENERATED_TESTS.exists() or GENERATED_TESTS.is_symlink():
        GENERATED_TESTS.unlink()
    config = GENERATED_TESTS.with_suffix(".json")
    if config.exists() or config.is_symlink():
        config.unlink()
    subprocess.run(["git", "apply", str(TESTS / "test_patch.diff")], check=True)
    feature_ids = json.loads((TESTS / "fail_to_pass.json").read_text())
    regression_ids = json.loads((TESTS / "pass_to_pass.json").read_text())
    results_path = LOGS / "test_outcomes.json"
    results_path.unlink(missing_ok=True)
    env = {
        **os.environ,
        "FACTORY_TEST_RESULTS": str(results_path),
        "FACTORY_VERIFIER_DIR": str(TESTS),
        "FACTORY_PYTHON": sys.executable,
    }
    # Click's pager tests use a fixed filename in the process temp directory.
    with TemporaryDirectory(prefix="counterexample-pytest-") as scratch:
        env["TMPDIR"] = scratch
        with (LOGS / "stdout.log").open("w") as out, (LOGS / "stderr.log").open("w") as err:
            run = subprocess.run(["bash", str(TESTS / "run_script.sh")], env=env, stdout=out, stderr=err)
    results = json.loads(results_path.read_text()) if results_path.is_file() else {}
    missing_ids = sorted(set(feature_ids + regression_ids) - results.keys())
    if run.returncode not in (0, 1) or missing_ids:
        raise SystemExit(f"Test infrastructure failed (pytest exit {run.returncode}, missing IDs {missing_ids})")

    failures = sorted(name for name, status in results.items() if status == "FAILED")
    upstream_failures = sorted(set(failures) - set(feature_ids))
    f2p_passed = sum(results[name] == "PASSED" for name in feature_ids)
    p2p_passed = sum(results[name] == "PASSED" for name in regression_ids)
    reward = f2p_passed / len(feature_ids) if p2p_passed == len(regression_ids) and not upstream_failures else 0.0
    write_json("grading_details.json", {
        "reward": reward,
        "f2p_passed": f2p_passed,
        "f2p_total": len(feature_ids),
        "p2p_passed": p2p_passed,
        "p2p_total": len(regression_ids),
        "upstream_failures": upstream_failures,
        "resolved": reward == 1.0,
    })
    write_json("reward.json", {"reward": reward})


if __name__ == "__main__":
    main()
