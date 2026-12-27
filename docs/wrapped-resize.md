# Wrapped lines during resize

The [follow-up report](resize-columns.md) covers the later changes for punctuation and unwrapped rows. The results below describe the first version of the experiment at `3e9bffb`.

This experiment compares `experiment/wrapped-resize` with `main` at `59fb6ee`. The largest repeatable gain was in plain prose. Median redraw fell from 11.45 to 6.08 ms (1.88×). Python and Unicode saw small overall changes. Long strings and URLs were slower in the event-loop test. The results do not establish a general 2× improvement or smoother presentation.

This branch changes how SublBook updates inline decorations. Text, cursor positions, selection, syntax, Markdown source, undo and Vintage commands still belong to Sublime.

## How it works

1. **Measure.** [The driver](../tools/wrap_benchmark.py) separates the split change and first viewport read, the wait for the draw callback, the draw and the final native layout flush. It counts repeated widths, new widths, replacement borders and indents, rejected candidates and missed requests.
2. **Isolate native layout.** Disposable notebook views measure how each group of decorations affects the first viewport read. Both the border and indent groups added significant time on long wrapped lines. The cost varies with host load and the remaining decorations, so the individual times cannot be added. Tests with smaller solid image data and simpler border markup did not show a consistent advantage with identical visuals. The experiment keeps the original imagery, border, backing colour, padding and active stripe.
3. **Reuse native measurements.** [WrapCache](../rendering/wraps.py) stores at most 96 cell/width entries per view, with a combined budget of 4,096 source rows and break positions. No phantom IDs or source strings go into this cache. The renderer drops the entries on native edits, changed cell plans, folds, zoom, tab or style changes. It keeps the existing path for single breaks and uninterrupted tokens, where replay added overhead. Cells without complete measurements, large cells over 96 lines, insufficient margin and exhausted frame guides use normal measurement.
4. **Batch changes.** [Renderer](../rendering/renderer.py) groups eligible visible cells during width-only updates. [Decorations](../rendering/decorations.py) retains live left anchors at unchanged source offsets and computes each new right gap separately. It places the changed anchors before the first native read. The same draw checks both sides of every break, row heights, start positions and final endpoints. A failure removes the staged decorations and remeasures the cell immediately. Existing handling of newly exposed cells, viewport anchors and bottom fill still runs.
5. **Limit predictions.** First visits to a width can reuse plain ASCII words only if the measured advances and every predicted break agree. Punctuation, tabs and complex scripts require an exact previous measurement or a normal draw. For a previously visited width, unchanged offsets can retain their indents even when another part of the line reflows. There is no reduced quality mode, delayed correction or alternate editing surface.
6. **Validate.** The comparison uses the same temporary package and window in alternating order. Checks cover geometry, hit testing, native editing, live window changes and sampled screen images.

## Timings

Sublime Text 4215 on macOS. Five pairs of 60 width requests per workload per build, 5,400 requests overall. Each sweep narrows for 30 steps and reverses for 30. Viewport widths were 785–908 px, or 807–930 px in Bike Share. One pair was discarded and repeated in full because the outer window changed size during the run. The driver targets 16 ms between requests. Median and p95 values below are medians of the five per-run statistics in milliseconds. The [90 runs](wrapped-resize.csv) include pairing, order and width ranges. Build A is main and B is the experiment.

| Workload | Redraw | Speed | Faster pairs | Redraw p95 | Resize to layout | Layout p95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Python list | 14.68 → 14.43 | 1.02× | 4/5 | 19.14 → 20.61 | 20.88 → 20.86 | 27.20 → 28.80 |
| Simple prose | 11.45 → 6.08 | 1.88× | 5/5 | 13.19 → 15.35 | 16.55 → 11.57 | 19.59 → 24.38 |
| Unicode Markdown source | 8.85 → 8.67 | 1.02× | 4/5 | 10.12 → 10.50 | 12.93 → 12.93 | 14.18 → 15.41 |
| Mixed lines | 5.07 → 4.55 | 1.11× | 3/5 | 7.59 → 7.97 | 8.47 → 8.00 | 19.42 → 18.22 |
| Unbroken strings | 6.52 → 7.80 | 0.84× | 2/5 | 12.70 → 15.83 | 12.26 → 13.46 | 21.48 → 27.52 |
| URLs | 6.18 → 6.91 | 0.90× | 2/5 | 12.52 → 17.06 | 11.61 → 14.09 | 19.48 → 23.71 |
| Bike Share previews | 1.85 → 1.90 | 0.97× | 2/5 | 2.98 → 3.45 | 5.38 → 5.38 | 7.08 → 14.33 |
| 200 short cells | 0.76 → 0.75 | 1.01× | 4/5 | 1.59 → 2.49 | 5.29 → 5.25 | 8.80 → 10.47 |
| Tall cells | 0.73 → 0.70 | 1.04× | 3/5 | 2.15 → 1.43 | 5.75 → 5.64 | 20.96 → 19.69 |

| Workload | First response | Settle | Request interval | Missed / 300 | Within 16.67 ms / 300 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Python list | 40.09 → 28.80 | 154.69 → 153.38 | 21.04 → 24.53 | 3 → 0 | 0 → 98 |
| Simple prose | 36.07 → 33.54 | 151.64 → 153.00 | 16.74 → 23.62 | 0 → 1 | 176 → 227 |
| Unicode Markdown source | 30.89 → 29.76 | 150.88 → 148.54 | 23.31 → 22.15 | 3 → 1 | 291 → 269 |
| Mixed lines | 26.41 → 39.27 | 150.86 → 149.21 | 19.42 → 18.36 | 1 → 2 | 273 → 262 |
| Unbroken strings | 41.07 → 34.71 | 151.34 → 150.72 | 22.03 → 21.98 | 2 → 1 | 214 → 201 |
| URLs | 36.32 → 32.80 | 154.17 → 151.85 | 22.93 → 23.20 | 3 → 2 | 257 → 224 |
| Bike Share previews | 22.61 → 19.97 | 149.08 → 149.56 | 16.62 → 16.65 | 3 → 1 | 291 → 284 |
| 200 short cells | 32.84 → 35.05 | 154.37 → 155.01 | 16.80 → 16.74 | 4 → 3 | 291 → 288 |
| Tall cells | 22.80 → 21.25 | 151.82 → 151.72 | 25.23 → 25.22 | 0 → 0 | 273 → 274 |

The experimental build completed 2,127 of 2,700 requests within 16.67 ms, against 2,066 for main. Missed widths fell from 19 to 11. This is an editor deadline count. For prose, the median interval between requests **grew** from 16.74 to 23.62 ms and p95 layout rose to 24.38 ms. A faster completed draw can coexist with fewer requests per second.

## First visits and reversals

A separate instrumented trace used small steps, wider steps and an irregular reversal. It counts a width as a repeat if a previous request used it. A repeat can still require a full measurement. These figures are medians from one diagnostic run per build. They include the final native flush and exclude scheduling.

| Fixture | First visit redraw, ms | Revisited width redraw, ms | Experiment exact / predicted attempts | Rejected |
| --- | ---: | ---: | ---: | ---: |
| Python list | 14.69 → 15.67 | 13.95 → 6.86 | 55 / 0 | 3 |
| Simple prose | 10.81 → 5.44 | 10.23 → 5.72 | 52 / 62 | 1 |
| Mixed lines | 4.29 → 4.88 | 3.94 → 2.52 | 54 / 0 | 0 |
| Unicode Markdown source | 8.56 → 8.96 | 7.95 → 3.97 | 54 / 0 | 0 |

Neither the URL nor the long-string fixture attempted cache replay. The exact-width cache primarily helps on a return drag. A first visit can pay for extra measurements. No rejected measurements were allowed to survive the draw.

## Native layout cost

On one isolated 24-step pass, the two long strings took 4.82 ms to change the split and read the viewport with all decoration groups, 0.11 ms with no groups, 2.07 ms with the 26 right borders alone and 2.16 ms with just the 26 indents. For the Python list the same figures were 6.09, 0.05, 2.73 and 2.92 ms with 34 breaks. These deliberately incomplete views were used only to diagnose costs. Their timings cannot be added or treated as production speedups.

## Immediate draws in the same process

This diagnostic ran both renderer classes in one comparison package, alternating which ran first for five pairs per workload. Each pair used 20 narrowing and 20 widening requests at each of two nominal step sizes. It called draw immediately after each split change and flushed layout. This excludes the wait for a monitor callback. The requested widths, break offsets, border gaps and sampled native positions matched across all 3,200 comparisons.

| Fixture | Step, px | Redraw, ms | Speed | Narrowing redraw | Widening redraw | Split through flush |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Python list | 1 | 13.83 → 13.29 | 1.04× | 13.91 → 14.34 | 13.79 → 6.64 | 19.74 → 19.10 |
| Python list | 6 | 14.85 → 12.44 | 1.19× | 15.21 → 15.69 | 14.34 → 8.18 | 21.01 → 18.34 |
| Simple prose | 1 | 10.15 → 5.11 | 1.98× | 10.10 → 5.27 | 10.31 → 4.96 | 14.65 → 9.72 |
| Simple prose | 6 | 11.38 → 5.71 | 1.99× | 11.59 → 5.81 | 11.05 → 5.48 | 16.42 → 10.59 |
| Unbroken strings | 1 | 5.91 → 6.49 | 0.91× | 6.00 → 6.51 | 6.51 → 6.87 | 10.87 → 11.60 |
| Unbroken strings | 6 | 10.50 → 11.05 | 0.95× | 10.42 → 11.13 | 10.73 → 10.25 | 15.64 → 16.21 |
| URLs | 1 | 5.08 → 5.08 | 1.00× | 5.09 → 5.09 | 5.08 → 5.06 | 9.67 → 9.66 |
| URLs | 6 | 9.69 → 9.75 | 0.99× | 9.56 → 9.73 | 9.69 → 9.60 | 14.40 → 14.52 |

With one-pixel steps the Python return redraw was 2.08× faster, while the whole sweep was 1.04× faster. URL redraws were roughly even. Unbroken strings took 5–10% longer in this control.

## Fidelity

The [native validation suite](../tools/native_validation.py) returned identical hashes for all 798 records at 12, 17 and 24 pt, including scrolling, mixed lines, previews, selections, text, edits and history. Separate live checks ran cell-local Vintage jumps and a two-cursor Unicode insertion followed by undo, redo and undo.

In two additional width ranges, a total of 648 source snapshots and 30,339 point-to-layout-to-text probes matched main. Samples covered Python lists, prose, tabs and Unicode, mixed lines, long strings and URLs. A full rebuild at the same width is a separate reference. Both builds showed the same 61 one-pixel differences in bottom fill and one URL split at the wider range. Both had 18 differences on mixed lines at the narrower range. These pre-existing differences limit claims of identical layout to a cold rebuild.

A separate 24 pt long-string check found displaced continuation rows before the callback on 17 of 60 changes in a wider pane. Both builds corrected all 460 positions during draw. In a narrower pane, each build deferred 1,595 off-screen positions across 60 changes. All 1,260 visible positions were correct throughout those probes, and all 58 positions were correct after settling. Neither build showed any displacement at 12 or 17 pt in the narrower pane.

At 12, 17 and 24 pt, matched screenshots produced identical decoded notebook pixels at full width and in the narrowed pane. Checks excluded the application chrome and neighbouring pane. The test used a separate scratch window with paired tabs. The desktop driver could drag the native split divider. Direct window-edge attempts did not change the outer size. The live observer recorded 45 viewport changes across the six tabs, with the requested extent present at each final read. This small, uneven sample is insufficient for frame-rate or input-latency claims. Screenshot capture serialised with input, so individual compositor frames during a drag remain unverified. The [known pre-callback reflow at high zoom](native-first.md#fidelity-and-remaining-limits) remains a limitation.

## Reproduce

Use a separate empty, one-pane Sublime window. Follow [the comparison package instructions](native-first.md#reproduce) for each checkout. Keep the driver from the experiment for both builds. In the Sublime console, use the checkout path on your machine.

```python
import runpy
tools = runpy.run_path("/path/to/SublBook/tools/wrap_benchmark.py")
tools["run"]("ZSublBookV2", mode="sweep")
```

Wait for one run to finish before starting another. Use `mode="isolate"` for decoration groups, `mode="trace"` for the irregular split trace, or `mode="check"` for source checks. Pass `report=records.append` with an empty list to collect results. Compare the recorded samples between builds at matching widths. The cold rebuild differences compare each build to its own fresh render. To measure an actual window drag on a scratch view, call `stop = tools["watch"](doc)` on the corresponding notebook, drag the window edge, then call `frames = stop()` to detach. The timestamps start at the first observed viewport read. Neither the probe nor a split test measures display presentation.
