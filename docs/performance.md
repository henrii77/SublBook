# Measuring SublBook resize performance

**Median redraws were 2.10× to 11.17× faster.** All five pairs of runs cleared 2× on this measure for all four workloads. Median time from a resize request to completed layout also cleared 2× for code, tall cells and Bike Share in the aggregate. Long strings reached 1.56×. At p95, Bike Share redraws and both long-string measures fell short of 2×.

The split test measures real viewport changes inside Sublime. A timestamped recording of a physical window drag was unavailable, so the visible frame rate and the delay from mouse movement to screen presentation remain unverified.

## Results

Times in milliseconds show baseline → optimized. Speedup divides the original time by the new time before rounding. Timings and repaint counts are medians of five runs. Missed widths are totals. The [per-run results](resize-benchmark.csv) include the order of each pair and all missed widths. The 95th percentile (p95) describes slower updates.

| Workload | Redraw median | Redraw p95 | Resize to layout median | Resize to layout p95 |
| --- | ---: | ---: | ---: | ---: |
| Code | 6.57 → 0.59 (11.17×) | 6.92 → 0.78 (8.90×) | 13.13 → 5.42 (2.42×) | 24.16 → 9.03 (2.68×) |
| Tall cells | 5.62 → 0.79 (7.10×) | 6.34 → 0.96 (6.61×) | 67.21 → 9.71 (6.92×) | 69.75 → 21.44 (3.25×) |
| Bike Share | 5.05 → 1.56 (3.23×) | 5.32 → 2.88 (1.85×) | 18.45 → 5.02 (3.67×) | 19.83 → 6.67 (2.97×) |
| Long strings | 12.97 → 6.17 (2.10×) | 13.76 → 12.16 (1.13×) | 18.38 → 11.76 (1.56×) | 19.60 → 17.99 (1.09×) |

| Workload | First response (ms) | Final settle (ms) | Cells repainted per change, median | Missed widths out of 1,000 |
| --- | ---: | ---: | ---: | ---: |
| Code | 63.5 → 28.6 | 196.2 → 177.3 | 9.0 → 0.0 | 5 → 1 |
| Tall cells | 116.7 → 113.0 | 235.2 → 229.9 | 2.0 → 0.0 | 0 → 0 |
| Bike Share | 43.9 → 28.1 | 205.4 → 181.0 | 5.0 → 2.0 | 5 → 1 |
| Long strings | 55.6 → 53.0 | 169.7 → 153.5 | 2.0 → 2.0 | 3 → 3 |

- **Redraw** starts at `Notebook.draw()` and includes a native viewport query to flush layout. **Resize to layout** starts just before changing the split and includes Sublime's own resize work and the wait for SublBook. Neither measure includes screen presentation.
- The driver requests 200 width changes per run, reversing every 30 steps and targeting 16 ms between requests. A busy editor can delay the next request. The driver matches a redraw only to the exact width requested before the next change. It counts unmatched widths separately. It cannot count display frames dropped by the compositor.
- **First response** measures the first completed redraw after motion starts. **Final settle** runs from the last change through the quiet period, pending work and preview completions, sampled about every 8 ms. The final geometry of every mounted cell must agree with the current viewport.
- A zero in the repaint column means the native frames followed the viewport without rebuilding a cell in Python. Sublime still performs layout. Tall cells pay for the full initial layout before the renderer can limit work to nearby rows.
- Timing depends on where the request lands in Sublime's timer cycle. The five baseline runs for Bike Share ranged from 8.17 to 18.86 ms for median resize to layout. The optimized runs ranged from 4.76 to 5.04 ms. Two of the five pairs fell short of 2× on this measure.

### Layout time and update frequency

The counts below include all five runs per workload and build. Each request had 16.67 ms to reach the correct layout, the time between refreshes at 60 Hz. Missed widths count against this total. Sublime can delay the next request, so a high count alone cannot establish that the display showed 60 frames per second.

| Workload | Layout within 16.67 ms, out of 1,000 | Median interval between requests (ms) |
| --- | ---: | ---: |
| Code | 606 → 991 | 25.47 → 16.63 |
| Tall cells | 0 → 904 | 67.25 → 29.98 |
| Bike Share | 326 → 997 | 18.58 → 16.66 |
| Long strings | 47 → 757 | 18.39 → 21.45 |

For long strings, more layouts met the deadline while the median gap between requests grew by 3.06 ms. The slower request cadence limits what these numbers say about smoothness. Tall cells also took longer than a refresh interval between requests.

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

Setting a fixed wrap column reduced the initial native layout cost for long strings, but forced more header and footer updates. Median resize-to-layout time reached 18.32 ms in a 200-change trial, so the renderer keeps automatic wrapping. Trials with polling intervals from 1 to 16 ms also left the long-string gap open.

### Additional checks

In a separate idle test before the wrapped-row optimization, the monitor ran 53 times in 3.5 seconds with one visible notebook on each build. With two visible panes it ran 54 times on each. CPU time measured around the monitor callbacks was about 0.33% of one core for one pane on both builds and 0.51% → 0.48% for two panes. After repeated resize sweeps, the shared Python plugin host used approximately 71–74 MiB → 63–72 MiB of resident memory during the two checks. These are short samples from a shared process and do not isolate the plugin's memory use.

The editor scale test verified Unicode inserts, undo, redo and source positions. These are single-run results. Initialization includes the first viewport. Edit and redraw medians cover 21 inserts, excluding deferred work.

| Cells | Init (ms) | Edit median (ms) | Redraw median (ms) |
| --- | ---: | ---: | ---: |
| 10 | 40.840 → 34.820 | 0.207 → 0.275 | 0.754 → 0.582 |
| 100 | 21.710 → 23.160 | 0.245 → 0.241 | 0.727 → 0.466 |
| 1000 | 29.660 → 30.220 | 0.457 → 0.512 | 0.689 → 0.525 |
| 10000 | 78.710 → 78.450 | 2.776 → 2.776 | 0.732 → 0.494 |

These short runs check typing and source positions for regressions. They do not establish a typing speedup.

Across 915 comparisons at 12, 17 and 24 points, retained and freshly painted cells had identical break offsets, gaps and relative caret positions. The check swept 31 widths in both directions and included tabs, Unicode, long tokens and the Bike Share notebook. It compared wrapped source in cells painted at the current width.

The 64- and 65-cell tests compared mounted frames, breaks, spacers and last-cell extensions with a fresh rebuild after reversing direction. The [edge-case notebook](../examples/SublBook%20Edge%20Cases.ipynb) exercised scrolling through long cells, saved outputs, Markdown and the end of the notebook. Frame alignment was checked at 12, 17 and 24 points.

### Right margin and wrapped rows

The right margin now uses the same theme color as the area between cells. Sublime paints that color behind the border and past the viewport edge. Previously, a strip of inline fill could move a continuation spacer onto its own row when the window narrowed.

For each of the three font sizes the wrap check narrowed the split in 30 steps and widened it in 30 steps. It measured the first character on each continuation row immediately after native layout, then again after SublBook drew. Before the callback, the baseline displaced rows on 90 of 180 changes. The optimized build displaced none across 5,776 positions. Both builds passed the post-draw check. These probes measure possible intermediate layouts, including offscreen text. They do not establish which intermediate states reached the display.

During split motion, a separate screenshot check sampled the outer 19 pixels of the 24-pixel margin between the cell border and the native scrollbar. A dark strip appeared in 12 of 12 baseline samples and none of 18 optimized samples. In 9 of the 18 optimized samples, wrapped-row borders still differed from the header edge by 3–4 pixels, about one width step. Captures took about 1.15 seconds each on the optimized run. They show the remaining alignment issue but cannot measure its duration or the frame rate.

## Reproduce

1. Install the package under test. For an isolated checkout with an existing SublBook installation, use [compare.py](../tools/compare.py) to build `ZSublBookV2`. Keep the same package name and settings for both builds. Close comparison tabs before swapping builds.
2. Open a new, empty one-pane window. From its Sublime console, run the following with the absolute path to this checkout. Replace `ZSublBookV2` with `SublBook` when testing the primary installation. Keep the test window free of other tabs.

   ```python
   import runpy
   test = runpy.run_path("/path/to/SublBook/tools/resize_benchmark.py")
   test["run"]("ZSublBookV2")
   ```

3. Wait for all four reports before repeating. Each timing pair contains the median and nearest-rank p95. Use `profile=True` in a separate diagnostic run for per-function times and call counts. Do timing comparisons with profiling disabled. Run `test["run"]("ZSublBookV2", verify_wraps=True)` separately to check the intermediate and final wrapped rows at three font sizes.
4. Use [scale.py](../tools/scale.py) for editor operations, then follow the [test instructions](../README.md#running-tests) for the unit and kernel integration suites.
5. For a presentation test, record the window edge and cell border together at a known capture rate. Compare their crossing times at matched widths with the inset removed. Separate the first motion, steady movement, reversal and final settle. Report the recording interval alongside the result.
