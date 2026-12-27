"""Wrapped-line diagnostics for the comparison package in an empty Sublime window.

Use runpy.run_path(... )["run"]("ZSublBookV2", mode="isolate") or mode="trace".
Use mode="sweep" for 60 event-loop changes per workload without tracing.
Use mode="deferred" to check a continuous drag and the final reflow.
Add scenarios=("edge",) to reproduce a widening animation over Angle autolink.
Use mode="snap" to catch native wrapping before the first resize callback.
Use mode="onset" for isolated resizes after activity and after idle.
Use mode="columns" to compare code positions on successive nearby widths.
Isolation removes decorations only on disposable fixtures. Trace mode drives real
split changes on the editor thread. Neither mode measures display presentation.
"""

import json
import runpy
import sys
from pathlib import Path
from time import perf_counter as clock

import sublime

bench = runpy.run_path(str(Path(__file__).with_name("resize_benchmark.py")))
SCENARIOS = ("python", "wrap", "url", "mixed", "prose", "unicode", "bike")

COLUMN_CASES = {
    "index": "    result = (" + " + ".join(f"item[{i}].value" for i in range(32)) + ")",
    "fields": "  values = [" + ", ".join(f"instance.field{i}" for i in range(30)) + "]",
    "operators": "  return " + " and ".join(f"a.b < x{i} or i != 4" for i in range(22)),
    "comment": "# "
    + ' This sentence has a quote, "quoted"; and a line of source (x = 10). ' * 7,
    "query": "SELECT " + ", ".join(f"table.col_{i}" for i in range(45)) + " FROM t",
    "strings": 'url = "https://host/' + "x" * 200 + '" + name + "?' + "a" * 240 + '"',
    "json": "    " + json.dumps({str(i): ["one", "two", i] for i in range(14)}),
    "arrows": "    " + " -> ".join(f"x.abc[{i}]" for i in range(38)),
    "predicates": "{'predicate':"
    + ",".join(f"(({i}==0||{i}>=2) ? 0 : {i})" for i in range(17))
    + "}",
    "numbers": "    test = [" + ("a " * 15 + "10.2e11, ") * 13 + "]",
}


def fixture(module, scenario):
    if scenario == "edge":
        path = (
            Path(__file__).resolve().parents[1]
            / "examples"
            / "SublBook Edge Cases.ipynb"
        )
        return json.loads(path.read_text())
    if scenario in ("wrap", "bike", "code", "tall"):
        return bench["fixture"](module, scenario)
    book = bench["fixture"](module, "wrap")
    if scenario in COLUMN_CASES:
        book["cells"] = book["cells"][:1]
        book["cells"][0]["source"] = COLUMN_CASES[scenario]
        return book
    source = {
        "python": "    values = ["
        + ", ".join(f"instance.field{i}" for i in range(68))
        + "]",
        "prose": "  ".join(
            ["The quick brown fox jumped over the lazy dog when the stars came out"]
            * 14
        ),
        "mixed": "x = 1\n" + "one " * 66 + "\ny = 2\n" + "aa" * 114,
        "url": "https://example.org/" + "az12a-test/dir/a?b=1&x=235/" * 36,
        "unicode": "漢字 e\u0301 🌏\tمرحبا café words 🔬 " * 22,
    }[scenario]
    for cell in book["cells"]:
        cell["source"] = source
        if scenario == "unicode":
            cell["cell_type"] = "markdown"
            del cell["outputs"], cell["execution_count"]
    return book


def isolate(window, doc, group):
    """Measure first viewport read before the plugin has a chance to draw."""
    v = doc.view
    counts = {"panels": 0, "spacers": 0, "borders": 0, "indents": 0, "annotations": 0}
    for layer in doc.renderer.cells.values():
        for attr in ("panels", "spacers"):
            objects = getattr(layer, attr)
            if group not in ("all", attr):
                objects.update([])
            counts[attr] += len(objects.phantoms)
        for name, key in (("borders", layer.wrap), ("indents", layer.continuations)):
            if group in ("all", name):
                counts[name] += sum(map(len, layer.breaks.values()))
            else:
                v.erase_phantoms(key)
        if group in ("all", "annotations"):
            counts["annotations"] += len(layer.lines)
        else:
            v.erase_regions(layer.name)
    v.viewport_extent()
    costs, widths = [], []
    for i in range(1, 25):
        start = clock()
        window.set_layout(bench["split"](0.88 - 0.004 * (12 - abs(i - 12))))
        width = v.viewport_extent()[0]
        costs.append(1000 * (clock() - start))
        widths.append(width)
    return {
        "group": group,
        "counts": counts,
        "native_ms": bench["summary"](costs),
        "width": [min(widths), max(widths)],
    }


def cases(window, module, mode, scenarios, report):
    original = window.layout()
    if window.num_groups() != 1 or any(
        v.size() or v.file_name() for v in window.views()
    ):
        raise RuntimeError("Use a new empty window")
    for scenario in scenarios:
        groups = (
            "all",
            "none",
            "panels",
            "spacers",
            "annotations",
            "borders",
            "indents",
        )
        if mode == "columns":
            groups = (17, 12, 20)
        elif mode != "isolate":
            groups = ("all",)
        for group in groups:
            if window.num_groups() != 1 or any(
                v.size() or v.file_name() for v in window.views()
            ):
                raise RuntimeError("The test window is no longer empty")
            v = window.new_file()
            book = fixture(module, scenario)
            if mode == "check":
                book["cells"] = book["cells"][:1]
            doc = module.Notebook(v, book, None, None)
            try:
                if mode == "check":
                    doc.init()
                    v.run_command(module.COMMAND + "_mode", {"nav": False})
                    result = yield from check_geometry(window, doc)
                    report({"scenario": scenario, **result})
                    continue
                if mode == "sweep":
                    result = yield from bench["sweep"](window, doc, scenario, 60)
                    report(result)
                    yield 1
                    continue
                widen = mode == "deferred" and scenario == "edge"
                window.set_layout(bench["split"](0.5 if widen else 0.88))
                window.focus_view(v)
                doc.init()
                if mode == "columns":
                    v.settings().set("font_size", group)
                    yield 300
                    yield from bench["wait_for_layout"](doc)
                    result = yield from check_columns(window, doc)
                    report({"scenario": scenario, "font": group, "samples": result})
                    continue
                if scenario == "bike":
                    for key, cell in doc.model.cells.items():
                        if cell["cell_type"] == "markdown":
                            doc.preview_markdown(key)
                yield 450
                yield from bench["wait_for_layout"](doc)
                bench["check_view"](window, doc)
                if mode == "onset":
                    result = yield from onset(window, doc)
                elif mode == "snap":
                    result = yield from snap(window, doc)
                elif mode == "deferred":
                    result = yield from deferred(window, doc, widen=widen)
                elif mode == "isolate":
                    result = isolate(window, doc, group)
                else:
                    result = yield from trace(window, doc)
                report(dict(scenario=scenario, **result))
            finally:
                if v.is_valid() and not doc.revision:
                    doc.saved = doc.revision
                    v.close()
                if (
                    window.is_valid()
                    and window.num_groups() == 2
                    and not window.views_in_group(1)
                ):
                    window.set_layout(original)
            yield 50


def run(
    version="ZSublBookV2",
    *,
    mode="trace",
    scenarios=None,
    window=None,
    report=print,
    done=None,
):
    if mode not in (
        "isolate",
        "trace",
        "sweep",
        "check",
        "columns",
        "onset",
        "deferred",
        "snap",
    ):
        raise ValueError(mode)
    module = sys.modules[version + ".editor.document"]
    steps = cases(
        window or sublime.active_window(),
        module,
        mode,
        scenarios
        or {
            "isolate": ("wrap",),
            "columns": tuple(COLUMN_CASES),
            "onset": ("code", "prose", "python", "wrap"),
            "trace": SCENARIOS,
            "check": SCENARIOS[:-1],
            "sweep": (*SCENARIOS, "code", "tall"),
            "deferred": (*SCENARIOS, "code", "tall"),
            "snap": ("edge", "python", "unicode", "bike"),
        }[mode],
        report,
    )

    def advance():
        try:
            delay = next(steps)
        except StopIteration:
            if done:
                done()
            return
        sublime.set_timeout(advance, delay)

    advance()


def snap(window, doc):
    """Inspect the native layout synchronously, before yielding to the monitor."""
    view, renderer = doc.view, doc.renderer
    samples = 0
    for fraction in (0.44, 0.88):
        bench["check_view"](window, doc)
        visible = view.visible_region()
        points = [
            pt
            for layer in renderer.cells.values()
            for line in layer.lines
            if visible.intersects(line)
            for pt in range(line.begin(), line.end() + 1)
        ]
        before = [view.text_to_layout(pt) for pt in points]
        previous = renderer.layout
        window.set_layout(bench["split"](fraction))
        view.viewport_extent()
        if not points or before != [view.text_to_layout(pt) for pt in points]:
            raise RuntimeError("Text shifted before the resize callback")
        samples += len(points)
        yield 250
        yield from bench["wait_for_layout"](doc)
        if (
            renderer.layout == previous
            or renderer.layout != renderer.measure()
            or view.settings().get("wrap_width") != renderer.layout.held_columns
            or any(
                layer.geometry[0] != renderer.layout
                for layer in renderer.cells.values()
            )
        ):
            raise RuntimeError("Final wrap width or cell geometry is stale")
    return {"stable_positions": samples}


def deferred(window, doc, *, widen=False):
    """Count redraws during a drag separately from post-drag preview updates."""
    view, renderer = doc.view, doc.renderer
    if widen:
        key, head, _, _ = next(
            part
            for part in doc.model.parts
            if view.substr(view.line(part[2])) == "### Angle autolink"
        )
        doc.focus(key, scroll=False)
        doc.draw()
        view.set_viewport_position((0, view.text_to_layout(head)[1] - 75), False)
        yield 450
        yield from bench["wait_for_layout"](doc)
        fractions = (0.58, 0.66, 0.74, 0.83, 0.92, 0.99)
    else:
        # Narrow then widen, ending at a different size from the start.
        fractions = [0.88 - (i + 1) * 0.01 for i in range(30)]
        fractions.extend(0.58 + (i + 1) * 0.012 for i in range(30))
    draw = doc.draw
    frames = []
    releases = 0

    def observed():
        nonlocal releases
        if doc.motion.held is not None:
            releases += 1
        begin = clock()
        draw()
        frames.append((begin, clock()))

    def native_state():
        settings = view.settings()
        return (
            settings.get("wrap_width") == renderer.layout.held_columns,
            settings.get("wrap_width_style"),
            view.change_count(),
            list(view.sel()),
        )

    original = native_state()
    doc.draw = observed
    try:
        held = 0
        for i, fraction in enumerate(fractions):
            bench["check_view"](window, doc)
            # A short hold can end before the next 16 ms sample. Count
            # draws from the final size request as post-drag work.
            during = len(frames)
            start = clock()
            window.set_layout(bench["split"](fraction))
            view.viewport_extent()
            # A delayed second step used to let the first width commit.
            interval = 35 if widen and i == 0 else 16
            yield max(1, interval - round((clock() - start) * 1000))
            held += doc.motion.held is not None
        yield 350
        yield from bench["wait_for_layout"](doc)
        bench["check_view"](window, doc)
        if (
            not releases
            or len(frames) == during
            or doc.motion.held is not None
            or renderer.layout != renderer.measure()
            or renderer.viewport_height != int(view.viewport_extent()[1])
            or any(
                layer.geometry[0] != renderer.layout
                for layer in renderer.cells.values()
            )
            or native_state() != original
        ):
            raise RuntimeError("Deferred resize failed to restore the notebook")
        begin, end = frames[during]
        return {
            "held_samples": held,
            "holds_released": releases,
            "draws_during": during,
            "draws_after": len(frames) - during,
            "first_redraw_ms": round((end - start) * 1000, 2),
            "draw_ms": round((end - begin) * 1000, 2),
        }
    finally:
        doc.draw = draw


def onset(window, doc):
    """Isolate first responses, including the wait for the monitor."""
    view, renderer = doc.view, doc.renderer
    draw = doc.draw
    frames = []
    samples = []

    def observe():
        begin = clock()
        draw()
        width = int(view.viewport_extent()[0])
        frames.append((begin, clock(), width, renderer.layout))

    doc.draw = observe
    try:
        for i in range(20):
            # Vary the phase relative to the editor's timer. Let the previous
            # resize settle, then let the active interval expire every fifth time.
            yield (1250 if i % 5 == 4 else 225) + (37 * i) % 80
            yield from bench["wait_for_layout"](doc)
            bench["check_view"](window, doc)
            old_width = int(view.viewport_extent()[0])
            active = doc.motion.active_until > clock()
            frames.clear()
            start = clock()
            window.set_layout(bench["split"](0.877 if i % 2 == 0 else 0.88))
            width = int(view.viewport_extent()[0])
            ready = clock()
            if old_width == width:
                raise RuntimeError("Widen the test window to produce distinct widths")
            while not frames:
                if clock() - ready > 1 or not view.is_valid():
                    raise RuntimeError("Missing first resize response")
                yield 20
            begin, end, actual, layout = frames[0]
            if doc.invalid or actual != width or layout != renderer.measure():
                raise RuntimeError("First draw did not match the requested size")
            samples.append(
                {
                    "active": active,
                    "width": width,
                    "native_ms": 1000 * (ready - start),
                    "callback_ms": 1000 * (begin - ready),
                    "redraw_ms": 1000 * (end - begin),
                    "total_ms": 1000 * (end - start),
                }
            )
        yield from bench["wait_for_layout"](doc)
    finally:
        doc.draw = draw
    return {"samples": samples}


def trace(window, doc):
    """Record first visits, returns and new widths on an irregular reversal."""
    v = doc.view
    draw = doc.draw
    changes, frames = [], []
    seen = {int(v.viewport_extent()[0])}
    widths = [
        *range(1, 21),
        *range(19, -1, -1),
        *range(6, 121, 6),
        111,
        103,
        90,
        87,
        78,
        63,
        53,
        43,
        31,
        27,
        16,
        9,
        3,
        0,
    ]
    scale = 0.88 / (v.viewport_extent()[0] + 5)
    cache = getattr(doc.renderer, "wraps", None)
    add = v.add_phantom
    counts = {"borders": 0, "indents": 0, "exact": 0, "predicted": 0, "rejected": 0}
    if cache:
        propose, verify = cache.propose, cache.verify

        def tracked(layer, layout, revision):
            hit = (layer.name, layout) in cache.entries
            rows = propose(layer, layout, revision)
            if rows:
                counts["exact" if hit else "predicted"] += 1
            return rows

        def checked(*args):
            ok = verify(*args)
            counts["rejected"] += not ok
            return ok

        cache.propose, cache.verify = tracked, checked

    def added(key, *args, **kwargs):
        if key.endswith(".wrap"):
            counts["borders"] += 1
        elif key.endswith(".wrap.left"):
            counts["indents"] += 1
        return add(key, *args, **kwargs)

    def observed():
        start = clock()
        draw()
        end = clock()
        width = int(v.viewport_extent()[0])
        frames.append((start, end, clock(), width))

    doc.draw = observed
    v.add_phantom = added
    try:
        for delta in widths:
            bench["check_view"](window, doc)
            start = clock()
            window.set_layout(bench["split"](0.88 - delta * scale))
            width = int(v.viewport_extent()[0])
            ready = clock()
            changes.append((start, ready, width, width in seen))
            seen.add(width)
            yield max(1, 16 - round((ready - start) * 1000))
        yield from bench["wait_for_layout"](doc)
        settled = clock()
    finally:
        doc.draw = draw
        del v.add_phantom
        if cache:
            del cache.propose, cache.verify

    samples = []
    missed = duplicate = 0
    for i, (request, ready, width, repeat) in enumerate(changes):
        if i and changes[i - 1][2] == width:
            duplicate += 1
            continue
        stop = changes[i + 1][0] if i + 1 < len(changes) else settled
        frame = next(
            (f for f in frames if request <= f[0] < stop and f[3] == width), None
        )
        if frame is None:
            missed += 1
            continue
        draw_start, draw_end, flush = frame[:3]
        samples.append(
            {
                "width": width,
                "repeat": repeat,
                "native_ms": (ready - request) * 1000,
                "callback_ms": (draw_start - ready) * 1000,
                "draw_ms": (draw_end - draw_start) * 1000,
                "flush_ms": (flush - draw_end) * 1000,
                "total_ms": (flush - request) * 1000,
            }
        )
    return {
        "samples": samples,
        "missed": missed,
        "duplicate": duplicate,
        "counts": counts,
        "settle_ms": 1000 * (settled - changes[-1][0]),
    }


def check_columns(window, doc):
    """Capture both sides of each break on narrowing and reversal."""
    v, r = doc.view, doc.renderer
    key, _, start, end = doc.model.parts[0]
    samples = []
    for delta in (*range(1, 38), *range(39, 83, 2), *range(80, 1, -3)):
        bench["check_view"](window, doc)
        doc.motion.until = clock() + 5
        window.set_layout(bench["split"](0.88 - delta / 1032))
        width = v.viewport_extent()[0]
        doc.draw()
        if doc.invalid or r.layout != r.measure():
            raise RuntimeError("Unexpected layout during column check")
        pos = v.text_to_layout
        points = [
            (offset, gap, pos(start + offset), pos(start + offset + 1))
            for offset, gap in r.cells[key].breaks.get(0, ())
        ]
        if not points:
            raise RuntimeError("Narrow the window until the fixture wraps")
        samples.append((width, pos(start), pos(end), points))
        if len(samples) % 6 == 0:
            yield 1
    return samples


def check_geometry(window, doc):
    """Compare a width reversal against a cold rebuild, including hit tests."""
    native = runpy.run_path(str(Path(__file__).with_name("native_validation.py")))
    view = doc.view

    def sample():
        hits = []
        for layer in doc.renderer.cells.values():
            for i, breaks in layer.breaks.items():
                for offset, _ in breaks:
                    point = layer.lines[i].a + offset
                    for p in (point - 1, point, point + 1):
                        x, y = view.text_to_layout(p)
                        hits.append((p, view.layout_to_text((x + 1, y + 3))))
        # A redraw can change the dictionary of anchors in place.
        return json.dumps(
            [
                native["snapshot"](doc),
                sorted(hits),
                [s.to_tuple() for s in view.sel()],
                view.substr(sublime.Region(0, view.size())),
            ],
            sort_keys=True,
        )

    steps = (1, 3, 6, 9, 13, 22, 45, 49, 68, 108, 68, 45, 22, 13, 9, 6, 3, 1)
    samples = []
    differences = []
    for font in (12, 17, 24):
        view.settings().set("font_size", font)
        window.set_layout(bench["split"](0.88))
        yield 380
        yield from bench["wait_for_layout"](doc)
        fresh = {}
        for rebuild, widths in ((False, steps), (True, sorted(set(steps)))):
            for i, delta in enumerate(widths):
                bench["check_view"](window, doc)
                doc.motion.until = clock() + 5
                window.set_layout(bench["split"](0.88 - delta / 1032))
                view.viewport_extent()
                if rebuild:
                    doc.rebuild()
                    fresh[delta] = sample()
                else:
                    doc.draw()
                    samples.append(sample())
                if rebuild or i % 4 == 0:
                    yield 1
        for i, (delta, state) in enumerate(zip(steps, samples[-len(steps) :])):
            if state != fresh[delta]:
                differences.append((font, i))
    return {"samples": samples, "cold_differences": differences}


def watch(doc):
    """Observe a live window drag. Call the returned function to detach.

    The first sample starts at the monitor's viewport query. OS events and
    compositor presentation aren't exposed by Sublime's Python API.
    """
    view = doc.view
    draw, extent = doc.draw, view.viewport_extent
    previous = extent()
    pending = None
    frames = []

    def read():
        nonlocal previous, pending
        start = clock()
        size = extent()
        if size != previous:
            pending = (start, clock(), size)
            previous = size
        return size

    def observed():
        nonlocal pending
        change, pending = pending, None
        start = clock()
        draw()
        returned = clock()
        if change:
            before, ready, size = change
            actual = extent()
            frames.append(
                {
                    "time": before,
                    "requested": size,
                    "actual": actual,
                    "native_ms": 1000 * (ready - before),
                    "callback_ms": 1000 * (start - ready),
                    "draw_ms": 1000 * (returned - start),
                    "flush_ms": 1000 * (clock() - returned),
                }
            )

    def stop():
        if doc.draw is observed:
            doc.draw = draw
        if view.viewport_extent is read:
            del view.viewport_extent
        return frames

    doc.draw, view.viewport_extent = observed, read
    return stop
