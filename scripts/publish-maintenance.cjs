const fs = require("node:fs");

module.exports = async function publish({ github, context, core }, report = fs.readFileSync("runtime/maintenance/latest.md", "utf8")) {
  const { repo, runId, serverUrl } = context;
  const { issues } = github.rest;
  const title = "Nightly maintenance findings";
  const url = `${serverUrl}/${repo.owner}/${repo.repo}/actions/runs/${runId}`;
  const body = `${report}\n\n[Run and maintenance-report artifact](${url})`;

  // Include legacy numbered titles and unlabeled issues. Never overwrite human reports.
  for await (const { data } of github.paginate.iterator(issues.listForRepo, {
    ...repo, state: "open", creator: "github-actions[bot]", per_page: 100,
  })) {
    const existing = data.find(issue => !issue.pull_request &&
      issue.user.login === "github-actions[bot]" &&
      /^Nightly maintenance findings(?: [0-9]+)?$/.test(issue.title));
    if (existing) {
      await issues.update({ ...repo, issue_number: existing.number, title, body });
      return;
    }
  }

  const labels = [];
  try {
    await issues.getLabel({ ...repo, name: "maintenance" });
    labels.push("maintenance");
  } catch (error) {
    if (error.status !== 404) throw error;
    core.warning("Missing maintenance label; opening an unlabeled issue.");
  }
  await issues.create({ ...repo, title, body, labels });
};
