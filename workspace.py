"""Local workspace for generating and validating Counterexample Factory datasets."""

import argparse
from collections import Counter
from datetime import datetime, timezone
from functools import partial
import hashlib
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.metadata
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import tomllib
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import urlopen
import uuid
from zipfile import ZIP_DEFLATED, ZipFile

import factory
import verify

ROOT = Path(__file__).resolve().parent
COMMIT = factory.DEMO_BASELINE
MANIFEST = ROOT / "evidence/click-baseline-blobs.json"
DEMO = "sample-42"
DEMO_HARBOR = ROOT / "evidence/harbor-42" / "baselines.json"
TASKS = {
    "prefix-1": ("Single-character abbreviations", "Prefix matching", "Accept a unique normalized prefix from one character.", "⌁"),
    "prefix-2": ("Minimum-length abbreviations", "Prefix matching", "Require at least two normalized characters.", "⌁"),
    "prefix-choice": ("Unique prefix matching", "Prefix matching", "Accept unambiguous prefixes at a generated minimum length.", "⌁"),
    "alias-canonical-wins": ("Canonical alias priority", "Alias resolution", "Keep canonical tokens when aliases collide.", "⇄"),
    "alias-reject-conflict": ("Conflicting alias rejection", "Alias resolution", "Reject aliases that map a canonical token to a different choice.", "⇄"),
    "config-first-option": ("Config-first options", "Source precedence", "Give config precedence over environment values.", "≡"),
    "fallback-group": ("Unknown-command fallback", "Command routing", "Route unknown command words to a registered fallback.", "↪"),
}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def read_json(path, default=None):
    if not path.is_file():
        return default
    return json.loads(path.read_text())


def write_json(path, value):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, indent=2) + "\n")
    temp.replace(path)


def installed(name):
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def validate_snapshot(path):
    manifest = read_json(MANIFEST)
    if manifest["commit"] != COMMIT:
        raise ValueError("The source manifest does not match the pinned commit.")
    for entry in manifest["blobs"]:
        file = path / entry["path"]
        if not file.is_file():
            raise ValueError(f"Baseline file missing: {entry['path']}")
        data = file.read_bytes()
        blob = hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()
        if blob != entry["sha"] or len(data) != entry["size"]:
            raise ValueError(f"Baseline file failed hash verification: {entry['path']}")
    for directory in ("src", "tests"):
        expected = {entry["path"] for entry in manifest["blobs"] if entry["path"].startswith(directory + "/")}
        actual = {str(file.relative_to(path)) for file in (path / directory).rglob("*")
                  if file.is_file() and "__pycache__" not in file.parts and file.suffix != ".pyc"}
        if actual != expected:
            raise ValueError(f"Unexpected files in baseline {directory}. Use a clean source snapshot.")


def download_snapshot(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as temp:
        stage = Path(temp) / "snapshot"
        with urlopen(f"https://codeload.github.com/pallets/click/zip/{COMMIT}", timeout=20) as response:
            contents = response.read(12_000_001)
        if len(contents) > 12_000_000:
            raise ValueError("The upstream source archive is larger than expected.")
        with ZipFile(BytesIO(contents)) as archive:
            for entry in read_json(MANIFEST)["blobs"]:
                target = stage / entry["path"]
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(archive.read(f"click-{COMMIT}/{entry['path']}"))
        validate_snapshot(stage)
        stage.rename(path)


class Workspace:
    def __init__(self, args):
        self.runs = args.runs.resolve()
        self.runs.mkdir(parents=True, exist_ok=True)
        self.checkout = args.checkout.resolve()
        self.snapshot = args.snapshot.resolve()
        self.models = args.model
        self.lock = threading.Lock()
        self.active = None
        for record in self.history():
            if record["status"] == "running":
                self.update(record, status="failed", error="The workspace stopped before this run finished.")

    def history(self):
        records = [read_json(path) for path in self.runs.glob("*/run.json")]
        return sorted(records, key=lambda row: row["created"], reverse=True)

    def update(self, record, **changes):
        record.update(changes)
        write_json(self.runs / record["id"] / "run.json", record)

    def health(self):
        docker = shutil.which("docker")
        runtime = False
        if docker:
            try:
                runtime = subprocess.run([docker, "info", "--format", "{{.ServerVersion}}"],
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2).returncode == 0
            except (OSError, subprocess.TimeoutExpired):
                pass
        harbor = installed("harbor")
        launcher = Path(sys.executable).with_name("harbor")
        container_ready = bool(runtime and harbor and re.fullmatch(r"0\.25\.\d+", harbor) and launcher.is_file())
        return {
            "baseline": COMMIT,
            "source": "Git checkout" if self.checkout.is_dir() else "Local snapshot" if self.snapshot.is_dir() else "Fetch on first run",
            "pytest": installed("pytest"),
            "harbor": harbor,
            "docker": runtime,
            "container_ready": container_ready,
            "models": self.models,
        }

    def paths(self, rid):
        if rid == DEMO:
            return ROOT / "generated_tasks", ROOT / "evidence/seed-42-local.json", ROOT / "evidence/seed-42-mutations.json"
        folder = self.runs / rid
        return folder / "tasks", folder / "verifier.json", folder / "mutations.json"

    def get(self, rid):
        if rid == DEMO:
            dataset, _, _ = self.paths(DEMO)
            if not DEMO_HARBOR.is_file() or not all(
                (dataset / f"pallets__click-{variant}-42" / "task.toml").is_file()
                for variant in factory.VARIANTS
            ):
                return None
            return {"id": rid, "seed": 42, "mode": "harbor", "status": "complete", "stage": "complete",
                    "created": None, "source": "Verified Git checkout", "sample": True}
        return read_json(self.runs / rid / "run.json")

    def describe(self, rid):
        record = self.get(rid)
        if record is None:
            return None
        dataset, report, mutations = self.paths(rid)
        container_jobs = sorted((self.runs / rid / "jobs").glob("baselines-*/baselines.json"))
        baseline = DEMO_HARBOR if rid == DEMO else container_jobs[-1] if container_jobs else None
        score = read_json(baseline) if baseline else None
        if score is not None:
            rows = score.get("results", [])
        else:
            rows = read_json(report, {}).get("results", [])
        mutant_rows = read_json(mutations, {}).get("results", [])
        verdicts = {(row["task"], row["agent"]): row for row in rows}
        tasks = []
        for config_file in sorted(dataset.glob("*/task.toml")):
            meta = tomllib.loads(config_file.read_text())["metadata"]
            name, family, summary, symbol = TASKS[meta["variant"]]
            task = meta["instance_id"]
            oracle, nop = verdicts.get((task, "oracle")), verdicts.get((task, "nop"))
            evidence = [m for m in mutant_rows if m["task"] == task and m["implementation"] not in {"baseline", "reference"}]
            tasks.append({
                "id": task, "variant": meta["variant"], "name": name, "family": family, "summary": summary,
                "symbol": symbol, "oracle": oracle, "nop": nop, "mutations": evidence,
                "test_count": len(read_json(config_file.parent / "tests/fail_to_pass.json", [])),
            })
        result = {
            **record, "tasks": tasks, "container": score is not None,
            "benchmarks": read_json(self.runs / rid / "benchmarks.json", []),
        }
        return result

    def start(self, seed, mode):
        if type(seed) is not int or not 0 <= seed <= 999_999_999:
            raise ValueError("Seed must be an integer from 0 to 999,999,999.")
        if mode not in {"local", "harbor", "benchmark"}:
            raise ValueError("Choose a supported run mode.")
        health = self.health()
        if not health["pytest"] and mode == "local":
            raise ValueError("Install pytest==8.4.2 in the workspace’s Python environment.")
        if mode != "local" and not health["container_ready"]:
            raise ValueError("Harbor 0.25.x and a running Docker engine are required for this run.")
        if mode == "benchmark" and not self.models:
            raise ValueError("Start the workspace with a benchmark model to enable this run.")
        with self.lock:
            if self.active is not None:
                raise ValueError("A run is already in progress.")
            rid = uuid.uuid4().hex[:12]
            folder = self.runs / rid
            folder.mkdir()
            record = {"id": rid, "seed": seed, "mode": mode, "status": "running",
                      "stage": "baseline", "created": now(), "source": None}
            self.update(record)
            self.active = rid
            threading.Thread(target=self.work, args=(record, folder), daemon=True).start()
            return record.copy()

    def source(self):
        if self.checkout.exists():
            factory.verify_checkout(self.checkout, COMMIT)
            return self.checkout, "Verified Git checkout"
        if self.snapshot.exists():
            validate_snapshot(self.snapshot)
            return self.snapshot, "GitHub-verified source snapshot"
        try:
            factory.clone_baseline(argparse.Namespace(checkout=self.checkout, commit=COMMIT))
        except subprocess.CalledProcessError:
            try:
                download_snapshot(self.snapshot)
            except (URLError, OSError, ValueError, KeyError) as error:
                raise RuntimeError("Could not fetch the pinned Click baseline. Run factory.py baseline with GitHub access, or launch with --snapshot.") from error
            return self.snapshot, "GitHub-verified source snapshot"
        return self.checkout, "Verified Git checkout"

    def command(self, folder, name, args, env=None):
        log = folder / (name + ".log")
        with log.open("w") as output:
            result = subprocess.run(args, cwd=ROOT, env=env, stdout=output, stderr=subprocess.STDOUT)
        if result.returncode:
            raise RuntimeError(f"{name} exited with status {result.returncode}. See run log for details.")

    def work(self, record, folder):
        try:
            source, label = self.source()
            self.update(record, stage="generation", source=label)
            dataset = folder / "tasks"
            options = argparse.Namespace(commit=COMMIT, out=dataset, seed=record["seed"], run_log=folder / "pipeline_run.json")
            factory.emit_tasks(options, (source / "src/click/__init__.py").read_text())
            if record["mode"] == "local":
                self.update(record, stage="verification")
                # Legacy upstream tests use a parametrization iterator accepted by the pinned pytest 8.
                pytest = installed("pytest") or ""
                filter_warning = pytest.startswith("9.")
                env = {**os.environ}
                if filter_warning:
                    env["PYTEST_ADDOPTS"] = "-W ignore::pytest.PytestRemovedIn10Warning"
                self.command(folder, "verify", [
                    sys.executable, str(ROOT / "workspace.py"), "verify-source", str(dataset),
                    str(source), str(folder / "verifier.json"), label,
                ], env)
                report = folder / "verifier.json"
                results = read_json(report)
                results["pytest_version"] = pytest
                results["pytest_addopts"] = env.get("PYTEST_ADDOPTS", "")
                write_json(report, results)
            else:
                self.update(record, stage="verification")
                self.command(folder, "harbor", [sys.executable, str(ROOT / "harbor_check.py"),
                             "--dataset", str(dataset), "--jobs-dir", str(folder / "jobs")])
            self.update(record, stage="mutations")
            self.command(folder, "mutations", [sys.executable, str(ROOT / "factory.py"), "audit",
                         "--dataset", str(dataset), "--click-source", str(source / "src/click"),
                         "--report", str(folder / "mutations.json")])
            if record["mode"] == "benchmark":
                self.update(record, stage="benchmark")
                self.benchmark(folder, dataset)
            self.update(record, status="complete", stage="complete", finished=now())
        except (Exception, SystemExit) as error:
            self.update(record, status="failed", error=str(error), finished=now())
        finally:
            with self.lock:
                self.active = None

    def benchmark(self, folder, dataset):
        harbor = Path(sys.executable).with_name("harbor")
        jobs = folder / "benchmarks"
        reports = []
        tasks = {path.parent.name: TASKS[tomllib.loads(path.read_text())["metadata"]["variant"]][1]
                 for path in dataset.glob("*/task.toml")}
        for index, model in enumerate(self.models, 1):
            name = f"model-{index}"
            self.command(folder, name, [str(harbor), "run", "--path", str(dataset), "--agent", "terminus-2",
                         "--model", model, "--jobs-dir", str(jobs), "--job-name", name])
            trials = []
            for path in (jobs / name).glob("*/result.json"):
                result = read_json(path)
                task = result["task_name"]
                verifier = result.get("verifier_result") or {}
                reward = (verifier.get("rewards") or {}).get("reward")
                trials.append({"task": task, "family": tasks[task], "reward": reward,
                               "error": bool(result.get("exception_info")) or reward is None})
            if len(trials) != len(tasks) or {trial["task"] for trial in trials} != tasks.keys():
                raise RuntimeError(f"{name} did not produce one trial per generated task.")
            resolved = Counter(row["family"] for row in trials if row["reward"] == 1 and not row["error"])
            errors = Counter(row["family"] for row in trials if row["error"])
            total = Counter(row["family"] for row in trials)
            reports.append({"model": model, "trials": trials,
                            "families": [{"family": family, "resolved": resolved[family], "total": count,
                                          "errors": errors[family]}
                                         for family, count in sorted(total.items())]})
            write_json(folder / "benchmarks.json", reports)
        if any(all(trial["error"] for trial in report["trials"]) for report in reports):
            raise RuntimeError("A model produced no gradable trials. Check its credentials and Harbor logs.")

    def artifact(self, rid, task=None):
        dataset, report, mutations = self.paths(rid)
        base = self.runs / rid
        if task:
            root = dataset / task
            paths = [(file, task + "/" + str(file.relative_to(root))) for file in root.rglob("*") if file.is_file()]
        else:
            paths = [(file, "generated_tasks/" + str(file.relative_to(dataset))) for file in dataset.rglob("*") if file.is_file()]
            paths += [(file, "evidence/" + file.name) for file in (report, mutations, MANIFEST, base / "benchmarks.json", base / "run.json") if file.is_file()]
            run_log = ROOT / "pipeline_run.json" if rid == DEMO else base / "pipeline_run.json"
            if run_log.is_file():
                paths.append((run_log, run_log.name))
            if rid == DEMO:
                for file in DEMO_HARBOR.parent.rglob("*"):
                    if file.is_file():
                        paths.append((file, "evidence/" + str(file.relative_to(ROOT / "evidence"))))
            report_mode = read_json(report, {})
            for row in report_mode.get("results", []):
                suite_log = row.get("suite_log")
                if suite_log:
                    parent = (report.parent / suite_log).parent
                    for log in parent.iterdir():
                        if log.is_file():
                            paths.append((log, "evidence/" + str(log.relative_to(report.parent))))
            for run_root in (base / "jobs", base / "benchmarks"):
                for file in run_root.rglob("*"):
                    if file.is_file() and file.suffix in {".json", ".log", ".txt"}:
                        paths.append((file, "evidence/" + str(file.relative_to(base))))
        if not paths:
            return None
        output = BytesIO()
        with ZipFile(output, "w", ZIP_DEFLATED) as archive:
            for file, name in paths:
                if "__pycache__" not in file.parts and file.suffix != ".pyc":
                    archive.write(file, name)
        return output.getvalue()


class Handler(BaseHTTPRequestHandler):
    def __init__(self, *args, workspace, **kwargs):
        self.workspace = workspace
        super().__init__(*args, **kwargs)

    def send_body(self, body, content_type, status=200, filename=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(body)

    def json(self, value, status=200):
        self.send_body(json.dumps(value).encode(), "application/json; charset=utf-8", status)

    def has_local_host(self):
        return bool(re.fullmatch(r"(?:127\.0\.0\.1|localhost)(?::[0-9]+)?", self.headers.get("Host", "")))

    def do_GET(self):
        if not self.has_local_host():
            return self.json({"error": "Use the workspace's localhost address."}, 403)
        path = urlsplit(self.path).path
        web = {
            "/": ("showcase.html", "text/html"), "/showcase.css": ("showcase.css", "text/css"),
            "/showcase.js": ("showcase.js", "text/javascript"), "/workspace": ("index.html", "text/html"),
            "/styles.css": ("styles.css", "text/css"), "/app.js": ("app.js", "text/javascript"),
        }
        if path in web:
            file, kind = web[path]
            self.send_body((ROOT / "web" / file).read_bytes(), kind + "; charset=utf-8")
        elif path == "/api/workspace":
            sample = self.workspace.get(DEMO)
            runs = self.workspace.history()
            if sample is not None:
                runs.append(sample)
            self.json({"health": self.workspace.health(), "runs": runs})
        elif path == "/api/showcase":
            self.showcase()
        else:
            self.get_run(path)

    def showcase(self):
        def baselines(path):
            rows = read_json(path, {}).get("results", [])
            return len(rows) // 2 if rows and all(row["valid"] for row in rows) else 0

        alias = read_json(ROOT / "evidence/alias-replay.json", {}).get("results", [])
        swap = next((row for row in alias if row["candidate"] == "canonical-wins"
                     and row["policy"] == "reject-conflict"), None)
        replay_path = ROOT / "output/portable/markupsafe-replay.json"
        replay = read_json(replay_path)
        if replay is None:
            replay = read_json(ROOT / "evidence/markupsafe-replay.json", {})
        wrong = next((row for row in replay.get("results", [])
                      if row["implementation"] == "believable-error" and row["valid"]), None)
        self.json({
            "click": {"tasks": baselines(DEMO_HARBOR), "swap": swap},
            "markupsafe": {
                "container": bool(baselines(ROOT / "evidence/markupsafe-harbor.json")),
                "wrong": wrong,
            },
        })

    def get_run(self, path):
        match = re.fullmatch(r"/api/runs/(sample-42|[a-f0-9]{12})(?:/(.*))?", path)
        if not match:
            return self.json({"error": "Page not found."}, 404)
        rid, route = match.groups()
        record = self.workspace.get(rid)
        if record is None:
            return self.json({"error": "Run not found."}, 404)
        if not route:
            return self.json(self.workspace.describe(rid))
        dataset, _, _ = self.workspace.paths(rid)
        if route == "archive":
            if record["status"] != "complete":
                return self.json({"error": "Export is available after validation finishes."}, 409)
            data = self.workspace.artifact(rid)
            return self.send_body(data, "application/zip", filename=f"counterexample-{rid}.zip")
        if route == "log" and rid != DEMO:
            folder = self.workspace.runs / rid
            logs = "\n\n".join(f"--- {file.name} ---\n{file.read_text(errors='replace')[-10000:]}"
                               for file in sorted(folder.glob("*.log")))
            return self.json({"log": logs or "No subprocess output yet."})
        task_match = re.fullmatch(r"tasks/(pallets__click-[a-z0-9-]+)(?:/(archive))?", route)
        if task_match:
            task, archive = task_match.groups()
            folder = dataset / task
            if (folder / "task.toml").is_file():
                if archive:
                    return self.send_body(self.workspace.artifact(rid, task), "application/zip", filename=f"{task}.zip")
                return self.json({"instruction": (folder / "instruction.md").read_text(),
                                  "config": (folder / "task.toml").read_text(),
                                  "files": sorted(str(file.relative_to(folder)) for file in folder.rglob("*")
                                                  if file.is_file() and "__pycache__" not in file.parts)})
        self.json({"error": "Artifact not found."}, 404)

    def do_POST(self):
        if not self.has_local_host():
            return self.json({"error": "Use the workspace's localhost address."}, 403)
        if self.path != "/api/runs":
            return self.json({"error": "Endpoint not found."}, 404)
        origin = self.headers.get("Origin")
        if origin and origin != f"http://{self.headers.get('Host')}":
            return self.json({"error": "Run requests must come from this workspace."}, 403)
        if self.headers.get_content_type() != "application/json":
            return self.json({"error": "Expected a JSON request."}, 415)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 2048:
                raise ValueError("Run request is too large or empty.")
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError("Expected a run configuration object.")
            record = self.workspace.start(body.get("seed"), body.get("mode"))
        except (ValueError, OSError) as error:
            return self.json({"error": str(error)}, 400)
        self.json(record, HTTPStatus.ACCEPTED)


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "verify-source":
        dataset, source, report, label = sys.argv[2:]
        return verify.check(Path(dataset), Path(source), Path(report), label, COMMIT)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--checkout", type=Path, default=ROOT / ".upstream/click")
    parser.add_argument("--snapshot", type=Path, default=ROOT / ".upstream/snapshot")
    parser.add_argument("--runs", type=Path, default=ROOT / ".runs")
    parser.add_argument("--model", action="append", default=[], help="Optional Harbor model identifier. Repeat to compare two models.")
    args = parser.parse_args()
    if len(args.model) > 2:
        parser.error("Set at most two benchmark models.")
    workspace = Workspace(args)
    try:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), partial(Handler, workspace=workspace))
    except PermissionError:
        parser.exit(1, "This environment blocks binding a localhost server. Run workspace.py from a local terminal.\n")
    print(f"Counterexample Factory at http://127.0.0.1:{server.server_port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    raise SystemExit(main())
