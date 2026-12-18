# AI / Agent development rules

## Required flow

`Read AGENTS.md and any assigned Issue → read only routed docs and affected code → confirm boundaries → focused implementation → test, correct and retest → inspect diff → submit Review`

The root [AGENTS.md](../AGENTS.md) routes the task to the relevant documents. Read a local `AGENTS.md` whenever the target directory has one.

## Non-negotiable limits

Standalone local tasks proceed from the user request through verification. First solve the explicit problem and reuse existing capability. Add a new module only when the authorized work cannot fit the current structure.

Do not perform unrelated refactors, large file moves, bulk renames, protocol changes, framework adoption, production-configuration edits, database or historical-data edits, or speculative empty-module scaffolding. Do not change a stable working module merely to make it “cleaner” or “more advanced”.

If an Issue-external problem is found, record it and leave it unchanged unless it directly blocks the Issue. If it blocks the Issue, explain the smallest necessary fix in the Review handoff.

## PR workflow

For one Issue, use one independent branch created from the latest `main`. The required path is:

`local tests → self-review diff → push Issue branch → create/update PR to main → Ready for Review → Owner review → Owner manual merge`

Agents and collaborators may push their own Issue branches and update their PRs. They must not directly push or force-push `main`, merge a PR, use the GitHub API to merge their own PR, bypass protection, or close a development Issue without Owner confirmation. A task is complete when its PR is Ready for Review, not when it is merged.

For each Review batch, the Owner checks conflicts, integration behavior, tests, scope, and Phase3/MQTT/production-data boundaries before manually merging approved PRs. GitHub Issues, rather than this document, define task order, ownership, and acceptance timing.

## Review handoff

Every Issue implementation remains in **Review** after its own tests pass. The handoff must state: (1) what changed, (2) what was not changed, (3) affected modules, (4) actual verification, and (5) remaining issues or risks. The Owner decides Done only after checking behavior, tests, diff scope, protocol compatibility, the relevant integration batch, and Phase3/MQTT/production-data boundaries.
