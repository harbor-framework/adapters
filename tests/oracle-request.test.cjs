const { test } = require("node:test");
const assert = require("node:assert/strict");
const { handle, candidates } = require("../.github/scripts/oracle-request.cjs");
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
  assert.deepEqual(candidates(url + "238", url + "238"), ["pull/238"]);
  assert.deepEqual(candidates("", ""), []);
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
  assert.deepEqual(candidates("<" + url + "232>", ""), ["pull/232"]);
});

test("fall back to structured dataset links, without treating notes as a pin", () => {
  const old = url.replace("harbor-framework", "laude-institute");
  const json = JSON.stringify([{dataset_pr: [old + 4], notes: url + 5}, {dataset_pr: url + 4}]);
  assert.deepEqual(candidates("", "", json), ["pull/4"]);
  assert.deepEqual(candidates("", url + 8, json), ["pull/8"]);
  assert.deepEqual(candidates("", "", "{"), []);
});

test("a reviewer can resolve a split explicitly", async () => {
  const f = fixture();
  f.context.payload.comment.body += " dataset=55";
  f.github.rest.repos.getContent = () => { throw Error("unexpected lookup"); };
  const get = f.github.rest.pulls.get;
  f.github.rest.pulls.get = async params => {
    if (params.repo === "harbor-datasets") assert.equal(params.pull_number, 55);
    return get(params);
  };
  await handle(f);
  assert.equal(f.outputs.dataset, "b".repeat(40));
});

test("only merged history with an exact directory uses a registry baseline", async () => {
  for (const folder of ["tiny-demo","different"]) {
    const f = fixture();
    const get = f.github.rest.pulls.get;
    f.github.rest.pulls.get = async p => p.repo === "adapters" ? get(p) : {data:{merged:true}};
    f.github.rest.repos.getContent = async p => ({data: p.path === "datasets" ?
      [{name:folder,type:"dir"}] : url+"1 "+url+"2"});
    f.github.rest.repos.getCommit = async () => ({data:{sha}});
    await handle(f);
    if (folder === "tiny-demo") {
      assert.equal(f.outputs.baseline,"true");
      assert.equal(f.outputs.dataset,sha);
      assert.equal(f.outputs.choices,undefined);
    } else {
      assert.equal(f.outputs.dataset,"");
      assert.equal(f.outputs.choices,"1,2");
    }
  }
});

const { recommend } = require("../.github/scripts/oracle-hint.cjs");

test("only ambiguous live choices with opt-in can use one advisory request", async () => {
  for (const mode of ["disabled", "closed", "valid", "invented", "timeout", "over-limit"]) {
    let calls = 0, summary = "";
    const core = {warning() {}, summary: {
      addHeading(){return this;}, addLink(){return this;}, addEOL(){return this;},
      addRaw(x){summary+=x;}, addCodeBlock(x){summary+=x;}, async write(){}
    }};
    const github = {rest:{pulls:{get:async p => ({data:{
      title: "public PR", body:"private notes", state:mode==="closed" && p.pull_number===2 ? "closed" : "open"
    }})}}};
    const env = {ADAPTER:"demo", CHOICES:mode==="over-limit"?"1,2,3,4,5,6,7":"1,2",
      ORACLE_HINT_MODEL:"demo", ORACLE_HINT_KEY:mode==="disabled"?"":"test"};
    await recommend({core,github}, env, async (url, options) => {
      calls++;
      assert.doesNotMatch(options.body,/private notes/);
      if (mode === "timeout") throw Error("timeout");
      return {ok:true,json:async()=>({stop_reason:"end_turn",content:[{text:mode==="valid"?"2":"99"}]})};
    });
    assert.equal(calls, ["valid","invented","timeout"].includes(mode)?1:0);
    assert.equal(summary.includes("dataset=2"),mode==="valid");
    assert.equal(summary.includes("dataset=1"),mode==="closed");
    assert.doesNotMatch(summary,/99/);
  }
});
