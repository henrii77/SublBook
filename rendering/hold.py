"""Keep a native notebook at its last painted width during a resize."""

from bisect import bisect_left, bisect_right
from math import ceil

import sublime

from .layout import HELD_BLEED, INLINE

EDGES = "subl_book.resize_edges"


class HeldFrame:
    def __init__(self, renderer):
        self.view = renderer.view
        self.layout = renderer.layout
        self.saved = {}
        self.annotations = []
        try:
            settings = self.view.settings()
            if settings.get("word_wrap") and not settings.get("wrap_width"):
                self.override("wrap_width_style", "constant")
                self.override("wrap_width", self.layout.held_columns)
            if renderer.doc.scheme_files and self.layout.margin:
                self.override("rulers", self.layout.canvas_ruler(HELD_BLEED))
            self.pin_edges(renderer)
        except Exception:
            self.restore()
            raise

    def override(self, name, value):
        settings = self.view.settings()
        old = settings.get(name)
        if old != value:
            self.saved[name] = old
            settings.set(name, value)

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
        settings = view.settings()
        for name, value in self.saved.items():
            if value is None:
                settings.erase(name)
            else:
                settings.set(name, value)
