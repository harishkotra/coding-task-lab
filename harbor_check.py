"""Run and validate the two Harbor 0.25.x baselines for each generated task."""

import argparse
import importlib.metadata
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=Path("generated_tasks"))
    parser.add_argument("--jobs-dir", type=Path, default=Path("jobs"))
    args = parser.parse_args()
    tasks = {path.parent.name for path in args.dataset.glob("*/task.toml")}
    if not tasks:
        raise SystemExit("No Harbor tasks found")
    try:
        version = importlib.metadata.version("harbor")
    except importlib.metadata.PackageNotFoundError:
        raise SystemExit("Install harbor==0.25.0 in this Python environment") from None
    harbor = Path(sys.executable).with_name("harbor")
    if not re.fullmatch(r"0\.25\.\d+", version) or not harbor.is_file():
        raise SystemExit("Run this script in a virtual environment with Harbor 0.25.x")

    args.jobs_dir.mkdir(parents=True, exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix="baselines-", dir=args.jobs_dir))
    rows = []
    for agent, expected in (("oracle", 1.0), ("nop", 0.0)):
        subprocess.run([
            str(harbor), "run", "--path", str(args.dataset), "--agent", agent,
            "--jobs-dir", str(run_dir), "--job-name", agent,
        ], check=True)
        trials = {}
        for file in (run_dir / agent).glob("*/result.json"):
            trial = json.loads(file.read_text())
            task = trial["task_name"]
            if task in trials:
                raise SystemExit(f"Duplicate result for {agent} on {task}")
            verifier = trial.get("verifier_result") or {}
            reward = (verifier.get("rewards") or {}).get("reward")
            detail_path = file.parent / "verifier/grading_details.json"
            details = json.loads(detail_path.read_text()) if detail_path.is_file() else {}
            valid = (
                trial.get("exception_info") is None
                and reward == expected
                and details.get("reward", reward) == reward
                and bool(details.get("p2p_total"))
                and details["p2p_passed"] == details["p2p_total"]
                and details["f2p_passed"] == (details["f2p_total"] if agent == "oracle" else 0)
                and not details["upstream_failures"]
            )
            trials[task] = {**details, "task": task, "agent": agent, "reward": reward, "valid": valid}
        if set(trials) != tasks:
            raise SystemExit(f"{agent} results do not match dataset: {sorted(tasks ^ trials.keys())}")
        rows.extend(trials.values())
    report = run_dir / "baselines.json"
    report.write_text(json.dumps({"harbor_version": version, "results": rows}, indent=2) + "\n")
    print(report)
    return 0 if all(row["valid"] for row in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
