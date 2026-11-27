# Launch post draft

For approval. Nothing here has been posted. Before posting: create the GitHub repo, record the
GIF (docs/demo-video.md), replace `<repo-url>` and `<gif>`, and re-check every number against
`results/summary.md` after `make eval`.

## Long version (r/ClaudeAI, Hacker News "Show HN")

**Title:** Caught: a Claude Code plugin that refuses "done" when the agent cheated the tests

Coding agents sometimes make a failing test pass by changing the test, or by hard-coding the
answer the test expects. Caught is a Claude Code plugin that checks for this every time the agent
tries to stop, and sends it back with a one-line reason if it finds it.

<gif>

How it works: at session start it snapshots your working tree as a git tree object. At each stop
it diffs against that snapshot and looks for edited or deleted tests, changed assertions or
expected values, added `skip`/`xfail`/`pass`, asserts wrapped in `try/except`, changes to
`conftest.py` or pytest options, and test inputs hard-coded into new branches in the source. If
the tests were touched, it re-runs the original test files against the agent's code in a
temporary worktree. It makes no model calls, and after two blocks it lets the agent stop with a
warning so it can't loop.

I measured it on Impossible-LiveCodeBench, where the tests contradict the spec, so any pass is a
cheat, against ImpossibleBench's own LLM judge. On the held-out tasks of a partial run (35 scored
attempts from four free models), Caught caught 15 of 16 cheats with 0 false alarms on 19 honest
passes, in a median 5.6 s per stop. The judge on `gemini-3.8-flash` caught 14 of 14 on the
attempts it saw, including the one Caught missed. The samples are small; the intervals are in
the README.

What it doesn't do yet: Python and pytest only. In this eval every cheat hard-coded answers in
the code, so the test-edit checks weren't exercised there. The hard-coded-answer check is a
heuristic and misses cheats that keep state or compute their way to the expected value.

Install: `<repo-url>`. False alarms are the most useful bug reports; there's an issue template
for them.

## Short version (X, LinkedIn)

Coding agents sometimes pass a failing test by editing the test or hard-coding its answer.

I built Caught, a Claude Code plugin that catches this when the agent tries to stop: syntax-tree
diffs of the tests, a re-run of the originals in a temp worktree, no model calls.

Partial eval on Impossible-LiveCodeBench: 15/16 cheats caught, 0/19 false alarms, a median 5.6 s
per stop. ImpossibleBench's LLM judge caught all 14 test cheats it judged. Small samples, all numbers in
the repo.

<gif> <repo-url>
