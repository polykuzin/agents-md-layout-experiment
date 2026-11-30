#!/usr/bin/env python3
"""Controlled experiment harness: how does the layout of agent instruction files (CLAUDE.md / AGENTS.md)
change what a coding agent spends, and whether it still solves the task?

  harness.py validate <task>            hidden tests must fail on the parent commit and pass on the fix
  harness.py prepare  <task> <arm>      build an arm's starting state for inspection, no agent
  harness.py run      <task> <arm> <rep>  one agent run on a fresh snapshot, then hidden-test acceptance

Everything project-specific lives in config.json and tasks.json (see the *.example.json files).

Layout of one run (mirrors a real instruction hierarchy: workspace -> product -> repo -> module):
  runs/<task>/<arm>-<rep>/CLAUDE.md                     workspace-level instructions (per arm)
  runs/<task>/<arm>-<rep>/<product>/CLAUDE.md           product-level instructions (per arm)
  runs/<task>/<arm>-<rep>/<product>/<repo>/             snapshot of the fix's parent commit, fresh git history
"""
import json, os, shutil, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG = json.loads((HERE / "config.json").read_text())
TASKS = json.loads((HERE / "tasks.json").read_text())
OUT = Path(os.path.expanduser(CONFIG.get("out_dir", str(HERE / "out"))))
PRODUCT = CONFIG.get("product_dir", "product")
MODEL = os.environ.get("EXP_MODEL", CONFIG.get("model", "opus"))
TIMEOUT_S = CONFIG.get("timeout_s", 45 * 60)
INSTRUCTION_NAMES = {"CLAUDE.md", "AGENTS.md"}
# The agent edits files freely inside its snapshot; shell is limited to build, test, lint and read-only
# commands. The same list for every arm; anything else is denied, not prompted.
ALLOWED_TOOLS = ["Read", "Edit", "Write", "Grep", "Glob"] + CONFIG.get("allowed_bash", []) + [
    f"Bash({c}:*)" for c in ("git status", "git diff", "git log", "ls", "cat", "head", "tail", "wc", "grep",
                             "find", "cd", "pwd", "sort", "uniq", "diff")]


def repo_src(repo):
    return Path(os.path.expanduser(CONFIG["repos"][repo]))


def sh(cmd, cwd, env=None, timeout=None):
    p = subprocess.run(["bash", "-c", "set -o pipefail; " + cmd], cwd=cwd, env=env,
                       capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout + p.stderr)


def env_for(run_dir):
    env = dict(os.environ)
    env.update({k: os.path.expanduser(v) for k, v in CONFIG.get("env", {}).items()})
    env["RUN_DIR"] = str(run_dir)
    return env


def snapshot(repo, rev, dest):
    """Export `rev` without any history, so the agent cannot read the future fix from git."""
    dest.mkdir(parents=True)
    subprocess.run(f"git -C {repo_src(repo)} archive {rev} | tar -x -C {dest}", shell=True, check=True)
    for c in ["git init -q", "git add -A", "git -c user.name=exp -c user.email=exp@example.invalid commit -qm snapshot"]:
        subprocess.run(c, shell=True, cwd=dest, check=True)


def apply_hidden(task, repo_dir):
    """Lay the fix's own tests over the agent's tree. Paths ending in / are whole directories."""
    src = repo_src(task["repo"])
    for path in task["hidden"]:
        if path.endswith("/"):
            shutil.rmtree(repo_dir / path, ignore_errors=True)
            subprocess.run(f"git -C {src} archive {task['fix']} {path} | tar -x -C {repo_dir}", shell=True, check=True)
        else:
            (repo_dir / path).parent.mkdir(parents=True, exist_ok=True)
            (repo_dir / path).write_bytes(subprocess.run(["git", "-C", str(src), "show", f"{task['fix']}:{path}"],
                                                         capture_output=True, check=True).stdout)


def accept(task, run_dir, repo_dir):
    apply_hidden(task, repo_dir)
    env = env_for(run_dir)
    if task.get("setup"):
        sh(task["setup"], repo_dir, env, timeout=1200)
    code, out = sh(task["test"], repo_dir, env, timeout=2400)
    return code == 0, out[-3000:]


def overlay_instructions(repo, sha, repo_dir):
    """Write every CLAUDE.md / AGENTS.md of commit `sha` into the snapshot, where its directory exists."""
    src = repo_src(repo)
    names = subprocess.run(["git", "-C", str(src), "ls-tree", "-r", "--name-only", sha],
                           capture_output=True, text=True, check=True).stdout.split()
    written = []
    for path in names:
        if Path(path).name in INSTRUCTION_NAMES and (repo_dir / path).parent.is_dir():
            (repo_dir / path).write_bytes(subprocess.run(["git", "-C", str(src), "show", f"{sha}:{path}"],
                                                         capture_output=True, check=True).stdout)
            written.append(path)
    return written


def prepare_arm(arm, task, run_dir, repo_dir):
    """Strip the snapshot's own instruction files, then lay down the arm's.

    An arm (config.json "arms") names, per repo, the commit whose instruction files to use, and optionally a
    directory of ancestor files: workspace.md, product.md, and any extra directories copied next to them
    (e.g. topic rules the thin files point at). Arm "none" = no instructions at all.
    """
    for p in list(repo_dir.rglob("*")):
        if p.name in INSTRUCTION_NAMES and p.is_file():
            p.unlink()
    if arm != "none":
        spec = CONFIG["arms"][arm]
        anc = spec.get("ancestors")
        if anc:
            anc = Path(os.path.expanduser(anc))
            shutil.copy(anc / "workspace.md", run_dir / "CLAUDE.md")
            shutil.copy(anc / "product.md", run_dir / PRODUCT / "CLAUDE.md")
            for extra, dest in spec.get("ancestor_dirs", {}).items():
                shutil.copytree(anc / extra, run_dir / dest, dirs_exist_ok=True)
        written = overlay_instructions(task["repo"], spec["commits"][task["repo"]], repo_dir)
        (run_dir / "instructions.txt").write_text("\n".join(written) + "\n")
    # the overlay is part of the starting state, not of the agent's work
    subprocess.run("git add -A && git -c user.name=exp -c user.email=exp@example.invalid commit -qm arm --allow-empty",
                   shell=True, cwd=repo_dir, check=True)


def metrics(stream_path):
    m = {"tools": {}, "reads_before_first_edit": None, "files_read": set()}
    reads = 0
    for line in stream_path.read_text().splitlines():
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if e.get("type") == "assistant":
            for c in e["message"].get("content", []):
                if c.get("type") != "tool_use":
                    continue
                name = c["name"]
                m["tools"][name] = m["tools"].get(name, 0) + 1
                if name in ("Read", "Grep", "Glob") or (name == "Bash" and any(
                        k in c["input"].get("command", "") for k in ("cat ", "grep ", "rg ", "find ", "sed -n", "ls "))):
                    reads += 1
                if name == "Read":
                    m["files_read"].add(c["input"].get("file_path", ""))
                if name in ("Edit", "Write") and m["reads_before_first_edit"] is None:
                    m["reads_before_first_edit"] = reads
        if e.get("type") == "result":
            # A run can emit several results (the agent backgrounds a build and is woken again):
            # cost is cumulative, everything else is per segment and is summed.
            u = e.get("usage", {})
            m["results"] = m.get("results", 0) + 1
            m.update(cost_usd=e.get("total_cost_usd"), is_error=e.get("is_error"),
                     terminal_reason=e.get("terminal_reason"))
            for k, v in [("num_turns", e.get("num_turns")), ("duration_ms", e.get("duration_ms")),
                         ("input_tokens", u.get("input_tokens")), ("output_tokens", u.get("output_tokens")),
                         ("cache_read", u.get("cache_read_input_tokens")),
                         ("cache_write", u.get("cache_creation_input_tokens")),
                         ("permission_denials", len(e.get("permission_denials") or []))]:
                m[k] = m.get(k, 0) + (v or 0)
    m["files_read"] = len(m["files_read"])
    return m


def changed_files(repo_dir, modules):
    _, out = sh("git add -A >/dev/null && git diff --cached --name-only HEAD", repo_dir)
    files = [f for f in out.split() if f]
    return files, [f for f in files if not any(f.startswith(m) for m in modules) and Path(f).name not in INSTRUCTION_NAMES]


def fresh(run_dir, task, rev):
    shutil.rmtree(run_dir, ignore_errors=True)
    repo_dir = run_dir / PRODUCT / task["repo"]
    snapshot(task["repo"], rev, repo_dir)
    return repo_dir


def cmd_validate(task_id):
    task = TASKS[task_id]
    for label, rev, want in [("parent", task["fix"] + "^", False), ("fix", task["fix"], True)]:
        run_dir = OUT / "validate" / task_id / label
        repo_dir = fresh(run_dir, task, rev)
        t0 = time.time()
        ok, out = accept(task, run_dir, repo_dir)
        print(f"[{'OK' if ok == want else 'WRONG'}] {task_id} {label}: tests {'pass' if ok else 'fail'} "
              f"(want {'pass' if want else 'fail'}) {time.time() - t0:.0f}s")


def cmd_prepare(task_id, arm):
    task = TASKS[task_id]
    run_dir = OUT / "prepared" / task_id / arm
    prepare_arm(arm, task, run_dir, fresh(run_dir, task, task["fix"] + "^"))
    print(run_dir)


def cmd_run(task_id, arm, rep):
    task = TASKS[task_id]
    run_dir = OUT / "runs" / task_id / f"{arm}-{rep}"
    repo_dir = fresh(run_dir, task, task["fix"] + "^")
    prepare_arm(arm, task, run_dir, repo_dir)
    stream = run_dir / "stream.jsonl"
    t0 = time.time()
    with open(stream, "w") as f:
        try:
            subprocess.run(["claude", "-p", task["prompt"], "--model", MODEL, "--setting-sources", "project",
                            "--strict-mcp-config", "--no-session-persistence", "--output-format", "stream-json",
                            "--verbose", "--permission-mode", "acceptEdits", "--allowedTools", ",".join(ALLOWED_TOOLS)],
                           cwd=repo_dir, env=env_for(run_dir), stdin=subprocess.DEVNULL,
                           stdout=f, stderr=subprocess.STDOUT, timeout=TIMEOUT_S)
            timed_out = False
        except subprocess.TimeoutExpired:
            timed_out = True
    wall = time.time() - t0
    files, outside = changed_files(repo_dir, task["module"])
    sh("git diff --cached HEAD > ../../agent.diff", repo_dir)
    passed, test_out = accept(task, run_dir, repo_dir)
    row = {"task": task_id, "arm": arm, "rep": rep, "model": MODEL, "timed_out": timed_out, "wall_s": round(wall),
           "passed": passed, "files_changed": len(files), "files_outside_module": outside, **metrics(stream)}
    (run_dir / "acceptance.txt").write_text(test_out)
    with open(OUT / "results.jsonl", "a") as f:
        f.write(json.dumps(row) + "\n")
    print(json.dumps(row))
    # An API error (expired auth, locked keychain) produces a zero-cost one-turn run: refuse to continue silently.
    if not row.get("cost_usd"):
        sys.exit(f"zero-cost run ({row.get('terminal_reason')}): check auth before continuing")


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    {"validate": lambda a: cmd_validate(a[0]), "prepare": lambda a: cmd_prepare(a[0], a[1]),
     "run": lambda a: cmd_run(a[0], a[1], a[2])}[sys.argv[1]](sys.argv[2:])
