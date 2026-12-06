# CourseCast: UCSD → UIUC course labels

Copy this package's contents into the CourseCast repository root. This script
uses Python's standard library; there are no new dependencies.

1. Download one CSV from [UCSD Winter 2023 Grad raw data](https://github.com/UCSD-Historical-Enrollment-Data/2023WinterGrad/tree/main/raw)
   to a local folder outside the repo. The example assumes `D:\UCSD\WI23G\raw`.
2. In PowerShell, from the CourseCast root, run:

   ```powershell
   python scripts/map_ucsd_courses.py "D:\UCSD\WI23G\raw\enrollment_2022-11-05T20_09_38_WI23G.csv" "data/live/wi23g_sample_annotated.csv" --term WI23G
   ```

3. Once the sample looks right, point the same command at the full raw folder:

   ```powershell
   python scripts/map_ucsd_courses.py "D:\UCSD\WI23G\raw" "data/live/wi23g_annotated.csv" --term WI23G
   ```

Run once per source term. Use your own paths if they differ; you can substitute
`./.venv/Scripts/python.exe` for `python` on Windows. A full quarter's output
can be large; keep it out of Git. Reusing an output path replaces that output.

The input columns and values are preserved, including the original course
code, section ID, timestamp, and seat counts. Use `course_display_label` in
the UI. The label names UCSD as the source and shows a UIUC analog where one
exists. Use source institution + term + section ID for modelling joins.
Multiple UCSD courses may share a UIUC analog; never merge them on that label.

Edit `mappings/ucsd_uiuc.csv` to add reviewed matches. These are catalog-based
topic comparisons, not transfer-credit decisions. `partial_overlap` means the
courses cover only some of the same material. Unmapped courses keep their
original names, and the script prints the most common ones for review.

- [UCSD CSE catalog for 2022–23](https://catalog.ucsd.edu/archive/2022-23/courses/CSE.html)
- [UIUC CS catalog](https://catalog.illinois.edu/courses-of-instruction/cs/)
- [UCSD Historical Enrollment Data](https://github.com/UCSD-Historical-Enrollment-Data/UCSDHistEnrollData)

This step only adds labels. Timestamp conversion, deduplication, capacity
checks, gaps, and training labels belong in a separate importer. A forecast
based on these records describes UCSD source data even when the UI shows a
UIUC comparison.
