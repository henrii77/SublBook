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
    doc.last_caret = pos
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


def wrapped_target(view, before, point, forward):
    # At a continuation spacer Sublime assigns the boundary caret to the
    # preceding row. j can stay on that row and k can skip a row entirely.
    position = view.text_to_layout
    target_y = position(before)[1] + (1 if forward else -1) * view.line_height()
    if (
        position(point)[1] < target_y
        and position(point + 1)[1] == target_y
        and view.substr(point) != "\n"
    ):
        return point + 1
    return point


def constrain_motion(doc, key, previous=None, *, forward=None):
    """Clip both ends, even when a motion replaces the original anchor."""
    parts = doc.model.parts
    if key not in parts.indices:
        return
    sel = doc.view.sel()
    corrected = []
    original = list(sel)
    vertical = previous is not None and len(previous) == len(original)
    for i, r in enumerate(original):
        a, b = doc.model.clamp_selection(r.a, r.b, cell=key)
        if (a, b) == (r.a, r.b):
            if vertical and forward is not None and b < parts[parts.indices[key]][3]:
                target = wrapped_target(doc.view, previous[i].b, b, forward)
                if target != b:
                    r = R(target if r.empty() else a, target, r.xpos)
            corrected.append(r)
        elif vertical:
            # j/k against a cell edge should leave the column unchanged.
            corrected.append(previous[i])
        else:
            corrected.append(R(a, b, r.xpos))
    if corrected != original:
        sel.clear()
        sel.add_all(corrected)


def goto_cell_line(doc, key, repeat=1, explicit_repeat=False, extend=False, ending="eof"):
    """Resolve Vintage gg/G within the cell without visiting the buffer edges."""
    view = doc.view
    parts = doc.model.parts
    _, _, start, end = parts[parts.indices[key]]
    if explicit_repeat:
        first = view.rowcol(start)[0]
        last = view.rowcol(end)[0]
        target = view.text_point(min(last, first + max(0, int(repeat) - 1)), 0)
    else:
        target = start if ending == "bof" else end
    sel = view.sel()
    regions = [R(r.a, target) if extend else R(target) for r in sel]
    sel.clear()
    sel.add_all(regions)
