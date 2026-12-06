const $ = (selector) => document.querySelector(selector);
const view = $("#view");
const runDialog = $("#run-dialog");
const taskDialog = $("#task-dialog");
const state = { current: null, run: null, runs: [], health: {}, detail: null, timer: null };
const pages = { overview: "Overview", tasks: "Task library", runs: "Run history", guide: "Methodology" };
const steps = [
  ["baseline", "Verify source"], ["generation", "Generate tasks"], ["verification", "Check rewards"],
  ["mutations", "Test wrong patches"], ["benchmark", "Benchmark models"],
];
const modeName = { local: "Local verifier", harbor: "Harbor containers", benchmark: "Model benchmark" };
const matrixLabels = { "prefix-1": "Prefix 1", "prefix-2": "Prefix 2", "prefix-choice": "Prefix choice", "alias-canonical-wins": "Alias priority", "alias-reject-conflict": "Alias reject", "config-first-option": "Config first", "fallback-group": "Group fallback" };

function escapeHTML(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[char]);
}

async function api(path, options) {
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "The workspace could not complete this request.");
  return data;
}

function say(message) {
  $("#announcement").textContent = message;
}

function page() {
  const target = location.hash.slice(1);
  return Object.hasOwn(pages, target) ? target : "overview";
}

function pill(text, tone = "") {
  return `<span class="pill ${tone}">${escapeHTML(text)}</span>`;
}

function status(run) {
  if (run.status === "running") return pill("Running", "running");
  if (run.status === "complete") return pill("Validated", "good");
  return pill("Failed", "bad");
}

function enabledExport() {
  const link = $("#export");
  link.hidden = state.run?.status !== "complete";
  if (link.hidden) link.removeAttribute("href");
  else link.href = `/api/runs/${state.current}/archive`;
}

function modeText(run) {
  if (run.container) return "Harbor container evidence";
  if (run.sample) return "Recorded local evidence";
  return modeName[run.mode] || "Evaluation";
}

function matrixCell(accepted) {
  if (accepted == null) return '<span class="matrix-cell">·</span>';
  return accepted ? '<span class="matrix-cell accepted">✓</span>' : '<span class="matrix-cell rejected">×</span>';
}

function matrix(run) {
  const rows = run.tasks.map((task) => {
    const verdict = (row) => row?.reward == null ? null : row.reward === 1;
    const mutations = task.mutations.slice(0, 3).map((test) => matrixCell(test.feature_pass));
    while (mutations.length < 3) mutations.push(matrixCell(null));
    return `<span class="matrix-label">${escapeHTML(matrixLabels[task.variant])}</span>${matrixCell(verdict(task.oracle))}${matrixCell(verdict(task.nop))}${mutations.join("")}`;
  });
  return `<div class="hero-matrix" aria-hidden="true">
    <div class="matrix-heading"><strong>Verifier matrix</strong><small>5 tasks × 5 implementations</small></div>
    <div class="matrix-grid"><span></span><span class="matrix-label">Ref.</span><span class="matrix-label">No-op</span><span class="matrix-label">M1</span><span class="matrix-label">M2</span><span class="matrix-label">M3</span>
    ${rows.join("") || '<span class="matrix-label">Pending</span>'}
    </div>
    <div class="legend"><span><i></i>Accepted</span><span><i></i>Rejected</span></div>
  </div>`;
}

function metrics(run) {
  const items = [
    ["Generated tasks", run.tasks.length, "Harbor-format packages"],
    ["References accepted", run.tasks.filter((task) => task.oracle?.reward === 1).length, "Reward = 1.0"],
    ["Wrong patches caught", run.tasks.flatMap((task) => task.mutations).filter((m) => !m.feature_pass && m.expected_result).length, "Failed a focused feature assertion"],
    ["Regressions passed", run.tasks.flatMap((task) => [task.oracle, task.nop]).reduce((n, row) => n + (row?.p2p_passed || 0), 0), "Across oracle and no-op"],
  ];
  return `<div class="metrics">${items.map(([label, count, description]) => `<div class="metric"><p>${label}</p><strong>${count}</strong><small>${description}</small></div>`).join("")}</div>`;
}

function taskTable(tasks) {
  if (!tasks.length) return '<div class="empty"><p>No tasks match this view.</p></div>';
  return `<div class="table-panel"><div class="table-scroll" tabindex="0" role="region" aria-label="Task results table">
    <table><caption class="sr-only">Generated task results</caption><thead><tr><th scope="col">Task</th><th scope="col">Family</th><th scope="col">Reference</th><th scope="col">No-op</th><th scope="col">Mutations caught</th></tr></thead><tbody>
    ${tasks.map((task) => {
      const caught = task.mutations.filter((m) => !m.feature_pass && m.expected_result).length;
      const oracle = task.oracle ? (task.oracle.reward === 1 ? pill("✓ Pass", "good") : pill("Failed", "bad")) : "—";
      const nop = task.nop ? (task.nop.reward === 0 ? pill("× Rejected", "running") : pill("Accepted", "bad")) : "—";
      return `<tr><th scope="row"><button type="button" class="task-link" data-task="${escapeHTML(task.id)}"><span class="task-icon" aria-hidden="true">${escapeHTML(task.symbol)}</span>${escapeHTML(task.name)}</button></th>
      <td class="family">${escapeHTML(task.family)}</td><td>${oracle}</td><td>${nop}</td><td class="numeric">${task.mutations.length ? `${caught}/${task.mutations.length}` : "—"}</td></tr>`;
    }).join("")}</tbody></table></div>
    <p class="table-foot">${tasks.length} ${tasks.length === 1 ? "task" : "tasks"} <span aria-hidden="true">·</span> Select a task to inspect its contract and evidence.</p></div>`;
}

function progress(run) {
  if (run.status === "complete") return "";
  const index = steps.findIndex(([step]) => step === run.stage);
  const visible = run.mode === "benchmark" ? steps : steps.slice(0, 4);
  const text = run.status === "failed" ? "Run failed" : "Evaluation in progress";
  return `<section class="run-progress" aria-label="${text}"><h2>${text}</h2>
    <p class="${run.error ? "error" : ""}">${escapeHTML(run.error || "This view updates as generation and checks finish.")}</p>
    <div class="steps">${visible.map(([step, label], i) => `<span class="progress-step ${i === index ? "active" : i < index ? "done" : ""}" ${i === index ? 'aria-current="step"' : ""}>${escapeHTML(label)}</span>`).join("")}</div>
    <button type="button" class="text-button" data-log>Show run log</button>
    <pre id="run-log" hidden></pre></section>`;
}

function benchmarkPanel(run) {
  if (!run.benchmarks.length) return "";
  return `<section class="guide-block"><h2>Model benchmark</h2><div class="table-scroll" tabindex="0" role="region" aria-label="Model benchmark results"><table><caption class="sr-only">Tasks resolved by model and family</caption>
    <thead><tr><th scope="col">Model</th><th scope="col">Task family</th><th scope="col">Resolved</th><th scope="col">Trial errors</th></tr></thead><tbody>
    ${run.benchmarks.flatMap((report) => report.families.map((item) => `<tr><td>${escapeHTML(report.model)}</td><td>${escapeHTML(item.family)}</td><td>${item.resolved}/${item.total}</td><td>${item.errors ?? 0}</td></tr>`)).join("")}
    </tbody></table></div></section>`;
}

function overview(run) {
  const sha = state.health.baseline || "";
  return `<div class="run-meta">${status(run)}<span class="seed">Seed ${run.seed}</span><span>${modeText(run)}</span>
    <a class="commit" href="https://github.com/pallets/click/commit/${escapeHTML(sha)}">pallets/click @ ${escapeHTML(sha.slice(0, 7))}</a></div>
    ${progress(run)}
    <section class="hero"><div><h1>Can the verifier catch a wrong patch?</h1><p>Generate feature tasks for Pallets Click and test the evidence before benchmarking coding agents.</p></div>${matrix(run)}</section>
    ${metrics(run)}
    <section><div class="section-title"><div><h2>Generated tasks</h2><p>Explore the contracts and verifier outcomes for this run.</p></div><a href="#tasks" class="text-button">Task library ↗</a></div>
    ${taskTable(run.tasks)}</section>${benchmarkPanel(run)}`;
}

function library(run) {
  const families = [...new Set(run.tasks.map((task) => task.family))].sort();
  return `<header class="page-heading"><h1>Task library</h1><p>Inspect the feature contract, package files, and counterexamples for seed ${run.seed}.</p></header>
    <div class="task-controls"><label>Search tasks<input id="task-query" type="search" placeholder="Search by name or rule"></label>
    <label>Family<select id="task-filter"><option value="">All families</option>${families.map((f) => `<option>${escapeHTML(f)}</option>`).join("")}</select></label></div>
    <div id="task-results">${taskTable(run.tasks)}</div>`;
}

function history() {
  const formatTime = (day) => day ? new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(new Date(day)) : "Recorded example";
  return `<header class="page-heading"><h1>Run history</h1><p>Open a saved run or return to the recorded example.</p></header>
    <div class="table-panel"><div class="table-scroll" tabindex="0" role="region" aria-label="Run history table"><table>
    <caption class="sr-only">Run history</caption><thead><tr><th scope="col">Run</th><th scope="col">Mode</th><th scope="col">Created</th><th scope="col">Status</th></tr></thead>
    <tbody>${state.runs.map((run) => `<tr><td><button class="task-link" type="button" data-run="${run.id}"><span class="task-icon" aria-hidden="true">◷</span> Seed ${run.seed}</button></td><td>${escapeHTML(modeName[run.mode])}</td><td>${escapeHTML(formatTime(run.created))}</td><td>${status(run)}</td></tr>`).join("")}</tbody>
    </table></div></div>`;
}

function guide() {
  const { health } = state;
  return `<header class="page-heading"><h1>Methodology</h1><p>How a task moves from source code to usable benchmark evidence.</p></header>
    <section class="guide-block"><h2>Pinned source</h2><p>Each package builds Pallets Click at <code>${escapeHTML(health.baseline)}</code>. A generation run checks the Git revision or verifies the source snapshot against GitHub blob hashes.</p></section>
    <section class="guide-block"><h2>Three validation checks</h2><ul><li>The reference implementation must score 1.0.</li><li>The unchanged implementation must score 0.0 with all listed regressions passing.</li><li>Deliberately wrong patches must fail at least one targeted assertion.</li></ul><p>Runs include the upstream Click tests. The verifier writes structured rewards and test outcomes.</p></section>
    <section class="guide-block"><h2>Runtime status</h2><p>Source: ${escapeHTML(health.source)}. Local pytest: ${escapeHTML(health.pytest || "unavailable")}. Harbor: ${escapeHTML(health.harbor || "unavailable")}. Docker: ${health.docker ? "ready" : "unavailable"}.</p><p>Optional models: ${escapeHTML(health.models?.join(", ") || "none configured")}.</p></section>`;
}

function render() {
  const current = page();
  $("#breadcrumb").textContent = pages[current];
  document.querySelectorAll("nav [data-page]").forEach((link) => {
    if (link.dataset.page === current) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
  enabledExport();
  $("#new-run").disabled = state.runs.some((run) => run.status === "running");
  const renderers = { overview, tasks: library, runs: history, guide };
  view.innerHTML = state.run || current === "guide"
    ? renderers[current](state.run)
    : `<header class="page-heading"><h1>${pages[current]}</h1><p>No evaluations yet. Select New run to generate and validate your first batch.</p></header>`;
}

function filterTasks() {
  const query = $("#task-query").value.trim().toLowerCase();
  const family = $("#task-filter").value;
  const matches = state.run.tasks.filter((task) => (!family || task.family === family) &&
    `${task.name} ${task.family} ${task.summary}`.toLowerCase().includes(query));
  $("#task-results").innerHTML = taskTable(matches);
  say(`${matches.length} matching tasks`);
}

async function selectRun(id, toOverview = false) {
  clearTimeout(state.timer);
  state.current = id;
  const selected = await api(`/api/runs/${id}`);
  if (id !== state.current) return;
  state.run = selected;
  if (toOverview && page() !== "overview") location.hash = "overview";
  render();
  if (state.runs.some((row) => row.status === "running")) schedule();
}

function schedule() {
  clearTimeout(state.timer);
  state.timer = setTimeout(async () => {
    try {
      const previous = state.run;
      const id = state.current;
      const active = state.runs.find((row) => row.status === "running");
      const run = await api(`/api/runs/${id}`);
      if (id !== state.current) return;
      state.run = run;
      if (active && active.id !== id) {
        const latest = await api(`/api/runs/${active.id}`);
        state.runs = state.runs.map((row) => row.id === latest.id ? latest : row);
        if (active.status !== latest.status) render();
      } else {
        state.runs = state.runs.map((row) => row.id === id ? run : row);
      }
      if (run.stage !== previous.stage || run.status !== previous.status || run.tasks.length !== previous.tasks.length) {
        render();
        say(run.status === "complete" ? "Evaluation complete." : run.status === "failed" ? "Evaluation failed. Run log is available." : steps.find(([id]) => id === run.stage)?.[1] || "Evaluation in progress.");
      }
      if (state.runs.some((row) => row.status === "running")) schedule();
    } catch (error) {
      say(error.message);
      schedule();
    }
  }, 1200);
}

function markdown(text) {
  const inline = (line) => escapeHTML(line).replace(/`([^\x60]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  const chunks = text.trim().split(/\n\n+/);
  return chunks.map((chunk) => {
    const lines = chunk.split("\n");
    if (lines.every((line) => line.startsWith("- "))) {
      return `<ul>${lines.map((line) => `<li>${inline(line.slice(2))}</li>`).join("")}</ul>`;
    }
    return chunk.startsWith("# ") ? `<h3>${inline(chunk.slice(2))}</h3>` : `<p>${inline(chunk)}</p>`;
  }).join("");
}

function showDetail(section) {
  const detail = state.detail;
  if (!detail) return;
  taskDialog.querySelectorAll("[data-detail]").forEach((button) => {
    button.setAttribute("aria-pressed", String(button.dataset.detail === section));
  });
  const box = $("#detail-content");
  if (!detail.data) {
    box.textContent = detail.error || "Loading task…";
    return;
  }
  if (section === "contract") box.innerHTML = markdown(detail.data.instruction);
  if (section === "package") box.innerHTML = `<h3>Package files</h3><ul>${detail.data.files.map((file) => `<li><code>${escapeHTML(file)}</code></li>`).join("")}</ul><details><summary>Task configuration</summary><pre>${escapeHTML(detail.data.config)}</pre></details>`;
  if (section === "evidence") {
    const { oracle, nop, test_count: count, mutations } = detail.task;
    const score = (row) => row ? Number(row.reward).toFixed(1) : "Pending";
    box.innerHTML = `<p><strong>Reference reward</strong> ${score(oracle)}<br><strong>No-op reward</strong> ${score(nop)}<br><strong>Feature checks</strong> ${count}</p>
      <h3>Deliberately wrong implementations</h3>
      ${mutations.map((result) => `<details><summary>${escapeHTML(result.implementation)} ${result.feature_pass ? pill("Accepted", "bad") : pill("Rejected", "good")}</summary><pre>${escapeHTML(result.feature_log)}</pre></details>`).join("") || "<p>Mutation results will appear here after the audit.</p>"}`;
  }
}

async function openTask(id) {
  const task = state.run.tasks.find((item) => item.id === id);
  if (!task) return;
  const path = `/api/runs/${state.current}/tasks/${id}`;
  const detail = { task, data: null };
  state.detail = detail;
  $("#task-title").textContent = task.name;
  $("#task-family").textContent = task.family;
  $("#task-export").href = path + "/archive";
  showDetail("contract");
  taskDialog.showModal();
  try {
    detail.data = await api(path);
  } catch (error) {
    detail.error = error.message;
  }
  if (state.detail === detail) showDetail(taskDialog.querySelector('[aria-pressed="true"]').dataset.detail);
}

function updateMode() {
  const mode = $("#mode").value;
  const descriptions = {
    local: "Run the packaged grader against verified source and the upstream suite.",
    harbor: "Build task images and run the oracle and no-op in Harbor.",
    benchmark: "After baseline validation, spend model API credits on one trial per task and configured model.",
  };
  $("#mode-help").textContent = descriptions[mode];
  $("#start-run").disabled = (mode === "local" && !state.health.pytest) ||
    (mode !== "local" && !state.health.container_ready) ||
    (mode === "benchmark" && !state.health.models.length);
  if ($("#start-run").disabled) $("#mode-help").textContent += mode === "local" ? " Install pytest to enable this mode." : " This mode needs Docker, Harbor 0.25.x, and a model for benchmark runs.";
}

function openRunDialog() {
  $("#form-error").hidden = true;
  $("#seed").value = state.run ? (state.run.seed + 1) % 1000000000 : 42;
  $("#mode").value = state.health.pytest ? "local" : state.health.container_ready ? "harbor" : "local";
  updateMode();
  runDialog.showModal();
}

$("#new-run").addEventListener("click", openRunDialog);
$("#mode").addEventListener("change", updateMode);
$("#run-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  $("#start-run").disabled = true;
  $("#form-error").hidden = true;
  try {
    const run = await api("/api/runs", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ seed: $("#seed").valueAsNumber, mode: $("#mode").value }),
    });
    state.runs.unshift(run);
    runDialog.close();
    await selectRun(run.id, true);
    say("Evaluation started.");
  } catch (error) {
    if (runDialog.open) {
      $("#form-error").textContent = error.message;
      $("#form-error").hidden = false;
    } else {
      say(error.message);
    }
  } finally {
    updateMode();
  }
});

document.addEventListener("click", async (event) => {
  const button = event.target.closest("button");
  if (!button) return;
  const { close, task, detail, run, log } = button.dataset;
  if (close) document.getElementById(close).close();
  if (task) await openTask(task);
  if (detail) showDetail(detail);
  if (run) {
    try { await selectRun(run, true); } catch (error) { say(error.message); }
  }
  if (log !== undefined) {
    const destination = $("#run-log");
    destination.hidden = !destination.hidden;
    button.textContent = destination.hidden ? "Show run log" : "Hide run log";
    if (!destination.hidden) {
      try { destination.textContent = (await api(`/api/runs/${state.current}/log`)).log; }
      catch (error) { destination.textContent = error.message; }
    }
  }
});

view.addEventListener("input", (event) => {
  if (["task-query", "task-filter"].includes(event.target.id)) filterTasks();
});
window.addEventListener("hashchange", render);

try {
  const data = await api("/api/workspace");
  state.health = data.health;
  state.runs = data.runs;
  if (state.runs.length) await selectRun(state.runs[0].id);
  else render();
} catch (error) {
  view.textContent = error.message;
  $("#new-run").disabled = true;
  $("#export").hidden = true;
}
