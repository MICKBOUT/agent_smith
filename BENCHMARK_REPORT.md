# SWE-bench Benchmark Report

Updated 2026-12-09. This report uses the run summaries and `solution.json`
artifacts saved under `benchmark_results/runs/`.

## Setup

Ten model identifiers were evaluated: five through the Google Generative
Language API's OpenAI-compatible endpoint and five through OpenRouter. Every
model received the same seven SWE-bench tasks: five Django tasks, one Sphinx
task, and one xarray task. This fixed set was chosen to make model results
comparable and to cover three repositories; it is a small, non-random sample.
Each model has one recorded run in the main comparison. A second DeepSeek V4
Flash run is included separately as an ablation.

The intended per-task limits are 30 iterations, 300,000 cumulative input
tokens, 10,000 cumulative output tokens, and 900 seconds. A row is counted as
Pass only when the saved validation result passed and output stayed within
10,000 tokens. The Gemma 4 run was produced under an earlier, looser output
budget; its six results above 10,000 tokens are therefore marked as failures
under the subject's limit, even where that run's original summary marked them
as passing.

These are historical runs from multiple development sessions, not a fully
controlled model bake-off with a pinned agent revision. Use the cross-model
results as exploratory evidence. The paired DeepSeek runs are more informative
for the ablation, but also include other changes made between runs.

## Results

Pass/fail uses the subject-compliant rule described above. `Wall time` is the
agent-reported per-task wall-clock time.

![Horizontal bars compare subject-compliant tasks passed; labels show mean combined input and output tokens per task.](benchmark_results/model_comparison.svg)

*Figure 1. Main comparison runs only; token volume is a resource-use proxy, not
monetary cost. Regenerate with `python3 benchmark_results/plot_model_comparison.py`.*

| Provider | Model | Task | Result | Iterations | Input tokens | Output tokens | Wall time |
|---|---|---|---:|---:|---:|---:|---:|
| Google Generative Language | `gemini-3.5-flash-lite` | `django__django-14672` | Pass | 11 | 120130 | 501 | 19.7 s |
| Google Generative Language | `gemini-3.5-flash-lite` | `sphinx-doc__sphinx-10449` | Fail | 17 | 277775 | 589 | 69.6 s |
| Google Generative Language | `gemini-3.5-flash-lite` | `django__django-11299` | Pass | 14 | 151997 | 603 | 64.2 s |
| Google Generative Language | `gemini-3.5-flash-lite` | `django__django-14493` | Fail | 7 | 72696 | 293 | 46.0 s |
| Google Generative Language | `gemini-3.5-flash-lite` | `django__django-11551` | Pass | 15 | 170042 | 1473 | 82.5 s |
| Google Generative Language | `gemini-3.5-flash-lite` | `django__django-12143` | Fail | 22 | 275375 | 682 | 83.1 s |
| Google Generative Language | `gemini-3.5-flash-lite` | `pydata__xarray-6938` | Pass | 21 | 257740 | 833 | 79.4 s |
| Google Generative Language | `gemini-3.6-flash` | `django__django-14672` | Pass | 19 | 288969 | 741 | 55.0 s |
| Google Generative Language | `gemini-3.6-flash` | `sphinx-doc__sphinx-10449` | Fail | 22 | 276680 | 770 | 54.8 s |
| Google Generative Language | `gemini-3.6-flash` | `django__django-11299` | Pass | 21 | 286067 | 905 | 49.2 s |
| Google Generative Language | `gemini-3.6-flash` | `django__django-14493` | Pass | 16 | 166375 | 981 | 110.7 s |
| Google Generative Language | `gemini-3.6-flash` | `django__django-11551` | Pass | 16 | 264835 | 1323 | 70.1 s |
| Google Generative Language | `gemini-3.6-flash` | `django__django-12143` | Pass | 15 | 233505 | 1048 | 44.7 s |
| Google Generative Language | `gemini-3.6-flash` | `pydata__xarray-6938` | Fail | 27 | 276430 | 926 | 55.6 s |
| Google Generative Language | `gemini-3.8-flash` | `django__django-14672` | Fail | 8 | 48014 | 257 | 41.7 s |
| Google Generative Language | `gemini-3.8-flash` | `sphinx-doc__sphinx-10449` | Fail | 20 | 259689 | 750 | 92.8 s |
| Google Generative Language | `gemini-3.8-flash` | `django__django-11299` | Fail | 1 | 0 | 0 | 7.2 s |
| Google Generative Language | `gemini-3.8-flash` | `django__django-14493` | Pass | 16 | 181182 | 1351 | 109.9 s |
| Google Generative Language | `gemini-3.8-flash` | `django__django-11551` | Fail | 12 | 278410 | 714 | 80.7 s |
| Google Generative Language | `gemini-3.8-flash` | `django__django-12143` | Pass | 22 | 263801 | 1817 | 154.2 s |
| Google Generative Language | `gemini-3.8-flash` | `pydata__xarray-6938` | Fail | 28 | 282471 | 1296 | 145.1 s |
| Google Generative Language | `gemini-4-carbon` | `django__django-14672` | Pass | 10 | 129115 | 504 | 63.1 s |
| Google Generative Language | `gemini-4-carbon` | `sphinx-doc__sphinx-10449` | Fail | 12 | 277864 | 1112 | 107.5 s |
| Google Generative Language | `gemini-4-carbon` | `django__django-11299` | Pass | 13 | 288111 | 1010 | 121.2 s |
| Google Generative Language | `gemini-4-carbon` | `django__django-14493` | Fail | 2 | 2772 | 143 | 66.5 s |
| Google Generative Language | `gemini-4-carbon` | `django__django-11551` | Fail | 6 | 30132 | 241 | 94.4 s |
| Google Generative Language | `gemini-4-carbon` | `django__django-12143` | Fail | 5 | 14107 | 173 | 106.6 s |
| Google Generative Language | `gemini-4-carbon` | `pydata__xarray-6938` | Fail | 19 | 290544 | 1203 | 120.3 s |
| Google Generative Language | `gemini-4-hydrogen` | `django__django-14672` | Pass | 14 | 180816 | 625 | 46.7 s |
| Google Generative Language | `gemini-4-hydrogen` | `sphinx-doc__sphinx-10449` | Fail | 11 | 295556 | 970 | 67.4 s |
| Google Generative Language | `gemini-4-hydrogen` | `django__django-11299` | Fail | 17 | 261365 | 697 | 73.7 s |
| Google Generative Language | `gemini-4-hydrogen` | `django__django-14493` | Pass | 17 | 263196 | 992 | 58.9 s |
| Google Generative Language | `gemini-4-hydrogen` | `django__django-11551` | Pass | 20 | 266327 | 1528 | 66.9 s |
| Google Generative Language | `gemini-4-hydrogen` | `django__django-12143` | Pass | 14 | 150187 | 1242 | 77.5 s |
| Google Generative Language | `gemini-4-hydrogen` | `pydata__xarray-6938` | Fail | 16 | 294080 | 1385 | 66.2 s |
| OpenRouter | `deepseek/deepseek-v4-flash` | `django__django-14672` | Pass | 10 | 60850 | 1176 | 28.8 s |
| OpenRouter | `deepseek/deepseek-v4-flash` | `sphinx-doc__sphinx-10449` | Fail | 22 | 184593 | 9968 | 100.8 s |
| OpenRouter | `deepseek/deepseek-v4-flash` | `django__django-11299` | Fail | 3 | 10069 | 599 | 6.8 s |
| OpenRouter | `deepseek/deepseek-v4-flash` | `django__django-14493` | Pass | 23 | 142324 | 6657 | 126.7 s |
| OpenRouter | `deepseek/deepseek-v4-flash` | `django__django-11551` | Pass | 9 | 43671 | 2532 | 38.3 s |
| OpenRouter | `deepseek/deepseek-v4-flash` | `django__django-12143` | Fail | 3 | 7550 | 280 | 7.2 s |
| OpenRouter | `deepseek/deepseek-v4-flash` | `pydata__xarray-6938` | Pass | 18 | 105168 | 3068 | 69.8 s |
| OpenRouter | `google/gemma-3-27b-it` | `django__django-14672` | Fail | 4 | 40194 | 475 | 41.1 s |
| OpenRouter | `google/gemma-3-27b-it` | `sphinx-doc__sphinx-10449` | Fail | 15 | 88003 | 496 | 78.5 s |
| OpenRouter | `google/gemma-3-27b-it` | `django__django-11299` | Fail | 8 | 69846 | 899 | 64.3 s |
| OpenRouter | `google/gemma-3-27b-it` | `django__django-14493` | Fail | 2 | 6341 | 320 | 29.7 s |
| OpenRouter | `google/gemma-3-27b-it` | `django__django-11551` | Fail | 2 | 10488 | 165 | 20.1 s |
| OpenRouter | `google/gemma-3-27b-it` | `django__django-12143` | Pass | 9 | 54024 | 397 | 45.8 s |
| OpenRouter | `google/gemma-3-27b-it` | `pydata__xarray-6938` | Fail | 30 | 284614 | 1103 | 164.6 s |
| OpenRouter | `google/gemma-4-31b-it` | `django__django-14672` | Fail (>10k cap) | 30 | 290166 | 34573 | 258.2 s |
| OpenRouter | `google/gemma-4-31b-it` | `sphinx-doc__sphinx-10449` | Fail (>10k cap) | 30 | 246325 | 33192 | 480.9 s |
| OpenRouter | `google/gemma-4-31b-it` | `django__django-11299` | Fail (>10k cap) | 30 | 269777 | 34066 | 233.1 s |
| OpenRouter | `google/gemma-4-31b-it` | `django__django-14493` | Fail (>10k cap) | 12 | 94374 | 16359 | 115.4 s |
| OpenRouter | `google/gemma-4-31b-it` | `django__django-11551` | Fail (>10k cap) | 15 | 127879 | 12725 | 261.6 s |
| OpenRouter | `google/gemma-4-31b-it` | `django__django-12143` | Pass | 15 | 124152 | 9300 | 94.8 s |
| OpenRouter | `google/gemma-4-31b-it` | `pydata__xarray-6938` | Fail (>10k cap) | 23 | 249108 | 59798 | 353.3 s |
| OpenRouter | `openai/gpt-oss-120b` | `django__django-14672` | Fail | 3 | 12691 | 282 | 4.9 s |
| OpenRouter | `openai/gpt-oss-120b` | `sphinx-doc__sphinx-10449` | Fail | 5 | 31220 | 423 | 57.3 s |
| OpenRouter | `openai/gpt-oss-120b` | `django__django-11299` | Fail | 25 | 221134 | 5474 | 149.6 s |
| OpenRouter | `openai/gpt-oss-120b` | `django__django-14493` | Pass | 11 | 58115 | 848 | 42.1 s |
| OpenRouter | `openai/gpt-oss-120b` | `django__django-11551` | Fail | 5 | 55801 | 1488 | 34.2 s |
| OpenRouter | `openai/gpt-oss-120b` | `django__django-12143` | Pass | 5 | 15797 | 362 | 21.8 s |
| OpenRouter | `openai/gpt-oss-120b` | `pydata__xarray-6938` | Fail | 11 | 88432 | 1544 | 363.1 s |
| OpenRouter | `upstage/solar-mini-4-5` | `django__django-14672` | Pass | 7 | 42018 | 606 | 40.6 s |
| OpenRouter | `upstage/solar-mini-4-5` | `sphinx-doc__sphinx-10449` | Fail | 4 | 12317 | 418 | 11.2 s |
| OpenRouter | `upstage/solar-mini-4-5` | `django__django-11299` | Fail | 4 | 13519 | 452 | 18.6 s |
| OpenRouter | `upstage/solar-mini-4-5` | `django__django-14493` | Fail | 3 | 7770 | 391 | 3.8 s |
| OpenRouter | `upstage/solar-mini-4-5` | `django__django-11551` | Fail | 4 | 14756 | 418 | 8.8 s |
| OpenRouter | `upstage/solar-mini-4-5` | `django__django-12143` | Fail | 4 | 10915 | 604 | 10.2 s |
| OpenRouter | `upstage/solar-mini-4-5` | `pydata__xarray-6938` | Fail | 4 | 11745 | 420 | 9.5 s |

The table contains 70 model-task results for 10 distinct models. Including the
DeepSeek treatment run below, all 77 run/task solution JSONs were checked and
are present.

## Provider reliability

Average response time and logged retry counts are taken from each run's saved
provider-reliability summary. Availability is the fraction of agent runs that
produced a completed output (7/7 for each model); it is a proxy for provider
availability, not a direct uptime measurement. The run schema does not expose
every failed API attempt, so zero logged retries should not be read as proof of
zero provider-side errors.

| Provider | Model | Average response time/request | Logged retries | Agent runs completed |
|---|---|---:|---:|---:|
| Google Generative Language | `gemini-3.5-flash-lite` | 3004 ms | 0 | 7/7 |
| Google Generative Language | `gemini-3.6-flash` | 2375 ms | 0 | 7/7 |
| Google Generative Language | `gemini-3.8-flash` | 5012 ms | 0 | 7/7 |
| Google Generative Language | `gemini-4-carbon` | 9630 ms | 0 | 7/7 |
| Google Generative Language | `gemini-4-hydrogen` | 3623 ms | 0 | 7/7 |
| OpenRouter | `deepseek/deepseek-v4-flash` (baseline) | 2247 ms | 0 | 7/7 |
| OpenRouter | `google/gemma-3-27b-it` | 2931 ms | 0 | 7/7 |
| OpenRouter | `google/gemma-4-31b-it` | 9083 ms | 0 | 7/7 |
| OpenRouter | `openai/gpt-oss-120b` | 2213 ms | 0 | 7/7 |
| OpenRouter | `upstage/solar-mini-4-5` | 2009 ms | 0 | 7/7 |

## Intermediary metrics

The following process metrics come from the paired DeepSeek solution traces.
The first-read/edit comparison uses the four tasks with final patches in both
runs; the test-to-submission comparison uses those same tasks. Step numbers are
from the saved solution traces.

| Metric | Baseline | Treatment | Interpretation |
|---|---:|---:|---|
| Mean step of first `read_file`/`edit_file` targeting a final-patch file (n=4 paired tasks) | 3.75 | 3.00 | Treatment reached the eventual patch files earlier on this paired subset. |
| Mean iterations from first passing `run_tests()` to `final_answer()` (n=4 paired tasks) | 1.00 | 1.00 | No mean change; treatment had one same-step submission and some tasks still used one or two more iterations. |

For treatment, all six overall-passing tasks had a visible successful test run
and final answer; their test-pass-to-final-answer distances averaged 1.00
iteration (range 0–2). The Sphinx task is excluded: its patch passed the
correctness check, but the agent did not claim completion.

## Ablation: reasoning-only response recovery

**Change:** the treatment run includes a single retry with reasoning disabled
when the model returns reasoning tokens but no visible response. It also uses
the updated output/reasoning controls and completion instructions. The
treatment logs contain 14 such logged retries. Other agent changes landed
between the two runs, so this is a bundled, one-run-per-variant ablation rather
than proof that the retry alone caused the score change.

**Comparison:** same model (`deepseek/deepseek-v4-flash`), provider (OpenRouter),
and seven tasks. Baseline run:
[summary](benchmark_results/runs/openrouter.ai__deepseek_deepseek-v4-flash__20261208-235927-891752/summary.json).
Treatment run:
[summary](benchmark_results/runs/openrouter.ai__deepseek_deepseek-v4-flash__20261209-000957-958322/summary.json).

| Task | Baseline | Treatment | Iterations (B→T) | Input tokens (B→T) | Output tokens (B→T) | Wall time (B→T) |
|---|---:|---:|---:|---:|---:|---:|
| `django__django-14672` | Pass | Pass | 10 → 7 | 60850 → 54716 | 1176 → 735 | 28.8 → 31.7 s |
| `sphinx-doc__sphinx-10449` | Fail | Fail | 22 → 24 | 184593 → 248981 | 9968 → 9968 | 100.8 → 98.8 s |
| `django__django-11299` | Fail | Pass | 3 → 21 | 10069 → 214164 | 599 → 7627 | 6.8 → 125.3 s |
| `django__django-14493` | Pass | Pass | 23 → 7 | 142324 → 26275 | 6657 → 1613 | 126.7 → 28.3 s |
| `django__django-11551` | Pass | Pass | 9 → 6 | 43671 → 33631 | 2532 → 1343 | 38.3 → 28.5 s |
| `django__django-12143` | Fail | Pass | 3 → 5 | 7550 → 16184 | 280 → 451 | 7.2 → 34.4 s |
| `pydata__xarray-6938` | Pass | Pass | 18 → 22 | 105168 → 151080 | 3068 → 5579 | 69.8 → 122.5 s |

**Observed outcome:** the subject-compliant validation score increased from
**4/7 (57.1%) to 6/7 (85.7%)**, a gain of two tasks or 28.6 percentage points.
There were no regressions among the other five tasks. The Django 11299 and
12143 runs changed from fail to pass. Sphinx remained an overall failure:
Moulinette found the patch correct, but the agent did not call `final_answer`,
so it was correctly not counted as complete.

This score gain did **not** reduce aggregate token use. Mean output rose from
3,469 to 3,902 tokens/task (+12.5%), mean input from 79,175 to 106,433
(+34.4%), and mean wall time from 54.1 to 67.1 seconds (+24.0%). Average
response time rose from 2,247 to 2,821 ms and logged retries from 0 to 14.
The additional cost accompanied two longer tasks being solved rather than
failing after three iterations; it is a solve-rate improvement, not evidence
of a token-efficiency improvement.

## Conclusions

- The best observed subject-compliant solve rate is DeepSeek V4 Flash with the
  treatment configuration: 6/7. Keep it as the primary candidate, with
  explicit completion gating; Sphinx shows why a correct patch without
  `final_answer` must remain a failure.
- Gemini 3.6 Flash is the lower-output fallback: 5/7 with mean output of 956
  tokens/task, zero logged retries, and 2,375 ms average response time. It
  meets the 2/3 SWE-bench threshold on this small seven-task sample.
- The other unmodified runs were below 5/7: Gemini 3.5 Flash Lite (4/7),
  Gemini 3.8 Flash (2/7), Gemini 4 Carbon (2/7), Gemini 4 Hydrogen (4/7),
  Gemma 3 27B (1/7), GPT-OSS 120B (2/7), and Solar Mini 4.5 (1/7). They are
  not preferred based on this sample.
- Gemma 4 31B's historical summary reports 6/7, but six results exceed the
  subject's 10,000-token output limit. Reclassified under the required limit,
  it scores 1/7 and is not a compliant candidate.
- Across the ten main model runs, 26/70 cells pass after applying the
  subject's output cap. Given the small task set and changing agent code,
  repeat runs with a pinned code revision before making stronger claims.

## Run artifacts

Each linked run directory contains its `summary.json` and one
`*_solution.json` for each of the seven tasks.

- Google Generative Language: [Gemini 3.5 Flash Lite](benchmark_results/runs/generativelanguage.googleapis.com__gemini-3.5-flash-lite__20261207-151310-096043/), [Gemini 3.6 Flash](benchmark_results/runs/generativelanguage.googleapis.com__gemini-3.6-flash__20261207-161942-272279/), [Gemini 3.8 Flash](benchmark_results/runs/generativelanguage.googleapis.com__gemini-3.8-flash__20261207-153618-204538/), [Gemini 4 Carbon](benchmark_results/runs/generativelanguage.googleapis.com__gemini-4-carbon__20261207-160452-214003/), [Gemini 4 Hydrogen](benchmark_results/runs/generativelanguage.googleapis.com__gemini-4-hydrogen__20261207-155120-342498/).
- OpenRouter: [DeepSeek V4 Flash baseline](benchmark_results/runs/openrouter.ai__deepseek_deepseek-v4-flash__20261208-235927-891752/), [DeepSeek V4 Flash treatment](benchmark_results/runs/openrouter.ai__deepseek_deepseek-v4-flash__20261209-000957-958322/), [Gemma 3 27B IT](benchmark_results/runs/openrouter.ai__google_gemma-3-27b-it__20261208-173342-990838/), [Gemma 4 31B IT](benchmark_results/runs/openrouter.ai__google_gemma-4-31b-it__20261208-230543-460948/), [GPT-OSS 120B](benchmark_results/runs/openrouter.ai__openai_gpt-oss-120b__20261208-171356-542020/), [Solar Mini 4.5](benchmark_results/runs/openrouter.ai__upstage_solar-mini-4-5__20261208-170531-548461/).

## Supplementary MBPP prompt experiment

The earlier MBPP prompt-feedback experiment remains incomplete and is not used
as evidence in this SWE-bench report. Its historical task 104 baseline was
Fail (8 iterations, 5,397 input tokens, 1,503 output tokens, 24.7 seconds);
the matching updated-prompt treatment and solution artifact are still pending.
