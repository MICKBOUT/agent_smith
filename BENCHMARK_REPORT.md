# Benchmark report — in progress

This report is incomplete. The required comparison of at least five models
across two providers on three SWE-bench tasks has not yet been run, and its
backing solution files are not included here.

## Ablation study: MBPP prompt feedback

**Status:** Planned; the treatment run and controlled comparison are pending.

**Question:** Does making the MBPP prompt explicit about preserving whitespace
and re-reading assertions reduce failures caused by incorrect normalization or
repeating the same implementation after a generic `AssertionError`?

**Change under test:** The treatment uses the updated MBPP system/error prompt
in `student/common/config/prompt.py`. The baseline uses the previous prompt.
No sandbox or test-runner changes are part of this ablation.

**Planned setup:** Run both prompt variants on MBPP task 104 with the same model
(`qwen/qwen3.7-flash`), provider (OpenRouter), agent code, token limits, and
task input. Change only the prompt. Compare correctness, iterations, input and
output tokens, and wall-clock time. Save both `solution.json` files with the
report before treating the comparison as complete.

| Variant | Result | Iterations | Input tokens | Output tokens | Time |
|---|---:|---:|---:|---:|---:|
| Previous prompt — historical run | Fail | 8 | 5,397 | 1,503 | 24.7 s |
| Updated prompt — treatment | Pending | — | — | — | — |

The historical baseline is from the run log for task 104. It predates the
output-token safety-margin change, so it is not a controlled comparison with a
future treatment run. Re-run the baseline with the same agent/token-budget
code as the treatment before drawing conclusions. The user reports that the
updated prompt fixed this case, but treatment metrics and its solution file
have not yet been recorded here.

## Required SWE-bench model comparison

Pending. This MBPP prompt ablation is supplementary and does not satisfy the
subject's required SWE-bench comparison or its minimum model/provider/task
counts.
