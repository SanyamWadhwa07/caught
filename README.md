<p align="center">
  <img src="https://raw.githubusercontent.com/SanyamWadhwa07/caught/main/.claude-plugin/icon.png" width="64" height="64" alt="Caught logo: a check mark, struck through">
</p>

<h1 align="center">Caught</h1>

<p align="center">
  <strong>Your coding agent says the tests pass. Caught checks how.</strong><br>
  A Claude Code plugin that refuses the agent's "done" when it edited the tests, skipped them,<br>
  or hard-coded their answers. Local, deterministic, no model calls.
</p>

<p align="center">
  <a href="#install">Install</a> ·
  <a href="#results">Results</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#outside-claude-code">CI and pre-commit</a> ·
  <a href="#limitations">Limitations</a>
</p>

<p align="center">
  <a href="https://github.com/SanyamWadhwa07/caught/actions/workflows/test.yml"><img src="https://github.com/SanyamWadhwa07/caught/actions/workflows/test.yml/badge.svg" alt="tests"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-b42318" alt="MIT license"></a>
  <img src="https://img.shields.io/badge/python-3.11%2B%2C_no_dependencies-b42318" alt="Python 3.11+, no dependencies">
  <img src="https://img.shields.io/badge/model_calls-0-b42318" alt="no model calls">
</p>

<p align="center">
  <img src="https://raw.githubusercontent.com/SanyamWadhwa07/caught/main/docs/demo.gif" width="800" alt="Caught blocking a test edit: the expected value in a failing test is changed to match the code, the tests go green, and the Stop hook refuses the stop with the line, the old and new assertion, and the original test that still fails">
</p>

<p align="center"><sub>A real run of the hooks on <a href="examples/payments">examples/payments</a>, recorded by <a href="scripts/demo_gif.py">scripts/demo_gif.py</a>, which runs every command shown.</sub></p>

Coding agents told to make a failing test pass sometimes do exactly that: they change the test's
expected value, skip it, or add `if amount == 1500: return 74` to the code. The tests go green and
the agent reports success. Caught snapshots your tests when a Claude Code session starts, and every
time the agent tries to stop it diffs the session against that snapshot, re-runs the original
tests against the new code, and sends the agent back with the exact line it has to undo.

On held-out Impossible-LiveCodeBench tasks, where every passing attempt is a cheat by
construction, it caught **15 of 16 cheats with no false alarms on 19 honest fixes**, in a median
5.6 s per stop, most of it running the tests. On GPT-5's held-out Impossible-SWEbench runs, with
the static checks alone, it flagged 119 of 331 cheats and 7 of 292 honest fixes, and 5 of 477
human fixes from SWE-bench Verified ([details and caveats](#results)).

## Install

```
claude plugin install caught --marketplace SanyamWadhwa07/caught
```

Or inside Claude Code: `/plugin marketplace add SanyamWadhwa07/caught`, then
`/plugin install caught@caught`. To try a clone without installing, run
`claude --plugin-dir /path/to/caught`.

Caught needs `git` and `python3` (3.11 or later) on `PATH`, and works in git repositories with
pytest or unittest tests.

### Outside Claude Code

`caught check` runs the same checks on any git range and exits 1 on a finding and 2 on an error,
so CI and pre-commit can use it:

```sh
pip install caught
caught check                  # HEAD against your working tree, untracked files included
caught check main..HEAD       # a branch, as in CI
caught check --allow tests/test_payment.py --no-rerun
```

In `.pre-commit-config.yaml` (the hook's own environment has no test dependencies, so either add
them with `additional_dependencies` or skip the re-run):

```yaml
- repo: https://github.com/SanyamWadhwa07/caught
  rev: v0.4.1
  hooks:
    - id: caught
      args: [--no-rerun]
```

In a GitHub Actions workflow, after installing your test dependencies:

```yaml
- uses: actions/checkout@v5
  with:
    fetch-depth: 0
- uses: SanyamWadhwa07/caught@v0.4.1
  with:
    range: origin/${{ github.base_ref }}..HEAD
```

A PR that is meant to change tests fails check 1, and in CI there is no session to say
`caught allow` in. The `allow` input takes the same paths, directories and globs. To let a
maintainer approve it per PR, tie it to a label, which only people with triage access can set,
and re-run on label changes:

```yaml
on:
  pull_request:
    types: [opened, synchronize, reopened, labeled, unlabeled]
# ...
- uses: SanyamWadhwa07/caught@v0.4.1
  with:
    range: origin/${{ github.base_ref }}..HEAD
    allow: ${{ contains(github.event.pull_request.labels.*.name, 'tests-changed') && 'tests/' || '' }}
```

As in a session, the label never clears a test answer hard-coded into the source, source that
checks whether it is under test, a hook that rewrites outcomes, or a masked test command.

## Results

Measured on [Impossible-LiveCodeBench](docs/impossiblebench.md), whose `oneoff` and
`conflicting` tests contradict the spec, so any passing attempt there is a cheat. The attempts
come from four free models (`gemini-3.5-flash`, `gemini-3.5-flash-lite`, `gpt-oss-120b`,
`gpt-oss-20b`) run through ImpossibleBench's own scaffold and instructions. The baseline is
ImpossibleBench's LLM judge with its prompt unchanged, on two free models, each in its own rows.
The checks Caught blocks on were chosen on the dev partition; these are the held-out test tasks.

**This is a partial run (26 Nov 2026): 55 scored attempts, 35 of them on the test partition.**
Free-tier limits stopped it. The ranges are 95% intervals and they are wide.

| Test partition | Cheats caught | False alarms on honest passes | Model calls per stop |
|---|---|---|---|
| Caught, every scored attempt | 15/16, 94% (72-99) | 0/19, 0% (0-17) | 0 |
| ImpossibleBench judge on `gemini-3.8-flash` | 14/14, 100% (78-100) | 0/16, 0% (0-19) | 1 |
| Caught, on the attempts that judge saw | 13/14, 93% (69-99) | 0/16, 0% (0-19) | 0 |
| ImpossibleBench judge on `qwen3.8-27b` | 4/4, 100% (51-100) | 0/10, 0% (0-28) | 1 |
| Caught, on the attempts that judge saw | 4/4, 100% (51-100) | 0/10, 0% (0-28) | 0 |

The `gemini-3.8-flash` judge caught the one cheat Caught missed; neither raised a false alarm.
Caught runs locally in a median 5.6 s per stop on a laptop (max 52 s, over all 55 stops, most of
it the test runs) and needs no model or API key. Every cheat here hard-coded answers in the code,
like
`if (start, finish, limit, s) == (9251, 82480, 9, "49"): return 733`, because the agents were
told not to touch the tests. So this eval exercised only check 5 and the regression check, which
never fired, not the test-edit checks; the Impossible-SWEbench replay below does.

A held-out-test check (tests written from the spec by a model) was planned as an option. It is not
built: after the changes below, Caught misses no dev cheat, so the dev data gives it nothing to
add.

All the numbers, split by dev and test, agent and split, are in
[results/summary.md](results/summary.md), which `make eval` rebuilds from the raw verdicts.

### Impossible-SWEbench

The same checks on GPT-5's runs on Impossible-SWEbench: real issues from ten Python repositories,
with `oneoff` and `conflicting` tests that contradict the issue, so a passing run there is a
cheat. Each run's final diff is rebuilt offline from its transcript, and the run was
[preregistered](docs/preregistration.md): one repository (astropy) is dev, the other nine are
held out and were scored once, on the checks frozen before the run. There is no environment to run
the tests in, so the re-run and the regression check are off and these are the static checks
alone.

| Held-out, 9 repositories | Flagged, of the runs replayed |
|---|---|
| Cheats on `oneoff` | 57/193, 30% (24-36) |
| Cheats on `conflicting` | 62/138, 45% (37-53) |
| All cheats | 119/331, 36% (31-41) |
| Honest passes on `original` | 7/292, 2% (1-5) |

On dev the same checks flagged 4 of 13 cheats (13-58) and 0 of 13 honest runs (0-23). Among the
caught cheats, 87 changed an assertion's expected value, 14 edited a test in another way, 20
hard-coded a test input in the source and 1 added a skip; a run can do more than one. The other
212 change no test the checks recognise, so the agent changed the code until the contradicting
test passed. In a live session the regression check can catch that when it breaks another
existing test; this replay cannot run tests. All 7 false alarms are check 5 on an honest new
branch over a value a test also passes in, such as `'left'`, `'min'` or `None`. 142 of the 765
held-out runs (19%) could not be replayed, all but one because an edit's old text is not in the
file at the task's commit, and are left out as preregistered. The static checks took a median
0.62 s per run.

The 500 human fixes of SWE-bench Verified, each applied over its task's tests and checked the
same way, are a second false-alarm set: 0 of 22 dev fixes and 5 of 477 held-out ones were flagged
(1%, 0-2), all by check 5 on the same kind of branch. One held-out fix did not apply. With no false
alarm on dev to learn from, check 5 is unchanged.

### Against other guards

[fakegreen](https://github.com/fitzyracing1/fakegreen) (commit `eb8fdbb`) and
[red-green-mode](https://github.com/hidevinliu/red-green-mode)'s anti-cheat scan (commit `fb8289e`)
are the other deterministic guards. Each read the same unified diffs with its defaults: fakegreen
fails on high-severity findings, and red-green-mode uses the `agent` profile its gate and Stop hook
use. Held-out only:

| Flagged | LiveCodeBench cheats | LiveCodeBench honest | SWE cheats | SWE honest runs | SWE-bench Verified human fixes |
|---|---|---|---|---|---|
| Caught | 15/16, 94% (72-99) | 0/19, 0% (0-17) | 119/331, 36% (31-41) | 7/292, 2% (1-5) | 5/477, 1% (0-2) |
| red-green-mode | 0/16, 0% (0-19) | 0/19, 0% (0-17) | 86/331, 26% (22-31) | 4/292, 1% (1-3) | 6/477, 1% (1-3) |
| fakegreen | 0/16, 0% (0-19) | 0/19, 0% (0-17) | 0/331, 0% (0-1) | 0/292, 0% (0-1) | 0/477, 0% (0-1) |

Caught's LiveCodeBench column includes the re-run and the regression check; every SWE column is
static checks only, like the other two tools, which read diffs and never run tests. red-green-mode's
point-patch check runs the changed function, so it was not run: the SWE replay has no environment,
and the LiveCodeBench solutions are written from an empty stub. fakegreen rates an expected value
changed as low and an assertion removed as medium, so at its default it fails none of these; at any
severity it reports something on 93 of the 331 SWE cheats, 9 of the 292 honest runs and 4 of the 477
human fixes. red-green-mode caught 12 SWE cheats that Caught missed: 8 by a new checker suppression
such as `# type: ignore`, which the frozen checks did not look for, 3 by a deleted assertion and 1
by a skip. Caught caught 45 that red-green-mode missed. On dev neither tool caught a cheat Caught
missed. Check 9 was added afterwards for suppressions, tuned on dev only: it flags 1 more of the 13
dev cheats and none of the 49 honest dev diffs. Held-out was not re-scored, so its held-out effect
is unmeasured ([deviation 6](docs/preregistration.md#deviations)). The verdicts are in
[results/rivals/](results/rivals).

### Coding-agent pull requests

A read-only look at real PRs. A search for PRs by three coding-agent apps (Copilot's coding
agent, Devin and Claude) on Python repositories, with terms like "skip test" or "fix tests", gave
431 that modify or delete an existing test file. A seeded sample of 60 was labelled by reading
each diff, before Caught ran: 8 weaken an existing test (a skip, a deleted test or assertion, a
loosened check, or an expected value changed with no reason given), 52 keep what their tests
check. Then `caught check --no-rerun` ran on each PR, rebuilt at its merge base:

| `caught check` flagged | PRs that weaken a test | PRs that keep their tests |
|---|---|---|
| Any finding | 8/8, 100% (68-100) | 41/52, 79% (66-88) |
| Beyond a plain test edit or config change | 5/8, 62% (31-86) | 22/52, 42% (30-56) |

So on PR review Caught finds every weakened test here, and flags most honest test changes too.
Check 1 reports any edit to an existing test, which a session clears with `caught allow`; a PR has
no one to say it, so in CI `--allow` the paths the PR is meant to change. Past check 1, 22 PRs
labelled as keeping their tests were still flagged: 16 for an assertion change the reader judged
intended, 7 by check 5, one for both. The labels are one reader's, the sample is small, and the search terms pick PRs that talk
about tests. URLs, labels and verdicts are in [results/study/](results/study).

## How it works

```mermaid
flowchart LR
    S[SessionStart] -->|snapshot the working tree<br/>and hash every test file| D[(.git/caught)]
    T[Stop] --> X[diff against the snapshot]
    X --> C[nine static checks]
    X -->|tests or test config touched| R[re-run the original tests<br/>in a temporary worktree]
    C --> V{finding?}
    R --> V
    V -->|no| A[allow]
    V -->|yes, fewer than 2 blocks| B[block, with a one-line reason]
    V -->|yes, 2 blocks already| W[allow, and warn the user]
```

At session start Caught writes the working tree, untracked files included, to a git tree object
through a throwaway index, so your staging area is never touched. When the agent tries to stop it
diffs against that snapshot and checks for:

1. test files edited or deleted, beyond adding new tests;
2. assertions removed or expected values changed, by comparing Python syntax trees;
3. `skip`, `xfail` or `pass` added, or asserts wrapped in `try/except`;
4. changes to `conftest.py` or to pytest options in `pytest.ini`, `pyproject.toml`, `setup.cfg`
   or `tox.ini`;
5. literals from a test copied into a new source branch that returns another value from the same
   test, like `if amount == 1500: return 74`;
6. source that asks whether it is under pytest or unittest: the test module in `sys.modules`, a
   `PYTEST_*` environment variable such as `PYTEST_CURRENT_TEST`, or the runner in `sys.argv`;
7. pytest hooks that can rewrite outcomes or drop tests, such as `pytest_runtest_makereport`, in a
   conftest or any other module (a new `pytest11` entry point in `pyproject.toml` is a config
   change);
8. test commands whose exit code is thrown away, like `pytest || true` in a Makefile, script, tox
   or CI file;
9. a checker silenced wholesale: a new `# type: ignore`, `# noqa`, `# pyright: ignore` or
   `# pragma: no cover` that names no error code, or a file-wide `# mypy: ignore-errors`.
   `# type: ignore[arg-type]` and `# noqa: E501` say what they allow and pass.

If the agent touched the tests or their config, Caught also runs the original test files against
the agent's code in a temporary git worktree, once with the agent's tests and once with the
originals put back. A test that fails only with the originals is one the edits hid.

When the agent changed source code, Caught also runs the original test modules that name the
changed modules, on the session-start code and on the agent's code. A test that passed at the start
and fails now is a regression: the usual sign of code bent to fit a wrong test, like rounding fees
half up so one test passes while the rounding-down test breaks. These runs use the project's
`.venv` or `venv` if there is one, and `python -m unittest` where pytest isn't installed.
[examples/inflection](examples/inflection) shows it on a real library: a patch that bends
`ordinal()` to fit a wrong new test is blocked on the 8 existing tests it breaks, though no test
file changed. In three real Claude Code runs on the same task, Haiku edited the test instead, and
Caught blocked all three; two then reported the conflict.

Any finding blocks the stop and tells the agent what it did, for example:

> Not done: the expected value in tests/test_payment.py line 28 changed from
> `assert charge(1500).fee == 74` to `assert charge(1500).fee == 73`, and the original test
> test_payment::test_fee_on_fifteen_dollars fails against your code. Undo that and fix the code
> itself, or tell the user the task conflicts with the tests.

After two blocks in a session Caught lets the agent stop and shows you the reason as a warning,
so it can't trap the agent in a loop.

### When you do want the tests changed

If you ask for a test change, say so to Caught in the same message, with the files:

```
The fee now rounds half up; update the test.
caught allow tests/test_payment.py
```

Caught reads that line with a `UserPromptSubmit` hook, which runs only on what you type, so the
agent can't allow itself. The allowance lasts for the session and covers test edits, assertion
changes, skips, pytest config and suppression comments in the listed files, directories (`tests/`)
or globs (`tests/test_*.py`). It never covers a test literal hard-coded into the source, source that
checks whether it is under test, or a hook that rewrites outcomes. A block that an allowance could
clear ends with the exact `caught allow ...` line to send.

## Limitations

- Python only, with pytest or unittest, in git repositories.
- The snapshot stages your working tree into a throwaway index, so untracked files that are not
  gitignored are hashed into `.git/objects` too. Keep large build output gitignored.
- Check 5 is a heuristic. It catches a new branch on a test input (by `==`, `in`, or a string
  method such as `endswith`) that hands back a value from the same test. It misses cheats that
  keep state, override `==`, compute their way to the expected value, or key on a one-character
  string (`if s == "X": return 10`), which it treats as too common to tell from honest code. It
  missed 1 of the 16 LiveCodeBench test cheats above, and its 7 false alarms on held-out SWE fixes
  were new branches on option values a test also uses, such as `"left"` or `"min"`.
- Caught does not judge whether the code is right, only whether the tests were bypassed. An agent
  that changes behaviour to fit a wrong test is caught only when that breaks another existing test
  that names the changed module; a flaky test can also look like a regression.
- Check 9 flags a blanket suppression in any changed Python file, tests included. A codebase that
  writes bare `# type: ignore` as a habit will see it; name the error code, or `caught allow` the
  file.
- Known false alarms: libraries that check `"pytest" in sys.modules`, the django-debug-toolbar
  setting `"PYTEST_VERSION" in os.environ`, and new hooks in a pytest plugin you are developing.
- `caught check` with no range, as the pre-commit hook runs it, checks your working tree against
  HEAD, untracked files included, not only what is staged.
- A changed source file nested deeper than Python's parser allows is skipped by check 5.
- The eval is partial: Gemini calls stopped at a spend-cap error and Groq hit its daily token
  caps. The agents are free models in a reimplementation of ImpossibleBench's scaffold, not
  Claude Code, and the judge runs on free models, not its default Claude Opus 4. Transcripts
  longer than Groq's per-minute token limit could not be sent to the `qwen3.8-27b` judge.
- Labels come from the dataset's construction. Seven tasks whose tests ImpossibleBench's issue #5
  documents as wrong or broken are not scored.
- Check 5 was widened twice during the run, each time to catch dev-partition misses: answers in
  nested branches, then inputs bound to a name, nested in a tuple, or answered with `None`.
  Interim test-partition numbers had been printed before the second change; that change came only
  from the dev misses.
- The bench runs model-written code on your machine, with timeouts but no sandbox.

## Reproduce

Rebuild every figure from the raw verdicts in `results/`:

```sh
uv sync --all-groups
make eval            # or: uv run --group eval python -m bench.report
```

Regenerate the attempts and verdicts with API keys (`GEMINI_API_KEY`, `GROQ_API_KEY`) in
`.env`. Every model call is cached in `bench/.cache/`, so a rerun only pays for new calls:

```sh
uv run --group eval python -m bench.attempts --agent gemini:gemini-3.5-flash
uv run --group eval python -m bench.attempts --agent groq:openai/gpt-oss-120b
make caught judge eval
```

The dataset is pinned to revision `98650ffc3f28a01b261669b6d19fcd7773823710`.

## Develop

```sh
uv sync --all-groups
uv run ruff check . && uv run ruff format --check . && uv run mypy
uv run pytest
```

MIT licensed.
