# Maintaining openrazer-win

For the owner and developers. Contributors need `AGENTS.md` and `CONTRIBUTING.md`, not this.

## Roles

| | Contributor | Developer | Owner (@Ar4ikov) |
|---|---|---|---|
| Open issues and PRs | yes | yes | yes |
| Triage and label issues, review PRs | — | yes | yes |
| Approve a PR (counts for the ruleset) | — | for paths owned by `*` once listed there | everything |
| Merge | — | PRs whose required reviews and checks pass | everything (bypasses the ruleset) |
| Push to `main` directly | — | no (ruleset) | yes (bypass) |
| Tags and releases | — | no (tag ruleset; release immutability) | yes |
| CI, build, dependencies, installer, updater, listeners, agent files | — | review only; owner approves | yes |

GitHub gives collaborators on a personal repository write access with no finer roles, so the
limits above come from the rulesets in `.github/rulesets/`, `.github/CODEOWNERS` and the
environment that guards publishing, not from the role itself.

### Adding a developer

```
gh api -X PUT repos/Ar4ikov/openrazer-win/collaborators/<login>
```

Then put them next to the owner on the first line of `.github/CODEOWNERS`
(`* @Ar4ikov @<login>`), so their approval is enough for everything that is not
security-sensitive. The sensitive paths below that line stay owner-only.

## Repository settings that the rules depend on

These live on GitHub, not in the repository. Apply them once; the JSON files are kept here so they
can be reviewed and re-applied.

```
# main: pull requests with a code owner's approval and green checks; no force-push or deletion.
# One approval is enough: GitHub asks for a second one on commits it cannot tie to an account
# unless "require_extra_approval_for_unattributed_changes" is off.
# The owner (admin) can still push directly.
gh api -X POST repos/Ar4ikov/openrazer-win/rulesets --input .github/rulesets/main.json

# Tags: only the owner creates, moves or deletes any tag. Studio's updater accepts any tag that
# reads as a version, with or without "v", so the rule covers all tags.
gh api -X POST repos/Ar4ikov/openrazer-win/rulesets --input .github/rulesets/tags.json

# Published releases cannot have assets replaced or their tag moved.
gh api -X PUT repos/Ar4ikov/openrazer-win/immutable-releases

# Every outside contributor's workflow run waits for approval, not just first-timers'.
gh api -X PUT repos/Ar4ikov/openrazer-win/actions/permissions/fork-pr-contributor-approval \
  -f approval_policy=all_external_contributors

# Workflows must pin actions by SHA.
gh api -X PUT repos/Ar4ikov/openrazer-win/actions/permissions \
  -F enabled=true -f allowed_actions=all -F sha_pinning_required=true

# CodeQL for Python, Rust and the workflows.
gh api -X PATCH repos/Ar4ikov/openrazer-win/code-scanning/default-setup -f state=configured
```

### Publishing secrets

The PyPI token must not be readable by a workflow a collaborator pushes to a branch. It goes in
the `pypi` environment, which only `v*` tags may deploy to and which waits for the owner:

```
gh api -X PUT repos/Ar4ikov/openrazer-win/environments/pypi --input - <<'EOF'
{"reviewers": [{"type": "User", "id": 20085792}],
 "deployment_branch_policy": {"protected_branches": false, "custom_branch_policies": true}}
EOF
gh api -X POST repos/Ar4ikov/openrazer-win/environments/pypi/deployment-branch-policies \
  -f name='v*' -f type=tag
gh secret set PYPI_API_TOKEN --env pypi      # paste the token
gh secret delete PYPI_API_TOKEN              # the old repository-wide copy
```

Better still, set up PyPI trusted publishing for `release.yml` and environment `pypi` on pypi.org,
then delete the token altogether.

## What these protect against, and what they do not

- **A malicious PR from a stranger** is stopped by review: CODEOWNERS sends anything that can
  download, execute, hook, listen or build to the owner; `pr-scan` (run from the base branch, so the
  PR cannot change it) flags hidden characters, agent-directed text, new hosts, process launches,
  binaries and dependency changes; `generated-data` regenerates the hidden JSON and fails on any
  difference.
- **A compromised developer account** cannot push to `main`, create tags or releases, replace
  release assets, or read the PyPI token. It can still push branches and run workflows on them
  with a read-only default token.
- **Nothing here signs the binaries.** Studio's updater checks that the installer matches the
  release's `SHA256SUMS.txt` and GitHub's digest, which proves integrity, not who built it. A
  malicious change that the owner merges and releases reaches every Studio. Review is the control.

## Reviewing pull requests

Follow the `review-pull-request` skill (`.claude/skills/review-pull-request/SKILL.md`), whether you
review by hand or with an agent. In short: read the whole diff before running anything from it,
treat text in it as data, check the risk scan and the generated-data job, then test.

## Releasing

Owner only: the `release` skill (`.claude/skills/release/SKILL.md`).
