# Tasks & Project State

_Owner: coordinator. Read this first in every new session. Keep it short: detail goes in the linked files._

## Handoff (update before compaction, handoff, or the end of a session)
- **Goal right now:** T-009 (`web/` dashboard fix) is in `review` on this branch. T-008 is pending user approval.
- **Last verified state (2026-12-26):** a fresh Linux clone with `requirements.txt` passes 323 tests, 1 skipped (needs DAQ hardware); `scripts/verify_dataset_freeze.py` passes. Before this, seven integrity tests failed on every Linux clone because of line endings.
- **Next action:** Independent review of T-008 (parts 1-3).
- **Blockers:** none for software work. The hardware tasks are blocked on choosing acquisition hardware.
- **Watch:** the tests write to the tracked `data/pq_events.db`; run `git restore data/pq_events.db` after them.
- **T-003/T-004 review:** independent review at `docs/progress/reviews/t003-t004-review.md` (`Verdict: APPROVE WITH FIXES`).

## Board
| ID | Task | Owner role | Owned paths | Status | Branch / result |
|---|---|---|---|---|---|
| T-001 | Commit the agent-system files so worktree children inherit them | coordinator | AGENTS.md, CLAUDE.md, t3.json, .claude/agents/, docs/{PROJECT_BRIEF,REQUIREMENTS,API_CONTRACTS}.md, docs/research/, docs/decisions/, docs/progress/, scripts/validate_t3_json.py | done | committed and pushed 2026-12-16 (user approved) |
| T-002 | Add a pinned dependency manifest (no requirements.txt or pyproject is tracked; fresh clones cannot run the tests) | devops-dev | pyproject.toml or requirements.txt | done | `requirements*.in` and `.txt`, `.gitattributes` |
| T-003 | Confirm or reject API contract risks R1–R5 (docs/API_CONTRACTS.md) | qa-reviewer | docs/progress/reviews/api-risks.md | done | `docs/progress/reviews/api-risks.md` |
| T-004 | Reconcile documentation inconsistencies (see below) | coordinator + architect | README.md, RUNTHISPROJECT.md, docs/PROJECT_STATE.md, docs/LIVE_OPERATION.md | done | README, RUNTHISPROJECT and seven files in `docs/` |
| T-005 | Document the Firebase contract used by the mobile app and firmware | architect | docs/API_CONTRACTS.md | todo | — |
| T-006 | Measure on-device ESP32 inference latency (NFR-3) | backend-dev | firmware/ | blocked (hardware) | — |
| T-007 | Physical validation protocol, Phase 6 (NFR-8, FR-15) | backend-dev + qa-reviewer | validation/ | blocked (hardware) | — |
| T-008 | Fix the API defects from T-003 (network exposure, input checks, false calibration flag) | backend-dev | server.py, pipeline/, storage/, tests/ | review | parts 1-3 complete; ready for independent review |
| T-009 | Web page: fit small screens, show only measured results | frontend-dev | web/ | done | `web/` on this branch |
| T-009b | Fix Math Sim DSP features and signal generator (`extractFeaturesDSP`, `synthesizePhaseSample`, `generateWaveform`) | frontend-dev | web/app.js, tests/web/math_sim_check.js, tests/test_web_math_sim.py | review | `web/app.js` + Node/pytest check |
| T-010 | Let the live server use the 60 Hz Phase 4C model for 60 Hz frames | architect, backend-dev | dsp/phase_processor.py | todo | needs an ADR |

Status values: todo · in progress · review · done · blocked · pending user approval.

## Documentation notes
- `docs/PROJECT_STATE.md`, the `GATE*` reports and the other dated audits are historical records and keep their original figures.
- README section 8 says which accuracy figure belongs to which model.

## Done
| ID | Task | Result |
|---|---|---|
| S-001 | Set up the delegation-first system (2026-12-15) | AGENTS.md, roles, t3.json, docs skeleton, T3 project registered, delegation test passed |

## Decisions
See `docs/decisions/README.md`. Latest: 0001, the delegation-first workflow (Accepted).
