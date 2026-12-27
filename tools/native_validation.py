"""Compare two renderers in the same empty Sublime window.

Use runpy.run_path on this script and call run("ZSublBookV2") once per
build. Pass a fresh list as samples to keep individual snapshots for comparison.
The editor can disable assert statements, so all checks are explicit.
"""

import hashlib
import json
import runpy
import sys
from pathlib import Path
from time import monotonic, perf_counter

import sublime

bench = runpy.run_path(str(Path(__file__).with_name("resize_benchmark.py")))


def snapshot(doc):
    """Capture actual editor positions, independent of phantom ids and cell keys."""
    v, r = doc.view, doc.renderer
    visible = v.visible_region()
    cells = []
    if doc.invalid:
        raise RuntimeError(doc.invalid)
    for number, (key, head, _, end) in enumerate(doc.model.parts):
        layer = r.cells.get(key)
        if not layer:
            continue
        points = [head, head + 1, end + 1]
        for row, line in enumerate(layer.lines):
            if line.b < visible.a or line.a > visible.b:
                continue
            points.extend([line.a, line.b])
            for offset, _ in layer.breaks.get(row, ()):
                points.extend([line.a + offset, line.a + offset + 1])
        cells.append(
            (
                number,
                [(p, v.text_to_layout(p)) for p in points],
                layer.breaks,
                layer.extra,
            )
        )
    return (
        r.layout.width,
        r.layout.height,
        v.viewport_extent(),
        v.layout_extent(),
        v.viewport_position(),
        cells,
    )


def fixture(module, scenario):
    name = "wrap" if scenario in ("mixed", "edit", "typing") else scenario
    book = bench["fixture"](module, name)
    cells = book["cells"]
    if scenario == "mixed":
        cells[0]["source"] = (
            "print('Hello 🌏')\t" * 9
            + "\n"
            + ("Some very long text that has a number of regular words in it 123 " * 3)
        )
        cells[1]["source"] = (
            "x = 12\n"
            + "z" * 500
            + "\n"
            + "y" * 201
            + "\n"
            + "variable = 'The quick red-panda jumps unexpectedly over the sleepy rabbit 🐇'"
            + " very " * 14
        )
    elif scenario == "edit":
        del cells[1:]
        cells[0]["source"] = "short = 0\n" + "a" * 680 + "\n" + "b" * 731 + "\nlast"
    elif scenario == "typing":
        del cells[1:]
        cells[0]["source"] = "short = 0\n" + "\n".join(
            chr(97 + i) * 360 for i in range(8)
        )
    return book


def exercise_geometry(window, doc, scenario, record, report):
    v, r = doc.view, doc.renderer
    if scenario == "bike":
        for key, cell in doc.model.cells.items():
            if cell["cell_type"] == "markdown":
                doc.preview_markdown(key)
    for font in (12, 17, 24):
        v.settings().set("font_size", font)
        window.set_layout(bench["split"](0.88))
        yield 600
        yield from bench["wait_for_layout"](doc)

        def spacers():
            return sum(len(layer.spacers.phantoms) for layer in r.cells.values())

        resting = spacers()
        moving = []
        for step in range(61):
            bench["check_view"](window, doc)
            doc.motion.until = monotonic() + 1
            window.set_layout(bench["split"](0.88 - 0.004 * (30 - abs(step - 30))))
            v.viewport_extent()
            doc.draw()
            record(snapshot(doc))
            moving.append(spacers())
            if step % 10 == 0:
                yield 1
        doc.motion.until = 0
        doc.draw()
        yield 230
        yield from bench["wait_for_layout"](doc)
        record(snapshot(doc))
        if scenario == "tall":
            report(
                {"font": font, "idle_spacers": resting, "moving_spacers": max(moving)}
            )
            for row in (3, 24, 42, 215, 300, 365, 386, 397, 399, 401, 511, 755, 0):
                bench["check_view"](window, doc)
                start = doc.model.parts[row // 401][2]
                point = v.text_point(v.rowcol(start)[0] + row % 401, 0)
                v.set_viewport_position((0, v.text_to_layout(point)[1]), False)
                yield 90
                record(snapshot(doc))


def exercise_edits(doc, record, report):
    # All edits happen together without yielding the main thread.
    v = doc.view
    key, _, start, _ = doc.model.parts[0]
    layer = doc.renderer.cells[key]
    ids = {i: anchors[:] for i, anchors in getattr(layer, "wrap_ids", {}).items()}
    v.sel().clear()
    v.sel().add(sublime.Region(start + 2))
    v.run_command("insert", {"characters": "xyz\n"})
    doc.draw()
    if ids:
        kept = sum(layer.wrap_ids.get(i + 1) == anchors for i, anchors in ids.items())
        report({"wrapped_lines": len(ids), "retained_after_edit": kept})
    record(snapshot(doc))
    v.sel().clear()
    v.sel().add(sublime.Region(start + 4))
    v.sel().add(sublime.Region(start + 690))
    for name in ("insert", "undo", "redo", "undo", "undo", "redo", "redo"):
        v.run_command(name, {"characters": "α🌏"} if name == "insert" else {})
        doc.draw()
        key, _, start, end = doc.model.parts[0]
        source = v.substr(sublime.Region(start, end))
        if doc.invalid or doc.model.cells[key]["source"] != source or not doc.sync():
            raise RuntimeError(f"Source diverged after {name}")
        record(snapshot(doc))
        record(([region.to_tuple() for region in v.sel()], source))


def time_edits(doc, report):
    """Measure one short editable line above eight untouched wrapped lines."""
    v = doc.view
    key, _, start, _ = doc.model.parts[0]
    source = doc.model.cells[key]["source"]
    v.sel().clear()
    v.sel().add(sublime.Region(start))
    doc.draw()
    v.viewport_extent()
    layer = doc.renderer.cells[key]
    if len(layer.breaks) != 8:
        raise RuntimeError("Use a width where each of the eight long lines wraps")
    ids = {i: anchors[:] for i, anchors in getattr(layer, "wrap_ids", {}).items()}
    times = []
    for _ in range(26):
        t = perf_counter()
        v.run_command("insert", {"characters": "x"})
        doc.draw()
        v.viewport_extent()
        times.append((perf_counter() - t) * 1000)
    if (
        doc.invalid
        or doc.model.cells[key]["source"] != "x" * 26 + source
        or not doc.sync()
    ):
        raise RuntimeError("Wrapped edit diverged from the notebook model")
    kept = sum(layer.wrap_ids.get(i) == anchors for i, anchors in ids.items())
    report(
        {
            "insert_draw_ms": bench["summary"](times[1:]),
            "tracked": len(ids),
            "retained": kept,
            "viewport": v.viewport_extent(),
        }
    )


def run(
    version="ZSublBookV2",
    *,
    window=None,
    report=print,
    done=None,
    typing=False,
    samples=None,
):
    """Run in a fresh, empty, one-pane window. Leave the scratch tabs alone."""
    window = window or sublime.active_window()
    module = sys.modules[version + ".editor.document"]
    initial = window.layout()
    digest = hashlib.sha256()
    count = 0

    def record(data):
        nonlocal count
        count += 1
        encoded = json.dumps(data, sort_keys=True)
        digest.update(encoded.encode())
        if samples is not None:
            samples.append(encoded)

    def trials():
        scenarios = ("typing",) if typing else ("wrap", "mixed", "tall", "bike", "edit")
        for name in scenarios:
            if window.num_groups() != 1 or any(
                v.size() or v.file_name() for v in window.views()
            ):
                raise RuntimeError("Use an empty test window")
            if not window.views():
                window.new_file().set_scratch(True)
            v = window.new_file()
            doc = module.Notebook(v, fixture(module, name), None, None)
            try:
                doc.init()
                if name in ("edit", "typing"):
                    v.run_command(module.COMMAND + "_mode", {"nav": False})
                    yield 400 if typing else 330
                    yield from bench["wait_for_layout"](doc)
                    if doc.revision or window.active_view() != v or v.is_read_only():
                        raise RuntimeError(
                            "Expected an untouched editable scratch view"
                        )
                    try:
                        if typing:
                            time_edits(doc, report)
                        else:
                            exercise_edits(doc, record, report)
                    finally:
                        doc.saved = doc.revision
                else:
                    yield from exercise_geometry(window, doc, name, record, report)
            finally:
                if v.is_valid() and (doc.revision == 0 or doc.revision == doc.saved):
                    doc.saved = doc.revision
                    v.close()
                if (
                    window.is_valid()
                    and window.num_groups() == 2
                    and not window.views_in_group(1)
                ):
                    window.set_layout(initial)
        if typing:
            return
        report(
            {
                "records": count,
                "geometry": digest.hexdigest(),
                "build": sublime.version(),
            }
        )

    steps = trials()

    def advance():
        try:
            delay = next(steps)
        except StopIteration:
            if done:
                done()
            return
        sublime.set_timeout(advance, delay)

    advance()
