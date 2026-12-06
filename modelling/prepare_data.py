"""Clean one term of raw UCSD WebReg snapshots for historical replay."""

import argparse
from pathlib import Path

import pandas as pd

RAW_FIELDS = {
    "time": "observed_at",
    "sec_id": "section_id",
    "subj_course_id": "source_course",
    "sec_code": "section_code",
    "available": "available",
    "enrolled_ct": "enrolled_ct",
    "waitlist": "waitlist",
    "total": "capacity",
}


def read_raw(folder):
    paths = sorted(folder.glob("*.csv"))
    if not paths:
        raise ValueError(f"No raw CSVs found in {folder}")
    frames = []
    for path in paths:
        frame = pd.read_csv(path, dtype="string", keep_default_na=False)
        missing = RAW_FIELDS.keys() - set(frame.columns)
        if missing:
            raise ValueError(f"{path}: missing columns {', '.join(sorted(missing))}")
        frames.append(frame)
    return paths, pd.concat(frames, ignore_index=True)


def prepare(folder, source_term, output):
    paths, raw = read_raw(folder)
    unique = raw.drop_duplicates().copy()
    duplicate_count = len(raw) - len(unique)
    raw_count = len(raw)
    del raw

    milliseconds = pd.to_numeric(unique["time"], errors="coerce")
    unique["observed_at"] = pd.to_datetime(
        milliseconds.where(milliseconds.mod(1).eq(0)), unit="ms", utc=True, errors="coerce"
    )
    identified = unique["sec_id"].str.strip().ne("") & unique["observed_at"].notna()
    identity_skipped = int((~identified).sum())
    unique = unique.loc[identified]

    # Examine conflicts before filtering seat values so an unusable conflicting
    # row cannot silently turn the same observation into a trusted measurement.
    conflicting = unique.duplicated(["sec_id", "observed_at"], keep=False)
    conflict_count = int(conflicting.sum())
    conflicts = unique.loc[conflicting, ["sec_id", "observed_at"]].drop_duplicates()
    clean = unique.loc[~conflicting, list(RAW_FIELDS) + ["observed_at"]].drop(columns="time")
    clean = clean.rename(columns={key: name for key, name in RAW_FIELDS.items() if key != "time"})

    for field in ("available", "capacity", "enrolled_ct", "waitlist"):
        values = pd.to_numeric(clean[field], errors="coerce")
        clean[field] = values.where(values.ge(0) & values.mod(1).eq(0)).astype("Int64")
    invalid_availability = clean["available"].isna()
    invalid_capacity = ~clean["capacity"].between(1, 9998).fillna(False)
    usable = ~(invalid_availability | invalid_capacity)
    result = clean.loc[usable].copy()
    result.insert(0, "source_term", source_term)
    result = result.sort_values(["source_term", "section_id", "observed_at"])

    print(f"Input: {len(paths):,} CSVs, {raw_count:,} rows")
    print(f"Exact duplicate rows skipped: {duplicate_count:,}")
    print(f"Missing section ID or invalid timestamp: {identity_skipped:,} rows skipped")
    print(f"Conflicting observations: {len(conflicts):,} timestamps, {conflict_count:,} rows skipped")
    print(f"Missing or invalid available seats: {invalid_availability.sum():,} rows")
    print(f"Missing or invalid capacity: {invalid_capacity.sum():,} rows")
    print(f"Rows skipped for either seat-count rule: {(~usable).sum():,}")
    print(f"Kept: {len(result):,} observations across {result['section_id'].nunique():,} sections")
    if result.empty:
        raise ValueError("No usable observations to write")
    output.parent.mkdir(parents=True, exist_ok=True)
    result.to_csv(output, index=False, date_format="%Y-%m-%dT%H:%M:%S.%fZ")
    print(f"Prepared observations: {output}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="Folder of raw CSVs from one source term")
    parser.add_argument("--term", required=True, help="Source term, for example WI23G")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        prepare(args.folder, args.term, args.output)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Error: {exc}\n")


if __name__ == "__main__":
    main()
