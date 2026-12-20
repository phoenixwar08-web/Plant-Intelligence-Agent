# Plant Intelligence Agent

## Project and control boundary

This project builds a long-running plant-care agent that turns real observations into structured, traceable care proposals and feedback. The stable control chain is:

```text
Phase1 → Phase2 → Phase3 → ActuatorLayer → MQTT → ESP32
```

Phase3 remains the final safety and execution authority. `state.v1` is complete and read-only; later Agent modules must not bypass the chain.

## Start here, then read only what the task needs

Follow the global workflow. Identify deliverables and acceptance criteria from the task and any assigned Issue. Diagnose failures, correct them within scope and verify again. Consult relevant sources as needed.

| Task | Read next |
| --- | --- |
| Ordinary implementation, test, or Review | `docs/AGENT_DEVELOPMENT_RULES.md` |
| State or shared protocol | `docs/PROTOCOLS_AND_BOUNDARIES.md` |
| Vision, Strategy, Episode, Feedback, Replay, or cross-module design | `docs/SYSTEM_ARCHITECTURE.md` and, when a protocol is involved, `docs/PROTOCOLS_AND_BOUNDARIES.md` |
| Phase3 or execution chain | `services/soil3/phase3/AGENTS.md` |

Read the affected code before editing it. A local `AGENTS.md` always applies to its directory.

## Actual development and production paths

The shared Windows checkout for this project is `D:\app\codex\Plant-Intelligence-Agent`. Other developers may clone elsewhere; use the repository root they actually opened rather than assuming a local path.

The Linux production project root is `/root/water`. For soil3, production source is `/root/water/app/services/soil3/phase3`, runtime state is `/root/water/runtime/instances/soil3/phase3`, long-term data is `/root/water/data/soil3/phase3`, and logs are `/root/water/logs/soil3/phase3`.

Repository source and production runtime data are separate. Normal development changes the Git checkout only; never infer, create, or edit production runtime/data/log paths unless the Issue explicitly authorizes production work.

## Scope rules

- Use the user request for standalone local work and the assigned Issue for tracked work. Proceed through verification without requiring a new Issue or repeating an existing authorization. Reuse existing capability first; add a module only when the current structure cannot carry the authorized work.
- Make the smallest change that solves the stated problem. Do not refactor stable code because it looks cleaner or more advanced.
- Do not edit, move, rename, or repair unrelated modules. Record adjacent problems unless they directly block the Issue; if they do, make the smallest fix and explain it in Review.
- Do not privately change public/frozen protocols or invent absent facts, timestamps, feedback, measurements, or outcomes.
- Do not handle Issue-external production problems, production configuration, databases, or historical data without explicit authorization.

When sources conflict, use this order: explicit Issue scope → local `AGENTS.md` → this file → `PROTOCOLS_AND_BOUNDARIES.md` → `SYSTEM_ARCHITECTURE.md` → other design/history documents. An Issue never overrides Phase3 safety rules, real pump-control boundaries, production-data protection, or database-structure limits.

## Git and pull requests

`main` is the protected integration branch. Agents and collaborators must not directly push or force-push `main`, merge a PR themselves, merge their own PR through the GitHub API, bypass branch/ruleset protection, or close a development Issue without Owner confirmation.

For each Issue, create one independent branch from the latest `main` (for example, `issue-<number>-<short-name>`). Agents may commit and push their own Issue branch, create or update its PR to `main`, and respond to Review feedback. They must not merge it.

An Issue implementation reaches **PR Ready for Review** after its own tests and Review handoff. An Issue is accepted only after the Owner has approved and manually merged its PR into `main`. Task order, ownership, and acceptance timing are defined only by the current GitHub Issues.

## Deployment and verification cadence

Every version change, including a hotfix, must be developed and recorded on an independent GitHub branch (never directly on `main`).

Use **Branch Develop → Root Verify → Merge to Main**:

1. **Develop on a branch**: Implement the change on an independent feature/Issue branch and pass local focused tests and regression checks first.
2. **Verify on `root` before merging to `main`**: With Owner confirmation, deploy/stage the exact branch commit SHA on the `root` openEuler host for real-environment verification (while preserving Phase3 safety boundaries, production data protection, and clean rollback capability). Record the exact branch commit SHA, PR number, and verification results so every running version is traceable to GitHub.
3. **Merge to `main` only after verification passes**: Once `root` verification succeeds and Review handoff is complete, the Owner approves and manually merges the PR into `main`. This keeps `main` guaranteed to contain verified, working code.
4. **Dev-only modules stay off `root`**: Work explicitly designated as in-progress development or offline research stays on its branch and must not be deployed to `root` until ready for verification.

## Review handoff

For Issue work, after tests and diff review, submit **Review**—do not self-close the Issue. State:

1. What changed.
2. What was explicitly not changed.
3. Which modules were affected.
4. What was actually verified.
5. Remaining issues or risks.
