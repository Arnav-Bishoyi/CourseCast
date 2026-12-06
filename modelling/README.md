# CourseCast historical UCSD replay

The replay estimates whether UCSD WebReg shows at least one available seat at
the requested ticket time. A section may close and reopen before the ticket.
The CSV reports probabilities for recorded UCSD sections from Winter 2023
graduate enrollment (WI23G). It uses the original course and section labels.

## Regenerate the export

From the repository root, put the raw CSVs in `data/raw/WI23G/`. The source
is the [UCSD Winter 2023 Grad raw folder](https://github.com/UCSD-Historical-Enrollment-Data/2023WinterGrad/tree/main/raw).
Keep raw inputs and generated outputs local.

```text
python -m pip install pandas numpy scikit-learn tzdata
python -m modelling.prepare_data data/raw/WI23G --term WI23G --output data/live/wi23g_observations.csv
python -m modelling.train_forecast data/live/wi23g_observations.csv --horizons 6 24 48 --output data/live/forecast_predictions.csv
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
sections within one UCSD graduate term. The same comparison was used for model
selection. Accuracy on other terms or at UIUC remains unmeasured.

## App handoff

The full export contains 36 predictions for 12 sections and one replay origin
per section. The exporter chooses origins with 24-hour support, prioritizes
origins with additional supported horizons, and includes different courses
first. IDs are strings. Both timestamps use UTC with a trailing `Z`.
Match on the exact term, section ID, origin, and ticket. Absent keys indicate
unsupported selections.

```csv
source_term,section_id,source_course,section_code,origin_at,ticket_at,probability,model_version
WI23G,098044,MATH 270B,A00,2023-02-01T18:46:46.558Z,2023-02-02T00:46:46.558Z,0.9861743101265653,status-baseline-v1
```
