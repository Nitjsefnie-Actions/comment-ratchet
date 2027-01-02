# Contributing to comment-ratchet

Issues and pull requests are welcome, especially a small source fixture whose
measured byte pair or ratchet verdict differs from the README. Include the
source, language, expected counts and the actual command output.

## LLM and agent contributions are welcome

You may use an LLM or coding agent. There is no separate review queue or
expectation that you rewrite its output by hand. Two conditions apply:

1. Disclose the serving model in each commit it authored:

   ```
   Co-Authored-By: <Model Name> <noreply@example.com>
   ```

   Use the plain model name, without a context-window suffix. For GPT-6.1 Sol,
   use `Co-Authored-By: GPT-6.1 Sol <noreply@openai.com>`. Inspect all outgoing
   commits, not only the tip:

   ```bash
   git log --format='%h %(trailers:key=Co-Authored-By,valueonly)' origin/main..HEAD
   ```

2. Verify every behavioral claim. Paste the command, actual output and exit
   status. A suite piped through another command can hide its failure.

## A new file is invisible until you name it

`.gitignore` denies by default and names back the files this repository ships.
Reopen a directory before allowing files inside it:

```
*
!tests/
tests/*
!tests/run.sh
```

After changing ignore rules, seed a junk file in each kept directory, prove
`git check-ignore -v` ignores it, and verify every intended file is tracked.

## Getting it running

Use Python 3.15 (any patch release), Node 24.24.0, Git, bash and ShellCheck.
Install the pinned toolchain into a venv; use the committed npm lockfile:

```bash
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install --require-hashes --only-binary=:all: -r requirements-test.txt
npm ci --ignore-scripts --no-audit --no-fund
tests/run.sh
shellcheck tests/run.sh
```

CI also lints and type-checks the Python. Install `requirements-lint.txt` the
same way, then run from the repository root:

```bash
python3 -m ruff check --select E9,F63,F7,F82 .
git ls-files "*.py" | xargs python3 -m pycodestyle
git ls-files "*.py" | xargs pylint --rcfile=.pylintrc
```

The `types` workflow runs [type-ratchet](https://github.com/Nitjsefnie-Actions/type-ratchet):
pyright's error count, measured with `pyrightconfig.json`, may not exceed
`pyright-baseline.json`, and a push to `main` lowers that record.

The suite ports claudit's measurement fixtures and ratchet boundaries, then
exercises the CLI against real disposable Git repositories. It covers exact
seed fallback, the require-tight records map over changed paths, base-file
authority, lower-only tightening, targeted fetch,
input validation, event dispatch, isolated consumer imports and the aggregate
verdict. Temporary repositories configure their own test identity; they never
change this checkout's commit identity. Run suites bare and read their actual
exit status.

The action installs its own dependencies and sets up Python and Node. To test
runner integration, install a branch in a disposable consumer repository and
run its PR workflow. Local subprocess tests do not replace a hosted run.

## Tighten this repository's records

On a default-branch push whose run passes a non-empty `push-key`, the action
commits the tightened comment-share records to the default branch itself; in
a repository whose workflows pass none, pull requests maintain the records.
This repository's `tests` workflow passes its key on a push to `main`, so the
action commits this repository's comment-share records on its default branch
too.
The size baseline is checked by the size-ratchet install block in
[size-baseline.yml](.github/workflows/size-baseline.yml): a pull request that
shrinks, deletes or excludes a recorded file may keep its entry, which the
check names in a notice, and the block's push run on `main`, which passes the
same non-empty key, tightens the records and commits any change itself. A pull request may keep the
base comment-share pair of a recorded file it changes: its check names the
entry tighten writes as a notice, and the push run on `main` commits it.
Growth past a record still fails.

For initial adoption, generate the exact seed for the proposed head and commit
it with the PR, because a seedless base uses the head seed under the strict
fallback rule:

```bash
COMMENT_RATCHET_MODE=tighten GITHUB_WORKSPACE="$PWD" python3 -I run.py
git add .github/comment-share.json
```

After adoption, head edits never replace the base policy for a check, and
records never rise: a pull request lowers an entry, carries its change or keeps
a changed file's base pair for the push run on `main` to lower, or its check
fails naming the pair.

## Test coverage

The `tests` workflow runs the suite through
[test-ratchet](https://github.com/Nitjsefnie-Actions/test-ratchet):
`plan` splits the test files into shards balanced by recorded run time, each
`test` job runs one shard's tests with coverage measured on Ubuntu and macOS,
and `report` combines the shards' coverage, gates the `ubuntu-latest-py3.15`
cell against the floor committed in `.github/ci-thresholds.json`, a floor that
only rises, and comments on the pull request. `.coveragerc` limits the report
to run.py and scripts/ci/*.py. A language with no record is reported and not
gated. The records and `.github/test-times.json` move only on a push to
`main` whose gate passed and whose artifacts all passed, committed with the
`main-push` environment's deploy key. A fork's pull request gets its comment
from `test-ratchet-comment.yml` once `tests` completes.

## House style

- Comments explain why. Keep the workflow comments that record supply-chain,
  permission, trigger and exit-status decisions accurate when changing a step.
- Inputs are environment data. Keep `${{ inputs.* }}` out of shell program
  text, and execute only the action's code and pinned parser dependencies.
- Preserve the port's lexical byte-count semantics. Add literal source and
  byte-pair fixtures for a measurement change; keep integer cross-products.
- Test behavior rather than prose. Do not pin README wording. For a bug fix,
  first reproduce the failure with a test that fails before the fix.

## CI conventions

The aggregate in `tests.yml` calls the audit, secrets and CodeQL
workflows on pull requests and pushes to main. CodeQL also runs directly on other
branch pushes to analyse the branch tip before merge. Direct runs share
a group per ref so a new push cancels work on a superseded tip. Pull
request and main analyses belong to the aggregate and use separate
per-run groups. Scheduled scans revisit history and pick up new rules.

The audit covers the requirements files at the root and under
`.github/workflows/`. The pip-audit manifest pins the tool but lets its
dependencies resolve afresh on each run. The job retries the whole
install so a transient failure outside pip's own retry list, such as an
HTTP 504, gets another attempt.

The actionlint job keeps curl's timeouts in `download.sh`, checks the
tarball's SHA-256 before extraction and uses the same install backoff
as the tests via `retry.sh`. Its `requirements.txt` includes the root
manifest so the composite wrapper reuses the action's ruamel.yaml pin.
A zizmor audit error (exit 1), such as a failed GitHub API
request, gets up to three attempts with waits of 15 and 30 seconds.
Findings (exits 11–14) and other errors fail the check immediately.

The audit also checks the npm lock because the JavaScript and TypeScript
parsers ship as npm dependencies. Dependabot groups npm version updates
separately from security updates.

## Commit messages

Use Conventional Commits with a required scope:

```
<type>(<scope>): <summary>

<body explaining why, when needed>

Co-Authored-By: <Model Name> <noreply@example.com>
```

The summary is imperative, lower case, has no trailing full stop and fits in
72 characters. One logical change per commit.

| Type | Use |
| --- | --- |
| `feat` | New behavior a caller can observe |
| `fix` | A caller-visible defect |
| `docs` | Documentation |
| `test` | Regression cases or test machinery |
| `build` | Dependency manifests Dependabot bumps: root pip and npm |
| `ci` | Workflows, Dependabot or automation |
| `refactor` | Structure without behavior changes |
| `perf` | A measured optimization |
| `chore` | Repository housekeeping |
| `revert` | A named earlier change |

| Scope | Subject |
| --- | --- |
| `action` | Inputs, dispatch and `action.yml` |
| `ratchet` | Measurement, records and policy |
| `harness` | Test machinery |
| Workflow name | That workflow, with type `ci` |
| `deps` | Dependency bumps, including Dependabot |
| `readme`, `contributing`, `security`, `coc` | The named document |
| `templates`, `repo` | Repository forms or furniture |

A workflow's name is a scope only with type `ci`: `ci(tests)` changes the
workflow, while `test(harness)` changes test machinery. Use `ci(deps)` for
dependency updates of actions and the workflow tooling pins, and `build(deps)` for
root pip and npm manifests. Breaking changes use both `!` and a `BREAKING CHANGE:`
footer explaining the caller impact. Releases follow semantic versioning:
breaking changes bump major, features minor, and other fixes patch.

## Issues

Use the [issue form](.github/ISSUE_TEMPLATE/issue.md). Its Description records
observed behavior; a proposed mechanism or fix belongs under Suggested Fix,
marked unverified. Omit reproduction steps that do not reliably reproduce it.
Exploitable input execution or ratchet bypass belongs in a
[private security advisory](https://github.com/Nitjsefnie-Actions/comment-ratchet/security/advisories/new).

### Claim it before you start

Comment `/claim` on an open unassigned issue, then confirm your login appears
in its assignees. This repository's claim workflow uses the separate
[claim action](https://github.com/Nitjsefnie-Actions/claim). Release an issue
you stop working on before it closes.

## One maintainer, on purpose

[@Nitjsefnie](https://github.com/Nitjsefnie) maintains this project. Security
response commitments depend on that maintainer's availability; see
[SECURITY.md](SECURITY.md).

## Pull requests

Keep changes small and single-purpose. Claim the issue first, name it in the
PR's Related Issues and Pull Requests section, and follow the repository's PR
template. Include what changed, why and actual verification output. File a
second defect separately rather than silently expanding the patch.
