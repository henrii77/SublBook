"""Sublime drawing operations scoped to a single cell."""

from bisect import bisect_left, bisect_right

import sublime

from .images import solid_image
from .layout import INLINE, wrap_position

R = sublime.Region

# Only omit decoration on rows whose native line count cannot change.
ROW_THRESHOLD = 96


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
        # Paired border and continuation ids for each logical source row.
        self.wrap_ids = {}
        self.previous_source = None
        self.base = []
        self.geometry = None
        self.guide = None
        self.breaks = {}
        self.extra = 0

    def source_lines(self, start, end, source, spacer, revision):
        # Inline spacers follow native edits. Query their anchors only when the
        # underlying lines or their styling might have changed.
        state = (start, end, source, spacer, revision)
        if self.line_state != state:
            self.previous_source = None
            if self.wrap_ranges and self.line_state and self.line_state[3] == spacer:
                self.previous_source = (
                    self.line_state,
                    self.lines,
                    self.annotation_state,
                )
            self.line_state = state
            self.lines = self.view.lines(R(start, end + 1)) if spacer else []
            self.mount(range(len(self.lines)))
            self.annotation_state = self.unwrapped = None
            if not self.previous_source:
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

    def row_range(self, region):
        first = bisect_left(self.lines, region.begin(), key=lambda r: r.b)
        last = bisect_right(self.lines, region.end(), key=lambda r: r.a)
        return range(first, last)

    def fit_spacers(self, layout, region, windowed):
        """Limit decorations to prefetched rows only after measuring every line."""
        rows = range(len(self.lines))
        if (
            windowed
            and self.unwrapped is not None
            and self.unwrapped <= layout.right - layout.padding
            and self.geometry[0].metrics == layout.metrics
        ):
            rows = self.row_range(region)
        if rows != self.mounted:
            self.mount(rows)
        return len(rows) != len(self.lines)

    def covers(self, region):
        rows = self.row_range(region)
        return not rows or (rows[0] in self.mounted and rows[-1] in self.mounted)

    def follows_width(self, layout):
        if not self.lines or self.unwrapped is None or layout.guide is None:
            return False
        previous = self.geometry[0]
        if (
            self.unwrapped > layout.right - layout.padding
            or previous.metrics != layout.metrics
            or not layout.fits_guide(self.guide)
        ):
            return False
        self.geometry = (layout, *self.geometry[1:])
        return True

    def clear_continuations(self):
        self.view.erase_phantoms(self.continuations)
        self.wrap_ranges.clear()
        self.wrap_ids.clear()
        self.previous_source = None

    def clear_wraps(self):
        self.clear_continuations()
        self.view.erase_phantoms(self.wrap)
        self.breaks.clear()

    def dispose(self):
        self.clear_wraps()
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
        self.guide = layout.guide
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
            if not self.previous_source or self.previous_source[2] != state:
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

        # A changed output, execution badge or viewport height doesn't
        # move any source anchors. Leave the native decorations in place.
        retained = set()
        prior, self.previous_source = self.previous_source, None
        if (
            prior
            and self.wrap_ranges
            and previous[0] == layout
            and previous[2:] == geometry[2:]
        ):
            retained = self.retain_after_edit(prior, lines, layout)
        elif (
            not prior
            and self.wrap_ranges
            and geometry == previous
            and self.checked(lines, layout)
        ):
            return
        elif not prior and self.wrap_ranges and moving and geometry[1:] == previous[1:]:
            retained = self.reconcile(layout, lines, stroke)
            if (
                retained
                and len(retained) == len(self.breaks)
                and self.max_x <= layout.right - layout.padding
            ):
                return
        if not retained:
            self.view.erase_phantoms(self.wrap)
            self.clear_continuations()
            if geometry != previous or prior:
                self.breaks.clear()
        else:
            self.breaks = {i: self.breaks[i] for i in retained}
        self.max_x = 0
        incomplete = False
        wrapped = bool(retained)
        for row, line in enumerate(lines):
            if row in retained or line.empty():
                continue
            cached = self.breaks.get(row) or None
            ids = []
            if cached is None and self.lines and line.size() > 2 * layout.columns:
                breaks = self.token_wraps(line, layout, spacer, stroke, ids)
                if breaks:
                    self.wrap_ids[row] = ids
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
                        self.wrap_rows(line, layout, spacer, stroke, ids, reserve)
                    )
                else:
                    breaks = cached
                    for offset, gap in breaks:
                        self.place_wrap(line.begin() + offset, gap, spacer, stroke, ids)
                complete = cached is not None or all(
                    gap is not None for _, gap in breaks
                )
                if complete and self.valid_wraps(line, breaks, layout):
                    if breaks:
                        self.breaks[row] = breaks
                        self.wrap_ids[row] = ids
                        if len(breaks) == 1 and self.lines:
                            self.measure_word(row, line, breaks[0], layout)
                    break
                self.breaks.pop(row, None)
                # A final incomplete line prevents selective reuse next frame.
                if reserve == 2 * layout.em:
                    incomplete = True
                cached = None
                if reserve < 2 * layout.em:
                    for phantom in ids:
                        self.view.erase_phantom_by_id(phantom)
                    ids.clear()
            wrapped |= bool(breaks)
        if incomplete:
            self.wrap_ranges.clear()
            self.wrap_ids.clear()
        self.unwrapped = (
            None
            if wrapped or incomplete or layout.inner < 2 * layout.em
            else self.max_x
        )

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

    def right_edge(self, point, gap, stroke):
        # Leave the margin to the canvas ruler. An inline fill here can
        # push the spacer onto its own row before the next resize callback.
        body = f'<body style="padding-left:{gap}px">{stroke}</body>'
        return self.view.add_phantom(self.wrap, R(point), body, sublime.LAYOUT_INLINE)

    def place_wrap(self, point, gap, spacer, stroke, ids):
        if gap is not None:
            ids.append(self.right_edge(point, gap, stroke))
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

    def retain_after_edit(self, prior, lines, layout):
        """Match unchanged wrapped lines by their native anchors after an edit."""
        (origin, _, old_source, _, _), old_lines, _ = prior
        start, _, source, _, _ = self.line_state
        if len(self.wrap_ids) != len(self.breaks):
            return set()
        pids = [pid for ids in self.wrap_ids.values() for pid in ids]
        positions = self.view.query_phantoms(pids)
        if len(positions) != len(pids):
            return set()
        found = {}
        anchors = iter(positions)
        for old, ids in self.wrap_ids.items():
            regions = [next(anchors) for _ in ids]
            if old not in self.wrap_ranges or not regions:
                continue
            splits = self.breaks[old]
            if len(regions) != 2 * len(splits):
                continue
            point = regions[0].a - splits[0][0]
            row = bisect_left(lines, point, key=lambda line: line.a)
            if row == len(lines) or lines[row].a != point or row in found:
                continue
            line, before = lines[row], old_lines[old]
            if (
                old_source[before.a - origin : before.b - origin]
                != source[line.a - start : line.b - start]
            ):
                continue
            if any(
                reg.a != point + splits[j // 2][0] or reg.b != reg.a + j % 2
                for j, reg in enumerate(regions)
            ):
                continue
            if self.check_breaks(line, splits, self.wrap_ranges[old][0], layout):
                found[row] = old
        if found:
            for old in self.wrap_ids.keys() - set(found.values()):
                for pid in self.wrap_ids[old]:
                    self.view.erase_phantom_by_id(pid)
            self.wrap_ids = {row: self.wrap_ids[old] for row, old in found.items()}
            self.wrap_ranges = {
                row: self.wrap_ranges[old] for row, old in found.items()
            }
            self.breaks = {row: self.breaks[old] for row, old in found.items()}
        return set(found)

    def checked(self, lines, layout):
        return len(self.wrap_ranges) == len(self.breaks) and all(
            self.check_breaks(lines[row], self.breaks[row], x, layout)
            for row, (x, _) in self.wrap_ranges.items()
        )

    def reconcile(self, layout, lines, stroke):
        """Retain the indentation of each independently verified source row."""
        limit = layout.right - layout.padding
        stable = {i for i, (x, stop) in self.wrap_ranges.items() if x <= limit < stop}
        if not stable or len(self.wrap_ids) != len(self.breaks):
            return set()
        # All gaps change together on a width change. A single native
        # erase for the right side avoids one round trip per visual row.
        self.view.erase_phantoms(self.wrap)
        for row in self.breaks.keys() - stable:
            self.wrap_ranges.pop(row, None)
            ids = self.wrap_ids.pop(row)
            for pid in ids[1::2]:
                self.view.erase_phantom_by_id(pid)
        for row in stable:
            x, _ = self.wrap_ranges[row]
            gap = layout.right - x
            start = lines[row].begin()
            self.breaks[row] = [(offset, gap) for offset, _ in self.breaks[row]]
            ids = self.wrap_ids[row]
            for j, (offset, _) in enumerate(self.breaks[row]):
                ids[2 * j] = self.right_edge(start + offset, gap, stroke)
        for row in stable:
            x, _ = self.wrap_ranges[row]
            if not self.check_breaks(lines[row], self.breaks[row], x, layout):
                self.breaks.clear()
                return set()
        return stable

    def stage_wraps(self, rows):
        """Update the two sides independently without triggering layout reads."""
        v = self.view
        stroke = self.annotation_state[1]
        spacer = self.line_state[3]
        v.erase_phantoms(self.wrap)
        # The non-empty left anchor survives a change to the adjacent border.
        # A source revision change always invalidates the complete batch.
        keep = {}
        for i, ids in self.wrap_ids.items():
            for (offset, _), pid in zip(self.breaks[i], ids[1::2]):
                keep[i, offset] = pid
        self.wrap_ranges.clear()
        self.breaks.clear()
        self.wrap_ids.clear()
        for i, row in enumerate(rows):
            if not row.breaks:
                continue
            self.breaks[i] = list(row.breaks)
            if row.interval is not None:
                self.wrap_ranges[i] = row.interval
            ids = self.wrap_ids[i] = []
            for offset, gap in row.breaks:
                pt = self.lines[i].a + offset
                left = keep.pop((i, offset), None)
                if left is None:
                    self.place_wrap(pt, gap, spacer, stroke, ids)
                else:
                    ids.extend((self.right_edge(pt, gap, stroke), left))
        for pid in keep.values():
            v.erase_phantom_by_id(pid)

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

    def token_wraps(self, line, layout, spacer, stroke, ids=None):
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
        if ids is None:
            ids = []
        for offset, gap in breaks:
            self.place_wrap(start + offset, gap, spacer, stroke, ids)
        if self.check_breaks(line, breaks, x, layout):
            return breaks
        for phantom in ids:
            v.erase_phantom_by_id(phantom)
        ids.clear()

    def wrap_rows(self, line, layout, spacer, stroke, ids, reserve):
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
                self.place_wrap(start, gap, spacer, stroke, ids)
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
