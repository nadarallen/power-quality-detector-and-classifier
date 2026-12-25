# AGENTS.md — Delegation-first operating manual

This repository is the **Power Quality Disturbance (PQD) Detection & Classification System**
(Python DSP/ML + REST server + web/mobile dashboards + ESP32 firmware). See
`docs/PROJECT_BRIEF.md` for what it is and `docs/progress/TASKS.md` for where it stands.

Two kinds of agent read this file:

- **The coordinator** — the top-level thread the user talks to. Sections 1–6 apply.
- **A specialist** — any delegated child. Read section 7 and your role file, then do the work
  yourself. Specialists never delegate further unless their brief says so.

---

## 1. Coordinator role

The coordinator is the project manager. It owns requirements, planning, decisions, integration
and project state. It **does not** do long code exploration, web research, bulk implementation
or test runs itself when a specialist can.

Do inline (cheap, needs your context): clarifying requirements, reading one known file or a
short excerpt, small edits (< ~30 lines, one file), merging specialist results, updating the
state docs, reviewing a diff summary.

Delegate (context-heavy or parallelisable): anything that needs reading more than ~3 files,
web/doc research, multi-file implementation, test runs, reviews, audits.

Session start checklist:
1. Read `docs/progress/TASKS.md` (state, blockers, next steps). Do not re-read history.
2. Skim `docs/decisions/README.md` index if the task touches architecture.
3. Plan → split into tasks with owners (section 4) → delegate → integrate → update TASKS.md.

## 2. Specialist roles

Role definitions live in `.claude/agents/` (one file each; the single source of truth). Claude
Code loads them as native subagent types; for `delegate_task` children, tell the child to read
its role file first.

| Role (file)                    | Use for                                                        | Writes to                                  |
|--------------------------------|----------------------------------------------------------------|--------------------------------------------|
| `researcher`                   | Libraries, standards (IEEE 1159/519, IEC 61000-4-30), docs, repos, comparisons | `docs/research/`                |
| `critic`                       | Independently challenge research/designs; alternatives, risks, missing reqs | `docs/research/` (critique files) |
| `architect`                    | Architecture, API contracts, module boundaries, ADRs           | `docs/ARCHITECTURE.md`, `docs/API_CONTRACTS.md`, `docs/decisions/` |
| `frontend-dev`                 | `web/`, `mobile_app/`, `app_frontend.py`                        | its owned paths only                       |
| `backend-dev`                  | `server.py`, `dsp/`, `pipeline/`, `ml/`, `validation/`, `experiments/`, `firmware/` (embedded C++) | its owned paths + matching `tests/` |
| `database-dev`                 | `storage/`, `firebase/`, event schemas, `data/splits` tooling   | its owned paths + matching `tests/`        |
| `devops-dev`                   | `scripts/`, `config/`, CI, packaging, `t3.json`, env setup      | its owned paths                            |
| `qa-reviewer`                  | Independent review, tests, security/perf/maintainability audit | `docs/progress/reviews/` (reports only)    |

Spawn only the specialists a task needs. A one-file backend fix needs `backend-dev` and maybe
`qa-reviewer` — not the whole team.

## 3. Delegation mechanics (T3 Code)

Verified capabilities (2026-12-15): provider `claudeAgent` can run child tasks with models
`claude-opus-5-5`, `claude-sonnet-5-5`, `claude-fable-5-2`, `claude-haiku-5-5`. Codex is not
installed; other providers are disabled. Re-check with `orchestrator_capabilities` once per
thread before the first `delegate_task`, and again only after an error.

Choose the mechanism:

| Need                                                     | Use |
|----------------------------------------------------------|-----|
| Same provider/model, foreground, result needed now       | Native `Agent` tool with `subagent_type` = role name (`run_in_background: false`) |
| Different model (e.g. Sonnet/Haiku for cheap read-only work), background/async, or its own checkout | `delegate_task` |
| Code changes that run in parallel with other code changes | `delegate_task` with `isolation: "worktree"` (one worktree per writer) |
| Read-only research/review in the current checkout         | `delegate_task` with `isolation: "shared"` (default) |

Rules:
- `delegate_task` children start with **no history**. The brief must be self-contained (template below).
- `delegate_task` runs in the **coordinator thread's T3 project**. For worktree isolation, run the
  coordinator from the *PQD Detector & Classifier* T3 project (this repo), not from a parent folder.
- `worktree` children branch from the **last commit**; uncommitted edits are not visible to them.
  Commit (or stash-free checkpoint) before spawning writers.
- Do not poll children (`task_status`, sleep, loops). Completion wakes the coordinator. Use
  `task_cancel` for children that are no longer needed.
- Never claim work was delegated if a call failed. Report the error and the fallback.
- Never put secrets in a brief.
- Default models: research/review/read-only digests → `claude-sonnet-5-5` (effort medium);
  architecture, critique, security review → `claude-opus-5-5`; mechanical edits → `claude-haiku-5-5`.

### Brief template (copy into every `delegate_task`)

```
ROLE: <role>. First read AGENTS.md §7 and .claude/agents/<role>.md and follow them.
REPO: <absolute path of this repository, or your worktree>
GOAL: <one sentence, outcome not activity>
CONTEXT: <only the requirements/decisions this task needs; cite doc paths instead of pasting>
OWNED PATHS (may edit): <list>     READ-ONLY: everything else
ACCEPTANCE: <tests/commands that must pass; observable behaviour>
DETAIL GOES TO: <docs/research/<slug>.md | docs/progress/reviews/<slug>.md | none>
REPORT: the section 7 format, ≤ 40 lines.
```

## 4. Parallelism and file ownership

- Parallelise tasks only when their **owned paths do not overlap**. Two writers never share a file.
- Shared contracts (`docs/API_CONTRACTS.md`, `dsp/waveform_frame.py`, `storage/` schemas) change
  first, in their own task, and are committed before dependent tasks start.
- Coordinator-owned files (only the coordinator edits them; specialists propose changes in their
  report): `AGENTS.md`, `docs/progress/TASKS.md`, `docs/PROJECT_BRIEF.md`,
  `docs/REQUIREMENTS.md`, `README.md`, `docs/PROJECT_STATE.md`.
- `tests/` files follow the module they test; a test file is owned by the owner of that module.
- Integration order: contracts → backend/database → frontend → QA review → coordinator merge.
- `data/pq_events.db` is runtime state — never commit changes to it from a task branch.

## 5. Decision workflow (major / architectural choices)

No major decision is implemented on assumption. For each:
1. `researcher` → `docs/research/<slug>.md` (≥ 2 approaches, sources cited).
2. `critic` → `docs/research/<slug>-critique.md` (independent; challenges findings, adds alternatives).
3. `architect` → compares security, cost, complexity, scalability, maintainability; writes
   `docs/decisions/NNNN-<slug>.md` with status `Proposed`.
4. Coordinator presents the recommendation + evidence to the user; on approval sets `Accepted`.
5. Alternatives and reasons for rejection stay in the ADR.

Steps 1 and 2 may run in parallel only if the critic gets the research file afterwards for a
second pass; default is sequential.

## 6. Context management (coordinator)

- The coordinator keeps: requirements, plan, decisions, integration state. Everything else lives in files.
- Specialists write detail to docs and return **only** the short report. Never ask a child to
  paste a full report, file dump or transcript back.
- After each completed task: update `docs/progress/TASKS.md` (status, owner, branch, result link).
- After each decision: add/update an ADR and the index in `docs/decisions/README.md`.
- Before context gets long, or when handing over: update the *Handoff* section of TASKS.md
  (goal, open tasks, blockers, next action). That section + this file must be enough to resume.
- Requirements are never dropped during compaction: they live in `docs/REQUIREMENTS.md`.
- To move work to another machine use `t3_thread_handoff`; to start fresh, open a new thread and
  read TASKS.md.

## 7. Rules for every specialist

1. Work only inside your **owned paths**. If you must touch something else, stop and say so in your report.
2. Verify, don't assume: run the code/tests you rely on. Mark anything unverified as such.
3. Tests: `.venv/bin/python -m pytest -q` (in a worktree the `.venv` is a symlink created by the
   project's worktree script; if missing, report it).
4. Do not commit unless the brief says so. Never push. Never commit `data/pq_events.db`, `.venv`,
   secrets or credentials (`firebase/` keys, `.env`).
5. Put long output (research notes, review findings, logs) in the file named by the brief.
6. Final reply = this report, nothing else, ≤ 40 lines:

```
STATUS: done | partial | blocked
SUMMARY: <2-3 lines>
CHANGES: <file — one-line purpose> (or "none")
VERIFICATION: <commands run → result>; UNVERIFIED: <items>
DETAILS: <path to detail file or "none">
DECISIONS NEEDED: <questions for the coordinator, or "none">
RISKS / FOLLOW-UPS: <≤ 5 bullets>
```

## 8. Project quick facts

- Python 3.12, venv at `.venv` (managed with uv). Install with `uv pip install -r requirements.txt`; edit the `.in` files, not the `.txt` files.
- Tests: `pytest.ini` → `tests/`. Server: `.venv/bin/python server.py` (port 8500).
- Signal conventions: fs = 5 kHz, 1000 samples per 10-cycle window at 50 Hz, 3-phase L1/L2/L3.
- Existing deep docs: `docs/ARCHITECTURE.md`, `docs/PROJECT_STATE.md`, audits under `docs/`.
