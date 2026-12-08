# Daily tap charts

Export a week from the heatmap page and save the CSV in `graphing/historical-data/`.
From the repository root, run:

```sh
graphing/.venv/bin/python graphing/plot_taps.py graphing/historical-data/taps-2026-11-09.csv
```

The local environment was created with access to the system's matplotlib. To
recreate it on another machine, run `python3 -m venv graphing/.venv` followed by
`graphing/.venv/bin/pip install -r graphing/requirements.txt`.

The program writes one PNG per day, including empty days, for every week with
taps, to `graphing/charts/`. Pass multiple CSV files to plot multiple weeks.
Use `--bucket-minutes 15` or `--bucket-minutes 60` to change the default
30-minute intervals, and `--output PATH` to change the output folder. Charts use
the local date and time stored in each CSV timestamp, including its UTC offset.
Repeated local times when daylight saving time ends share a bucket.

Events are sorted by timestamp across all input files. In each consecutive run
of events from the same `user_uid`, only the first is kept, even if the
run crosses a date or week boundary. Another person's tap starts a new run.
The existing collector records tap-ins, not tap-outs. CSVs with no taps cannot
indicate which week to plot and will produce an error.

## Tap leaderboard

Create a CSV leaderboard from one or more exported weeks:

```sh
python3 graphing/leaderboard.py graphing/historical-data/taps-2026-11-09.csv --output graphing/leaderboard.csv
```

The leaderboard ranks everyone who appears in the supplied files by their
number of taps after the same consecutive-repeat filter used for the charts.
Ties share a rank. Names and emails use the latest nonempty values in the input;
users are identified by `user_uid`. Without `--output`, CSV is printed to the
terminal. The leaderboard counts filtered tap events, not the application's
semester points, which can increment at most once per day. Avoid supplying
multiple copies of the same export, since events are not deduplicated by ID.
