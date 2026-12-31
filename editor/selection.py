"""Cell navigation and visible viewport positioning."""

import sublime

R = sublime.Region


def focus(doc, k, scroll=True):
    # show() unfolds a region when asked to reveal a point inside it.
    # The end boundary still belongs to this cell and keeps its preview folded.
    _, _, start, end = doc.model.parts[doc.model.parts.indices[k]]
    pos = end + 1 if k in doc.markdown_previews else start
    doc.view.sel().clear()
    doc.view.sel().add(R(pos))
    doc.movement.last_caret = pos
    if not scroll:
        return
    if hasattr(doc, "active_cell") and doc.active_cell != k:
        doc.schedule()
    doc.view.show(pos, keep_to_left=True)
    if doc.view.settings().get("subl_book_command"):
        doc.align_pending = True
        doc.align_cell()


def align_cell(doc):
    v = doc.view
    if not v.is_valid() or not v.sel():
        return
    key = doc.current()
    _, head, _, end = doc.model.parts[doc.model.parts.indices[key]]
    top = v.text_to_layout(head)[1]
    bottom = v.text_to_layout(end + 1)[1] + v.line_height()
    height = v.viewport_extent()[1]
    y = v.viewport_position()[1]
    if top < y or bottom > y + height:
        y = top if bottom - top > height else max(0, min(top, bottom - height) if top >= y else top)
    v.set_viewport_position((0, y), False)


def current(doc):
    return doc.model.at(doc.view.sel()[0].b if doc.view.sel() else 0)


def line_target(
    view, region, start, end, repeat=1, explicit_repeat=False, extend=False, ending="eof"
):
    """Resolve gg/G and counted jumps in the originating cell."""
    if explicit_repeat:
        first = view.rowcol(start)[0]
        last = view.rowcol(end)[0]
        target = view.text_point(min(last, first + max(0, int(repeat) - 1)), 0)
    else:
        target = start if ending == "bof" else end
    return R(region.a, target) if extend else R(target)


def editable(model, regions, direction=0):
    """Validate every replacement before changing text or a Vintage register."""
    for region in regions:
        a, b = region.begin(), region.end()
        if a == b:
            a += min(0, direction)
            b += max(0, direction)
        if not model.contains(a, b):
            return False
    return True


def copy_source(doc):
    chunks = [
        doc.view.substr(R(max(r.begin(), start), min(r.end(), end)))
        for r in doc.view.sel()
        for _, _, start, end in doc.model.parts
        if r.begin() <= end and start <= r.end()
    ]
    sublime.set_clipboard("\n\n".join(chunks))


def cut_lines(doc):
    """Return safe cut ranges, [] to block, or None for ordinary native cut."""
    ranges = []
    clipped = False
    for region in doc.view.sel():
        point = region.b
        _, _, start, end = doc.model.parts[doc.model.locate(point)]
        line = doc.view.full_line(point)
        left, right = max(start, line.begin()), min(end, line.end())
        if line.end() > end:
            clipped = True
            if left > start:
                left -= 1  # Remove the preceding source newline on the final row.
        if left >= right:
            return []
        ranges.append(R(left, right))
    return ranges if clipped else None
