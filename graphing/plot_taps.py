#!/usr/bin/env python3
"""Plot daily tap counts from the weekly CSV export."""
import argparse
import csv
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import MaxNLocator


def load_taps(paths):
    taps = []
    for path in paths:
        with path.open(encoding="utf-8-sig", newline="") as source:
            reader = csv.DictReader(source)
            if not reader.fieldnames or not {"tapped_at", "user_uid"}.issubset(reader.fieldnames):
                raise ValueError(f"{path}: expected tapped_at and user_uid columns")
            for line, row in enumerate(reader, 2):
                try:
                    timestamp = datetime.fromisoformat(row["tapped_at"])
                    if timestamp.utcoffset() is None or not row["user_uid"].strip():
                        raise ValueError("timestamp must have a UTC offset and user_uid must be present")
                except (ValueError, TypeError) as exc:
                    raise ValueError(f"{path}:{line}: invalid tap: {exc}") from exc
                taps.append((timestamp, row["user_uid"].strip()))
    return sorted(taps, key=lambda tap: tap[0])


def limit_consecutive(taps):
    """Keep only the first tap in each chronological run of a user."""
    previous = None
    run = 0
    for timestamp, user in taps:
        run = run + 1 if user == previous else 1
        previous = user
        if run == 1:
            yield timestamp, user


def plot_day(day, counts, bucket, output):
    fig, ax = plt.subplots(figsize=(12, 4.5), layout="constrained")
    slots = 1440 // bucket
    ax.bar([i * bucket / 60 for i in range(slots)],
           [counts[i] for i in range(slots)], width=bucket / 60 * .9,
           align="edge", color="#247b64")
    ax.set(title=f"M5 tap-ins — {day:%A, %B %d, %Y}",
           xlabel="Local time", ylabel=f"Taps per {bucket} minutes", xlim=(0, 24))
    ax.set_xticks(range(0, 25, 2),
                  [f"{hour % 12 or 12} {'AM' if hour % 24 < 12 else 'PM'}"
                   for hour in range(0, 25, 2)])
    ax.yaxis.set_major_locator(MaxNLocator(integer=True))
    ax.set_ylim(bottom=0, top=max(1, max(counts.values(), default=0) * 1.1))
    ax.grid(axis="y", alpha=.25)
    ax.set_axisbelow(True)
    fig.savefig(output, dpi=150)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", nargs="+", type=Path, help="weekly CSV export(s)")
    parser.add_argument("--bucket-minutes", type=int, default=30, choices=(15, 30, 60))
    parser.add_argument("--output", type=Path, default=Path("graphing/charts"))
    args = parser.parse_args()
    try:
        taps = load_taps(args.csv)
    except (OSError, ValueError, csv.Error) as exc:
        parser.error(str(exc))
    if not taps:
        parser.error("no taps found in the supplied CSV files")
    kept = list(limit_consecutive(taps))
    counts = Counter((timestamp.date(), (timestamp.hour * 60 + timestamp.minute) // args.bucket_minutes)
                     for timestamp, _ in kept)
    weeks = {timestamp.date() - timedelta(days=timestamp.weekday()) for timestamp, _ in taps}
    args.output.mkdir(parents=True, exist_ok=True)
    for monday in sorted(weeks):
        for offset in range(7):
            day = monday + timedelta(days=offset)
            daily = Counter({slot: count for (date, slot), count in counts.items() if date == day})
            plot_day(day, daily, args.bucket_minutes, args.output / f"{day}.png")
    print(f"Read {len(taps)} taps; kept {len(kept)}, discarded {len(taps) - len(kept)} consecutive repeats.")
    print(f"Wrote {len(weeks) * 7} daily charts to {args.output}")


if __name__ == "__main__":
    main()
