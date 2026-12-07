# CourseCast Illinois course forecasts

Choose an Illinois course, a ticket date, and a ticket time, then click
**Show forecast**. The prototype uses mapped UIUC course names to demonstrate
the forecast workflow. Multiple historical sections can appear as separate
examples under one Illinois course. The app displays dates and times in Central
time. The internal API and CSV use UTC.

## Ticket calendars

**Historical replay** opens on the exported 24-hour ticket when one is
available. Choose a date from the calendar popup to see the exact model times
for that day. A date between exported tickets can have zero available times.

**Spring 2027** opens by default and covers full-semester registration from
November 2, 2026 through February 1, 2027. It offers three-hour slots in Central
time, plus the first registration time and the add deadline on the boundary
dates. Choose a course, date, and time, then click **Show forecast**. The Spring
picker lists every Illinois course present in the fitted model, including
CS 225, CS 374, CS 523, CS 533, and CS 573 in the local showcase export.
[Registration times](https://www.registrar.illinois.edu/registration/registration-process/online-registration/spring-2027-registration-times/)
· [Full-semester add deadline](https://www.registrar.illinois.edu/ug-reg-dlines-sp27/)

Generate the Spring course models from prepared benchmark observations. The
Spring and Fall inputs use the reviewed course mappings as the preparation
filter. The Winter input can reuse the broader prepared replay data. Extract
the snapshot CSVs into `data/raw/SP23/` and `data/raw/FA22G/`.
[Spring snapshots](https://github.com/UCSD-Historical-Enrollment-Data/2023Spring/tree/d9399ad7de9019046072dbc45ad635233a9535a4/raw)
· [Fall graduate snapshots](https://github.com/UCSD-Historical-Enrollment-Data/2022FallGrad/tree/a1470fa65c3e6ae312de7de4bd63c7188369c4c2/raw)

```powershell
$pattern = .\.venv\Scripts\python.exe -c "import re; from scripts.map_courses import DEFAULT_MAP, load_mapping; print('|'.join(re.escape(key) for key in load_mapping(DEFAULT_MAP)))"
.\.venv\Scripts\python.exe -m modelling.prepare_data data/raw/SP23 --term SP23 --course-pattern $pattern --output data/live/sp23_mapped_observations.csv
.\.venv\Scripts\python.exe -m modelling.prepare_data data/raw/FA22G --term FA22G --course-pattern $pattern --output data/live/fa22g_mapped_observations.csv
.\.venv\Scripts\python.exe -m backend.export_scenario_model data/live/wi23g_observations.csv data/live/sp23_mapped_observations.csv data/live/fa22g_mapped_observations.csv
```

The command writes `data/live/spring_model.json`. For each mapped section with
an open seat at its first observation during registration, training measures
follow-up until its first observed fill or the last observation before a data
gap of more than 24 hours. Sections that stay open are followed through their
last observed time. Follow-up is measured as a fraction of the span from the
first observation to the term's regular add deadline. The exporter fits a
time-to-fill rate per course, using one full window of pooled follow-up to
stabilize courses with sparse data. The resulting probability can only decline
as the selected Spring ticket moves later in the registration window. The
Historical replay view still estimates availability at the exact ticket time.
[Archived registration calendar](https://blink.ucsd.edu/instructors/courses/enrollment/calendars/2022.html)

FastAPI serves the course list at `GET /scenarios/options` and takes `course`
and `ticket_at` at `POST /scenarios/forecast`.

## Windows setup

Run these commands in PowerShell from the repository root. If you already have
`.venv`, skip its creation.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

### Run with the fixture

In the backend terminal:

```powershell
$env:COURSECAST_FORECAST_CSV = "tests/fixtures/forecast_predictions.csv"
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload
```

In a second terminal from the same root:

```powershell
.\.venv\Scripts\python.exe -m streamlit run frontend/app.py
```

Open the local URL printed by Streamlit and choose **Historical replay**.
Select `CS 573` and Nov 16, 2022 at 11:00 AM CST. **Show forecast**
displays **72%**. The Nov 17 ticket displays **0%**. Changing a selection clears
the result until you request a forecast for it.

### Run with the real export

Place Arnav's generated CSV at `data/live/forecast_predictions.csv`. Stop the
backend with Ctrl+C. In that terminal, clear the fixture override and restart:

```powershell
Remove-Item Env:COURSECAST_FORECAST_CSV -ErrorAction SilentlyContinue
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload
```

For an export in another location, set `COURSECAST_FORECAST_CSV` before starting
the backend. Relative paths are resolved from the repository root. The backend
reads the current file on each replay request, so replacing the CSV at the
same path takes effect on the next request. Restart after changing the
environment variable. Refresh Streamlit to reload the options.

### Showcase walkthrough

Start the backend with the real exports as described above and start Streamlit
with the same frontend command. Open [CourseCast](http://localhost:8501).
For Spring, compare two dates for the same course and time. For the original
benchmark walkthrough, choose **Historical replay**. The Winter replay export
exposes **CS 533** and opens on its **24-hour ticket**, which shows **6.50%**.

| Horizon | Ticket time in Central time | Displayed estimate |
| --- | --- | --- |
| 6 hours | Feb 1, 2023 at 6:55:51.823 PM CST | 3.10% |
| 24 hours | Feb 2, 2023 at 12:55:51.823 PM CST | 6.50% |
| 48 hours | Feb 3, 2023 at 12:55:51.823 PM CST | 8.57% |

After changing tickets, click **Show forecast** again. The estimated event is
at least one available seat at the selected historical ticket time. The replay
demonstrates the forecasting workflow for Illinois courses using a mapped
historical benchmark. See the [model evaluation](../modelling/README.md) for
the chronological splits, later-term benchmark, and the scope of validation.

### Verify the export

Pick a row with an Illinois match in `mappings/uiuc.csv`. Select its mapped
course, historical example if offered, and ticket in Streamlit. Example numbers
follow the options endpoint order within each mapped course. Compare the
displayed percentage, rounded to two decimal places, with the row's
`probability × 100`. The internal forecast response carries the unrounded
probability, exact key, and `model_version`.

The CSV uses these columns in this order:

```csv
source_term,section_id,source_course,section_code,origin_at,ticket_at,probability,model_version
```

Keep FastAPI accessible to the Streamlit server for the internal forecast
lookups. `GET /replay/options` lists exported selections. `POST /replay/forecast` takes
`source_term`, string `section_id`, `origin_at` and `ticket_at` from those
options. Requests require offset-aware timestamps, and equivalent UTC offsets
match the same exact key. Valid keys absent from the export return
`forecast_status: "unavailable"` with a null probability. A missing, empty,
or malformed export returns HTTP 503 on the replay routes.

The UIUC course picker displays reviewed analogs for an external historical benchmark. These results have not been validated on UIUC enrollment data.
[Winter 2023 graduate snapshots](https://github.com/UCSD-Historical-Enrollment-Data/2023WinterGrad/tree/main/raw)
· [Historical benchmark data index](https://github.com/UCSD-Historical-Enrollment-Data/UCSDHistEnrollData)

## Synthetic demo and tests

To enable the developer demo, set `$env:COURSECAST_ENABLE_DEMO = "1"` in the
Streamlit terminal before starting it. Choose **Synthetic demo** to open the
original demo. Its API routes are `GET /health`, `GET /sections`, and
`POST /forecast`.

Run the tests from the repository root:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
