#!/usr/bin/env python3
"""Create a tap leaderboard from one or more weekly CSV exports."""
import argparse
import csv
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path


def clean(value):
    value = (value or "").strip()
    return "" if value.upper() == "NULL" else value


def make_leaderboard(paths):
    events = []
    for path in paths:
        with path.open(encoding="utf-8-sig", newline="") as source:
            reader = csv.DictReader(source)
            if not reader.fieldnames or not {"tapped_at", "user_uid"}.issubset(reader.fieldnames):
                raise ValueError(f"{path}: expected tapped_at and user_uid columns")
            for line, row in enumerate(reader, 2):
                try:
                    timestamp = datetime.fromisoformat(row["tapped_at"])
                    uid = clean(row.get("user_uid"))
                    if timestamp.utcoffset() is None or not uid:
                        raise ValueError("timestamp must have a UTC offset and user_uid must be present")
                except (ValueError, TypeError) as exc:
                    raise ValueError(f"{path}:{line}: invalid tap: {exc}") from exc
                events.append((timestamp, uid, clean(row.get("full_name")) or clean(row.get("name")),
                               clean(row.get("campus_id"))))
    events.sort(key=lambda event: event[0])
    counts = Counter()
    people = {}
    previous = None
    for _, uid, name, email in events:
        old_name, old_email = people.get(uid, ("", ""))
        people[uid] = (name or old_name, email or old_email)
        if uid != previous:
            counts[uid] += 1
        previous = uid
    ordered = sorted(counts, key=lambda uid: (-counts[uid], people[uid][0].casefold(), uid))
    result = []
    last_count = None
    rank = 0
    for index, uid in enumerate(ordered, 1):
        if counts[uid] != last_count:
            rank = index
        result.append((rank, people[uid][0], uid, people[uid][1], counts[uid]))
        last_count = counts[uid]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", nargs="+", type=Path, help="weekly CSV export(s)")
    parser.add_argument("--output", type=Path, help="write CSV to this file instead of standard output")
    args = parser.parse_args()
    try:
        rows = make_leaderboard(args.csv)
        if args.output:
            with args.output.open("w", encoding="utf-8", newline="") as output:
                write_csv(output, rows)
            print(f"Wrote {len(rows)} people to {args.output}", file=sys.stderr)
        else:
            write_csv(sys.stdout, rows)
    except (OSError, ValueError, csv.Error) as exc:
        parser.error(str(exc))


def write_csv(output, rows):
    writer = csv.writer(output)
    writer.writerow(["rank", "name", "user_uid", "campus_id", "taps"])
    writer.writerows(rows)


if __name__ == "__main__":
    main()
