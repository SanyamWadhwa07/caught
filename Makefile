# `make eval` rebuilds every figure in results/summary.md from the raw verdicts in results/.
# The other targets call free model APIs with the keys in .env, and cache every call.
.PHONY: eval attempts caught judge

eval:
	uv run --group eval python -m bench.report

attempts:
	uv run --group eval python -m bench.attempts --agent $(AGENT)

caught:
	uv run --group eval python -m bench.caught

judge:
	uv run --group eval python -m bench.judge
