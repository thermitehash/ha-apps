# ha-apps: repo-wide decisions made without asking

Decisions that apply to the whole repo (CI, tooling). Each app keeps its own
`DECISIONS.md` in its folder. Newest first.

## 2026-12-26: macOS CI can run on GitHub when the Mac is away

Heather's MacBook was packed for travel, and she asked for the tests to run on
GitHub. The Test workflow's manual run has a `macos_on` choice: `mac` (the
default) or `github` (`macos-latest`). Pushes and pull requests still use the
Mac.

## 2026-12-12: macOS CI runs on Heather's Mac (self-hosted runner)

GitHub-hosted macOS runners cancelled the macOS jobs on PR #34 for lack of
capacity. Heather asked for macOS jobs to run on her own Mac instead.

1. **Runner:** `woodbine-mac-ha-apps`, labels `self-hosted, macOS, ARM64,
   woodbine-mac`, installed in `~/actions-runners/ha-apps` on
   Heathers-MacBook-Pro as a launchd service
   (`actions.runner.thermitehash-ha-apps.woodbine-mac-ha-apps`). It is a
   LaunchAgent, so it runs while Heather is logged in; it restarts with her
   login after a reboot. Workflows target `[self-hosted, macOS, woodbine-mac]`.
2. **Repo-level, one runner per repo:** thermitehash is a personal account,
   which has no account-wide runners, so each repo that wants the Mac gets
   its own runner folder under `~/actions-runners/`. The existing
   simple-space runner in `~/actions-runner` was left as it is.
3. **Fork PRs never run on the Mac.** This repo is public, and a self-hosted
   runner executes whatever code the PR contains. Each macOS job has
   `if: github.event_name != 'pull_request' ||
   github.event.pull_request.head.repo.full_name == github.repository`, so it
   runs for pushes, manual runs and PRs from branches of this repo, and is
   skipped for fork PRs (the Ubuntu jobs still run for them).
4. **Approval for every outside contributor.** A fork PR can edit the
   workflow file and remove that `if`, so the job guard alone isn't enough.
   The repo's Actions setting "Approval for running fork pull request
   workflows" was raised from *first-time contributors* to *all external
   contributors*: no outside workflow runs until Heather approves it. Before
   approving a fork PR, check that it doesn't change `.github/workflows/`.
5. **pytest matrix split into two jobs.** A job-level `if` can't read the
   matrix, so `Pytest (ubuntu-latest)` and `Pytest (macOS, self-hosted)` are
   now separate jobs with the same steps. No branch protection requires the
   old `Pytest (macos-latest)` check name, so nothing else had to change.
6. **Python on the Mac comes from `astral-sh/setup-uv`**, not
   `actions/setup-python`. setup-python's macOS builds install a `.pkg` with
   `sudo installer` into `/Library/Frameworks`, which fails on a self-hosted
   runner (first run: `mkdir: /Users/runner: Permission denied`). uv puts a
   managed Python 3.14 in the user's own folders, with no sudo and nothing
   system-wide; the Ubuntu jobs keep setup-python.
