"""Sublime drawing operations scoped to a single cell."""

from bisect import bisect_left, bisect_right

import sublime

from .images import solid_image
from .layout import INLINE, wrap_position

R = sublime.Region


def rect(width, height, color):
    return solid_image(width, height, color) if width > 0 else ""


class Decorations:
    def __init__(self, view, key, navigate=None):
        self.view = view
        self.name = "subl_book.paint." + key
        self.panels = sublime.PhantomSet(view, self.name)
        self.navigate = navigate
        self.spacers = sublime.PhantomSet(view, self.name + ".lines")
        self.line_state = self.annotation_state = None
        self.lines = []
        self.mounted = range(0)
        self.unwrapped = None
        self.max_x = 0
        self.wrap = self.name + ".wrap"
        self.continuations = self.wrap + ".left"
        # Row -> [last caret x, first width that may change the break).
        self.wrap_ranges = {}
        self.base = []
        self.geometry = None
        self.breaks = {}
        self.extra = 0

    def source_lines(self, start, end, source, spacer, revision):
        # Inline spacers follow native edits. Query their anchors only when the
        # underlying lines or their styling might have changed.
        state = (start, end, source, spacer, revision)
        if self.line_state != state:
            self.line_state = state
            self.lines = self.view.lines(R(start, end + 1)) if spacer else []
            self.mount(range(len(self.lines)))
            self.annotation_state = self.unwrapped = None
            self.wrap_ranges.clear()
        return self.lines

    def mount(self, rows):
        self.mounted = rows
        spacer = self.line_state[3]
        self.spacers.update(
            [
                sublime.Phantom(R(self.lines[i].a), spacer, sublime.LAYOUT_INLINE)
                for i in rows
            ]
        )

    def fit_spacers(self, layout, region, moving):
        # Sublime relays out every inline phantom on a width change. Only
        # remove spacers where the measured text still fits on one row.
        if len(self.lines) < 128:
            return
        rows = range(len(self.lines))
        if (
            moving
            and self.unwrapped is not None
            and self.unwrapped <= layout.right - layout.padding
            and self.geometry[0].metrics == layout.metrics
        ):
            start = bisect_left(self.lines, region.begin(), key=lambda r: r.b)
            end = bisect_right(self.lines, region.end(), key=lambda r: r.a)
            rows = range(max(0, start - 32), min(len(self.lines), end + 32))
        if rows != self.mounted:
            self.mount(rows)

    def follows_width(self, layout):
        if not self.lines or self.unwrapped is None or layout.guide is None:
            return False
        previous = self.geometry[0]
        if (
            self.unwrapped > layout.right - layout.padding
            or previous.metrics != layout.metrics
            or previous.guide != layout.guide
        ):
            return False
        self.geometry = (layout, *self.geometry[1:])
        return True

    def clear_continuations(self):
        self.view.erase_phantoms(self.continuations)
        self.wrap_ranges.clear()

    def dispose(self):
        self.clear_continuations()
        self.view.erase_phantoms(self.wrap)
        self.view.erase_regions(self.name)
        self.view.erase_regions(self.name + ".fold")
        self.spacers.update([])
        self.panels.update([])

    def paint(
        self,
        layout,
        panels,
        lines,
        spacer,
        stroke,
        color,
        fold,
        geometry,
        moving,
        background=None,
    ):
        previous = self.geometry
        self.geometry = geometry
        self.base = panels
        # Keep the bottom extension across paints so the last panel doesn't
        # shrink and grow again on every pixel of a drag.
        if self.extra:
            panels = panels[:-1] + [self.footer(panels[-1].region.a)]
        self.panels.update(panels)
        if fold:
            if self.annotation_state != fold:
                self.view.erase_phantoms(self.wrap)
                self.view.erase_regions(self.name)
                self.view.add_regions(
                    self.name + ".fold",
                    [fold],
                    "region.subl_book.canvas",
                    flags=sublime.NO_UNDO
                    | sublime.DRAW_NO_OUTLINE
                    | sublime.HIDE_ON_MINIMAP,
                )
                self.annotation_state = fold
            self.breaks.clear()
            self.clear_continuations()
            self.unwrapped = None
            return
        state = (layout.metrics, stroke, color, background)
        if self.annotation_state != state:
            self.wrap_ranges.clear()
            self.view.erase_regions(self.name + ".fold")
            self.annotate(layout, lines, stroke, color, background)
            self.annotation_state = state
            self.unwrapped = None

        # A measured rightmost endpoint proves every single-row line still
        # fits, even with tabs and proportional or wide Unicode characters.
        if (
            self.unwrapped is not None
            and previous[1:] == geometry[1:]
            and self.unwrapped <= layout.right - layout.padding
        ):
            return
        if len(self.mounted) != len(lines) and self.lines:
            self.mount(range(len(self.lines)))
        self.view.erase_phantoms(self.wrap)
        tail = rect(layout.tail, layout.height, color)
        if self.wrap_ranges and moving and geometry[1:] == previous[1:]:
            if self.reuse_continuations(layout, lines, stroke, tail):
                return
            self.view.erase_phantoms(self.wrap)
            self.breaks.clear()
        self.clear_continuations()
        if geometry != previous:
            self.breaks.clear()
        self.max_x = 0
        wrapped = False
        for row, line in enumerate(lines):
            if line.empty():
                continue
            cached = self.breaks.get(row) or None
            ids = []
            if cached is None and self.lines and line.size() > 2 * layout.columns:
                breaks = self.token_wraps(line, layout, spacer, stroke, tail)
                if breaks:
                    self.breaks[row] = breaks
                    x = layout.right - breaks[0][1]
                    self.wrap_ranges[row] = (x, x + int(layout.em))
                    wrapped = True
                    continue
            # A later spacer can move an earlier break on a long URL.
            # Check the finished line, including when replaying cached breaks.
            for reserve in (0, layout.em, 2 * layout.em):
                if cached is None:
                    breaks = list(
                        self.wrap_rows(line, layout, spacer, stroke, tail, ids, reserve)
                    )
                else:
                    breaks = cached
                    for offset, gap in breaks:
                        self.place_wrap(
                            line.begin() + offset, gap, spacer, stroke, tail, ids
                        )
                complete = cached is not None or all(
                    gap is not None for _, gap in breaks
                )
                if complete and self.valid_wraps(line, breaks, layout):
                    if breaks:
                        self.breaks[row] = breaks
                        if moving and len(breaks) == 1 and self.lines:
                            self.measure_word(row, line, breaks[0], layout)
                    break
                self.breaks.pop(row, None)
                cached = None
                if reserve < 2 * layout.em:
                    for phantom in ids:
                        self.view.erase_phantom_by_id(phantom)
                    ids.clear()
            wrapped |= bool(breaks)
        self.unwrapped = None if wrapped or layout.inner < 2 * layout.em else self.max_x

    def annotate(self, layout, lines, stroke, color, background):
        # Annotations track the right edge automatically on the last visual row.
        anchors = [R(line.end()) for line in lines]
        if anchors:
            margin = rect(layout.margin - INLINE - 1, layout.height, color)
            background = background or self.view.style()["background"]
            annotation = (
                f'<body style="background-color:{background}">{stroke}{margin}</body>'
            )
            self.view.add_regions(
                self.name,
                anchors,
                flags=sublime.NO_UNDO | sublime.HIDE_ON_MINIMAP,
                annotations=[annotation] * len(anchors),
                annotation_color=background,
            )
        else:
            self.view.erase_regions(self.name)

    def right_edge(self, point, gap, stroke, tail):
        body = f'<body style="padding-left:{gap}px">{stroke}{tail}</body>'
        return self.view.add_phantom(self.wrap, R(point), body, sublime.LAYOUT_INLINE)

    def place_wrap(self, point, gap, spacer, stroke, tail, ids):
        if gap is not None:
            ids.append(self.right_edge(point, gap, stroke, tail))
        # An empty range sorts before the one-character range, even after
        # replacing just the right edge. Both begin at the same caret.
        ids.append(
            self.view.add_phantom(
                self.continuations, R(point, point + 1), spacer, sublime.LAYOUT_INLINE
            )
        )

    def valid_wraps(self, line, breaks, layout):
        if not breaks:
            return True
        end_x, end_y = self.view.text_to_layout(line.end())
        first_y = self.view.text_to_layout(line.begin())[1]
        return end_y - first_y == len(breaks) * layout.height and end_x <= layout.right

    def measure_word(self, row, line, split, layout):
        # Between this space and the next possible word break, only the
        # gap to the right border varies. Keep a conservative pixel range.
        offset, gap = split
        if gap is None:
            return
        source = self.view.substr(line)
        if (
            not source.isascii()
            or not source.isprintable()
            or source[offset - 1] != " "
        ):
            return
        remaining = source[offset:]
        word = remaining.partition(" ")[0]
        distance = min(len(word), 31)
        x = layout.right - gap
        origin = self.view.text_to_layout(line.begin())[0]
        end = self.view.text_to_layout(line.end())[0]
        if (
            abs(x - origin - offset * layout.em) <= 1
            and abs(end - origin - len(remaining) * layout.em) <= 1
        ):
            self.wrap_ranges[row] = (x, x + int(distance * layout.em) - 1)

    def reuse_continuations(self, layout, lines, stroke, tail):
        # Keep the left spacers only if all wrapped rows were measured
        # fixed-width runs, and no other row now needs a wrap.
        limit = layout.right - layout.padding
        if len(self.breaks) != len(self.wrap_ranges) or self.max_x > limit:
            return False
        if any(not x <= limit < stop for x, stop in self.wrap_ranges.values()):
            return False
        for row, (x, _) in self.wrap_ranges.items():
            gap = layout.right - x
            start = lines[row].begin()
            self.breaks[row] = [(offset, gap) for offset, _ in self.breaks[row]]
            for offset, _ in self.breaks[row]:
                self.right_edge(start + offset, gap, stroke, tail)
        return all(
            self.check_breaks(lines[row], self.breaks[row], x, layout)
            for row, (x, _) in self.wrap_ranges.items()
        )

    def check_breaks(self, line, breaks, x, layout):
        point = line.begin()
        position = self.view.text_to_layout
        origin, y = position(point)
        end_x, end_y = position(line.end())
        if (
            end_y != y + len(breaks) * layout.height
            or end_x > layout.right - layout.padding
        ):
            return False
        for offset, _ in breaks:
            if position(point + offset) != (x, y):
                return False
            y += layout.height
            # Check the other side of the seam as well. A misplaced spacer
            # can leave the line count unchanged but indent the next row.
            first_x, first_y = position(point + offset + 1)
            if first_y != y or abs(first_x - origin - layout.em) > 1:
                return False
        return True

    def token_wraps(self, line, layout, spacer, stroke, tail):
        """Try a single batch for long runs of fixed-width text.

        Read the first actual break from the editor. Only predict inside one
        uninterrupted ASCII token, and verify the final positions in Sublime.
        A ligature, native word break or extra row falls back to wrap_rows.
        """
        v = self.view
        start = line.begin()
        x, y = v.text_to_layout(start)
        limit = layout.right - layout.padding
        if limit <= x or layout.columns < 8:
            return
        pt = v.layout_to_text((limit, y + layout.height / 2))
        if pt > start and v.text_to_layout(pt)[0] > limit:
            pt -= 1
        step = pt - start
        if step < 32 or pt >= line.end():
            return
        token = v.substr(R(pt - 32, line.end()))
        if not token.isascii() or not token.isprintable() or " " in token:
            return
        x, first_y = v.text_to_layout(pt)
        if first_y != y:
            return
        gap = round(layout.right - x)
        if not layout.padding <= gap < layout.padding + layout.em + 1:
            return
        breaks = [(offset, gap) for offset in range(step, line.size(), step)]
        ids = []
        for offset, gap in breaks:
            self.place_wrap(start + offset, gap, spacer, stroke, tail, ids)
        if self.check_breaks(line, breaks, x, layout):
            return breaks
        for phantom in ids:
            v.erase_phantom_by_id(phantom)

    def wrap_rows(self, line, layout, spacer, stroke, tail, ids, reserve):
        v = self.view
        height, em, right = layout.height, layout.em, layout.right
        if layout.inner < 2 * em:
            return
        point = line.begin()
        y = v.text_to_layout(point)[1] + height
        # A spacer changes the next wrap, so measure rows in display order.
        limit_x = right - layout.padding - reserve
        while True:
            end_x, end_y = v.text_to_layout(line.end())
            if end_y < y and end_x <= limit_x:
                self.max_x = max(self.max_x, end_x)
                break
            start = v.layout_to_text((0, y + height / 2)) if end_y >= y else line.end()
            if start == line.end() or v.text_to_layout(start)[0] > limit_x:
                limit = v.layout_to_text((limit_x, y - height / 2))
                # layout_to_text rounds to the nearest caret position.
                if limit > point and v.text_to_layout(limit)[0] > limit_x:
                    limit -= 1
                if point < limit < start:
                    prefix = v.substr(R(max(point, limit - 32), limit))
                    start = wrap_position(prefix, limit)
            if not point < start < line.end():
                # A single oversized glyph is not proof that the line fits.
                self.max_x = float("inf")
                break
            # On long tokens Sublime can wrap the spacer onto a row of
            # its own. Retry one character earlier before caching the break.
            minimum = max(point + 1, start - 4)
            while True:
                x, previous_y = v.text_to_layout(start)
                gap = round(right - x) if previous_y < y and x <= right else None
                checkpoint = len(ids)
                self.place_wrap(start, gap, spacer, stroke, tail, ids)
                if v.text_to_layout(start + 1)[1] <= y or start <= minimum:
                    break
                while len(ids) > checkpoint:
                    v.erase_phantom_by_id(ids.pop())
                start -= 1
            point = start
            yield start - line.begin(), gap
            y += height

    def footer(self, point):
        last = self.base[-1]
        body = last.content
        if self.extra:
            fill = f'<div style="font-size:1px;padding-top:{self.extra}px"></div>'
            body = body.rsplit("</body>", 1)[0] + fill + "</body>"
        return sublime.Phantom(R(point), body, last.layout, last.on_navigate)

    def fill_viewport(self, footer_point):
        # Account for the previous extension without removing unchanged panels.
        extra = max(
            0,
            self.extra
            + int(self.view.viewport_extent()[1])
            - int(self.view.layout_extent()[1]),
        )
        if extra == self.extra:
            return
        self.extra = extra
        # A preceding edit may have moved the footer since the last paint.
        current = self.view.query_phantoms([p.id for p in self.panels.phantoms])
        panels = [
            sublime.Phantom(r, p.content, p.layout, p.on_navigate)
            for p, r in zip(self.base[:-1], current)
            if r.a >= 0
        ]
        panels.append(self.footer(footer_point))
        self.panels.update(panels)
