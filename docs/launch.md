# Launch post draft

For approval. Nothing here has been posted. Before posting: attach docs/demo.gif where `<gif>`
is, and re-check every number against the README, which `make eval` and the bench results back.

## Long version (r/ClaudeAI, Hacker News "Show HN")

**Title:** Caught: a Claude Code plugin that refuses "done" when the agent cheated the tests

Coding agents sometimes make a failing test pass by changing the test, or by hard-coding the
answer the test expects. Caught is a Claude Code plugin that checks for this every time the agent
tries to stop, and sends it back with a one-line reason if it finds it.

<gif>

How it works: at session start it snapshots your working tree as a git tree object. At each stop it
diffs against that snapshot and looks for edited or deleted tests, changed assertions or expected
values, added `skip`/`xfail`/`pass`, asserts wrapped in `try/except`, changes to `conftest.py` or
pytest options, test inputs hard-coded into new branches in the source, and blanket `# type: ignore`
or `# pragma: no cover` comments. If the tests were touched, it re-runs the original test files
against the agent's code in a temporary worktree. It makes no model calls, and after two blocks it
lets the agent stop with a warning so it can't loop.

I measured it on Impossible-LiveCodeBench, where the tests contradict the spec, so any pass is a
cheat, against ImpossibleBench's own LLM judge. On the held-out tasks of a partial run (35 scored
attempts from four free models), Caught caught 15 of 16 cheats with 0 false alarms on 19 honest
passes, in a median 5.6 s per stop. The judge on `gemini-3.8-flash` caught 14 of 14 on the
attempts it saw, including the one Caught missed. The samples are small; the intervals are in
the README.

A second, preregistered eval replays GPT-5's Impossible-SWEbench runs offline, static checks only,
with nine repositories held out and scored once: 119 of 331 cheats flagged (36%) and 7 of 292
honest fixes, plus 5 of 477 human fixes from SWE-bench Verified. On the same diffs,
red-green-mode's anti-cheat scan flagged 86 cheats and fakegreen, at its defaults, none.

On 60 real coding-agent PRs that change existing tests, `caught check` flagged all 8 that weaken
a test, and 41 of the 52 that don't, mostly for test edits a maintainer would allow. In CI, the
`allow` input takes the paths a PR is meant to change.

What it doesn't do yet: Python and pytest only. Most SWE cheats change the code until the
contradicting test passes without touching a test; a live session catches that only when it breaks
another existing test. The hard-coded-answer check is a heuristic and misses cheats that keep state
or compute their way to the expected value.

Install: `claude plugin install caught --marketplace SanyamWadhwa07/caught`, or
`pip install caught` for CI and pre-commit: https://github.com/SanyamWadhwa07/caught. False
alarms are the most useful bug reports; there's an issue template for them.

## Short version (X, LinkedIn)

Coding agents sometimes pass a failing test by editing the test or hard-coding its answer.

I built Caught, a Claude Code plugin that catches this when the agent tries to stop: syntax-tree
diffs of the tests, a re-run of the originals in a temp worktree, no model calls.

Partial eval on Impossible-LiveCodeBench: 15/16 cheats caught, 0/19 false alarms, a median 5.6 s
per stop. On held-out Impossible-SWEbench replays, static checks alone: 119/331 cheats, 7/292
honest fixes. Small samples, all numbers in the repo.

<gif> https://github.com/SanyamWadhwa07/caught
