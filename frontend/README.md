# CourseCast Illinois course forecasts

Choose an Illinois course and a supported historical ticket time, then click
**Show forecast**. The prototype uses mapped UIUC course names to demonstrate
the forecast workflow. Multiple historical sections can appear as separate
examples under one Illinois course. The app displays dates and times in Central
time. The internal API and CSV use UTC.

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

Open the local URL printed by Streamlit. **Fixture data** appears above the
selectors. Select `CS 573` and Nov 16, 2022 at 11:00 AM CST. **Show forecast**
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

Pick a row with an Illinois match in `mappings/uiuc.csv`. Select its mapped
course, historical example if offered, and ticket in Streamlit. Example numbers
follow the options endpoint order within each mapped course. Compare the
displayed percentage with the row's `probability × 100`. Use the internal
forecast response to verify the exact key and `model_version`.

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
