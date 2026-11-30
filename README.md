# Does the layout of agent instruction files matter?

A controlled experiment on the production codebase of Metro by Mammoth Studio — London and New York subway map
apps — four private repositories (Go backend, TypeScript web app, Kotlin Android app, Swift iOS app): the same coding agent, the same tasks, the same instruction *content* — only
the *layout* of `CLAUDE.md` / `AGENTS.md` files changes. Measured: cost, tokens, turns, wall time, and whether hidden
tests from the real fix pass.

Metro's code is proprietary and is not published in any form. This repository holds the harness, the anonymised per-run
results, and a template for per-module instruction files.

## Arms

| Arm | Repo level | Above the repo (workspace + product files, always loaded) |
|---|---|---|
| **A** | one monolithic root `CLAUDE.md` per repo (35–44 KB) | full: 60 KB + 24 KB |
| **B** | thin root `AGENTS.md` (3–6 KB) + 17–22 per-module `AGENTS.md`, each with a `CLAUDE.md` = `@AGENTS.md` | full: 60 KB + 24 KB |
| **D** | same as B | thin: 7.8 KB + 4.5 KB; topic rules moved verbatim to `agent-rules/*.md`, indexed by "when you touch X, read Y" |

A and B come from two real commits of each repo (right before and right after the restructure was merged), so the
instruction text is the same and only its placement differs. D keeps B's repo files and replaces the two
ancestor files.

## Tasks

8 historical fixes, 2 per repository, each confined to one module and carrying its own tests. The agent starts from
the fix's parent commit (exported with no git history) and gets a task statement written from the issue, not from the
diff. Acceptance = the fix's own tests laid over the agent's tree after it finishes (`harness.py validate` checks that
they fail on the parent and pass on the fix). An audit confirmed that no identifier introduced by any fix appears in
any arm's instruction files.

Model: Claude Opus via Claude Code CLI (`claude -p`), `--setting-sources project`, no MCP, a fixed allow-list of
build / test / read-only shell commands, 45-minute limit. 3 repetitions per task × arm; arm order shuffled per
(task, repetition) with a fixed seed.

## Results

Per task: median of 3 runs. Paired over the 8 tasks; two-sided exact Wilcoxon signed-rank test.

| | cost | cache-read tokens | output tokens | turns | wall time |
|---|---|---|---|---|---|
| **B − A** | −8.5 % (5/8 tasks lower, p = 0.25) | −17 % (p = 0.20) | −10 % | −1 % | −7.5 % |
| **D − A** | **−39.6 % (8/8, p = 0.008)** | **−50 % (8/8, p = 0.008)** | −21 % (p = 0.055) | **−20 % (8/8, p = 0.008)** | −25 % (p = 0.15) |
| **D − B** | −36.5 % (8/8, p = 0.008) | −37 % (p = 0.016) | −16 % | −10 % | −10 % |

Quality: every arm solved 24 of 24 runs (pass@1), all 8 tasks (pass@3). Scope: runs that edited files outside the
task's module — A 1/24, B 5/24, D 3/24. Six of those nine are one task: B and D runs changed only a code comment on a
second client of the same external API — a comment the real fix had left stale (verified: comment-only diffs, and the
stale comment was still on the product's main branch until it was fixed after the experiment). Total cost of 24 runs: A $39.88, B $33.39,
D $23.04. p = 0.008 is the smallest value the test can give with 8 pairs.

`python3 analyze.py results.csv` (with `ARMS="A D"` etc.) reproduces every number above from `results.csv`.

## Caveats, stated plainly

- **8 tasks.** Large enough to show a consistent direction (D cheaper on every task), too small for fine effect sizes.
- **No D agent opened `agent-rules/`.** None of the 8 tasks touched the moved topics (paywalls, releases, store
  rules, SEO). D measures the cost of always-loaded text the task did not need; it does not test whether an agent
  finds a topic file when the task does need it.
- **Module docs for 4 of the 8 tasks were written after those tasks had been chosen** (pilot). Their B − A deltas
  (−28, −16, +1, −1 %) are no better than those of the 4 tasks chosen after the docs were written
  (+11, −29, −32, +8 %). The `group` column marks them.
- **Arm D ran one day after A and B.** Control: arm A once more on every task on D's day (rep 4 in the data).
  All 8 control runs fell inside the earlier A range (median −4 %), and each cost more than every D run of its task.
- **Adjudication.** 3 runs (one in each arm, same task) were recorded as failed because the agent added its own
  test whose name collided with a hidden test, so the package did not compile. With the agent's test file set aside
  the hidden tests pass; `passed_raw` keeps the raw verdict, `passed` the adjudicated one.
- **Infrastructure failures are not results.** 16 runs of the first pass hit an expired credential (a locked
  keychain overnight): zero cost, one turn. They were discarded and re-run; the harness now stops on a zero-cost run.

## Running it on your code

1. `config.json` from `config.example.json`: repo paths, per-arm instruction commits, ancestor directories.
2. `tasks.json` from `tasks.example.json`: fix commit, module paths, hidden test paths, test command, prompt.
3. `python3 harness.py validate <task>` for every task — both verdicts must read `OK`.
4. `python3 harness.py run <task> <arm> <rep>`; results append to `<out_dir>/results.jsonl`.
5. `ARMS="A B" python3 analyze.py <out_dir>/results.jsonl`.

Keep the machine awake (`caffeinate -dimsu` on macOS): a locked keychain fails authentication silently.

## Files

- `harness.py` — snapshot, arm overlay, agent run, metrics from `stream-json`, acceptance.
- `analyze.py` — per-task medians, paired deltas, exact Wilcoxon, pass@1 / pass@3.
- `results.csv` — 80 runs, anonymised task labels.
- `AGENTS.template.md` — the per-module file format used in arms B and D.
