# Test the benchmark before it judges an AI

I built **Coding Task Lab** for the Innodata AI Hackathon to answer a question that comes before any model leaderboard: **would this test suite notice if the implementation got the key rule wrong?**

A feature can look correct on the happy path, keep existing tests green, and still violate the specification. If a benchmark accepts that patch, the model’s score tells us more about the grader’s blind spots than the model’s ability. So I gave the grader known right answers, unchanged code, and believable mistakes before using it to evaluate a solver.

The result is a Python pipeline that emits Harbor tasks for a pinned copy of Click, plus a separate MarkupSafe recipe that uses the same packager and grader. The project includes a CLI and a small local browser workspace. You can run the validation without calling a model.

## One input, two specifications

The clearest example uses Click’s option parsing. Both tasks receive `--mode DEPLOY`. After normalization, `DEPLOY` matches the canonical choice `deploy`, but an alias also points that spelling to a different choice.

- **Canonical-priority policy:** accept the canonical value and print `deploy`.
- **Reject-conflict policy:** reject the input because the two matches disagree.

Both policies are reasonable. The question is whether the implementation follows the one it was given. The task generator shares the alias fixtures and changes the expected outcome for the collision. Here is a reduced version of the behavioral test, intended to run against a checkout with the proposed `AliasChoice` implementation:

```python
import click
from click.testing import CliRunner


@click.command()
@click.option(
    "--mode",
    type=click.AliasChoice(
        ["deploy", "stage"], aliases={"deploy": "stage"}, case_sensitive=False
    ),
    required=True,
)
def cli(mode):
    click.echo(mode)


result = CliRunner().invoke(cli, ["--mode", "DEPLOY"])

# On the reject-conflict task:
assert result.exit_code == 2, result.output
```

Swap in the canonical-priority implementation and the assertion says `0 != 2 : deploy`. It’s a concrete failure: the patch accepted an input that the contract said to reject. Under the packaged grader, each reference scored **11/11** on its own contract and **10/11** on the other. The sole failed check was the collision test; the listed regressions still passed.

I also replayed a separately written canonical-priority implementation. It uses the original `Choice.convert` for canonical values and consults its alias mapping only after that lookup fails. It passed the canonical-priority contract. That is evidence that the grader accepted a different implementation structure. It was not a blinded external review.

## From a repository to a runnable task

```mermaid
flowchart LR
    C["Pinned Git checkout"] --> V["Verify origin, SHA, and clean state"]
    V --> G["Generate the task"]
    R["Feature policy or repo recipe"] --> G
    S["Seed"] --> G
    G --> P["Harbor package"]
    P --> O["Oracle: apply the reference patch"]
    P --> N["No-op: leave the checkout unchanged"]
    P --> W["Wrong-patch replay or focused mutation audit"]
    O --> T["Packaged pytest grader"]
    N --> T
    W --> U["Targeted behavior checks"]
    T --> E["Reward, failed tests, and logs"]
    U --> E
    E --> UI["CLI, localhost workspace, or export"]
```

The generator verifies the origin and full commit SHA, then uses the checkout to build unified diffs against real source files. Each package includes the feature contract, reference patch, behavioral test patch, Dockerfile, and scripts Harbor needs. The Dockerfile checks out the pinned revision again inside the image. A reproducible task needs both a consistent spec and a consistent starting point.

I wrote the feature catalog and tests as templates. There is no model call in package generation. The seed controls the fixture data and can also select a rule. In the prefix-choice task, seed 42 requires a minimum of three normalized characters; seed 43 requires one. The instructions, implementation, and tests all reflect the same threshold. That is more useful than generating five copies of a task with renamed labels.

Two runs with the same seed and pinned checkout produced identical task files. Telemetry lives outside the task packages so a changing wall-clock measurement doesn’t change the task itself. The [CI workflow](../.github/workflows/harbor.yml) does the same comparison before running Harbor.

## How the grader avoids guessing

The generated package declares two sets of pytest node IDs:

- **Feature checks** (`fail_to_pass.json`) describe the new behavior. They should fail on unchanged code and pass on the reference.
- **Regression checks** (`pass_to_pass.json`) describe behaviors that must keep working. The packaged grader runs the wider upstream suite as well.

The pytest plugin records outcomes by node ID rather than extracting counts from a terminal summary. The grader checks whether expected IDs are missing or pytest terminated unexpectedly. Those cases are infrastructure errors, not evidence that a coding agent failed. Once the results are valid, the scoring rule is straightforward:

```python
feature_passes = sum(results[node] == "PASSED" for node in feature_ids)
regressions_pass = all(results[node] == "PASSED" for node in regression_ids)

if not regressions_pass or upstream_failures:
    reward = 0.0
else:
    reward = feature_passes / len(feature_ids)

resolved = reward == 1.0
```

That distinction matters when reporting mutation results. A wrong patch can pass most requirements and earn partial credit. In the alias replay it scored `10/11`, but it did not resolve the task. The [full grader](../templates/grade.py) writes that numerical reward and its supporting details separately.

The toolchain is intentionally small: Python, Git, pytest, Bash, and Harbor/Docker for container trials. The browser workspace uses Python’s HTTP server on loopback and plain HTML, CSS, and JavaScript. It reads structured run results, so the judge-facing showcase stays simple while the lab exposes the spec, failed assertions, and evidence exports.

## Portability: same grader, different repository

For [MarkupSafe](https://github.com/pallets/markupsafe), I wrote a task about joining ordinary strings with values already marked as HTML. The rules require escaping plain strings without escaping existing `Markup` a second time.

The [reference](../recipes/markupsafe/reference.py) reuses MarkupSafe’s handling of separators and joined items:

```python
return escape(separator).join(values)
```

The believable mistake converts every item to `str` first:

```python
return escape(separator).join(str(value) for value in values)
```

That throws away the information that `Markup("<b>OK</b>")` is already marked up. The wrong patch produces `&lt;b&gt;OK&lt;/b&gt; done` instead of `<b>OK</b> done`. In a browser the user sees the tag characters instead of a bold label. The wrong patch passed **4/5** checks; the check for preserving existing markup caught it. Harbor validated the reference at `1.0` and unchanged code at `0.0`.

To replay it from your checkout:

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install pytest==8.4.2
.venv/bin/python portable.py recipes/markupsafe \
  --check output/portable/markupsafe-replay.json
```

The portable path accepts a recipe with a pinned GitHub repository, a feature spec, a patch, and pytest tests. For a simple insertion, it can generate the patch from an anchor and a reference snippet; a recipe can supply a multi-file diff instead. A custom Dockerfile and runner accommodate different Python layouts. The recipe still needs to know how that repository works. Supporting a second language means adapting its test runner to return the same feature/regression outcomes, not just changing a URL.

## What we measured, and what we didn’t

| Check | Recorded result |
| --- | --- |
| Click, seed 42 and seed 43 | For each seed, five reference runs at `1.0` and five unchanged runs at `0.0` |
| Listed Click regressions | All passed across both baselines for each seed |
| Focused Click wrong-patch audit | Each of 15 deliberate wrong patches per seed failed a feature assertion |
| Cross-policy alias replay | Swapped references failed exactly the collision check |
| MarkupSafe portability | Oracle `1.0`, no-op `0.0`, and a local wrong-patch replay at `4/5` |

One practical bug surfaced while running local replays concurrently: Click’s pager tests use a fixed filename in the temp directory. Independent verifier processes could collide on that file and report false regressions. The grader now gives each pytest process its own temporary directory. That’s a useful reminder: a reproducibility problem can come from the test environment even when the code under test hasn’t changed.

These runs establish that the demonstrated graders detect the mistakes we tried. They say nothing about a model’s solve rate. The workspace can run exploratory Terminus-2 benchmarks with configured credentials, but the submitted evaluation didn’t measure model difficulty.

## Where I’d take it next

I’d add **independent implementations as a regular check** instead of doing one-off replays. Then I’d build one non-Python adapter and compare how well the scoring model carries over. On the reporting side, I want the output to answer “Which rule did the solver miss?” before presenting an aggregate percentage.

The goal is simple: **test the benchmark before it judges an AI.**

[Get started or contribute](../README.md#quick-start)

Built by [Harish Kotra](https://harishkotra.me) · [Checkout my other builds](https://dailybuild.xyz)
