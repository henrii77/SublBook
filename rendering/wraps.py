"""Verified, view-local measurements for width-only changes.

A width is meaningful only within one text and style revision. Never cache
phantom IDs or absolute buffer points. Both can move independently of a cell.
"""

from collections import OrderedDict
from math import ceil
from typing import NamedTuple

from .layout import INLINE, wrap_position

MAX_ENTRIES = 96
MAX_BREAKS = 4096
MAX_LINES = 96


class Row(NamedTuple):
    origin: float
    end: float
    breaks: tuple
    first: tuple
    interval: tuple | None


def measure(layer, layout, expected=None):
    """Read both sides of every seam, including the last native endpoint."""
    position = layer.view.text_to_layout
    rows = []
    for i, line in enumerate(layer.lines):
        splits = tuple(layer.breaks.get(i, ()))
        origin, y = position(line.a)
        end, bottom = position(line.b)
        if (
            bottom != y + layout.height * len(splits)
            or end > layout.right - layout.padding
        ):
            return
        first = []
        for offset, gap in splits:
            if gap is None or position(line.a + offset) != (layout.right - gap, y):
                return
            y += layout.height
            x, actual = position(line.a + offset + 1)
            if actual != y:
                return
            first.append(x)
        row = Row(origin, end, splits, tuple(first), layer.wrap_ranges.get(i))
        if expected is not None and row != expected[i]:
            return
        rows.append(row)
    return tuple(rows)


def same_columns(row, text, old, layout):
    """Check both native wrapping and the inner text limit for ASCII code."""
    origin, em = row.origin, old.em

    def columns(px):
        return int((px - origin + 0.499) / em)

    if columns(old.total + INLINE) != columns(layout.total + INLINE) or columns(
        old.right - old.padding
    ) != columns(layout.right - layout.padding):
        return False
    start = 0
    for offset, gap in row.breaks:
        x = old.right - gap
        if x > layout.right - layout.padding or x != round(
            origin + (offset - start) * em
        ):
            return False
        start = offset
    return row.end == round(origin + (len(text) - start) * em)


def predict(row, text, old, layout):
    """Only extrapolate a measured, monospaced row with unambiguous breaks."""
    if (
        not row.breaks
        or not text.isascii()
        or not text.isprintable()
        or row.origin != int(row.origin)
    ):
        return
    origin, em = row.origin, layout.em
    limit = layout.right - layout.padding
    columns = int((limit - origin + 0.499) / em)
    if columns < 32 or columns >= len(text):
        return
    if any(abs(x - origin - em) > 1 for x in row.first):
        return

    if row.interval or row.end > limit:
        return
    if text.replace(" ", "").isalpha():
        # For plain words we can check the complete sequence of word breaks.
        if any(len(word) > 31 for word in text.split()):
            return
        start = 0
        for offset, gap in row.breaks:
            stop = start + columns
            if (
                stop >= len(text)
                or wrap_position(text[stop - 32 : stop], stop) != offset
            ):
                return
            x = old.right - gap
            if (
                text[offset - 1] != " "
                or x > limit
                or abs(x - origin - (offset - start) * em) > 1
            ):
                return
            start = offset
        if start + columns < len(text):
            return
    else:
        # Sublime can break code at punctuation before SublBook searches
        # for a space at the padded edge. Keep the *measured* boundaries
        # only while both widths admit the same number of whole glyphs.
        if layout.fold or not same_columns(row, text, old, layout):
            return
    splits = tuple((off, gap + layout.right - old.right) for off, gap in row.breaks)
    return row._replace(breaks=splits)


class WrapCache:
    """Limit both the number of widths and the total retained work per view."""

    def __init__(self):
        self.context = None
        self.entries = OrderedDict()
        self.size = 0

    @staticmethod
    def inputs(view):
        settings = view.settings()
        return (
            settings.get("font_size"),
            settings.get("font_options"),
            settings.get("word_wrap"),
            settings.get("wrap_width"),
            settings.get("indent_subsequent_lines"),
            view.folded_regions(),
        )

    def matches(self, view):
        return self.context == self.inputs(view)

    def clear(self):
        self.context = None
        self.entries.clear()
        self.size = 0

    def discard(self, key):
        old = self.entries.pop(key, None)
        if old:
            self.size -= old[1]

    def put(self, key, rows):
        cost = sum(1 + len(row.breaks) for row in rows)
        self.discard(key)
        if cost > MAX_BREAKS:
            return
        while len(self.entries) >= MAX_ENTRIES or self.size + cost > MAX_BREAKS:
            self.discard(next(iter(self.entries)))
        self.entries[key] = (rows, cost)
        self.size += cost

    def remember(self, layer, layout):
        if (
            not layer.breaks
            # The existing measured token and single-word intervals are
            # cheaper than replay. Let them keep their live anchors.
            or len(layer.wrap_ranges) == len(layer.breaks)
            or not any(len(splits) > 1 for splits in layer.breaks.values())
            or not layer.lines
            or len(layer.lines) > MAX_LINES
            or len(layer.mounted) != len(layer.lines)
            # The inline insets and a caret must fit within the margin.
            # Otherwise a shrinking viewport can put a phantom on its
            # own row before Sublime delivers the next width change.
            or layout.margin < 2 * INLINE + ceil(layout.em)
            or not layer.guide
            or any(
                len(layer.wrap_ids.get(i, ())) != 2 * len(s)
                for i, s in layer.breaks.items()
            )
            or sum(map(len, layer.breaks.values())) > MAX_BREAKS
        ):
            return
        rows = measure(layer, layout)
        if rows:
            if not self.entries:
                self.context = self.inputs(layer.view)
            self.put((layer.name, layout), rows)

    def propose(self, layer, layout, revision):
        if (
            not layer.breaks
            or len(layer.wrap_ranges) == len(layer.breaks)
            or not layer.geometry
            or not layer.line_state
            or layer.line_state[4] != revision
            or not layout.fits_guide(layer.guide)
            or layer.previous_source
        ):
            return
        old = layer.geometry[0]
        if old.metrics != layout.metrics or old == layout:
            return
        key = (layer.name, layout)
        hit = self.entries.get(key)
        if hit and len(hit[0]) == len(layer.lines):
            # A single-word interval can retain an earlier valid split on a
            # widening drag. Follow main's live anchor, not a different one
            # measured at the same width while narrowing.
            limit = layout.right - layout.padding
            for i, (x, stop) in layer.wrap_ranges.items():
                if x <= limit < stop and hit[0][i].breaks != tuple(
                    (off, layout.right - x) for off, _ in layer.breaks[i]
                ):
                    return
            self.entries.move_to_end(key)
            return hit[0]
        last = self.entries.get((layer.name, old))
        if last and len(last[0]) == len(layer.lines) == 1:
            row = predict(last[0][0], layer.line_state[2], old, layout)
            if row:
                return (row,)

    def verify(self, layer, layout, rows):
        key = (layer.name, layout)
        if measure(layer, layout, rows) is None:
            self.discard(key)
            layer.view.erase_phantoms(layer.wrap)
            layer.clear_continuations()
            layer.breaks.clear()
            return False
        self.put(key, rows)
        layer.geometry = (layout, *layer.geometry[1:])
        layer.max_x = max((row.end for row in rows if not row.breaks), default=0)
        return True
