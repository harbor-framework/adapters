const { test } = require("node:test");
const assert = require("node:assert/strict");
const { handle, linkedRevision } = require("../.github/scripts/oracle-request.cjs");
const url = "https://github.com/harbor-framework/harbor-datasets/pull/";
const sha = "a".repeat(40);

function fixture() {
  const outputs = {}, posted = [];
  const pr = { state: "open", base: {ref: "main"}, head: {sha}, changed_files: 1, body: "" };
  const context = {
    actor: "tester", repo: {owner: "harbor-framework", repo: "adapters"}, runId: 9,
    payload: {
      action: "created", repository: { default_branch: "main" },
      issue: { number: 8, pull_request: {} },
      comment: { body: "/check-adapter-oracle", user: { login: "tester", type: "User" } }
    }
  };
  const github = {
    paginate: async () => [{ filename: "src/tiny-demo/adapter.py" }],
    rest: {
      repos: {
        getCollaboratorPermissionLevel: async () => ({ data: {permission: "write"} }),
        getContent: async () => ({data: url + "238"})
      },
      pulls: {get: async ({repo}) => ({data: repo === "adapters" ? pr : {head: {sha: "b".repeat(40)}}})},
      issues: {createComment: async ({body}) => posted.push(body)}
    }
  };
  const core = { setOutput: (k, v) => {outputs[k] = v;} };
  return { context, github, core, outputs, posted, pr };
}

process.env.GITHUB_RUN_ATTEMPT = "1";

test("one trusted reply and two immutable pins", async () => {
  const f = fixture();
  await handle(f);
  assert.deepEqual(f.outputs, {name: "tiny-demo", sha, dataset: "b".repeat(40)});
  assert.equal(f.posted.length, 1);
  assert.match(f.posted[0], /actions\/runs\/9/);
});

test("ignore edits, non-PRs, command suffixes, closed PRs and unauthorized users", async () => {
  for (const edit of [
    f => f.context.payload.action = "edited",
    f => f.context.payload.issue.pull_request = null,
    f => f.context.payload.comment.body += " extra",
    f => f.context.actor = "other",
    f => f.pr.state = "closed",
    f => f.github.rest.repos.getCollaboratorPermissionLevel = async () => ({data:{permission:"read"}})
  ]) {
    const f = fixture();
    edit(f);
    await handle(f);
    assert.deepEqual(f.outputs, {});
    assert.deepEqual(f.posted, []);
  }
});

test("no guess when dataset links disagree", async () => {
  assert.equal(linkedRevision(url + "238", url + "238"), "pull/238");
  assert.equal(linkedRevision("", ""), null);
  const f = fixture();
  f.pr.body = url + "123";
  await handle(f);
  assert.equal(f.outputs.dataset, "");
  assert.match(f.posted[0], /pending/);
});

test("a changed head triggers no run or post", async () => {
  const f = fixture();
  const fetch = f.github.rest.pulls.get;
  let calls = 0;
  f.github.rest.pulls.get = async params => {
    if (params.repo === "adapters" && ++calls === 2) f.pr.head.sha = "c".repeat(40);
    return fetch(params);
  };
  await assert.rejects(() => handle(f), /PR changed/);
  assert.deepEqual(f.outputs, {});
  assert.deepEqual(f.posted, []);
});

test("a rerun cannot reuse an old request", async () => {
  const f = fixture();
  process.env.GITHUB_RUN_ATTEMPT = "2";
  try {
    await handle(f);
    assert.deepEqual(f.outputs, {});
    assert.deepEqual(f.posted, []);
  } finally {
    process.env.GITHUB_RUN_ATTEMPT = "1";
  }
});

test("one changed project with a pinned tree", async () => {
  const f = fixture();
  f.github.paginate = async () => [{ filename: "src/other_project/pyproject.toml" }];
  f.github.rest.repos.getContent = async ({path}) => {
    assert.equal(path, "src/other_project/README.md");
    return {data: url.replace("pull/", "tree/") + sha + "/datasets/other_project"};
  };
  await handle(f);
  assert.deepEqual(f.outputs, {name: "other_project", sha, dataset: sha});
});

test("ambiguous, incomplete and unsafe paths start no trials", async () => {
  for (const names of [["a","b"], [".."], ["a b"], ["a\nb"], []]) {
    const f = fixture();
    f.github.paginate = async () => names.map(n => ({filename: "src/" + n + "/README.md"}));
    f.pr.changed_files = names.length;
    await handle(f);
    assert.deepEqual(f.outputs, {});
  }
});

test("angle brackets around a dataset PR are valid Markdown", () => {
  assert.equal(linkedRevision("<" + url + "232>", ""), "pull/232");
});
