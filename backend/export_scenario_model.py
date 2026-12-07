"""Fit section time-to-first-fill forecasts from historical registration snapshots."""

import argparse
from pathlib import Path
from tempfile import NamedTemporaryFile

import pandas as pd

from backend.scenarios import DEFAULT_MODEL, CourseModel, ScenarioModel
from scripts.map_courses import DEFAULT_MAP, course_key, load_mapping


PACIFIC = "America/Los_Angeles"
MAX_SNAPSHOT_GAP = pd.Timedelta(hours=24)
# Schedule publication, continuing enrollment opens, and the last day to add.
SNAPSHOT_WINDOWS = {
    "FA22G": ("2022-05-17", "2022-05-20", "2022-10-07"),
    "WI23G": ("2022-11-02", "2022-11-07", "2023-01-20"),
    "SP23": ("2023-02-10", "2023-02-18", "2023-04-14"),
    "SP23G": ("2023-02-10", "2023-02-18", "2023-04-14"),
}


def read_training_rows(paths: list[Path]) -> pd.DataFrame:
    mapping = load_mapping(DEFAULT_MAP)
    fields = ["source_term", "section_id", "source_course", "observed_at", "available"]
    rows = pd.concat([
        pd.read_csv(path, usecols=fields, dtype={"section_id": "string", "source_course": "string"})
        for path in paths
    ], ignore_index=True)
    course_codes = rows["source_course"].fillna("").map(course_key)
    rows["course"] = course_codes.map({source: match[0] for source, match in mapping.items()})
    rows = rows.dropna(subset=["course"]).copy()
    rows["observed_at"] = pd.to_datetime(rows["observed_at"], format="ISO8601", utc=True)
    missing = set(rows["source_term"]) - SNAPSHOT_WINDOWS.keys()
    if missing:
        raise ValueError(f"Set the registration snapshot window for: {', '.join(sorted(missing))}")
    day = rows["observed_at"].dt.tz_convert(PACIFIC).dt.strftime("%Y-%m-%d")
    starts = rows["source_term"].map({term: dates[0] for term, dates in SNAPSHOT_WINDOWS.items()})
    ends = rows["source_term"].map({term: dates[2] for term, dates in SNAPSHOT_WINDOWS.items()})
    return rows.loc[day.ge(starts) & day.le(ends)].sort_values("observed_at")


def section_follow_up(section: pd.DataFrame, opens: pd.Timestamp, deadline: pd.Timestamp) -> tuple[int, float]:
    eligible = section.loc[section["observed_at"].ge(opens)]
    if eligible.empty or eligible["available"].iloc[0] <= 0:
        return 0, 0.0

    origin = eligible["observed_at"].iloc[0]
    previous = origin
    for observed, available in eligible[["observed_at", "available"]].itertuples(index=False, name=None):
        if observed - previous > MAX_SNAPSHOT_GAP:
            break
        if available <= 0:
            return 1, (observed - origin) / (deadline - origin)
        previous = observed
    return 0, (previous - origin) / (deadline - origin)


def fit_models(rows: pd.DataFrame) -> ScenarioModel:
    summaries = {}
    for course, sections in rows.groupby("course", sort=True):
        fills = 0
        exposure = 0.0
        for (term, _), section in sections.groupby(["source_term", "section_id"], sort=False):
            _, first_day, last_day = SNAPSHOT_WINDOWS[term]
            opens = pd.Timestamp(first_day, tz=PACIFIC)
            deadline = pd.Timestamp(last_day, tz=PACIFIC) + pd.DateOffset(days=1)
            filled, watched = section_follow_up(section, opens, deadline)
            fills += filled
            exposure += watched
        summaries[course] = fills, exposure

    pooled_exposure = sum(watched for _, watched in summaries.values())
    if pooled_exposure <= 0:
        raise ValueError("The mapped snapshots contain no continuous open-seat follow-up")
    pooled_rate = sum(fills for fills, _ in summaries.values()) / pooled_exposure
    courses = {}
    for course, (fills, exposure) in summaries.items():
        # One full registration window of pooled exposure stabilizes sparse courses.
        rate = (fills + pooled_rate) / (exposure + 1)
        courses[course] = CourseModel(fill_rate=rate)
        print(f"{course}: {fills} observed first fills, {exposure:.2f} section-windows of follow-up, rate {rate:.3f}")
    return ScenarioModel(model_version="first-fill-survival-v1", courses=courses)


def export_model(observation_paths: list[Path], output: Path) -> None:
    model = fit_models(read_training_rows(observation_paths))
    output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=output.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(model.model_dump_json(indent=2) + "\n")
            file.close()
            temporary.replace(output)
        finally:
            file.close()
            temporary.unlink(missing_ok=True)
    print(f"Exported {len(model.courses)} fitted course models to {output}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("observations", nargs="+", type=Path)
    parser.add_argument("--output", type=Path, default=DEFAULT_MODEL)
    args = parser.parse_args()
    if args.output.resolve() in {path.resolve() for path in args.observations}:
        parser.error("Choose an output path different from the observations")
    try:
        export_model(args.observations, args.output)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Error: {error}\n")


if __name__ == "__main__":
    main()
