"""Keep a native notebook at its last painted width during a resize."""

from bisect import bisect_left, bisect_right
from math import ceil

import sublime

from .frames import WINDOW_THRESHOLD
from .layout import INLINE

EDGES = "subl_book.resize_edges"


class WrapWidth:
    """Keep automatic wrapping aligned with the last painted cell frame."""

    def __init__(self, view):
        self.view = view
        self.columns = None
        self.saved = None

    def update(self, layout, enabled):
        settings = self.view.settings()
        width = settings.get("wrap_width")
        if (
            not enabled
            or not settings.get("word_wrap")
            or (self.saved is not None and width != self.columns)
        ):
            self.restore()
            return
        if self.saved is None:
            if width:  # Respect an explicit user wrap column.
                return
            self.saved = (width, settings.get("wrap_width_style"))
        if settings.get("wrap_width_style") != "constant":
            settings.set("wrap_width_style", "constant")
        columns = layout.held_columns
        if self.columns != columns:
            self.columns = columns
            settings.set("wrap_width", self.columns)

    def restore(self):
        if self.saved is None:
            return
        settings = self.view.settings()
        for name, current, original in (
            ("wrap_width", self.columns, self.saved[0]),
            ("wrap_width_style", "constant", self.saved[1]),
        ):
            if settings.get(name) == current and original != current:
                if original is None:
                    settings.erase(name)
                else:
                    settings.set(name, original)
        self.columns = self.saved = None


class HeldFrame:
    def __init__(self, renderer):
        self.view = renderer.view
        self.layout = renderer.layout
        # Both native rewrapping and remounting a window of cells can
        # block the next step of a window animation.
        windowed = len(renderer.doc.model.parts) > WINDOW_THRESHOLD
        self.wait_for_animation = windowed or any(
            layer.breaks for layer in renderer.cells.values()
        )
        self.annotations = []
        try:
            self.pin_edges(renderer)
        except Exception:
            self.restore()
            raise

    def pin_edges(self, renderer):
        # Annotations follow the viewport even with a fixed wrap column.
        # Temporarily anchor each visible end stroke to its source line.
        view = self.view
        region = renderer.prefetched_rows(view.visible_region())
        revision = view.change_count()
        carets = (
            {selection.b for selection in view.sel()}
            if not view.is_read_only()
            else set()
        )
        room = self.layout.margin >= INLINE + ceil(self.layout.em)
        edges = []
        for layer in renderer.cells.values():
            if not layer.lines or not isinstance(layer.annotation_state, tuple):
                continue
            # Edits above an unchanged cell can shift its native anchors.
            lines = layer.lines
            if layer.line_state[4] != revision:
                lines = view.get_regions(layer.name)
            first = bisect_left(lines, region.begin(), key=lambda line: line.b)
            last = bisect_right(lines, region.end(), key=lambda line: line.a)
            if first == last:
                continue
            self.annotations.append((layer, lines, layer.annotation_state[1:]))
            if not room or not self.layout.border:
                continue
            stroke = layer.annotation_state[1]
            for line in lines[first:last]:
                # A second phantom on an empty line puts its caret after
                # the border. Keep the native insertion point in place.
                if line.b in carets and view.line(line.b).empty():
                    continue
                x, _ = view.text_to_layout(line.b)
                gap = round(self.layout.right - x)
                if gap >= 0:
                    edges.append((line.b, gap, stroke))

        # Complete all measurements before any decoration invalidates layout.
        for layer, _, _ in self.annotations:
            view.erase_regions(layer.name)
        for point, gap, stroke in edges:
            body = f'<body style="padding-left:{gap}px">{stroke}</body>'
            view.add_phantom(EDGES, sublime.Region(point), body, sublime.LAYOUT_INLINE)

    def restore(self):
        view = self.view
        if self.annotations:
            view.erase_phantoms(EDGES)
            for layer, lines, style in self.annotations:
                layer.annotate(self.layout, lines, *style)
