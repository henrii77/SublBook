"""One movement policy per notebook, shared by native and Vintage commands."""

import sublime

from . import selection

R = sublime.Region


class VisualRows:
    """Resolve display positions against Sublime's current font, wraps and phantoms."""

    def __init__(self, view):
        self.view = view
        self.height = view.line_height()

    def move(self, region, start, end, delta, extend):
        view = self.view
        x, y = view.text_to_layout(region.b)
        preferred = region.xpos if region.xpos >= 0 else x
        edge = end if delta > 0 else start
        edge_y = view.text_to_layout(edge)[1]
        target_y = y + delta * self.height
        if (delta > 0 and target_y > edge_y) or (delta < 0 and target_y < edge_y):
            if y == edge_y:
                return region if extend or region.empty() else R(region.b, region.b, preferred)
            target_y = edge_y
        point = view.layout_to_text((preferred, target_y + self.height / 2))
        point = max(start, min(point, end))
        # Both sides of a wrap share one buffer offset. The inline inset
        # places its caret on the previous row, even when hit from below.
        if (
            point < end
            and view.text_to_layout(point)[1] < target_y
            and view.text_to_layout(point + 1)[1] == target_y
            and view.substr(point) != "\n"
        ):
            point += 1
        return R(region.a if extend else point, point, preferred)


class Movement:
    def __init__(self, doc):
        self.doc = doc
        self.view = doc.view
        self.origins = ()
        self.viewport = None
        self.last_caret = None

    def begin(self, keep_viewport=False):
        # Vintage actions can replace both endpoints before running a motion.
        self.origins = tuple(self.doc.model.at(r.a) for r in self.view.sel())
        self.viewport = self.view.viewport_position() if keep_viewport else None

    def finish(self):
        self.origins = ()
        if self.viewport is not None:
            self.view.set_viewport_position(self.viewport, False)
            self.viewport = None

    def replace(self, regions):
        sel = self.view.sel()
        sel.clear()
        sel.add_all(regions)

    def cells(self, regions):
        model = self.doc.model
        for i, region in enumerate(regions):
            key = self.origins[i] if len(self.origins) == len(regions) else None
            if key not in model.parts.indices:
                key = model.at(region.a)
            yield region, model.parts[model.parts.indices[key]]

    def vertical(self, delta, extend=False, reveal=False):
        rows = VisualRows(self.view)
        targets = [
            rows.move(r, start, end, delta, extend)
            for r, (_, _, start, end) in self.cells(list(self.view.sel()))
        ]
        self.replace(targets)
        if reveal:
            self.view.show(self.view.sel(), show_surrounds=False)

    def motion(self, inner, args):
        if inner == "move" and args.get("by") == "lines":
            self.vertical(1 if args.get("forward") else -1, args.get("extend", False))
        elif inner == "vi_goto_line":
            self.replace(
                [
                    selection.line_target(self.view, r, start, end, **args)
                    for r, (_, _, start, end) in self.cells(list(self.view.sel()))
                ]
            )
        else:
            self.view.run_command(inner, args)
            self.constrain()

    def constrain(self):
        regions = list(self.view.sel())
        corrected = []
        for r, (key, _, _, _) in self.cells(regions):
            a, b = self.doc.model.clamp_selection(r.a, r.b, cell=key)
            corrected.append(r if (a, b) == (r.a, r.b) else R(a, b, r.xpos))
        if corrected != regions:
            self.replace(corrected)

    def selection_changed(self):
        doc, view = self.doc, self.view
        sel = view.sel()
        if doc.invalid or not sel:
            return
        if self.origins or len(sel) > 1 or view.has_non_empty_selection_region():
            self.constrain()
        if len(sel) == 1 and sel[0].empty():
            point = sel[0].b
            previous = self.last_caret if self.last_caret is not None else point
            self.last_caret = point
            parts = doc.model.parts
            index = doc.model.locate(point)
            key, _, start, end = parts[index]
            if key in doc.markdown_previews and view.is_read_only():
                if point != end + 1:
                    doc.focus(key, scroll=False)
                    doc.schedule()
            elif not start <= point <= end:
                # Mouse and unbound native commands may land in cell padding.
                if point < start:
                    target = parts[index - 1][3] if previous >= start and index else start
                else:
                    target = (
                        parts[index + 1][2] if previous <= end and index + 1 < len(parts) else end
                    )
                self.last_caret = target
                self.replace([R(target)])
                doc.schedule()
                return
        if doc.current() != doc.active_cell:
            doc.schedule()
