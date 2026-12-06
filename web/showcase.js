const proof = document.querySelector("#proof");

try {
  const response = await fetch("/api/showcase");
  if (!response.ok) throw new Error("Cannot load recorded results.");
  const { click, markupsafe } = await response.json();
  if (click.swap) {
    document.querySelector("#click-score").textContent =
      `${click.swap.f2p_passed}/${click.swap.f2p_total} checks passed; task not solved.`;
  }
  if (markupsafe.wrong) {
    document.querySelector("#portable-score").textContent =
      `${markupsafe.wrong.f2p_passed}/${markupsafe.wrong.f2p_total} checks passed; task not solved.`;
  }
  const results = [];
  if (click.tasks) results.push(`Click: all ${click.tasks} reference patches passed, and every unchanged baseline scored zero.`);
  if (markupsafe.container) results.push("MarkupSafe: the reference passed and the unchanged baseline scored zero in Docker.");
  proof.textContent = results.join(" ") || "This checkout has no recorded runs. Open the lab or run the second-repo command below.";
} catch (error) {
  proof.textContent = "Recorded results could not be loaded.";
}
