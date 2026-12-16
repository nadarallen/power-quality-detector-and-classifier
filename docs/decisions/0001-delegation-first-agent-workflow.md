# 0001 — Delegation-first multi-agent workflow

- **Status:** Accepted
- **Date:** 2026-12-15
- **Deciders:** user (requested), coordinator
- **Requirements:** NFR-10

## Context
The project spans DSP/ML, a server, web and mobile apps, firmware and cloud. If one agent does all of this in a single conversation, its context fills with file dumps and research text, and requirements get lost when the conversation is compacted. T3 Code offers native subagents (Claude `Agent`), `delegate_task` (async children, other models, git worktree isolation) and `t3.json` for project defaults.

## Options considered
| Option | Pros | Cons |
|---|---|---|
| A. Single agent, no delegation | Simplest | Context bloat; no independent review; no parallelism |
| B. Coordinator plus role subagents (native + `delegate_task`), state kept in docs | Small coordinator context; parallel worktrees; independent QA and critique | Briefs must be self-contained; uncommitted work is not visible to worktree children |
| C. One top-level T3 thread per role | Full isolation | Heavy to manage; the user has to switch between threads; duplicated setup |

## Decision
Option B.
- **Coordinator:** the top-level thread.
- **Specialist roles:** defined once in `.claude/agents/*.md`.
- **Delegation:** native `Agent` for foreground work on the same model. `delegate_task` for async work, work on another model (Sonnet or Haiku for cheap read-only tasks), and code changes in a worktree.
- **Thread environment:** `t3.json` sets `defaultThreadEnvMode: "worktree"`, and a worktree-create script symlinks the shared `.venv`.
- **Project state:** kept in `docs/progress/TASKS.md`, `docs/REQUIREMENTS.md` and the ADRs.

## Consequences
- Positive:
  - The coordinator only reads reports of about 40 lines.
  - Writers run in parallel without editing the same files.
  - Reviews are done by an independent agent.
- Negative / accepted risks:
  - Every brief has to restate the context the task needs.
  - Work must be committed before writers are spawned.
  - `delegate_task` runs in the coordinator thread's T3 project, so for worktree children the coordinator must run from the PQD project.
  - Codex and the other providers are not available, so every child is a Claude model.
- Follow-up tasks: T-001, T-002 in TASKS.md.

## Rejected alternatives
- A: it fails the context-preservation requirement.
- C: too much overhead for a 4-person academic project. It can still be done on request with `t3_thread_launch`.
