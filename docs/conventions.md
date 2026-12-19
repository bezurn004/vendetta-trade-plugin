# Project conventions: what they are and how to use them

This project follows the working habits that professional software teams use. Each section below says what the practice is, why reviewers look for it, and what to do day to day. [CONTRIBUTING.md](../CONTRIBUTING.md) is the short rule list; this page is the explanation.

| Practice | Where it lives | Signal it sends |
|---|---|---|
| [Issues](#issues) | GitHub Issues tab, templates in `.github/ISSUE_TEMPLATE/` | Work is planned and traceable |
| [Labels and milestones](#labels-and-milestones) | Issues tab | Work is triaged and scheduled |
| [Projects board](#projects-board) | Projects tab | You can see the state of everything at a glance |
| [Branches and pull requests](#branches-and-pull-requests) | `.github/pull_request_template.md` | Every change is reviewed and tested before `main` |
| [Conventional Commits](#conventional-commits) | `.github/workflows/pr-title.yml` | A readable, consistent history |
| [Changelog and releases](#changelog-and-releases) | `CHANGELOG.md`, Releases | Users know what changed and when |
| [Decision records](#decision-records-adrs) | `docs/decisions/` | Choices are made deliberately, with trade-offs written down |
| [CI quality gates](#ci-quality-gates) | `.github/workflows/ci.yml` | Nothing broken reaches `main` |
| [Dependabot and CodeQL](#dependabot-and-codeql) | `.github/dependabot.yml`, `.github/workflows/codeql.yml` | Security is part of the routine |
| [Branch protection](#branch-protection) | Settings, Rules | The rules above are enforced, not just written |
| [Repository hygiene](#repository-hygiene) | README, LICENSE, CONTRIBUTING, SECURITY | The project is easy to pick up |

## Issues

**What:** one issue per bug, feature or task. The issue is where the problem is described and discussed; the pull request is where it is solved.

**Why:** a reviewer can follow any line of code back to the reason it exists: commit, PR, issue.

**How:**
- New issue: Issues tab, **New issue**, pick **Bug report** or **Feature or wishlist item**. The forms ask the right questions.
- Write titles as the outcome: "Group routes by item", "Best trades never load at grey-space stations".
- Close issues from a PR by writing `Fixes #12` (or `Closes #12`) in the PR description. GitHub closes the issue when the PR merges and links the two.
- Phase test results still go in the phase testing document. Anything in them that needs work becomes an issue that links back to that document.

## Labels and milestones

**Labels** say what kind of work an issue is and where it belongs:

| Label | Meaning |
|---|---|
| `bug`, `enhancement`, `documentation`, `question` | Kind of work |
| `epic:core`, `epic:assisted-trading`, `epic:mining` | Which [epic](epics/README.md) it belongs to |
| `area:plugin`, `area:backend`, `area:web-ui`, `area:ci` | Which part of the code it touches |
| `needs-spec` | Needs a spec or decision before anyone builds it |
| `good first issue` | Small and self-contained; good for a newcomer |
| `dependencies` | Opened by Dependabot |

**Milestones** are the phases: "Core Phase 3: web UI", "Core Phase 4: deeper analysis", and so on. An issue with no milestone is in the **backlog**: wanted, but not scheduled. When you plan a phase, move backlog issues into its milestone. The milestone page then shows progress as a percentage of closed issues.

## Projects board

**What:** a GitHub Projects board shows issues and PRs as cards in columns (Backlog, Ready, In progress, In review, Done).

**How to set it up (about two minutes):**
1. On your GitHub profile, **Projects**, **New project**, pick the **Board** template, name it "EVO".
2. In the project's settings, link it to this repository.
3. In **Workflows**, turn on "Item added to project", "Item closed" and "Pull request merged" so cards move by themselves.
4. On the repository's Issues tab, select all open issues and use **Projects** to add them.

## Branches and pull requests

**What:** `main` always works. Each change happens on a short-lived branch and comes back through a pull request.

**How:**
- Name branches by type and topic: `feat/group-routes`, `fix/greyspace-routes`, `docs/conventions`.
- One issue per branch, merged within days rather than weeks.
- The PR template asks what changed, why, how it was tested, and whether docs and the changelog are updated. Fill it in even when you are the only reviewer: it is the record a hiring manager will read.
- Use **Squash and merge**. The PR becomes one commit on `main`, and its title becomes the commit message.
- Delete the branch after merging (the repository already does this automatically).

## Conventional Commits

**What:** a fixed format for commit messages and PR titles: `type(scope): summary`.

| Type | Use for | Version bump |
|---|---|---|
| `feat` | A new feature for the player | minor (0.4.1 to 0.5.0) |
| `fix` | A bug fix | patch (0.4.1 to 0.4.2) |
| `docs` | Documentation only | none |
| `test` | Tests only | none |
| `refactor` | Code change with no behaviour change | none |
| `perf` | Faster, same behaviour | patch |
| `build`, `ci` | Docker, packaging, workflows | none |
| `chore` | Housekeeping, dependency bumps | none |

Scopes for this repo: `plugin`, `ingest`, `api`, `web`, `db`, `docs`, `ci`. A `!` after the type (`feat(api)!:`) marks a breaking change.

Examples:
- `feat(web): group routes by item`
- `fix(api): include grey space when docked there`
- `docs: add conventions guide`

**Enforced by:** the **PR title** check fails a PR whose title does not match. Because PRs are squash-merged, that is enough to keep `main` consistent. Commits inside a branch can be less strict.

## Changelog and releases

**What:** `CHANGELOG.md` lists what changed in each version, in plain language, newest first ([Keep a Changelog](https://keepachangelog.com/en/1.1.0/) format). Versions follow [Semantic Versioning](https://semver.org/): `MAJOR.MINOR.PATCH`. Below 1.0.0 anything may change, so this project uses minor versions for new features and patch versions for fixes.

**How:**
1. Every PR adds a line under **Unreleased**, in the right group: Added, Changed, Fixed, Removed.
2. To release (for example at the end of a phase):
   - Bump the version in the plugin, `backend/pyproject.toml` and `web/package.json`.
   - In `CHANGELOG.md`, rename **Unreleased** to `[0.5.0] - YYYY-MM-DD` and start a new empty **Unreleased** above it. Update the compare links at the bottom.
   - Merge that PR, then on GitHub: **Releases**, **Draft a new release**, create the tag `v0.5.0` on `main`, and paste that version's changelog section as the notes.

The changelog already covers 0.1.0 to 0.4.1. Tagging those past versions is optional; a good start is to tag `v0.4.1` on the current `main` and release `v0.5.0` when Phase 3 merges.

## Decision records (ADRs)

**What:** `docs/decisions/` holds one short record per design choice: context, decision, alternatives, consequences. The industry name is Architecture Decision Record (ADR). This project already has fifteen.

**Why:** it is the strongest single signal that design choices were deliberate. In an interview you can point to a record and explain the trade-off.

**How:** see [decisions/README.md](decisions/README.md). Link the record from the PR that implements it.

## CI quality gates

**What:** GitHub Actions runs checks on every pull request. A red check means "do not merge".

| Workflow | Checks |
|---|---|
| `CI` / lint | `ruff check` and `ruff format --check` (Python style and common bugs) |
| `CI` / test | Back-end tests against PostgreSQL; plugin tests in Lua 5.1 |
| `CI` / web, e2e (from Phase 3) | ESLint, TypeScript type check, unit tests, build, API types up to date, a browser smoke test |
| `PR title` | Conventional Commits format |
| `CodeQL` | Security analysis |

**Planned next** (tracked as issues): `mypy` type checking for the back end, and a test coverage report.

**How:** open the PR's **Checks** tab to see which step failed and its log. Fix it on the branch and push; the checks run again.

## Dependabot and CodeQL

**Dependabot** reads `.github/dependabot.yml` and checks the Python packages, npm packages (web UI), Docker base image and GitHub Actions for new versions. Once a week, on Monday, it gathers every update into **one** PR. That PR runs CI, so if the checks pass you can usually merge it. If a check fails, one update in the bundle is usually the cause (often a major version): fix it on the PR branch, or add an `ignore` entry for that package and let next week's PR try again. Security fixes do not wait for Monday: each gets its own PR straight away. It also raises **security alerts** for known vulnerabilities: turn these on under Settings, Code security, "Dependabot alerts" and "Dependabot security updates".

**CodeQL** is GitHub's code scanner. It looks for security problems, such as SQL built from user input, in the Python code and the workflow files. Findings appear under the Security tab, Code scanning. Treat a finding like a bug: fix it, or dismiss it with a reason.

## Branch protection

**What:** a rule on `main` that GitHub enforces: changes only through pull requests, and only when the required checks are green.

**How:** Settings, Rules, Rulesets, **New branch ruleset**, target `main`:
- Require a pull request before merging (0 approvals, since you are the only maintainer).
- Require status checks to pass: `lint`, `test`, `web`, `e2e`, `conventional-commit`.
- Block force pushes.

Under Settings, General, Pull Requests, allow only **squash merging** and set the default commit message to "Pull request title". This makes the PR title check meaningful.

## Repository hygiene

- **README** is the storefront: what it does, a screenshot or GIF, a one-command quick start, the architecture diagram, and links onward.
- **LICENSE**: GPL-3.0. Anyone may use and change the code, but changed versions they share must stay open source. MIT is the common alternative if you prefer fewer conditions; changing it is your call.
- **CONTRIBUTING.md**, **SECURITY.md**, issue and PR templates: show that the project is ready for other people.
- **No secrets** in the repository: `.env` is ignored, `.env.example` holds safe defaults.

## Talking about it in an interview

A few things worth pointing to:
- A bug report issue, the PR that fixed it (with tests), and the changelog line: the whole loop.
- A decision record where you chose between alternatives, and why.
- The CI checks on a PR, and a Dependabot PR you merged.
- The phase documents with test steps: you tested your own software against written acceptance checks.
