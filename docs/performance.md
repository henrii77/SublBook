# Measuring SublBook resize performance

**Median redraw time fell by at least half for all four workloads.** Code, tall cells and the Bike Share notebook also reached 2× for median time from resize to completed layout in this set of runs. Long strings reached 1.50× for that measure. Their slowest updates improved less than their typical updates.

The split test measures real viewport changes inside Sublime. A timestamped recording of a physical window drag was unavailable, so the visible frame rate and the delay from mouse movement to screen presentation remain unverified.

## Results

Times in milliseconds show baseline → optimized. Speedup divides the original time by the new time before rounding. Timings and repaint counts are medians of five runs. Missed widths are totals. The [per-run results](resize-benchmark.csv) include the order of each pair and all missed widths. The 95th percentile (p95) describes slower updates.

| Workload | Redraw median | Redraw p95 | Resize to layout median | Resize to layout p95 |
| --- | ---: | ---: | ---: | ---: |
| Code | 6.75 → 0.64 (10.56×) | 7.21 → 0.89 (8.13×) | 25.53 → 5.49 (4.65×) | 27.97 → 9.13 (3.06×) |
| Tall cells | 5.96 → 0.85 (7.05×) | 6.45 → 1.13 (5.69×) | 68.29 → 9.79 (6.98×) | 69.32 → 21.84 (3.17×) |
| Bike Share | 5.17 → 1.56 (3.31×) | 5.55 → 2.78 (2.00×) | 18.42 → 4.81 (3.83×) | 20.50 → 6.37 (3.22×) |
| Long strings | 13.18 → 6.50 (2.03×) | 14.42 → 12.44 (1.16×) | 18.57 → 12.35 (1.50×) | 20.38 → 18.74 (1.09×) |

| Workload | First response (ms) | Final settle (ms) | Cells repainted per change, median | Missed widths out of 1,000 |
| --- | ---: | ---: | ---: | ---: |
| Code | 71.4 → 31.1 | 205.7 → 175.1 | 9.0 → 0.0 | 4 → 1 |
| Tall cells | 120.9 → 117.1 | 237.1 → 228.4 | 2.0 → 0.0 | 0 → 0 |
| Bike Share | 43.2 → 26.6 | 196.7 → 181.5 | 5.0 → 2.0 | 3 → 1 |
| Long strings | 72.8 → 36.0 | 177.3 → 150.2 | 2.0 → 2.0 | 4 → 1 |

- **Redraw** starts at `Notebook.draw()` and includes a native viewport query to flush layout. **Resize to layout** starts just before changing the split and includes Sublime's own resize work and the wait for SublBook. Neither measure includes screen presentation.
- The driver requests 200 width changes per run, reversing every 30 steps and targeting 16 ms between requests. A busy editor can delay the next request. The driver matches a redraw only to the exact width requested before the next change. It counts unmatched widths separately. It cannot count display frames dropped by the compositor.
- **First response** measures the first completed redraw after motion starts. **Final settle** runs from the last change through the quiet period, pending work and preview completions, sampled about every 8 ms. The final geometry of every mounted cell must agree with the current viewport.
- A zero in the repaint column means the native frames followed the viewport without rebuilding a cell in Python. Sublime still performs layout. Tall cells pay for the full initial layout before the renderer can limit work to nearby rows.
- Timing depends on where the request lands in Sublime's timer cycle. The five baseline runs for Bike Share ranged from 8.21 to 18.91 ms for median resize to layout. The optimized runs ranged from 4.77 to 4.93 ms. Two of the five pairs fell short of 2× on this measure.

### Layout time and update frequency

A separate pair of runs measured how many requests reached the correct layout within 16.67 ms, the time between refreshes at 60 Hz. Each workload requested 200 widths. The test includes missed requests in the denominator. Sublime can delay the next request, so a high count alone cannot establish that the display showed 60 frames per second.

| Workload | Layout within 16.67 ms, out of 200 | Median interval between requests (ms) |
| --- | ---: | ---: |
| Code | 86 → 199 | 26.39 → 16.60 |
| Tall cells | 0 → 178 | 68.43 → 30.56 |
| Bike Share | 197 → 200 | 19.40 → 16.64 |
| Long strings | 2 → 140 | 18.86 → 23.34 |

For long strings, more layouts met the deadline while the median gap between requests grew by 4.47 ms. The slower request cadence limits what these numbers say about smoothness. Tall cells also took longer than a refresh interval between requests.

## Test setup

Sublime Text build 4215 on macOS, JetBrains Mono at 17 points, 10.2 px per em, a 950 × 962 starting viewport and the same comparison package name, settings and enabled plugins throughout. The code workloads reported viewport widths of 718–833 px. Bike Share reported 740–855 px including the fold marker. Markdown previews and saved outputs warmed up before sampling.

The baseline was the renderer and editor at `09b17f2` with the same local keyboard edits retained in both builds. Five pairs of runs alternated which version went first. Profiling was disabled during the timed sweeps. Each sweep started at the top of the notebook. The optimized version targets 3 ms between checks during motion, subtracting time spent drawing. The renderer restores any deferred work after 140 ms at a stable width.

| Fixture | Contents |
| --- | --- |
| Code | 200 cells with three short lines each |
| Tall cells | Two 401-row cells |
| Bike Share | [Saved example](../examples/Bike%20Share.ipynb) with Markdown, a table and a chart |
| Long strings | Two 1,061-character lines with long runs of uninterrupted ASCII |

### Remaining costs

Sublime lays out the existing inline decorations when the split changes. For long strings, that cost remains even if SublBook only replaces the right border of each wrapped row. When a break moves, both the left padding and the right border must move. These updates account for much of the gap between the median and p95.

Before reusing a break, SublBook verifies the last caret on each wrapped row, the first character on the next row and the end of the line. A mismatch triggers fresh measurement. For charts, the renderer keeps the existing preview during movement and waits to reflow it until the width settles. A folded Markdown preview entirely below a plot can wait until it becomes visible or motion ends.

### Additional checks

In a separate idle test before the wrapped-row optimization, the monitor ran 53 times in 3.5 seconds with one visible notebook on each build. With two visible panes it ran 54 times on each. CPU time measured around the monitor callbacks was about 0.33% of one core for one pane on both builds and 0.51% → 0.48% for two panes. After repeated resize sweeps, the shared Python plugin host used approximately 71–74 MiB → 63–72 MiB of resident memory during the two checks. These are short samples from a shared process and do not isolate the plugin's memory use.

The editor scale test verified Unicode inserts, undo, redo and source positions. These are single-run results. Initialization includes the first viewport. Edit and redraw medians cover 21 inserts, excluding deferred work.

| Cells | Init (ms) | Edit median (ms) | Redraw median (ms) |
| --- | ---: | ---: | ---: |
| 10 | 37.450 → 40.220 | 0.240 → 0.271 | 0.871 → 0.589 |
| 100 | 22.850 → 23.950 | 0.272 → 0.249 | 0.783 → 0.473 |
| 1000 | 49.480 → 36.530 | 0.572 → 0.559 | 0.892 → 0.560 |
| 10000 | 85.000 → 88.920 | 3.050 → 3.133 | 0.963 → 0.742 |

These short runs check typing and source positions for regressions. They do not establish a typing speedup.

Across 885 comparisons at 12, 17 and 24 points, retained and freshly painted cells had identical break offsets, gaps and relative caret positions. The check swept 31 widths in both directions and included tabs, Unicode, long tokens and the Bike Share notebook. It compared wrapped source in cells painted at the current width.

The 64- and 65-cell tests compared mounted frames, breaks, spacers and last-cell extensions with a fresh rebuild after reversing direction. The [edge-case notebook](../examples/SublBook%20Edge%20Cases.ipynb) exercised scrolling through long cells, saved outputs, Markdown and the end of the notebook. The right margin uses the canvas color throughout a resize. Frame alignment was checked at 12, 17 and 24 points.

## Reproduce

1. Install the package under test. For an isolated checkout with an existing SublBook installation, use [compare.py](../tools/compare.py) to build `ZSublBookV2`. Keep the same package name and settings for both builds. Close comparison tabs before swapping builds.
2. Open a new, empty one-pane window. From its Sublime console, run the following with the absolute path to this checkout. Replace `ZSublBookV2` with `SublBook` when testing the primary installation. Keep the test window free of other tabs.

   ```python
   import runpy
   test = runpy.run_path("/path/to/SublBook/tools/resize_benchmark.py")
   test["run"]("ZSublBookV2")
   ```

3. Wait for all four reports before repeating. Each timing pair contains the median and nearest-rank p95. Use `profile=True` in a separate diagnostic run for per-function times and call counts. Do timing comparisons with profiling disabled.
4. Use [scale.py](../tools/scale.py) for editor operations, then follow the [test instructions](../README.md#running-tests) for the unit and kernel integration suites.
5. For a presentation test, record the window edge and cell border together at a known capture rate. Compare their crossing times at matched widths with the inset removed. Separate the first motion, steady movement, reversal and final settle. Report the recording interval alongside the result.
