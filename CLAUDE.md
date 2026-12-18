# NBA Edge: instructions for coding sessions

Before every task, read these two files in full:

1. `docs/SPEC.md`: the single source of truth. If code and spec disagree, the code is wrong until the spec is changed.
2. `docs/STATUS.md`: the current phase, open tasks, exit-check evidence and decisions waiting for the owner.

## Working rules

- Work one phase at a time, in order. Do not start the next phase without the owner's OK.
- Every commit message and test names a requirement ID (for example `FR-05`).
- A phase is done only when every exit check has evidence in `docs/STATUS.md`. Checks that need real game days to pass are marked `waiting`, never `passed`.
- To change the spec, propose the change to the owner first. After approval, add a change-log row in `docs/SPEC.md`, then change the code.
- Verify APIs, quotas and library behaviour against current docs or real responses. Do not guess.
- Never invent data or results. Test fixtures are labelled `FAKE` and never reach the ledger tables.
- Never weaken a test or threshold to make something pass.
- Evaluation rules are frozen before Phase 6 results exist.

## Hard limits

- Virtual money only. No bet placement, no bookmaker accounts.
- Free data tiers only, unless the owner approves a cost.
- Runs in GitHub Actions on the owner's repository (owner decision 18 Dec 2026); the owner's Windows computer stays a fallback.
- API keys live only in `.env` and in the repository's encrypted GitHub Actions secrets, both filled in by the owner. Never print, log or commit them.
- Ask before installing system software, pushing to GitHub or scheduling jobs.

## Environment

- Python 3.11 (`py -3.11`), virtual environment in `.venv/`.
- Store times in UTC. Show them in IST. Group picks by US game date.
