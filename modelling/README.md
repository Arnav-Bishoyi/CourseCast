# CourseCast UIUC forecasting prototype

CourseCast is a UIUC seat-availability prototype. The replay estimates whether
a section in an external historical enrollment benchmark had at least one
available seat at the ticket time, including after a reopening. The export
uses the benchmark's original section identifiers. The app can display
reviewed UIUC course analogs. Forecast accuracy on UIUC sections remains
unmeasured.

## Regenerate the export

From the repository root, put the raw CSVs in `data/raw/WI23G/`. The source
is the [Winter 2023 graduate benchmark snapshots](https://github.com/UCSD-Historical-Enrollment-Data/2023WinterGrad/tree/main/raw).
Keep raw inputs and generated outputs local.

```text
python -m pip install pandas numpy scikit-learn tzdata
python -m modelling.prepare_data data/raw/WI23G --term WI23G --output data/live/wi23g_observations.csv
python -m modelling.train_forecast data/live/wi23g_observations.csv --horizons 6 24 48 --prefer-course "CSE 240B" --output data/live/forecast_predictions.csv
```

These commands also work in PowerShell. CPU is sufficient. The modelling
dependencies are installed in the Python environment used for these commands.
For a 24-hour baseline-only run, use the same training command with
`--baseline-only` and omit `--horizons`.

## How the dataset and labels are built

1. Parse Unix milliseconds as UTC, preserve the section ID as text, and sort
   by source term, section ID, and observation time. Drop exact duplicate rows.
   When rows disagree on the same section and timestamp, omit the entire
   observation. Keep observations with nonnegative availability and capacity
   from 1 through 9,998. Missing enrollment and waitlist counts remain missing.
2. For each usable origin, set the ticket time to the origin plus the forecast
   horizon. Find the same section's closest usable observation within 60
   minutes of that time, preferring the earlier observation if tied. Its label
   is 1 when available seats are greater than zero and 0 otherwise. Skip the
   candidate if there is no usable match. Retain the observation time used to
   assign the label for the split.
3. Set one cutoff using the timestamp at the 80th percentile of usable
   observation rows, or specify an explicit timezone-aware `--cutoff`. Test
   origins begin at the cutoff. Training origins, ticket times, and label
   observation times all precede it.
4. At each horizon, compare a baseline that uses the training open rate for the
   origin's open/closed status with logistic regression. A missing baseline
   group falls back to the overall training open rate. Logistic regression
   uses origin seat counts, enrollment, waitlist, capacity, open/closed status,
   and Pacific hour and weekday. Fit imputation, scaling, and the model on the
   training examples. Choose logistic regression only if it scores strictly
   lower on the same later examples.

## WI23G evaluation

The 157 CSVs contained 4,021,686 rows. Preparation kept 1,331,483 observations
across 111 sections and excluded 2,690,203 rows with invalid capacity. No
duplicates, timestamp conflicts, missing section IDs, invalid timestamps, or
invalid availability were found in this run. The test cutoff was
`2023-02-01T18:46:46.558Z`.

| Horizon | Train examples | Test examples | Test open rate | Missing ticket observation | Label coverage | Baseline Brier | Logistic Brier |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 6 h | 1,057,612 | 262,905 | 87.9515% | 6,957 | 99.48% | 0.00041625 | 0.00066699 |
| 24 h | 1,042,221 | 251,245 | 87.9616% | 22,541 | 98.31% | 0.00175261 | 0.00263305 |
| 48 h | 1,035,253 | 236,161 | 87.9777% | 38,146 | 97.14% | 0.00315719 | 0.00447462 |

Label coverage is the fraction of usable origins matched to an observation
near the ticket, before applying the chronological split. The baseline had
the lower Brier score at all three horizons, so the export uses
`status-baseline-v1`. Scores summarize repeated observations of the same
sections within one graduate benchmark term. The same comparison was used for model
selection. See the later-term evaluation below for the separate Spring
holdout. Accuracy at UIUC remains unmeasured.

## Spring 2023 holdout

The baseline uses the original WI23G training cutoff and rates. The Spring
labels are used only for scoring. Download the Spring 2023 raw CSVs into
`data/raw/SP23/`. This run used 121 CSVs from the source revision linked below.
The course filter selects 200-level CSE, COGS, MATH, and ECE sections before
applying the same cleaning and label rules used for WI23G. [Spring 2023 benchmark snapshots](https://github.com/UCSD-Historical-Enrollment-Data/2023Spring/tree/d9399ad7de9019046072dbc45ad635233a9535a4/raw)

```text
python -m modelling.prepare_data data/raw/SP23 --term SP23G --course-pattern "(CSE|COGS|MATH|ECE) 2[0-9]{2}[A-Z]*" --output data/live/sp23g_observations.csv
python -m modelling.evaluate_transfer data/live/wi23g_observations.csv data/live/sp23g_observations.csv --train-cutoff 2023-02-01T18:46:46.558Z --horizons 6 24 48
```

The course filter kept 3,429,139 rows. Capacity checks left 1,036,963 usable
observations across 113 sections. Spring observations ran from February 16
through May 16, 2023 UTC, after the Winter training cutoff.

| Horizon | Labelled Spring rows | Missing ticket observation | Label coverage | Status baseline Brier | Persistence Brier | Overall training rate Brier |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 6 h | 1,025,790 | 11,173 | 98.92% | 0.01020685 | 0.01033642 | 0.15906554 |
| 24 h | 1,005,574 | 31,389 | 96.97% | 0.02182894 | 0.02244688 | 0.16065981 |
| 48 h | 990,290 | 46,673 | 95.50% | 0.03326631 | 0.03496350 | 0.16195514 |

Persistence assigns 1 to sections open at the origin and 0 to closed sections.
The improvement is persistence Brier minus status baseline Brier, so positive
values favor the status baseline. The 95% intervals use 2,000 paired bootstrap
draws with whole sections as the resampling unit. Each draw preserves the
row-weighted score and uses the same rows for both forecasts. The intervals
describe variability across sections in this benchmark term.

| Horizon | Labelled sections | Brier improvement | 95% section bootstrap interval |
| --- | ---: | ---: | ---: |
| 6 h | 113 | +0.00012957 | [−0.00000749, +0.00027445] |
| 24 h | 113 | +0.00061794 | [+0.00009972, +0.00117347] |
| 48 h | 93 | +0.00169718 | [+0.00066009, +0.00287619] |

The 24-hour improvement is 2.75% relative to persistence. Most of the gain came
from sections closed at the origin. At 6 hours the interval includes zero. At
24 and 48 hours the intervals favor the status baseline on this benchmark.

| 24-hour origin status | Labelled rows | Predicted open | Observed open | Brier improvement |
| --- | ---: | ---: | ---: | ---: |
| Closed | 176,019 | 6.50% | 5.92% | +0.00347132 |
| Open | 829,555 | 97.11% | 98.54% | +0.00001249 |

The 24-hour Spring Brier score was higher than the 0.00175261 Winter score.
The transfer command only reports metrics. The app continues to use its
separately generated forecast CSV.

## App handoff

The full export contains 36 predictions for 12 sections and one replay origin
per section. The exporter chooses origins with 24-hour support, prioritizes
origins with additional supported horizons, and includes different courses
first. The preferred source course has the reviewed UIUC CS 533 analog, so the
UI has a supported choice. Course preference only affects which sections
are exported. IDs are strings. Both timestamps use UTC with a trailing `Z`.
Match on the exact term, section ID, origin, and ticket. Absent keys indicate
unsupported selections.

```csv
source_term,section_id,source_course,section_code,origin_at,ticket_at,probability,model_version
WI23G,102387,CSE 240B,A00,2023-02-01T18:55:51.823Z,2023-02-02T18:55:51.823Z,0.06501545007364054,status-baseline-v1
```
