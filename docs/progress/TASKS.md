# Tasks & Project State

_Owner: coordinator. Read this first in every new session. Keep it short: detail goes in the linked files._

## Handoff (update before compaction, handoff, or the end of a session)
- **Goal right now:** The delegation-first agent system is set up. Next, triage the API contract risks and the documentation inconsistencies.
- **Last verified state (2026-12-16):** local `main` fast-forwarded 33 commits to `origin/main` `8a4e567` (2026-09/10 work: Simulink bridge, IEEE 9-bus models, research dashboard, a documentation consistency audit). The agent-system files are committed (T-001). The local `data/pq_events.db` runtime changes are in `git stash` ("local pq_events.db runtime changes (pre-pull 2026-12-16)"), not committed.
- **Next action:** Re-check T-004 against the pulled commits (`docs/PROJECT_AUDIT.md` may already fix several items). Then delegate T-003 to `qa-reviewer`.
- **Blockers:** none for software work. The hardware tasks are blocked on choosing acquisition hardware.

## Board
| ID | Task | Owner role | Owned paths | Status | Branch / result |
|---|---|---|---|---|---|
| T-001 | Commit the agent-system files so worktree children inherit them | coordinator | AGENTS.md, CLAUDE.md, t3.json, .claude/agents/, docs/{PROJECT_BRIEF,REQUIREMENTS,API_CONTRACTS}.md, docs/research/, docs/decisions/, docs/progress/, scripts/validate_t3_json.py | done | committed and pushed 2026-12-16 (user approved) |
| T-002 | Add a pinned dependency manifest (no requirements.txt or pyproject is tracked; fresh clones cannot run the tests) | devops-dev | pyproject.toml or requirements.txt | todo | — |
| T-003 | Confirm or reject API contract risks R1–R5 (docs/API_CONTRACTS.md) | qa-reviewer | docs/progress/reviews/api-risks.md | todo | — |
| T-004 | Reconcile documentation inconsistencies (see below) | coordinator + architect | README.md, RUNTHISPROJECT.md, docs/PROJECT_STATE.md, docs/LIVE_OPERATION.md | todo | — |
| T-005 | Document the Firebase contract used by the mobile app and firmware | architect | docs/API_CONTRACTS.md | todo | — |
| T-006 | Measure on-device ESP32 inference latency (NFR-3) | backend-dev | firmware/ | blocked (hardware) | — |
| T-007 | Physical validation protocol, Phase 6 (NFR-8, FR-15) | backend-dev + qa-reviewer | validation/ | blocked (hardware) | — |

Status values: todo · in progress · review · done · blocked · pending user approval.

## Known documentation inconsistencies (input for T-004; written against `393063c`, re-verify against `8a4e567`)
- **Test counts disagree.** README says 58 tests. PROJECT_STATE says 108 (107 passed, 1 skipped). REAL_HARDWARE_VALIDATION says 105. There are 93 `def test_` functions.
- **Accuracy and class figures disagree.**
  - RUNTHISPROJECT: 95.90 %, ≤100 µs inference, Flutter for mobile.
  - README and PROJECT_STATE: 96.87 % / 99.40 % accuracy, about 310–326 µs inference.
  - `doc/`: 5 classes, while the code has 8. `doc/` also uses `d:/Major proj` paths.
- **PROJECT_STATE.md is stale.** It says HEAD is `27d386b` with a clean tree.
- **Feature counts are unclear.** The relationship between the 32-feature and 47-feature sets, and the class-ID ordering, need clarifying.
- **Wrong endpoint name.** LIVE_OPERATION.md documents `/api/telemetry/stream`, but the code serves `/api/stream/telemetry`.

## Done
| ID | Task | Result |
|---|---|---|
| S-001 | Set up the delegation-first system (2026-12-15) | AGENTS.md, roles, t3.json, docs skeleton, T3 project registered, delegation test passed |

## Decisions
See `docs/decisions/README.md`. Latest: 0001, the delegation-first workflow (Accepted).
