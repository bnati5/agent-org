const test = require("node:test");
const assert = require("node:assert/strict");
const publish = require("./publish-maintenance.cjs");

function fixture(status) {
  const open = [];
  const user = { login: "github-actions[bot]" };
  const issues = {
    async getLabel() {
      if (status) throw Object.assign(new Error("label lookup"), { status });
    },
    async create(data) { open.push({ ...data, user, number: open.length + 1 }); },
    async update(data) { Object.assign(open[data.issue_number - 1], data); },
  };
  const github = {
    rest: { issues },
    paginate: { async *iterator() { yield { data: [] }; yield { data: open }; } },
  };
  const context = { repo: { owner: "org", repo: "repo" }, serverUrl: "https://github.com", runId: 1 };
  return { open, run: report => publish({ github, context, core: { warning() {} } }, report) };
}

test("missing label creates once and refreshes the unlabeled report", async () => {
  const { open, run } = fixture(404);
  await run("first");
  await run("second");
  assert.equal(open.length, 1);
  assert.deepEqual(open[0].labels, []);
  assert.match(open[0].body, /^second/);
});

test("preserve human issues, label new issues and reuse legacy bot titles", async () => {
  const { open, run } = fixture();
  open.push({ title: "Nightly maintenance findings", user: { login: "human" } });
  await run("first");
  assert.deepEqual(open[1].labels, ["maintenance"]);
  open[1].title += " 123";
  await run("second");
  assert.equal(open.length, 2);
  assert.match(open[1].body, /^second/);
});

test("unexpected API errors propagate without a create retry", async () => {
  const { open, run } = fixture(403);
  await assert.rejects(run("report"), /label lookup/);
  assert.equal(open.length, 0);
});
