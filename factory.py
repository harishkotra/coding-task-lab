"""Generate and audit Click feature tasks for Harbor 0.25.x."""

import argparse
import ast
import difflib
import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from pathlib import Path

TEMPLATES = Path(__file__).with_name("templates")
UPSTREAM = "https://github.com/pallets/click.git"
DEMO_BASELINE = "1d038f270701498433cb432f54db89f95f07a845"
VARIANTS = ("prefix-choice", "alias-canonical-wins", "alias-reject-conflict", "config-first-option", "fallback-group")
TEST_FILE = "tests/test_counterexample_contract.py"
TEST_DATA = "tests/test_counterexample_contract.json"

DOCKERFILE = """\
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends git \\
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir pytest==8.4.2 pluggy==1.6.0 \\
    packaging==25.0 iniconfig==2.1.0 pygments==2.19.2
RUN git clone --no-checkout --depth 1 {upstream} /app \\
    && git -C /app fetch --depth 1 origin {commit} \\
    && git -C /app checkout --detach FETCH_HEAD \\
    && test "$(git -C /app rev-parse HEAD)" = "{commit}"
WORKDIR /app
ENV PYTHONPATH=/app/src
"""
def verify_checkout(checkout, expected, upstream=UPSTREAM):
    def git(*args):
        return subprocess.check_output(["git", "-C", str(checkout), *args], text=True).strip()

    origins = {upstream, upstream.removesuffix(".git"), upstream.replace("https://github.com/", "git@github.com:")}
    if git("remote", "get-url", "origin") not in origins:
        raise SystemExit(f"Checkout origin must match {upstream}")
    if git("rev-parse", "HEAD") != expected:
        raise SystemExit(f"Checkout HEAD must match {expected}")
    if git("status", "--porcelain", "--untracked-files=all"):
        raise SystemExit("Checkout must be clean")


def clone_baseline(args):
    checkout_baseline(args.checkout, args.commit, UPSTREAM)


def checkout_baseline(checkout, commit, upstream):
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise SystemExit("--commit must be a full lowercase Git SHA")
    if not checkout.exists():
        checkout.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=checkout.parent) as temp:
            stage = Path(temp) / "checkout"
            subprocess.run(["git", "clone", "--no-checkout", "--depth", "1", upstream, str(stage)], check=True)
            commands = (("fetch", "--depth", "1", "origin", commit), ("checkout", "--detach", commit))
            for command in commands:
                subprocess.run(["git", "-C", str(stage), *command], check=True)
            verify_checkout(stage, commit, upstream)
            stage.rename(checkout)
    verify_checkout(checkout, commit, upstream)
    print(f"Verified {upstream} at {commit}: {checkout}")



def case(rule, choices, token, expected, **options):
    return dict(rule=rule, choices=choices, input=token, expected=expected, options=options)


def task_random(seed, variant):
    family = "alias" if variant.startswith("alias-") else variant
    return random.Random(f"{seed}:{family}")


def make_task(variant, rng):
    suffix = "".join(rng.choices("abcdefghijklmnopqrstuvwxyz", k=10))
    long = "stage-" + suffix
    if variant == "fallback-group":
        feature = "FallbackGroup"
        contract = """Export `click.FallbackGroup`, a subclass of `click.Group` usable as `@click.group(cls=click.FallbackGroup, fallback_command="inspect")`.

- Accept normal Group arguments plus a keyword-only `fallback_command`, defaulting to `None`. It is the exact registered name of the fallback command. Reject a non-`None` fallback together with `chain=True` using `ValueError`.
- Resolve registered commands first using normal Click lookup, including the context token normalizer. A registered fallback invoked explicitly behaves like any other registered command.
- In a normal invocation, if the first command word is unknown, does not start with `-`, and the configured fallback resolves to a command, invoke the fallback with the original, unnormalized command word as its first argument and all remaining arguments in order. The fallback parses those arguments normally.
- Report the registered fallback name through the parent group's `Context.invoked_subcommand` and use that name when creating the child context.
- Preserve ordinary behavior for group help, empty input, option-like words starting with `-`, resilient parsing, and absent or unregistered fallback names. Errors from an existing command must never trigger fallback. Keep ordinary `click.Group` behavior unchanged.
"""
        cases = {"unknown": "USER_" + suffix.upper(), "operand": rng.choice(["east", "west", "central"])}
        source = (TEMPLATES / "fallback_group.py").read_text()
        mutations = {
            "drops-original-word": ("return self.fallback_command, fallback, args", "return self.fallback_command, fallback, args[1:]"),
            "reports-unknown-as-command": ("return self.fallback_command, fallback, args", "return word, fallback, args"),
            "skips-normalized-command": (
                "command = self.get_command(ctx, normalized_name)", "command = None"
            ),
        }
        return feature, contract, cases, source, mutations

    if variant == "config-first-option":
        feature = "ConfigFirstOption"
        contract = """Export `click.ConfigFirstOption` as an opt-in subclass of `click.Option` for ordinary scalar options.

- Accept the normal Option constructor and support `@click.option(..., cls=click.ConfigFirstOption)`.
- Use this precedence: explicit command-line value, the option's entry in Context.default_map, environment variable, then the declared option default.
- A configuration entry containing zero counts as present. Unrelated default-map keys must not suppress the environment variable.
- Report the selected value's real ParameterSource. Preserve Click's type conversion and leave regular Option behavior unchanged.
"""
        cases = {"config_value": rng.randrange(9, 80)}
        source = (TEMPLATES / "config_priority.py").read_text()
        condition = 'if ctx.default_map is not None and self.name in ctx.default_map:'
        mutations = {
            "environment-first": (condition, "if False:"),
            "mask-unrelated-environment": (condition, "if ctx.default_map is not None:"),
            "ignore-zero-config": (condition, "if ctx.default_map and ctx.default_map.get(self.name):"),
        }
        return feature, contract, cases, source, mutations

    if variant.startswith("prefix"):
        minimum = rng.choice((1, 2, 3))
        feature = "PrefixChoice"
        contract = f"""Export `click.PrefixChoice(choices, case_sensitive=True)` as a subclass of `click.Choice`.

- Preserve ordinary exact matching and give it priority, including when another choice starts with the same token.
- If exact matching fails, accept a prefix of at least **{minimum}** normalized character(s) only when it matches exactly one canonical choice.
- Normalize both input and canonical choices using existing Choice normalization, including the context token normalizer and case sensitivity.
- Return the original canonical object, including enum members. For insufficient, ambiguous, or unmatched inputs, raise Click's ordinary invalid-choice error.
"""
        cases = [
            case("exact beats earlier longer match", ["stage", "st"], "st", "st"),
            case("unique prefix", [long, "stop"], "sta", long),
            case("ambiguous prefix", [long, "start"], "sta", None),
            case("one character", [long, "deploy"], "s", long if minimum == 1 else None),
            case("two characters", [long, "deploy"], "st", long if minimum <= 2 else None),
            case("empty input", [long], "", None),
            case("unknown input", [long], "zzz", None),
            case("context and case normalization", [long], "STAGE_", long, case_sensitive=False),
            case("length after normalization", ["sstage"], "ßt" if minimum == 3 else "ß",
                 "sstage", case_sensitive=False),
        ]
        source = (TEMPLATES / "prefix.py").read_text().replace("__MIN_LENGTH__", str(minimum))
        mutations = {
            "wrong-minimum": (
                f"if len(normalized_input) >= {minimum}:",
                f"if len(normalized_input) >= {(minimum % 3) + 1}:",
            ),
            "first-match": ("if len(matches) == 1:", "if matches:"),
            "ignore-normalization": (
                "normalized_input = self.normalize_choice(choice=value, ctx=ctx)", "normalized_input = str(value)"
            ),
        }
    else:
        reject = variant.endswith("reject-conflict")
        feature = "AliasChoice"
        collision_rule = (
            "A matching alias targeting a different choice makes a canonical-token collision invalid."
            if reject else "A canonical token wins over aliases that normalize to that token."
        )
        contract = f"""Export `click.AliasChoice(choices, *, aliases, case_sensitive=True)` as a subclass of `click.Choice`.

- Accept a mapping of string aliases to canonical choice objects. Reject targets outside the declared choices with `ValueError` during construction.
- Normalize input, aliases, and canonical choices with existing Choice normalization. Return the original canonical object, including enum members.
- {collision_rule}
- For a token with no canonical match, reject aliases that normalize to that token if they point to different choices. Multiple spellings of the same target are valid.
- Reject unknown or conflicting input through Click's `BadParameter`. Keep inherited choice discovery limited to canonical choices.
"""
        choices = [long, "deploy"]
        cases = [
            case("canonical input", choices, "deploy", "deploy", aliases={}),
            case("alias maps to canonical", choices, "legacy-" + suffix, long, aliases={"legacy-" + suffix: long}),
            case("context and case normalization", choices, "OLD_MODE", long,
                 aliases={"old-mode": long}, case_sensitive=False),
            case("canonical collision", choices, "DEPLOY", None if reject else "deploy",
                 aliases={"deploy": long}, case_sensitive=False),
            case("same-target canonical collision", choices, "DEPLOY", "deploy",
                 aliases={"DEPLOY": "deploy"}, case_sensitive=False),
            case("ambiguous aliases", choices, "ALT", None,
                 aliases={"alt": long, "ALT": "deploy"}, case_sensitive=False),
            case("equivalent aliases", choices, "ALT", long,
                 aliases={"alt": long, "ALT": long}, case_sensitive=False),
            case("unknown input", choices, "missing", None, aliases={}),
        ]
        source = (TEMPLATES / "alias.py").read_text().replace("__REJECT_COLLISION__", str(reject))
        mutations = {
            "opposite-collision-policy": (f"if {reject} and any(", f"if {not reject} and any("),
            "first-alias-wins": (
                "if any(target != matching_aliases[0] for target in matching_aliases):", "if False:"
            ),
            "ignore-alias-normalization": (
                "self.normalize_choice(choice=alias, ctx=ctx) == normalized_input", "alias == normalized_input"
            ),
        }
    return feature, contract, cases, source, mutations


def patch_file(path, before, after):
    fromfile = f"a/{path}" if before else "/dev/null"
    mode = "" if before else "new file mode 100644\n"
    return f"diff --git a/{path} b/{path}\n{mode}" + "".join(difflib.unified_diff(
        before.splitlines(keepends=True), after.splitlines(keepends=True),
        fromfile=fromfile, tofile=f"b/{path}", n=2,
    ))


def solution_patch(feature, source, public):
    module = "src/click/_counterexample_feature.py"
    header = (
        "from __future__ import annotations\n\n"
        "import collections.abc as cabc\nimport typing as t\n\n"
        "from .core import Command, Context, Group, Option\n"
        "from .exceptions import BadParameter\n"
        "from .types import Choice, ParamTypeValue\n\n"
        "if t.TYPE_CHECKING:\n    from .core import Parameter\n\n\n"
    )
    anchor = "from .decorators import argument as argument"
    export = f"from ._counterexample_feature import {feature} as {feature}"
    if public.count(anchor) != 1 or "from ._counterexample_feature import" in public:
        raise SystemExit("Click export layout changed or the feature already exists")
    exposed = public.replace(anchor, export + "\n" + anchor, 1)
    return patch_file(module, "", header + source) + patch_file("src/click/__init__.py", public, exposed)


def generate(args):
    if not re.fullmatch(r"[0-9a-f]{40}", args.commit):
        raise SystemExit("--commit must be a full lowercase Git SHA")
    verify_checkout(args.checkout, args.commit)
    emit_tasks(args, (args.checkout / "src/click/__init__.py").read_text())


def emit_tasks(args, public):
    args.out.mkdir(parents=True, exist_ok=True)
    destinations = [args.out / f"pallets__click-{v}-{args.seed}" for v in VARIANTS]
    if any(path.exists() for path in destinations):
        raise SystemExit("At least one output task already exists. Choose a fresh output or seed.")
    rows = []
    with tempfile.TemporaryDirectory(dir=args.out) as temporary:
        staging = Path(temporary)
        for variant, destination in zip(VARIANTS, destinations):
            began = time.perf_counter()
            rng = task_random(args.seed, variant)
            feature, contract, cases, source, _ = make_task(variant, rng)
            root = staging / destination.name
            if feature == "FallbackGroup":
                checks = (TEMPLATES / "group_checks.py").read_text()
                upstream_regressions = [
                    "tests/test_commands.py::test_invoked_subcommand",
                    "tests/test_commands.py::test_aliased_command_canonical_name",
                ]
            elif feature == "ConfigFirstOption":
                checks = (TEMPLATES / "option_checks.py").read_text()
                upstream_regressions = [
                    "tests/test_commands.py::test_default_maps",
                    "tests/test_options.py::test_multiple_envvar",
                ]
            else:
                checks = (TEMPLATES / "checks.py").read_text()
                upstream_regressions = [
                    "tests/test_normalization.py::test_choice_normalization",
                    "tests/test_basic.py::test_choice_option",
                ]
            feature_class = next(node for node in ast.parse(checks).body if isinstance(node, ast.ClassDef) and node.name == "Feature")
            names = [node.name for node in feature_class.body if isinstance(node, ast.FunctionDef)]
            if feature in {"PrefixChoice", "AliasChoice"}:
                policy = "prefix" if feature == "PrefixChoice" else "alias"
                names = [name for name in names if name.startswith((f"test_{policy}_", "test_choice_"))]
                fixture = {"class_name": feature, "cases": {entry["rule"]: entry for entry in cases}}
            else:
                fixture = cases
            pytest_test_ids = [f"{TEST_FILE}::Feature::{name}" for name in names]
            regression_class = next(node for node in ast.parse(checks).body if isinstance(node, ast.ClassDef) and node.name == "Regression")
            listed_regressions = [
                f"{TEST_FILE}::Regression::{node.name}"
                for node in regression_class.body
                if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")
            ] + upstream_regressions
            write_package(
                root, destination.name, "pallets/click", args.commit, "BSD-3-Clause", variant, args.seed,
                f"# Add {feature} to Click\n\n{contract}\n"
                "Keep existing Click behavior intact. Implement the feature in the library.\n",
                DOCKERFILE.format(upstream=UPSTREAM, commit=args.commit),
                solution_patch(feature, source, public), checks, fixture, pytest_test_ids, listed_regressions,
            )
            rows.append({
                "instance_id": destination.name, "model": None, "model_calls": 0,
                "wall_seconds": round(time.perf_counter() - began, 6), "attempts": 1,
                "n_input_tokens": 0, "n_output_tokens": 0, "n_cache_tokens": 0,
            })
        for destination in destinations:
            (staging / destination.name).rename(destination)
            print(destination)
    if args.run_log:
        args.run_log.parent.mkdir(parents=True, exist_ok=True)
        args.run_log.write_text(json.dumps({"pipeline": "counterexample-factory/0.2", "tasks": rows}, indent=2) + "\n")


def write_package(
    root, instance, repo, commit, license_id, variant, seed,
    instruction, dockerfile, solution, checks, fixture, feature_ids, regression_ids,
    runner=None,
):
    files = {
        "instruction.md": instruction,
        "task.toml": f'''version = "1.0"

[metadata]
name = "{instance}"
instance_id = "{instance}"
task = "swe-feature-implementation"
source_repo = "{repo}"
base_commit = "{commit}"
license = "{license_id}"
programming_language = "python"
variant = "{variant}"
seed = {seed}

[environment]
docker_image = ""
network_mode = "no-network"
build_timeout_sec = 600
cpus = 1
memory_mb = 2048
storage_mb = 4096

[agent]
timeout_sec = 600

[verifier]
environment_mode = "shared"
timeout_sec = 180

[rollout_baseline.oracle]
reward = 1.0

[rollout_baseline.nop]
reward = 0.0
''',
        "environment/Dockerfile": dockerfile,
        "tests/test_patch.diff": patch_file(TEST_FILE, "", checks)
                                 + patch_file(TEST_DATA, "", json.dumps(fixture, indent=2) + "\n"),
        "tests/fail_to_pass.json": json.dumps(feature_ids, indent=2) + "\n",
        "tests/pass_to_pass.json": json.dumps(regression_ids, indent=2) + "\n",
        "solution/solve.sh": (TEMPLATES / "solve.sh").read_text(),
        "solution/patch.diff": solution,
    }
    for name in ("test.sh", "grade.py", "run_script.sh", "parser.py"):
        files[f"tests/{name}"] = (TEMPLATES / name).read_text()
    if runner is not None:
        files["tests/run_script.sh"] = runner
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        if name.endswith(".sh"):
            path.chmod(0o755)



def audit(args):
    if not (args.click_source / "types.py").is_file():
        raise SystemExit("--click-source must point to the Click package directory")
    tasks = sorted(args.dataset.glob("pallets__click-*/task.toml"))
    if not tasks:
        raise SystemExit("No generated tasks found")

    def run_checks(source_root, suite):
        return subprocess.run(
            [sys.executable, str(source_root / TEST_FILE), "-v", suite],
            cwd=source_root,
            env={**os.environ, "PYTHONPATH": str(source_root / "src"), "PYTHONDONTWRITEBYTECODE": "1"},
            capture_output=True,
            text=True,
        )

    rows = []
    for metadata in tasks:
        task = metadata.parent.resolve()
        config = tomllib.loads(metadata.read_text())["metadata"]
        variant = config["variant"]
        _, _, _, _, mutations = make_task(variant, task_random(config["seed"], variant))
        original = (task / "solution/patch.diff").read_text()
        implementations = {"baseline": None, "reference": original}
        for name, (old, new) in mutations.items():
            if original.count(old) != 1:
                raise SystemExit(f"Expected one mutation site for {task.name}/{name}")
            implementations[name] = original.replace(old, new)
        for name, implementation in implementations.items():
            with tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                shutil.copytree(args.click_source, root / "src/click", ignore=shutil.ignore_patterns("__pycache__"))
                subprocess.run(["git", "apply", str(task / "tests/test_patch.diff")], cwd=root, check=True)
                if implementation is not None:
                    subprocess.run(["git", "apply", "-"], input=implementation, text=True, cwd=root, check=True)
                feature = run_checks(root, "Feature")
                regression = run_checks(root, "Regression")
                feature_pass = feature.returncode == 0
                expected = name == "reference"
                if expected:
                    feature_matches = feature_pass
                elif name == "baseline":
                    feature_matches = not feature_pass and "AttributeError" in feature.stderr
                else:
                    feature_matches = not feature_pass and "FAIL:" in feature.stderr and "ERROR:" not in feature.stderr
                rows.append({
                    "task": task.name,
                    "implementation": name,
                    "feature_pass": feature_pass,
                    "regression_pass": regression.returncode == 0,
                    "expected_result": feature_matches and regression.returncode == 0,
                    "feature_log": feature.stderr,
                    "regression_log": regression.stderr,
                })

    source_digest = hashlib.sha256()
    for path in sorted(args.click_source.rglob("*.py")):
        source_digest.update(str(path.relative_to(args.click_source)).encode())
        source_digest.update(path.read_bytes())
    report = {"mode": "host-smoke", "click_source_sha256": source_digest.hexdigest(), "results": rows}
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n")
    for row in rows:
        print(f"{row['task']:30} {row['implementation']:28} "
              f"feature={'pass' if row['feature_pass'] else 'fail'} "
              f"regression={'pass' if row['regression_pass'] else 'fail'}")
    return 0 if all(row["expected_result"] for row in rows) else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    baseline = commands.add_parser("baseline", help="Clone and verify the pinned Click revision")
    baseline.add_argument("--checkout", type=Path, default=Path(".upstream/click"))
    baseline.add_argument("--commit", default=DEMO_BASELINE)
    baseline.set_defaults(run=clone_baseline)

    generator = commands.add_parser("generate")
    generator.add_argument("--checkout", type=Path, default=Path(".upstream/click"))
    generator.add_argument("--out", type=Path, default=Path("generated_tasks"))
    generator.add_argument("--seed", type=int, default=42)
    generator.add_argument("--commit", default=DEMO_BASELINE)
    generator.add_argument("--run-log", type=Path)
    generator.set_defaults(run=generate)

    auditor = commands.add_parser("audit")
    auditor.add_argument("--dataset", type=Path, default=Path("generated_tasks"))
    auditor.add_argument("--click-source", type=Path, required=True)
    auditor.add_argument("--report", type=Path, default=Path("evidence/host-smoke.json"))
    auditor.set_defaults(run=audit)
    args = parser.parse_args()
    return args.run(args)


if __name__ == "__main__":
    raise SystemExit(main())
