// Only this job has write access. It never checks out the contributor's code.
const command = "/check-adapter-oracle";
const dataset = "https://github.com/harbor-framework/harbor-datasets";

function linkedRevision(readme, body) {
  const refs = new Set();
  for (const match of (readme + "\n" + body).matchAll(
    /https:\/\/github\.com\/harbor-framework\/harbor-datasets\/(pull\/[1-9]\d*|tree\/[a-f0-9]{40})(?=[\s>)#/?.,]|$)/g
  )) refs.add(match[1]);
  return refs.size === 1 ? [...refs][0] : null;
}

async function handle({ github, context, core }) {
  const { issue, comment, action } = context.payload;
  if (!issue?.pull_request || action !== "created" || comment.body !== command ||
      comment.user.type !== "User" || comment.user.login !== context.actor ||
      process.env.GITHUB_RUN_ATTEMPT !== "1") return;

  const { owner, repo } = context.repo;
  const { repos, pulls, issues } = github.rest;
  const { data: access } = await repos.getCollaboratorPermissionLevel({
    owner, repo, username: context.actor
  });
  if (!["write", "maintain", "admin"].includes(access.permission)) return;

  const params = { owner, repo, pull_number: issue.number };
  const { data: pr } = await pulls.get(params);
  if (pr.state !== "open" || pr.base.ref !== context.payload.repository.default_branch) return;
  const files = await github.paginate(pulls.listFiles, { ...params, per_page: 100 });
  const paths = new Set(files.filter(f => f.status !== "removed")
    .map(f => f.filename.match(/^src\/([^/]+)\//)?.[1]).filter(Boolean));
  const reply = body => issues.createComment({ owner, repo, issue_number: issue.number, body });
  const [name] = paths;
  if (paths.size !== 1 || !/^[a-zA-Z0-9][a-zA-Z0-9_-]*$/.test(name) || files.length !== pr.changed_files) {
    return reply("Please request a check on a PR with one adapter under src/<name>. No trials started.");
  }
  const sha = pr.head.sha;
  if (!/^[0-9a-f]{40}$/.test(sha)) throw Error("Missing PR commit");
  const { data: readme } = await repos.getContent({
    owner, repo, path: `src/${name}/README.md`, ref: sha, mediaType: { format: "raw" }
  });
  const link = linkedRevision(readme, pr.body || "");
  let revision = "";
  if (link?.startsWith("pull/")) {
    const { data } = await pulls.get({
      owner: "harbor-framework", repo: "harbor-datasets", pull_number: Number(link.split("/")[1])
    });
    revision = data.head.sha;
  } else if (link) {
    revision = link.split("/")[1];
  }
  if (revision && !/^[0-9a-f]{40}$/.test(revision)) throw Error("Invalid dataset commit");
  const current = await pulls.get(params);
  if (current.data.head.sha !== sha || current.data.state !== "open") {
    throw Error("PR changed. Request a new check on the current revision.");
  }
  core.setOutput("name", name);
  core.setOutput("sha", sha);
  core.setOutput("dataset", revision);
  const run = "https://github.com/" + owner + "/" + repo + "/actions/runs/" + context.runId;
  const status = revision ? "[Dataset](" + dataset + "/tree/" + revision + ")" :
    "Dataset comparison pending. Please link a single dataset PR or a pinned dataset tree.";
  await reply(`[${name} oracle run](` + run + ") for " + sha + ". " + status);
}

module.exports = { handle, linkedRevision };
