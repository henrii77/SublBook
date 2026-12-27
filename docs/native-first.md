# Native-first rendering experiment

The largest gain came from reducing the number of inline spacers Sublime has to lay out **before the first resize callback**. In the tall-cell test, first response improved 5.35×, median time to layout improved 1.74× and redraw improved 1.30×. The other workloads had similar median redraw times to the [optimized branch](performance.md). This experiment did not double redraw speed across notebooks.

## What changed

- **Tall cells.** After measuring the full cell, SublBook can remove offscreen line spacers when all 96 or more logical lines fit on single rows. In cell navigation it preloads at least a viewport or 32 rows on each side. During a resize it keeps 16 extra rows on each side. Prefetch crosses cell boundaries. When a cell needs wrapping or editing resumes at a stable width, SublBook restores the full set. The underlying buffer and syntax stay intact.
- **Width changes.** The existing minihtml width guide now has a 192 px range. A frame can stay mounted across sizing boundaries while there is at least 16 px of room on both sides of its actual guide. The renderer retains the original 64 px base calculation. A coarser base produced one-pixel changes in offscreen panel geometry in testing.
- **Wrapped text.** Each eligible line owns pairs of border and continuation anchors. When one line reflows, other measured lines can keep their indentation. After edits, SublBook asks Sublime where the anchors moved. It compares both positions, the source line and the measured breaks before reusing them. Incomplete measurements disable reuse. Source, selections and undo history remain native.

### Where inline phantoms remain

The experiment keeps the cell frames, inline output and preview placement, visible line insets and wrapped borders. In isolated prototypes, replacing the two frame panels with block phantoms added 56 px per cell at 17 pt. Using an editor margin for indentation clipped the border, active stripe or execution badge. A folded preview with a flexible width added a blank row. Those variants are excluded. No alternate text surface or padding characters were added.

## Resize benchmark

Each entry shows optimized → experimental in milliseconds. Values are medians of five runs per build, including the median of the five per-run p95s. The [40 individual runs](native-first-benchmark.csv) include repaint counts, order, request intervals and viewport widths.

| Workload | Redraw median | Redraw p95 | Resize to layout median | Resize to layout p95 |
| --- | ---: | ---: | ---: | ---: |
| 200 short code cells | 0.692 → 0.691 | 3.680 → 3.478 | 4.995 → 5.139 | 11.865 → 14.922 |
| Two 401-row cells | 0.940 → 0.721 | 1.688 → 1.239 | 9.814 → 5.653 | 22.172 → 22.248 |
| Bike Share | 1.049 → 1.060 | 2.453 → 2.312 | 4.216 → 4.279 | 5.709 → 5.729 |
| Two long strings | 7.332 → 7.208 | 8.873 → 8.961 | 11.296 → 11.103 | 12.983 → 13.383 |

| Workload | First response | Final settle | Median request interval | Within 16.67 ms / 1,000 | Missed widths / 1,000 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Code | 25.623 → 23.765 | 176.429 → 172.229 | 16.734 → 16.820 | 979 → 960 | 1 → 1 |
| Tall | 113.683 → 21.232 | 232.528 → 154.768 | 28.681 → 25.281 | 865 → 863 | 0 → 0 |
| Bike Share | 11.352 → 20.186 | 167.217 → 182.662 | 16.676 → 16.605 | 996 → 992 | 0 → 2 |
| Long strings | 23.489 → 20.412 | 149.356 → 150.553 | 20.716 → 20.780 | 986 → 983 | 1 → 1 |

All five tall-cell pairs improved median redraw, layout, first response and settle. The median request interval still exceeds a 60 Hz refresh period. Across all four workloads, 3,798 of 4,000 experimental requests met the 16.67 ms budget, down from 3,826 on the optimized build. The timing data do not show a general smoothness improvement.

For short code cells, median time to layout rose by 0.144 ms. Layout p95 rose by 3.057 ms and was slower in four of five pairs. Bike Share first response and final settle regressed by 8.834 and 15.445 ms in the aggregate. First response was particularly variable, ranging from 8.345 to 33.911 ms on the experiment. Long-string median layout improved slightly while its p95 rose by 0.400 ms.

**Method.** Sublime Text 4215 on macOS, JetBrains Mono at 17 pt (10.2 px per em), profiling off. The baseline was `perf/incremental-resize` at `49b62c0`. Both used the same local Vintage navigation changes, settings and comparison package. Each workload ran 200 split changes per build per pair, with the optimized version first in odd pairs. Measured width was 1078–1250 px for code, tall cells and long strings, and 1100–1272 px for [Bike Share](../examples/Bike%20Share.ipynb). These widths differ from the older [main-branch comparison](performance.md), so its numbers cannot serve as a baseline here.

Redraw includes the draw callback and native layout flush. Resize to layout also includes the split change and callback delay. A requested width without a matching draw before the next request counts as missed. Final settle includes the 140 ms quiet period. The 16 ms target interval can slip when the editor is busy. These measurements do not establish physical window-drag latency or displayed frame rate.

## Inline spacers and editing

The tall-cell fixture starts at the top of the notebook. Counts include line spacers only. Motion counts are the maximum over a sweep.

| Font | At rest in cell navigation | During resize |
| --- | ---: | ---: |
| 12 pt | 802 → 90 | 108 → 60 |
| 17 pt | 802 → 65 | 97 → 49 |
| 24 pt | 802 → 56 | 88 → 40 |

In a separate typing test, all eight wrapped lines kept their native anchors while a short line above them changed. The median time for an insert, immediate draw and layout flush fell from **7.611 to 1.965 ms (3.87×)**. Median p95 fell from 11.979 to 2.818 ms. This test isolates reuse of unchanged wrapped lines. It does not predict general typing speed or the cost of editing the wrapped token itself.

Each run used a 1424 × 782 viewport, one short line and eight unbroken 360-character lines in a single code cell. The driver discarded the first insert and measured 25 more on the editor thread. As with resizing, builds alternated order in five pairs.

| Pair | Optimized median | Experimental median | Optimized p95 | Experimental p95 |
| --- | ---: | ---: | ---: | ---: |
| 1 | 7.916 | 1.873 | 11.979 | 2.921 |
| 2 | 7.611 | 1.965 | 12.162 | 2.668 |
| 3 | 8.382 | 1.979 | 12.033 | 3.200 |
| 4 | 6.971 | 1.442 | 9.364 | 1.725 |
| 5 | 7.423 | 2.001 | 11.646 | 2.818 |

## Fidelity and remaining limits

- **783 of 798 records matched exactly.** All 15 differences came from narrowing the 24 pt long-string case. The first cell reflowed and exposed the next cell. The optimized build left that second cell at its previous width, adding 264–363 px of spurious layout height in those samples. The experiment repaints the newly exposed cell in the same draw. All settled measurements matched.
- A separate check probed **3,582 continuation positions** across 180 changes. At 12 and 17 pt both versions had zero displacements before and after the draw. At 24 pt, the optimized build had 522 misplaced positions before the callback and 206 after. The experiment had 412 before and **zero after**. At 24 pt, 15 of 60 intermediate native layouts still had a displaced row before SublBook ran. A negative minihtml margin prevented this in a prototype, but changed the right border in captured images, so it was excluded.
- In a separate static screenshot check at 17 pt and a 1424 × 782 viewport, all 97 sampled 16-pixel image bands in the notebook matched byte for byte with matching caret visibility. Mounted line spacers fell from 802 to 63. This check excludes the application title and status bars.
- Scroll tests covered 39 jumps, including jumps across cell boundaries, sampled 90 ms after each jump. A large jump can outrun prefetch until the next check. The 16 ms scroll monitor also wakes more often than the normal idle monitor. These checks do not rule out a transient frame with missing insets during a jump.
- The model, native text, selections, Unicode edits, multicursor changes and undo/redo matched. In a separate full-width test, entering edit mode restored all 802 line spacers. A Unicode insertion on line 301 and undo both succeeded before returning to navigation. The editor scale test covered 10 to 10,000 cells. Rebuilds at 64 and 65 cells and 11 stops in the [edge-case notebook](../examples/SublBook%20Edge%20Cases.ipynb) also passed. The checks sample geometry and editing behavior. They cannot prove pixel identity for every theme, font, display and interaction.

## Reproduce

Use the same [comparison package](../tools/compare.py) name and settings for each build. Keep SublBook installed. Use an empty, single-pane window. Run the following in the Sublime console, one call at a time, waiting for each to finish. Leave the scratch tabs alone. Replace the paths with those of this checkout and use these same scripts against both builds.

```python
import runpy
resize = runpy.run_path("/path/to/SublBook/tools/resize_benchmark.py")
checks = runpy.run_path("/path/to/SublBook/tools/native_validation.py")
resize["run"]("ZSublBookV2")
resize["run"]("ZSublBookV2", verify_wraps=True)
samples = []
checks["run"]("ZSublBookV2", samples=samples)
checks["run"]("ZSublBookV2", typing=True)
```

Repeat with each build, closing comparison tabs before switching. Keep the viewport size fixed. Use separate lists for each build to compare individual records. The script also reports an overall digest and the tall-cell spacer counts. For timing runs, wait for all four workload reports and keep profiling off. For physical presentation measurements, record the window edge and notebook border in the same high-speed capture and compare their movement at matched widths.
