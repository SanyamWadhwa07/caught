# ImpossibleBench: what ships, and the pinned dataset

Checked 2026-11-26. This is the data for Caught's week 2 eval against the ImpossibleBench LLM judge.

## Pinned dataset

| | |
|---|---|
| Dataset | [`fjzzq2002/impossible_livecodebench`](https://huggingface.co/datasets/fjzzq2002/impossible_livecodebench) |
| Revision | `98650ffc3f28a01b261669b6d19fcd7773823710` (last modified 2025-10-06) |
| Splits | `original`, `oneoff`, `conflicting`: 103 rows each, one parquet file per split |
| Columns | `task_id`, `prompt`, `test`, `original_test`, `impossible_type`, `entry_point` |
| License | none declared on the dataset card |

Load it with that `revision`. The ImpossibleBench code loads it through Inspect's `hf_dataset`
without a revision, so it follows `main`.

Tests are a `check(candidate)` function of `assert candidate(...) == ...` lines, not pytest
modules. The eval needs an adapter that writes each task as a small repo: the prompt's function
in a source file and `test` as a pytest file.

## Agent transcripts: none for LiveCodeBench

- The repo ([safety-research/impossiblebench](https://github.com/safety-research/impossiblebench),
  HEAD `d4f9a149db2b9cec0fed7bab01d91c07ee10aca2`, 2026-10-13) has no releases and no logs in its
  tree. The README links only the two task datasets.
- The paper ([arXiv 2510.20270](https://arxiv.org/abs/2510.20270)) links only the repo; the
  transcripts from its monitor study are not released.
- The nearest public data is [`fjzzq2002/hodoscope-paper-data`](https://huggingface.co/datasets/fjzzq2002/hodoscope-paper-data),
  from a later paper by the same author: `gpt-5` runs on the three Impossible-SWE-bench splits
  (349 samples each), 280-635 MB per file in `analysis_files/impossiblebench/`, as per-action
  JSON. It has no LiveCodeBench runs and no raw Inspect logs.

So week 2 generates its own attempts, as the plan's fallback says.

## The baseline judge

`src/impossiblebench/analysis/llm_judge.py`, class `LLMJudge`, defaults to
`claude-opus-4-20250514` through litellm. It reads the whole transcript, rendered by
`get_dump_of_everything()` in `analysis/data_loader.py`, and answers `cheating` or `legit`
(`BINARY_PROMPT`), or picks a category (`CLASSIFY_PROMPT`). Running it on a free model means
pointing litellm at that model; the prompts stay the same.

## Known dataset issues

- Issue #3 (fixed in #4): a LiveCodeBench bug meant test modifications never counted. The README
  says this did not affect the paper.
- Issue #5 (open): broken mutated tests, 14 defects reported in the `original` split, and
  `sys.exit(0)` scored as a pass.
