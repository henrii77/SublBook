# Resize results after checking both wrap limits

Compared with main, median redraw was **2.15× faster for 200 short cells**, **2.45× faster for two tall cells**, 1.97× faster for prose and 1.39× faster for Python lists. Long strings and URLs were roughly even. Bike Share redraw was 0.02 ms slower. Median resize to layout improved by up to 1.49× against main. These measurements leave the general 2× goal open.

This is a follow-up to the [first wrapped-line experiment](wrapped-resize.md). It compares the same nine workloads at matching viewport widths. The original renderer predates the resize work. Main includes both the earlier resize changes and native-first rendering. The experiment includes the verified width cache and the changes below.

## What changed

- **Wrapped code.** Sublime can break a line at punctuation before SublBook searches for a space at the padded edge. The renderer now checks how many glyphs fit at both limits. It reuses measured offsets only when both counts stay constant, the printable ASCII advances match the measured endpoints and the entire line passes the usual native checks. It never infers a new punctuation boundary. Tabs and non-ASCII text retain the exact-width or measurement path.
- **Plain cells.** Native annotations and the panel background overlap the right margin. On unwrapped cells with complete measurements, the renderer can reuse the same background ruler for up to eight pixels of movement. Wrapped rows, saved outputs, Markdown previews, extra bottom fill, changed plans and incomplete measurements use the exact ruler. The exact ruler also returns when motion settles.
- **Validation.** The new [column check](../tools/wrap_benchmark.py) probes both sides of each break at one-, two- and three-pixel nominal steps. The fixtures include field access, indexing, operators, comments, SQL, strings, JSON, arrows, predicates and numbers.

## Results

Measured inside Sublime Text 4215 on macOS with JetBrains Mono at 17 pt. Timings in milliseconds are medians of five per-run statistics. The order in each timing column is **original → main → experiment**. Speed ratios divide the baseline median by the experimental median. A value below 1 means the experiment was slower.

| Workload | Median redraw | vs original | vs main | Redraw p95 | Median resize to layout | vs original | vs main |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python lists | 14.46 → 15.80 → 11.35 | 1.27× | 1.39× | 18.71 → 20.36 → 19.46 | 20.48 → 22.28 → 17.57 | 1.17× | 1.27× |
| Simple prose | 11.63 → 11.07 → 5.62 | 2.07× | 1.97× | 14.34 → 14.22 → 12.91 | 16.51 → 16.05 → 10.76 | 1.53× | 1.49× |
| Mixed lines | 7.42 → 4.91 → 4.37 | 1.70× | 1.12× | 8.51 → 8.40 → 6.25 | 20.91 → 8.48 → 7.78 | 2.69× | 1.09× |
| Unbroken strings | 12.20 → 6.37 → 6.38 | 1.91× | 1.00× | 14.93 → 12.99 → 12.93 | 17.30 → 11.78 → 11.73 | 1.47× | 1.00× |
| URLs | 11.56 → 6.12 → 6.05 | 1.91× | 1.01× | 12.95 → 11.40 → 11.36 | 16.72 → 11.59 → 11.53 | 1.45× | 1.01× |
| Unicode source | 10.65 → 8.71 → 8.02 | 1.33× | 1.09× | 16.80 → 10.68 → 10.73 | 16.65 → 12.76 → 11.78 | 1.41× | 1.08× |
| 200 short cells | 5.81 → 0.66 → 0.31 | 18.93× | 2.15× | 9.32 → 1.96 → 1.37 | 12.87 → 4.95 → 4.62 | 2.79× | 1.07× |
| Two tall cells | 5.81 → 0.75 → 0.31 | 18.99× | 2.45× | 15.37 → 2.19 → 0.84 | 70.17 → 5.81 → 5.15 | 13.63× | 1.13× |
| Bike Share | 5.49 → 1.61 → 1.63 | 3.37× | 0.99× | 10.28 → 3.21 → 2.55 | 17.89 → 5.02 → 4.99 | 3.59× | 1.01× |

| Workload | Layout p95 | Request interval | First response | Settle | Within 16.67 ms / 300 | Missed widths / 300 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Python lists | 26.23 → 28.01 → 30.18 | 20.68 → 21.78 → 23.44 | 55.92 → 49.08 → 42.55 | 171.62 → 157.53 → 152.53 | 0 → 0 → 128 | 6 → 2 → 2 |
| Simple prose | 32.38 → 20.53 → 27.70 | 16.74 → 16.39 → 22.01 | 51.54 → 46.99 → 38.48 | 160.10 → 152.93 → 153.33 | 136 → 217 → 247 | 4 → 2 → 3 |
| Mixed lines | 23.49 → 16.87 → 10.87 | 21.79 → 18.50 → 17.02 | 54.40 → 26.40 → 35.66 | 172.08 → 148.51 → 151.91 | 109 → 270 → 288 | 7 → 1 → 2 |
| Unbroken strings | 24.66 → 19.15 → 21.59 | 17.54 → 21.30 → 21.68 | 56.82 → 45.37 → 31.78 | 167.73 → 152.09 → 151.42 | 66 → 195 → 236 | 5 → 2 → 0 |
| URLs | 32.74 → 20.01 → 17.17 | 17.09 → 22.14 → 22.35 | 48.29 → 52.95 → 46.58 | 174.35 → 150.19 → 159.66 | 135 → 230 → 267 | 5 → 3 → 2 |
| Unicode source | 27.80 → 16.64 → 16.48 | 25.59 → 22.03 → 20.95 | 50.86 → 37.82 → 39.90 | 166.01 → 152.70 → 149.45 | 136 → 276 → 278 | 8 → 1 → 3 |
| 200 short cells | 28.26 → 11.94 → 7.56 | 23.17 → 16.65 → 16.59 | 45.72 → 41.71 → 24.15 | 167.86 → 160.99 → 151.99 | 188 → 265 → 293 | 4 → 3 → 1 |
| Two tall cells | 101.79 → 18.93 → 17.41 | 70.24 → 23.14 → 21.84 | 81.14 → 21.34 → 22.78 | 228.44 → 165.92 → 165.94 | 0 → 225 → 280 | 0 → 0 → 0 |
| Bike Share | 23.58 → 7.65 → 7.06 | 19.71 → 16.65 → 16.61 | 35.72 → 15.52 → 21.95 | 159.82 → 147.96 → 147.38 | 118 → 291 → 293 | 5 → 1 → 3 |

| Build | Within 16.67 ms / 2,700 | Missed widths |
| --- | ---: | ---: |
| Original | 888 | 44 |
| Main | 1,969 | 15 |
| Experiment | 2,310 | 16 |

The experiment completed 85.6% of the requests within 16.67 ms, up from 72.9% on main and 32.9% on the original. It missed one more requested width than main. Python and prose both saw **longer** request intervals and worse 95th-percentile layout times despite faster median redraws. The editor deadline count cannot prove smoother dragging. In particular, the measured interval for prose went from 16.39 to 22.01 ms.

## Visual and editing checks

- The [native validation suite](../tools/native_validation.py) matched main on all 798 records, including scrolling, geometry, edits and history. All 2,580 column samples matched across the ten code fixtures at 12, 17 and 20 pt. The renderer kept a previously measured arrangement on 1,970 of those draws in a separate instrumented pass.
- A separate edit-mode check at 12, 17 and 24 pt matched main on 324 snapshots and 11,703 click positions around wrap boundaries. Vintage jumps and a two-cursor Unicode insertion followed by undo, redo and undo also passed. Both builds still showed the [previously observed differences from a full rebuild](wrapped-resize.md#fidelity) at some widths.
- We switched the renderer within each of 12 scratch documents and repeated the last two pane width changes. Decoded pixels in the sampled notebook area matched for all 12 documents, covering unwrapped cells and wrapped Python at 12, 17 and 24 pt. The ruler was seven pixels farther right in the unwrapped samples. Wrapped Python used the new reuse path at 12 and 17 pt and the normal measurement path at 24 pt. The comparison excluded the adjacent pane and application chrome. An initial comparison of two separate 12 pt documents showed different underlines. Those stayed with their respective documents when the renderers swapped.
- During development a shifted ruler exposed a thin strip above a panel when the notebook contained saved output. That case now keeps the exact ruler. An extended left decoration was clipped and per-break annotations appeared only on the final row. Neither substitute was adopted. The sampled checks do not establish pixel identity between resize callbacks.

## Method and limits

The [135 run summaries](resize-columns.csv) record 8,100 requests in 45 sweeps per build. Each sweep reduces the native pane width over 30 steps, then reverses over 30 steps. The target request interval is 16 ms. Viewport widths were 785–908 px for source workloads and 807–930 px in Bike Share. The three builds rotated order in a single disposable window with the same comparison package, keyboard configuration and benchmark driver. The original uses the renderer and document monitor from `09b17f2`, main uses `59fb6ee`, and the experiment uses this checkout. Profiling was off.

Redraw includes the Python draw and a native layout flush. Resize to layout starts immediately before the split change and includes callback delay. The first response is the first completed draw after motion starts. Settle includes the 140 ms quiet period. Requests without a draw at the requested width before the next request count as missed. A slower request interval can mask missed widths. These tests cannot establish the compositor's frame rate or physical window-edge latency. Host load varied during the runs. The results include slow runs and the CSV shows individual values.

Use the [comparison setup](wrapped-resize.md#reproduce) with the same driver for every build. Run `mode="sweep"` for the timings. For source positions, pass `mode="columns", report=records.append` with a fresh list per build and compare those lists at matching widths after all 30 cases finish. Run the [native validation suite](../tools/native_validation.py) separately.
