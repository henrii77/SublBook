"""Run in a fresh one-pane Sublime window, never in a working layout.

From the console, with the path to this checkout and the chosen package:
    import runpy
    runpy.run_path("/path/to/tools/resize_benchmark.py")["run"]("ZSublBookV2")

This changes a real split width on the event loop. Layout completion is an
editor-side measurement. It does not time the display compositor.
"""

import json
import sys
from itertools import pairwise
from math import ceil
from pathlib import Path
from statistics import median
from time import perf_counter as clock

import sublime


def fixture(module, scenario):
    if scenario == "bike":
        path = Path(__file__).resolve().parents[1] / "examples" / "Bike Share.ipynb"
        return json.loads(path.read_text())
    source, count = {
        "code": ("x = 123\ny = x * 5\nprint(y)", 200),
        "tall": ("x = 123\n" * 400, 2),
        "wrap": ("prefix = '" + "abcdefg" * 150 + "'", 2),
    }[scenario]
    book = module.new_notebook()
    book["cells"] = [
        {
            "cell_type": "code",
            "source": source,
            "metadata": {},
            "execution_count": None,
            "outputs": [],
        }
        for _ in range(count)
    ]
    return book


def split(fraction):
    return {
        "cols": [0.0, fraction, 1.0],
        "rows": [0.0, 1.0],
        "cells": [[0, 0, 1, 1], [1, 0, 2, 1]],
    }


def summary(values):
    return [
        round(median(values), 3),
        round(sorted(values)[ceil(0.95 * len(values)) - 1], 3),
    ]


def settled(doc):
    r = doc.renderer
    return not (
        doc.motion.until
        or doc.redraw
        or r.pending
        or r.deferred
        or r.index.dirty
        or r.outputs.waiting
        or r.outputs.inflight
    )


def wait_for_layout(doc):
    deadline = clock() + 15
    while not settled(doc):
        if clock() >= deadline or not doc.view.is_valid():
            raise RuntimeError("Notebook failed to settle")
        yield 16


def sweep(window, doc, scenario, samples, profile=False):
    view = doc.view
    window.set_layout(split(0.88))
    window.focus_view(view)
    doc.init()
    if scenario == "bike":
        for key, cell in doc.model.cells.items():
            if cell["cell_type"] == "markdown":
                doc.preview_markdown(key)
        if not doc.markdown_previews:
            raise RuntimeError("Markdown preview required for the bike workload")
    yield 600
    yield from wait_for_layout(doc)
    renderer = doc.renderer
    draw = doc.draw
    if profile:
        from cProfile import Profile

        profiler = Profile()
    updates = []
    changes = []

    def observe():
        start = clock()
        if profile:
            profiler.runcall(draw)
        else:
            draw()
        width = int(view.viewport_extent()[0])  # flush pending native layout
        updates.append((start, clock(), width, len(renderer.last_painted)))

    doc.draw = observe
    try:
        for i in range(1, samples + 1):
            if (
                not view.is_valid()
                or doc.revision
                or window.num_groups() != 2
                or window.active_view_in_group(0) != view
                or window.views_in_group(1)
            ):
                raise RuntimeError("Benchmark view lost focus")
            start = clock()
            window.set_layout(split(0.88 - 0.004 * (30 - abs(i % 60 - 30))))
            width = int(view.viewport_extent()[0])
            changes.append((start, width))
            yield max(1, 16 - round(1000 * (clock() - start)))
        deadline = clock() + 15
        while not settled(doc) or renderer.layout != renderer.measure():
            if not view.is_valid() or clock() > deadline:
                raise RuntimeError("Final size did not settle")
            yield 8
        settle_ms = (clock() - changes[-1][0]) * 1000
    finally:
        doc.draw = draw

    if profile:
        print(scenario, "redraw profile")
        profiler.print_stats(sort="time")
    # Sublime's plugin host can disable Python assert statements.
    if renderer.layout != renderer.measure() or any(
        layer.geometry[0] != renderer.layout for layer in renderer.cells.values()
    ):
        raise RuntimeError("Stale final cell geometry")
    if any("Loading…" in body for _, body in renderer.output_html.values()):
        raise RuntimeError("Missing final preview")
    # Match only frames for the exact size requested before the next change.
    # Skipped sizes are counted explicitly, never credited as instant updates.
    draws, lags, painted = [], [], []
    for i, (start, width) in enumerate(changes):
        end = changes[i + 1][0] if i + 1 < len(changes) else clock()
        match = next(
            (u for u in updates if start <= u[0] < end and u[2] == width), None
        )
        if match:
            painted.append(match[3])
            draws.append((match[1] - match[0]) * 1000)
            lags.append((match[1] - start) * 1000)
    if not draws:
        raise RuntimeError("No matching frames")
    # A busy main thread delays the next width request. Count matching
    # layouts within a fixed time as well as reporting the actual cadence.
    intervals = [(after[0] - before[0]) * 1000 for before, after in pairwise(changes)]
    return {
        "scenario": scenario,
        "samples": samples,
        "skipped": samples - len(draws),
        "within_60hz_budget": sum(lag <= 1000 / 60 for lag in lags),
        "request_interval_ms": summary(intervals) if intervals else None,
        "redraw_ms": summary(draws),
        "resize_to_layout_ms": summary(lags),
        "first_ms": round(1000 * (updates[0][1] - changes[0][0]), 3),
        "settle_ms": round(settle_ms, 3),
        "painted_cells": summary(painted),
        "width_range": [min(w for _, w in changes), max(w for _, w in changes)],
        "em": renderer.layout.em,
        "build": sublime.version(),
    }


def run(
    version="SublBook",
    samples=200,
    *,
    window=None,
    report=print,
    done=None,
    profile=False,
):
    """Report [median, p95] in milliseconds. Use an empty test window."""
    if samples < 1:
        raise ValueError("Expected at least one sample")
    module = sys.modules[version + ".editor.document"]
    window = window or sublime.active_window()
    if window.num_groups() != 1 or any(
        v.size() or v.file_name() for v in window.views()
    ):
        raise RuntimeError("Open a new, empty window for the benchmark")
    initial = window.layout()
    if not window.views():
        window.new_file().set_scratch(True)

    def trials():
        for scenario in ("code", "wrap", "bike", "tall"):
            if window.num_groups() != 1 or any(
                v.size() or v.file_name() for v in window.views()
            ):
                raise RuntimeError("Benchmark window is no longer empty")
            view = window.new_file()
            doc = module.Notebook(view, fixture(module, scenario), None, None)
            try:
                result = yield from sweep(window, doc, scenario, samples, profile)
                report(dict(package=version, **result))
            finally:
                if view.is_valid() and doc.revision == 0:
                    doc.saved = doc.revision
                    view.close()
                if (
                    window.is_valid()
                    and window.num_groups() == 2
                    and not window.views_in_group(1)
                ):
                    window.set_layout(initial)
            yield 200

    tests = trials()

    def advance():
        try:
            delay = next(tests)
        except StopIteration:
            if done:
                done()
            return
        sublime.set_timeout(advance, delay)

    advance()
