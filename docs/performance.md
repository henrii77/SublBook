# Measuring SublBook resize performance

The target is a twofold improvement in both redraw speed and how quickly the notebook follows a moving edge. **Ordinary code and tall cells reached 2× in both editor measurements.** Rich output redraws reached 2× at the median. The chart workload still misses the latency target, and long unbroken strings miss both targets.

These are editor timings. A timestamped recording of a physical window drag was unavailable. The split test exercises real viewport changes, but cannot establish visible frame rate or the delay from a mouse movement to a displayed pixel.

## Results

Times in milliseconds show baseline → optimized. Speedup divides the original time by the new time before rounding. Each number is the median of five runs of that statistic. The 95th percentile (p95) describes slower updates.

| Workload | Redraw median | Redraw p95 | Resize to layout median | Resize to layout p95 |
| --- | ---: | ---: | ---: | ---: |
| Code | 6.77 → 0.65 (10.48×) | 7.21 → 0.94 (7.66×) | 13.72 → 5.62 (2.44×) | 28.53 → 11.78 (2.42×) |
| Tall cells | 6.02 → 0.89 (6.78×) | 6.68 → 1.29 (5.18×) | 68.98 → 10.02 (6.88×) | 71.85 → 23.63 (3.04×) |
| Bike Share | 5.10 → 2.27 (2.24×) | 5.78 → 3.45 (1.68×) | 8.42 → 5.49 (1.53×) | 9.41 → 6.68 (1.41×) |
| Long strings | 13.49 → 11.36 (1.19×) | 14.67 → 12.50 (1.17×) | 18.97 → 16.96 (1.12×) | 20.38 → 18.38 (1.11×) |

| Workload | First response (ms) | Final settle (ms) | Cells repainted per change, median | Missed widths out of 1,000 |
| --- | ---: | ---: | ---: | ---: |
| Code | 72.0 → 30.9 | 204.8 → 175.3 | 9.0 → 0.0 | 3 → 0 |
| Tall cells | 122.0 → 120.8 | 241.0 → 229.5 | 2.0 → 0.0 | 0 → 0 |
| Bike Share | 48.1 → 17.2 | 205.2 → 180.9 | 5.0 → 3.0 | 4 → 0 |
| Long strings | 73.3 → 48.0 | 174.5 → 154.0 | 2.0 → 2.0 | 5 → 2 |

- **Redraw** starts at `Notebook.draw()` and includes a native viewport query to flush layout. **Resize to layout** starts just before changing the split and includes Sublime's own resize work and the wait for SublBook. Neither measure includes screen presentation.
- The driver requests 200 width changes per run, reversing every 30 steps and targeting 16 ms between requests. A busy editor can delay the next request. The driver matches a redraw only to the exact width requested before the next change. It counts unmatched widths separately. It cannot count display frames dropped by the compositor.
- **First response** measures the first completed redraw after motion starts. **Final settle** runs from the last change through the quiet period, pending work and preview completions, sampled about every 8 ms. The final geometry of every mounted cell must agree with the current viewport.
- A zero in the repaint column means the native frames followed the viewport without rebuilding a cell in Python. Sublime still performs layout. Tall cells pay for the full initial layout before the renderer can limit work to nearby rows.
- Timing depends on where the request lands in Sublime's timer cycle. For ordinary code the baseline run medians for resize to layout ranged from 13.29 to 26.33 ms. For Bike Share they ranged from 8.27 to 19.80 ms. Treat the ratios as workload-specific observations.

## Test setup

Sublime Text build 4215 on macOS, JetBrains Mono at 17 points, 10.2 px per em, a 950 × 962 starting viewport and the same comparison package name, settings and enabled plugins throughout. The code workloads reported viewport widths of 718–833 px. Bike Share reported 740–855 px including the fold marker. Markdown previews and saved outputs warmed up before sampling.

The baseline was the renderer and editor at `09b17f2` with the existing local keyboard edits retained in both builds. Five paired runs alternated order. An initial 4 ms timer improved the Bike Share median but increased its resize-to-layout p95 from 9.41 to 16.61 ms. After testing timer intervals, the final build used a 3 ms target during motion, accounting for time spent drawing. The tables compare the same five baseline runs with five more runs of the tuned build. Profiling was disabled for these measurements. The timed sweeps start at the top of the notebook. After adding scroll anchoring for lower positions, a separate 200-step run per workload confirmed the final geometry and preview checks. Its median redraws were 0.65 ms for code, 0.88 ms for tall cells, 2.26 ms for Bike Share and 11.23 ms for long strings.

| Fixture | Contents |
| --- | --- |
| Code | 200 cells with three short lines each |
| Tall cells | Two 401-row cells |
| Bike Share | [Saved example](../examples/Bike%20Share.ipynb) with Markdown, a table and a chart |
| Long strings | Two 1,061-character lines with long runs of uninterrupted ASCII |

### Remaining costs

The profiler attributed most of the long-string cost to native layout while measuring and placing inline continuations. SublBook checks the predicted break positions after placing the whole run. If any position disagrees it removes the prediction and measures row by row. Dropping continuation borders or using approximate wrapping would change the visible result. Rich outputs retain the existing preview during movement and reflow after 140 ms of stable width.

### Additional checks

With one visible notebook the monitor ran 53 times in a 3.5-second idle sample on each build. With two visible panes it ran 54 times on each. CPU time measured around the monitor callbacks was about 0.33% of one core for one pane on both builds and 0.51% → 0.48% for two panes. After repeated resize sweeps, the shared Python plugin host used approximately 71–74 MiB → 63–72 MiB of resident memory during the two checks. These are short samples from a shared process and do not isolate the plugin's memory use.

The editor scale test verified Unicode inserts, undo, redo and source positions. These are single-run results. Initialization includes the first viewport. Edit and redraw medians cover 21 inserts, excluding deferred work.

| Cells | Init (ms) | Edit median (ms) | Redraw median (ms) |
| --- | ---: | ---: | ---: |
| 10 | 40.020 → 39.560 | 0.282 → 0.286 | 0.903 → 0.590 |
| 100 | 24.120 → 22.690 | 0.273 → 0.263 | 0.784 → 0.517 |
| 1000 | 36.280 → 33.580 | 0.474 → 0.579 | 0.707 → 0.682 |
| 10000 | 84.170 → 81.760 | 2.888 → 2.956 | 0.851 → 0.614 |

Edit timing varied across runs. At 1,000 cells the measured median insert took 0.105 ms longer. These results support a resize speedup, with no claim of faster typing.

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
