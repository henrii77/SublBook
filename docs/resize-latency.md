# First redraw after a pause

SublBook detects a new resize sooner by checking viewport dimensions between regular monitor passes. Across 240 isolated changes per build, the median time from a split change to a matching layout fell from **34.47 ms to 27.24 ms** (1.27×). The number of requests that finished within 16.67 ms rose from 14 to 64. These results measure the first response after a pause. They do not establish a 2× improvement in continuous resizing or displayed frame rate.

This comparison isolates the monitor change on top of the [wrapped-line renderer](resize-columns.md) at `8621596`. Both builds used identical rendering, native editing, cell borders, colours and wrap rules.

## How it works

The [monitor](../editor/document.py) still schedules a full pass every 32 ms after activity and every 64 ms while idle. During the second following a draw, it checks the sizes of previously visible views at 8 ms intervals. When idle it adds one check halfway through the 64 ms interval. Checks share a single timeout chain. Hidden notebooks alone do not start these extra checks.

A size change triggers a full pass immediately. That pass confirms the notebook is still visible, samples the change and draws at full quality. During resizing, the existing 3 ms timer takes over. The quiet period remains 140 ms. A size check cannot postpone the next scheduled scroll, queued update or maintenance pass by starting a new timer period.

## First response

Times are in milliseconds, before → after. The [individual measurements](resize-onset.csv) include the initial split change and viewport read, callback wait, and draw with a final native layout read. Each row pools the samples for that workload across three runs. The component medians need not add up to the median total.

| Workload | Median callback wait | Median redraw | Median total | Total p95 | Within 16.67 ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| 200 short cells | 15.13 → 0.15 | 1.33 → 1.27 | 26.52 → 11.64 | 37.52 → 24.01 | 14 → 52 / 60 |
| Python lists | 17.99 → 0.19 | 10.26 → 15.74 | 35.16 → 27.23 | 49.70 → 45.18 | 0 → 12 / 60 |
| Prose | 12.26 → 0.18 | 10.10 → 16.27 | 34.89 → 28.89 | 58.41 → 43.57 | 0 → 0 / 60 |
| Unbroken strings | 16.08 → 0.19 | 14.19 → 16.44 | 41.90 → 32.37 | 157.53 → 50.14 | 0 → 0 / 60 |
| All active starts | 13.30 → 0.18 | 10.43 → 14.78 | 33.39 → 25.87 | 49.02 → 42.31 | 12 → 55 / 192 |
| All idle starts | 23.72 → 4.62 | 9.23 → 9.90 | 40.37 → 33.58 | 76.75 → 62.23 | 2 → 9 / 48 |
| All starts | 15.66 → 0.18 | 10.15 → 12.33 | 34.47 → 27.24 | 58.41 → 47.62 | 14 → 64 / 240 |

The largest gain was for short cells (2.28×). Python lists, prose and unbroken strings all reached the correct width sooner, even though each spent longer in the first redraw itself. The callback wait starts **after** the initial native viewport read. An expired timer can therefore give a near-zero callback wait even if the initial resize took several milliseconds.

## Continuous resizing

The [54 sustained runs](resize-sustained.csv) covered 1,620 requests per build. Each sweep used 60 changes over 123 pixels with one reversal, targeting 16 ms between requests. Values below are medians of 27 per-run statistics per build. Missed widths and completions within budget are totals.

| Measure | Before | With size checks |
| --- | ---: | ---: |
| First response | 23.83 ms | 26.45 ms |
| Median redraw | 5.80 ms | 5.66 ms |
| Median resize to layout | 10.99 ms | 10.76 ms |
| Layout p95 | 16.72 ms | 18.11 ms |
| Request interval | 22.20 ms | 21.70 ms |
| Settle | 152.08 ms | 151.84 ms |
| Missed widths | 8 | 0 |
| Within 16.67 ms | 1,376 | 1,370 |

A missed width had no matching draw before the next width request. A busy editor can delay requests, which also makes a missed width less likely. The new build completed all requested widths, but six fewer layouts met the time budget. The first response in a continuous sweep and the 95th percentile also got slower. The sweeps begin 600 ms after opening each notebook, with the next change already scheduled. They sample a different point in the timer cycle from the isolated starts above.

## CPU cost

The [monitor timings](resize-monitor.csv) come from three 2.4-second samples per pane count, state and build. They show the median fraction of one CPU core used during callbacks, estimated by measuring Python process CPU time immediately around each call to `refresh_layout`. The CSV also includes the CPU use of the entire shared plugin host, including work outside callbacks. Other plugins can affect both figures.

| Visible notebooks | Idle | Active, no motion |
| --- | ---: | ---: |
| 1 | 0.36% → 0.47% | 0.57% → 1.09% |
| 2 | 0.43% → 0.58% | 0.73% → 1.53% |

The active measurement holds the timer in its one-second post-draw state for the whole sample. It excludes the cost of actual edits. The extra checks increase CPU use even if the size stays constant.

## Correctness and reproduction

In a separate run the two monitors agreed on the first draw for all 48 changes, including 3,354 hit tests around wrap boundaries. This check let the real timer initiate each draw. It compared viewport and text positions, wrap offsets, selections and native click targets while checking that the source stayed editable and unchanged. Each of the six fixtures used eight width changes, including a reversal and a pause of more than a second. The fixtures covered Python, prose, unbroken strings, mixed lines, Unicode and URLs.

The first [native validation](../tools/native_validation.py) run with the new monitor differed from main on 11 of 798 records. At 24 pt on mixed lines the viewport moved down one pixel for ten samples, then ended 215 pixels lower after settling. The wrap offsets and positions of all glyphs common to both snapshots still matched. A full rerun of each monitor matched main on all 798 records. Three more passes of the mixed fixture matched all 186 records each. **The cause of the scroll jump remains unresolved.** These checks cannot guarantee identical presentation throughout a drag.

The edit-mode comparison against main matched all 324 snapshots and 11,703 hit tests across 12, 17 and 24 pt. Vintage jumps, two-cursor Unicode insertion, undo and redo passed. The [known differences from a fresh rebuild](wrapped-resize.md#fidelity) remain.

Use the [comparison setup](wrapped-resize.md#reproduce) in an empty Sublime window. Run the same [driver](../tools/wrap_benchmark.py) with `mode="onset"` and `mode="sweep"` on each build. The order was before/after, after/before, before/after. The tests used Sublime Text 4215 on macOS, JetBrains Mono at 17 pt and the same scratch window. For onset the pane alternated between integer widths 905 and 908 px. Each workload ran 20 changes per round, with varied waits after each response. Every fifth wait exceeded one second. Timing starts before changing the split and ends inside the first matching draw, so the observer's subsequent wait is excluded.

The editor and operating system can delay timers. Host load varied across runs, and the samples retain stalls. A native split change exercises Sublime's event loop and layout engine. These measurements cannot determine when a physical window drag appeared on the display.
