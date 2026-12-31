"""Plan a notebook frame, then update only cells whose inputs changed."""

from functools import lru_cache, partial
from time import monotonic

import sublime

from ..core.notebook import text
from ..core.runtime import SETTING, pref
from .decorations import ROW_THRESHOLD, Decorations, rect
from .frames import BUDGET, PREFETCH, WINDOW_THRESHOLD, visible_range
from .hold import WrapWidth
from .images import execution_badge
from .layout import CANVAS_OVERLAP, GUIDE_LENGTH, HELD_BLEED, INLINE, Layout
from .markdown_preview import STYLE, fill_equations, render_markdown
from .notebook_colors import blend
from .outputs import CSS, Outputs
from .plan import CellPlan, PlanIndex
from .wraps import WrapCache

R = sublime.Region


@lru_cache(maxsize=64)
def width_guide(base):
    # Inline minihtml has an intrinsic width. Let Sublime wrap a zero-height
    # run of single-pixel spaces to its current viewport instead of replacing
    # every header and footer for each pixel of movement.
    spaces = "\u200b " * GUIDE_LENGTH
    return f'<div style="padding-left:{base}px;height:0px;font-size:1px">{spaces}</div>'


class Renderer:
    def __init__(self, doc):
        self.doc = doc
        self.view = doc.view
        self.index = PlanIndex()
        self.wraps = WrapCache()
        self.wrap_revision = None
        self.cells = {}
        self.outputs = Outputs(doc.session, self.index)
        self.layout = None
        self.wrap_width = WrapWidth(self.view)
        self.defer_resize = None
        self.last_painted = set()
        self.viewport_height = 0
        self.ruler = None
        self.pending = {}
        self.deferred = set()
        self.output_html = {}
        self.markdown_pages = {}
        self.window = range(0)
        self.fold_state = None
        self.resize_anchor = None
        self.bottom_jump = None
        self.scroll = None
        self.scroll_until = 0
        self.row_windows = []

    def measure(self):
        v = self.view
        current_fold = max(0, -v.settings().get("margin", -INLINE) - INLINE)
        # Sublime's fold icon changes in discrete steps with the font size.
        # Measure inside the fold. At EOF the endpoint also includes the
        # inline preview and any filler extending it to the viewport bottom.
        fold_width = 0
        if self.doc.markdown_previews:
            for _, _, start, _ in self.doc.model.parts.selected(
                self.doc.markdown_previews
            ):
                fold_width = v.text_to_layout(start)[0]
                break
        return Layout.measure(
            v.viewport_extent()[0] - INLINE - current_fold,
            v.line_height(),
            v.em_width(),
            fold_width,
            sublime.load_settings(SETTING),
        )

    def clear(self):
        self.doc.motion.release()
        self.wrap_width.restore()
        for key, layer in self.cells.items():
            layer.dispose()
            self.outputs.forget(key)
        self.cells.clear()
        self.wraps.clear()
        self.row_windows.clear()
        self.pending.clear()
        self.deferred.clear()
        self.output_html.clear()
        self.markdown_pages.clear()
        self.index.previous.clear()
        self.resize_anchor = None
        self.bottom_jump = None
        self.fold_state = None
        self.outputs.collect()

    def sync_folds(self):
        d, v = self.doc, self.view
        if not d.markdown_previews:
            self.fold_state = None
            return
        enabled = pref("markdown_preview", True)
        regions = v.folded_regions()
        # Sublime can unfold a preview without an edit. Compare actual ranges
        # as well as the revision before skipping the notebook-wide scan.
        state = (
            d.model.parts,
            v.change_count(),
            d.revision,
            d.active_cell,
            v.is_read_only(),
            enabled,
            regions,
            dict(d.markdown_previews),
        )
        if d.motion.until and self.fold_state == state:
            return
        self.fold_state = state
        folds = {(r.begin(), r.end()) for r in regions}
        visible = {}
        for key, _, start, end in d.model.parts.selected(tuple(d.markdown_previews)):
            source = text(d.model.cells[key]["source"])
            if (
                not enabled
                or source != d.markdown_previews[key]
                or (key == d.active_cell and not v.is_read_only())
            ):
                d.edit_markdown(key)
                continue
            # Fold the trailing newline too, so the preview occupies the
            # footer row without leaving a separate line for the fold marker.
            if (start - 1, end + 1) in folds or v.fold(R(start - 1, end + 1)):
                visible[key] = source
        d.markdown_previews = visible

    def scrolled(self, now):
        if (
            not self.row_windows
            and not self.doc.motion.until
            and len(self.doc.model.parts) <= WINDOW_THRESHOLD
        ):
            return False
        position = self.view.viewport_position()
        if position != self.scroll:
            self.scroll = position
            self.scroll_until = now + 0.14
            if self.doc.motion.until:
                return True
        elif now >= self.scroll_until or self.doc.motion.until:
            return False
        # show() can update the scroll target before the animated visible
        # region gets there. Recheck the region until the animation finishes.
        region = self.view.visible_region()
        self.remember_anchor(region.begin(), position)
        if self.row_windows:
            lookahead = self.prefetched_rows(region, guard=True)
            if any(not layer.covers(lookahead) for layer in self.row_windows):
                return True
        wanted = visible_range(self.doc.model.parts, region.begin(), region.end())
        return wanted.start < self.window.start or wanted.stop > self.window.stop

    def plans(self, rows):
        d = self.doc
        session = d.session
        for key, _, start, end in rows:
            cell = d.model.cells[key]
            yield CellPlan(
                key,
                text(cell["source"]),
                cell["cell_type"],
                key == d.active_cell,
                key in d.markdown_previews,
                key in d.folded,
                cell.get("execution_count"),
                (session.running == key, key in session.queued, key in session.failed),
                key == d.model.parts[-1][0],
                session.revisions[key],
            )

    def commit_wrap_width(self, layout):
        # Changing the native column lays out every mounted inline phantom.
        # Drop obsolete wrap pairs before that pass, while keeping the line
        # starts, panels and any cells already painted at the target width.
        reflow = False
        if (
            self.defer_resize
            and self.wrap_width.columns is not None
            and self.layout is not None
            and self.layout.width != layout.width
            and not self.doc.motion.until
        ):
            for layer in self.cells.values():
                if layer.breaks and layer.geometry[0].width != layout.width:
                    layer.clear_wraps()
                    reflow = True
        self.wrap_width.update(layout, self.defer_resize)
        return reflow

    def invalidate_annotations(self):
        # Undo/redo can discard NO_UNDO right edges even in untouched cells.
        # Keep folded previews (whose state is a Region) and output caches.
        for layer in self.cells.values():
            if isinstance(layer.annotation_state, tuple):
                layer.annotation_state = None
        self.doc.schedule()

    def draw(self):
        d, v = self.doc, self.view
        if d.invalid:
            d.clear_marker()
            self.clear()
            return
        d.active_cell = d.current()
        self.sync_folds()
        layout = self.measure()
        # Sublime can rewrap before our first resize callback. Commit the
        # native column with the cell geometry, including between drags.
        self.defer_resize = pref("defer_resize", True)
        reflow = self.commit_wrap_width(layout)
        self.viewport_height = int(v.viewport_extent()[1])
        self.buffer_change = v.change_count()
        if self.resize_anchor and self.layout and layout.width != self.layout.width:
            # Sublime may already have rewrapped text above the viewport
            # before the resize callback. Don't override a simultaneous scroll.
            revision, position, first, anchor = self.resize_anchor
            if revision == self.buffer_change and position == v.viewport_position():
                self.restore_anchor(first, anchor, position)
        if layout != self.layout:
            self.layout = layout
            margin = -INLINE - layout.fold
            if v.settings().get("margin") != margin:
                v.settings().set("margin", margin)
        style = v.style()
        foreground = style["foreground"]
        self.background = style["background"]
        self.theme = {
            "foreground": foreground,
            "background": d.canvas,
            "width": layout.output_width,
        }
        self.edge = blend(d.canvas, foreground, 0.18) if layout.border else d.source_bg
        gutter = bool(v.settings().get("gutter"))
        context = (
            layout.metrics,
            d.canvas,
            d.source_bg,
            d.marker_color,
            foreground,
            v.settings().get("color_scheme"),
            gutter,
            v.is_read_only(),
            v.settings().get("tab_size"),
            v.settings().get("font_face"),
            self.wrap_width.columns is not None,
        )
        parts = d.model.parts
        windowed = len(parts) > WINDOW_THRESHOLD
        region = v.visible_region()
        first = region.begin()
        if windowed:
            self.window = visible_range(
                parts, first, region.end(), 2 if d.motion.until else PREFETCH
            )
            # A structural change can recreate anchors for unchanged cells.
            context += (parts,)
        else:
            self.window = range(len(parts))
        rows = [parts[i] for i in self.window]
        plans, changed, removed = self.index.diff(self.plans(rows), context, windowed)
        # Native decorations track edits. A virtualized tall cell also uses
        # absolute buffer offsets to find the visible subset of its rows.
        for key, _, start, end in rows:
            layer = self.cells.get(key)
            if layer and layer.lines and layer.annotation_state is None:
                # The plan may still match even though its annotations are gone.
                changed.add(key)
            if (
                layer
                and len(layer.lines) >= ROW_THRESHOLD
                and layer.line_state[:2] != (start, end)
            ):
                changed.add(key)
        # A ruler update invalidates native settings. When every mounted
        # source row fits, its existing annotation covers small width changes.
        # Wrapped rows have no trailing annotation. Outputs can introduce a
        # half-pixel gap between panels, so both need the exact margin.
        if self.wrap_width.columns is not None:
            ruler = layout.canvas_ruler(HELD_BLEED)
        elif (
            d.motion.until
            and not changed
            and not removed
            and not self.pending
            and not self.output_html
            and not d.markdown_previews
            and self.covered_margin(layout)
        ):
            ruler = layout.covered_ruler(self.ruler)
        else:
            ruler = layout.ruler
        if d.scheme_files and ruler != self.ruler:
            self.ruler = ruler
            v.settings().set("rulers", ruler)
        # A cache entry belongs to one native view and a single generation
        # of its anchors, folds, styling, content and active-cell decoration.
        if self.wraps.entries and (
            changed
            or removed
            or self.wrap_revision != self.buffer_change
            or not self.wraps.matches(v)
        ):
            self.wraps.clear()
        # Width alone leaves the content plan intact. Update the viewport
        # first and bring other mounted frames up to date once motion ends.
        if not d.motion.until:
            changed.update(key for key in plans if self.needs_width(key))
        anchor = v.text_to_layout(first)[1] if removed else None
        position = v.viewport_position()
        for key in (
            self.markdown_pages.keys() & plans.keys() & self.index.previous.keys()
        ):
            if self.index.previous[key].source != plans[key].source:
                del self.markdown_pages[key]
        for key in removed:
            layer = self.cells.pop(key, None)
            if layer:
                layer.dispose()
            self.pending.pop(key, None)
            self.deferred.discard(key)
            self.output_html.pop(key, None)
            if key not in parts.indices:
                self.markdown_pages.pop(key, None)
            self.outputs.forget(key, keep_page=key in parts.indices)
        if removed:
            self.restore_anchor(first, anchor, position)
            self.outputs.collect()
        if not d.motion.until:
            changed.update(self.deferred)
            self.deferred.clear()
        for key in self.index.dirty:
            self.output_html.pop(key, None)
        self.index.commit(plans, context)
        self.gutter = gutter
        # A source edit may shift pending cells even if their plans match.
        for part in rows:
            if part[0] in changed or part[0] in self.pending:
                self.pending[part[0]] = part
        self.drain(reflow=reflow)
        if v.settings().get("subl_book_command") and getattr(d, "align_pending", False):
            d.align_pending = False
            d.align_cell()

    def covered_margin(self, layout):
        limit = layout.right - layout.padding
        return all(
            layer.lines
            and layer.unwrapped is not None
            and layer.unwrapped <= limit
            and not layer.extra
            and layer.guide is not None
            for layer in self.cells.values()
        )

    def needs_width(self, key):
        layer = self.cells.get(key)
        return (
            not layer
            or not layer.geometry
            or layer.geometry[0].width != self.layout.width
        )

    def resize_wraps(self, parts, visible, painted):
        """Stage eligible width-only changes together, then flush and check."""
        work = []
        for i in visible:
            key = parts[i][0]
            layer = self.cells.get(key)
            if layer and key in self.index.previous and self.needs_width(key):
                rows = self.wraps.propose(layer, self.layout, self.buffer_change)
                if rows:
                    work.append((key, layer, rows))
        for _, layer, rows in work:
            layer.stage_wraps(rows)
        for key, layer, rows in work:
            # A rejection leaves the old width in place. The ordinary paint
            # below will measure the source again before this callback exits.
            if self.wraps.verify(layer, self.layout, rows):
                painted.add(key)
                if key in self.output_html:
                    self.deferred.add(key)

    def jump_to_bottom(self):
        v = self.view
        y = max(0, v.layout_extent()[1] - v.viewport_extent()[1])
        v.set_viewport_position((0, y), False)
        self.bottom_jump = (self.doc.model.parts[-1][0], v.viewport_position()[1])

    def drain(self, *, reflow=False):
        """Prioritize visible cells, then use spare time for nearby cells."""
        v, d = self.view, self.doc
        parts = d.model.parts
        region = v.visible_region()
        first = region.begin()
        x, y = v.viewport_position()
        if self.bottom_jump is not None and (
            self.bottom_jump != (parts[-1][0], y)
            or not v.is_read_only()
            or d.current() != parts[-1][0]
        ):
            # Scrolling, editing or navigating away cancels the jump.
            self.bottom_jump = None
        anchor = v.text_to_layout(first)[1] if y > 0 else None
        visible = visible_range(
            parts, first, region.end(), overscan=0 if reflow or d.motion.until else 2
        )
        self.outputs.visible = {parts[i][0] for i in visible}
        if d.motion.until:
            self.scroll = (x, y)
        painted = set()

        def update(key):
            _, head, start, end = self.pending.pop(key)
            if key not in self.cells:
                self.cells[key] = Decorations(v, key, partial(self.navigate, key))
            self.paint(self.index.previous[key], head, start, end, self.gutter)
            painted.add(key)

        deadline = monotonic() + BUDGET
        if d.motion.until and not self.pending and self.wraps.entries:
            self.resize_wraps(parts, visible, painted)
        for i in visible:
            part = parts[i]
            key = part[0]
            if key in self.pending:
                update(key)
            elif (
                d.motion.until and key in self.index.previous and self.needs_width(key)
            ):
                # A tall plot can push the next preview beyond the viewport,
                # even when visible_region() includes its folded marker.
                # Only defer width changes, and check after the plot reflows.
                if (
                    i > visible.start
                    and i == visible.stop - 1
                    and self.index.previous[key].preview
                    and v.text_to_layout(part[1])[1] >= y + self.viewport_height
                ):
                    self.outputs.visible.discard(key)
                    break
                layer = self.cells.get(key)
                if layer and layer.follows_width(self.layout):
                    # Native frames already follow the viewport. Reflow
                    # cached outputs when the final width is known.
                    if key in self.output_html:
                        self.deferred.add(key)
                else:
                    self.pending[key] = part
                    update(key)
        # Reflowing a long line can expose a cell that was below the fold
        # when we took the visible range. Resolve it before returning control
        # to Sublime, even if there won't be another resize event.
        if visible.stop < len(parts) and (
            reflow or (d.motion.until and any(self.cells[k].breaks for k in painted))
        ):
            bottom = y + self.viewport_height
            if reflow and anchor is not None:
                # Account for the scroll correction at the end of this pass.
                bottom += v.text_to_layout(first)[1] - anchor
            for i in range(visible.stop, len(parts)):
                part = parts[i]
                key = part[0]
                if (
                    key not in self.index.previous
                    or v.text_to_layout(part[1])[1] >= bottom
                ):
                    break
                self.outputs.visible.add(key)
                if key in self.pending or self.needs_width(key):
                    self.pending[key] = part
                    update(key)
        if not d.motion.until:
            while self.pending and (not painted or monotonic() < deadline):
                update(next(iter(self.pending)))
        # Spacer updates never change the source or the vertical extent.
        # Re-read the visible range after panels have changed the layout.
        self.row_windows.clear()
        row_region = None
        for key, layer in self.cells.items():
            if key in self.pending or len(layer.lines) < ROW_THRESHOLD:
                continue
            if row_region is None:
                row_region = self.prefetched_rows(
                    v.visible_region() if painted else region
                )
            if layer.fit_spacers(
                self.layout, row_region, bool(d.motion.until) or v.is_read_only()
            ):
                self.row_windows.append(layer)
        self.last_painted = painted
        if not self.pending:
            self.outputs.collect()
        key, _, _, end = parts[-1]
        if key in self.cells and key not in self.pending:
            self.cells[key].fill_viewport(end + 1)
        if self.bottom_jump is not None:
            self.jump_to_bottom()
            if (
                key in self.cells
                and not self.pending
                and not self.outputs.waiting
                and not self.outputs.inflight
                and not self.index.dirty
            ):
                self.bottom_jump = None
            first = v.visible_region().begin()
        elif painted and anchor is not None:
            self.restore_anchor(first, anchor, (x, y))

        if y > 0:
            self.remember_anchor(first, v.viewport_position())
        else:
            self.resize_anchor = None

    def prefetched_rows(self, region, guard=False):
        # Use buffer rows across cell boundaries, so the next cell's
        # first lines are ready even when its header is just out of view.
        v = self.view
        pad = (
            16
            if self.doc.motion.until or guard
            else max(32, self.viewport_height // self.layout.height)
        )
        first = max(0, v.rowcol(region.begin())[0] - pad)
        last = v.rowcol(region.end())[0] + pad
        return R(v.text_point(first, 0), v.text_point(last, 0))

    def remember_anchor(self, first, position):
        if position[1] > 0:
            self.resize_anchor = (
                self.buffer_change,
                position,
                first,
                self.view.text_to_layout(first)[1],
            )
        else:
            self.resize_anchor = None

    def restore_anchor(self, first, anchor, position):
        x, y = position
        v = self.view
        if (
            y > 0
            and self.bottom_jump is None
            and not getattr(self.doc, "align_pending", False)
        ):
            delta = v.text_to_layout(first)[1] - anchor
            if delta:
                v.set_viewport_position((x, max(0, y + delta)), False)

    def content(self, plan, cell):
        key = plan.key
        if plan.folded or not cell.get("outputs"):
            self.output_html.pop(key, None)
            return ""
        signature = (
            plan.output_revision,
            self.layout.output_width,
            self.layout.em,
            self.doc.canvas,
            self.theme["foreground"],
        )
        cached = self.output_html.get(key)
        if cached and signature == cached[0]:
            return cached[1]
        if (
            self.doc.motion.until
            and cached
            and cached[0][0] == plan.output_revision
            and cached[0][2:] == signature[2:]
        ):
            self.deferred.add(key)
            return cached[1]
        self.outputs.dependencies[key] = set()
        body = self.outputs.render(
            key, cell["outputs"], self.theme, self.layout, plan.output_revision
        )
        self.output_html[key] = (signature, body)
        return body

    def navigate(self, key, href):
        if href.lower().startswith(("https://", "http://")):
            sublime.run_command("open_url", {"url": href})
        elif href.startswith("copy-"):
            self.doc.copy(key, int(href[5:]))
        elif href.startswith(("mdcol-", "mdrow-")):
            action, index, target = href.split("-")
            pages = self.markdown_pages.setdefault(key, {})
            col, row = pages.get(int(index), (0, 0))
            pages[int(index)] = (
                (int(target), row) if action == "mdcol" else (col, int(target))
            )
            self.index.dirty.add(key)
            self.doc.schedule()
        elif href.startswith("columns-"):
            _, index, anchor = href.split("-")
            self.outputs.table_anchors[key, int(index)] = int(anchor)
            self.index.dirty.add(key)
            self.doc.schedule()

    def markdown(self, plan):
        layout = self.layout

        def equation(formula, block):
            return self.outputs.preview(
                plan.key,
                "render",
                output={},
                equation=formula,
                size=round(layout.em * (1.5 if block else 1.25)),
                color=self.theme["foreground"][:7],
            )

        return fill_equations(
            render_markdown(
                plan.source,
                layout.columns,
                (
                    layout.preview_content_width,
                    layout.em,
                    self.doc.canvas,
                    self.theme["foreground"],
                ),
                tuple(self.markdown_pages.get(plan.key, {}).items()),
            ),
            layout.columns,
            layout.preview_content_width,
            equation,
        )

    def paint(self, plan, head, start, end, gutter):
        d, v, g = self.doc, self.view, self.layout
        key = plan.key
        layer = self.cells[key]
        cell = d.model.cells[key]
        panels = []
        fold = None
        active = plan.active and not gutter and g.stripe_width > 0
        if plan.active and gutter and v.is_read_only():
            state = (key, v.change_count())
            if state != getattr(d, "marker_state", None):
                v.set_reference_document(
                    v.substr(R(0, head)) + "\u2064" + v.substr(R(end + 1, v.size()))
                )
                d.marker_state = state

        # A preview follows the clipped native fold marker. Its width and
        # left inset already exclude the marker's width.
        inset = g.fold if plan.preview else 0
        origin = g.origin - inset
        stripe_left = g.stripe_left - inset

        def stripe(body):
            if not active:
                return body
            return (
                f'<div style="margin-left:{stripe_left}px;border-left:{g.stripe_width}px solid '
                f'{d.marker_color};padding-left:{g.origin - g.stripe_left - g.stripe_width}px">{body}</div>'
            )

        top = g.top if head == 0 else 0
        width = g.preview_width if plan.preview else g.total
        canvas_style = f"background-color:{d.canvas}"
        pinned = self.wrap_width.columns is not None and not plan.preview
        elastic = not pinned and not plan.preview and g.guide is not None
        if elastic:
            guide = width_guide(g.guide)
        else:
            overlap = g.panel_overlap if pinned else CANVAS_OVERLAP
            canvas_style += f";margin-right:-{overlap}px;width:{width}px"
            guide = ""
        canvas_width = '<div style="height:1px"></div>' + guide

        def inline(pt, body, click=None):
            panels.append(sublime.Phantom(R(pt), body, sublime.LAYOUT_INLINE, click))

        def panel(pt, body):
            inline(
                pt,
                f'<body style="{canvas_style};padding-top:{top if plan.preview else 0}px">{CSS}{body}{canvas_width}</body>',
                layer.navigate,
            )

        stroke = rect(1, g.height, self.edge)
        margin_right = g.guide_margin if elastic else g.margin
        margin = f"margin:0 {margin_right}px 0 {0 if active else origin}px;"
        spacer = None
        if plan.preview or not cell.get("outputs") or plan.folded:
            self.outputs.dependencies[key] = set()
        if plan.preview:
            preview = (
                f'<div class="cellmd" style="{margin}padding:0 {g.padding + 1}px 0.2rem">'
                f"{self.markdown(plan)}</div>"
            )
            fold = R(head, end + 1)
            footer = STYLE + stripe(preview)
        else:
            left = rect(g.origin, g.height, d.canvas)
            if active:
                left = (
                    rect(g.stripe_left, g.height, d.canvas)
                    + rect(g.stripe_width, g.height, d.marker_color)
                    + rect(
                        g.origin - g.stripe_left - g.stripe_width, g.height, d.canvas
                    )
                )
            header = stripe(
                f'<div style="{margin}height:{g.height - 1}px;background-color:{d.source_bg};'
                f'border-left:1px solid {self.edge};border-top:1px solid {self.edge};border-right:1px solid {self.edge}"></div>'
            )
            inline(
                head + 1,
                f'<body style="{canvas_style};padding-top:{top}px">{header}{guide}</body>',
            )
            spacer = f"<body>{left}{stroke}{rect(g.padding - INLINE, g.height, d.source_bg)}</body>"
            badge = (
                execution_badge(cell, *plan.execution)
                if plan.kind == "code"
                else "&nbsp;"
            )
            footer = stripe(
                f'<div style="{margin}padding:3px {g.padding}px 0;background-color:{d.source_bg};'
                f'border-left:1px solid {self.edge};border-right:1px solid {self.edge};border-bottom:1px solid {self.edge}">'
                f'{badge}<div style="height:1px"></div></div>'
            )
        content = self.content(plan, cell)
        if content:
            content = f'<div style="padding-left:{g.text_left}px">{content}</div>'
        elif not plan.last:
            content = '<div style="font-size:0.48rem">&nbsp;</div>'
        panel(end + 1, footer + content)
        moving = bool(d.motion.until)
        lines = layer.source_lines(start, end, plan.source, spacer, self.buffer_change)
        if not plan.last:
            layer.extra = 0
        layer.paint(
            g,
            panels,
            lines,
            spacer,
            stroke,
            d.canvas,
            fold,
            (
                g,
                plan.source,
                plan.kind,
                v.settings().get("tab_size"),
                v.settings().get("font_face"),
                gutter,
            ),
            moving,
            self.background,
        )
        if moving and layer.breaks:
            self.wrap_revision = self.buffer_change
            self.wraps.remember(layer, g)
