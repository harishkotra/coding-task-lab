"""Build a Harbor task for a pinned GitHub repository from a local pytest recipe."""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib

from factory import DOCKERFILE, TEST_FILE, checkout_baseline, patch_file, write_package


def try_implementations(checkout, task, implementations, logs):
    results = []
    for name, implementation, expected in implementations:
        destination = logs / name
        with tempfile.TemporaryDirectory() as temp:
            tree = Path(temp) / "source"
            shutil.copytree(checkout, tree, ignore=shutil.ignore_patterns(".git", "__pycache__"))
            if implementation is not None:
                subprocess.run(["git", "apply", "-"], cwd=tree, text=True, input=implementation, check=True)
            subprocess.run(
                [sys.executable, str(task / "tests/grade.py")], cwd=tree, check=True,
                env={**os.environ, "FACTORY_LOGS": str(destination)},
            )
        details = json.loads((destination / "grading_details.json").read_text())
        outcomes = json.loads((destination / "test_outcomes.json").read_text())
        failed = [n for n, value in outcomes.items() if n.startswith(f"{TEST_FILE}::") and value == "FAILED"]
        valid = (
            details["p2p_total"] > 0 and details["p2p_passed"] == details["p2p_total"]
            and not details["upstream_failures"]
            and (details["f2p_passed"] == details["f2p_total"] if expected else bool(failed))
            and (name != "no-change" or details["f2p_passed"] == 0)
        )
        results.append({"implementation": name, **details, "failed_tests": failed, "valid": valid})
        print(f"{name:16} {details['f2p_passed']}/{details['f2p_total']} checks   reward={details['reward']:.2f}")
    return results


def reference_patch(recipe, config, checkout):
    authored = recipe / "solution.diff"
    if authored.is_file():
        return authored.read_text()
    source_file = Path(config["source_file"])
    if source_file.is_absolute() or ".." in source_file.parts or not (checkout / source_file).resolve().is_relative_to(checkout):
        raise SystemExit("source_file must point inside the checked-out repository.")
    baseline = (checkout / source_file).read_text()
    anchor = config["insert_before"]
    if not anchor or baseline.count(anchor) != 1:
        raise SystemExit("The recipe's insertion anchor must occur exactly once at the pinned commit.")
    implementation = (recipe / "reference.py").read_text()
    updated = baseline.replace(anchor, implementation + "\n\n" + anchor, 1)
    return patch_file(source_file.as_posix(), baseline, updated)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recipe", type=Path)
    parser.add_argument("--checkout", type=Path)
    parser.add_argument("--out", type=Path, default=Path("output/portable/tasks"))
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--check", type=Path, metavar="REPORT", help="Run the packaged grader locally and save evidence.")
    args = parser.parse_args()
    recipe = args.recipe.resolve()
    config = tomllib.loads((recipe / "recipe.toml").read_text())
    repo, slug, commit, license_id = (config[key] for key in ("repo", "slug", "commit", "license"))
    if not re.fullmatch(r"[\w][\w.-]*/[\w][\w.-]*", repo, re.ASCII):
        raise SystemExit("Recipe repo must be a GitHub owner/repo.")
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug) or not re.fullmatch(r"[\w.+-]+", license_id):
        raise SystemExit("Recipe must use a lowercase slug and an SPDX license identifier.")
    upstream = f"https://github.com/{repo}.git"
    checkout = (args.checkout or (Path(".upstream") / repo)).resolve()
    checkout_baseline(checkout, commit, upstream)
    solution = reference_patch(recipe, config, checkout)
    feature = [f"{TEST_FILE}::{name}" for name in config["feature_tests"]]
    regressions = config["regression_tests"]
    if not feature or not regressions or len(set(feature + regressions)) != len(feature + regressions):
        raise SystemExit("Provide nonempty, distinct feature and regression test IDs.")

    instance = f"{repo.replace('/', '__')}-{slug}-{args.seed}"
    root = args.out.resolve() / instance
    root.parent.mkdir(parents=True, exist_ok=True)
    if root.exists():
        raise SystemExit(f"Task already exists: {root}. Choose a fresh output or seed.")
    docker_path = recipe / "Dockerfile"
    dockerfile = docker_path.read_text() if docker_path.is_file() else DOCKERFILE
    dockerfile = dockerfile.replace("{upstream}", upstream).replace("{commit}", commit)
    runner_path = recipe / "run_script.sh"
    with tempfile.TemporaryDirectory(dir=root.parent) as temp:
        package = Path(temp) / instance
        write_package(
            package, instance, repo, commit, license_id, slug, args.seed,
            (recipe / "instruction.md").read_text(), dockerfile, solution,
            (recipe / "checks.py").read_text(), {"seed": args.seed}, feature, regressions,
            runner_path.read_text() if runner_path.is_file() else None,
        )
        subprocess.run(
            ["git", "apply", "--check", str(package / "solution/patch.diff"), str(package / "tests/test_patch.diff")],
            cwd=checkout, check=True,
        )
        package.rename(root)
    print(f"Package: {root}")

    if args.check:
        report = args.check.resolve()
        mutation = config["wrong_patch"]
        if not mutation["before"] or solution.count(mutation["before"]) != 1:
            raise SystemExit("The wrong patch's original line must occur exactly once in the reference patch.")
        wrong = solution.replace(mutation["before"], mutation["after"], 1)
        cases = [("reference", solution, True), ("no-change", None, False), ("believable-error", wrong, False)]
        results = try_implementations(checkout, root, cases, report.parent / (report.stem + "-logs"))
        report.write_text(json.dumps({"repo": repo, "commit": commit, "task": instance, "results": results}, indent=2) + "\n")
        return 0 if all(row["valid"] for row in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
