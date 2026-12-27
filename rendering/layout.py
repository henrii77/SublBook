"""Pixel geometry shared by Markdown, native text, outputs and cell frames."""

from dataclasses import dataclass
from math import ceil

# Sublime adds this much space on either side of an inline phantom.
INLINE = 5
# The canvas body uses a negative right margin to overlap the native inset.
CANVAS_OVERLAP = INLINE + 1
# Cover newly exposed pixels between a native resize and the next draw.
CANVAS_BLEED = 64
# During a deferred drag, the canvas can grow by an entire display.
HELD_BLEED = 16384
GUIDE_LENGTH = 192


def pixels(value, default):
    return (
        max(0, int(value))
        if isinstance(value, int) and not isinstance(value, bool)
        else default
    )


@dataclass(frozen=True)
class Layout:
    width: int
    height: int
    em: float
    top: int
    margin: int
    padding: int
    fold: int
    border: bool
    stripe: bool

    @classmethod
    def measure(cls, width, height, em, fold_width, settings):
        width = max(1, int(width))
        margin = min(width // 4, pixels(settings.get("cell_margin"), 24))
        padding = min(width // 6, pixels(settings.get("cell_padding"), 16))
        return cls(
            width,
            max(1, round(height)),
            max(1, em),
            pixels(settings.get("notebook_top_padding"), 24),
            margin,
            max(INLINE, padding),
            ceil(fold_width),
            bool(settings.get("cell_border", True)),
            settings.get("active_cell_indicator", "stripe") == "stripe",
        )

    @property
    def metrics(self):
        """Width-independent inputs to the cell decoration plan."""
        return (
            self.height,
            self.em,
            self.top,
            self.margin,
            self.padding,
            self.fold,
            self.border,
            self.stripe,
        )

    @property
    def guide(self):
        # The editor leaves one caret width beyond intrinsic inline content.
        # Narrow margins cannot absorb that inset. Use fixed sizing there.
        width = self.total - (ceil(self.em) - INLINE)
        if width < 128 or self.margin < abs(ceil(self.em) - INLINE):
            return None
        return width // 64 * 64 - 32

    def fits_guide(self, base):
        # Keep 16 px on both sides to absorb progress before the next
        # callback. Use the actual panel base, not the previous viewport.
        width = self.total + INLINE - ceil(self.em)
        return base is not None and 16 <= width - base <= GUIDE_LENGTH - 16

    @property
    def guide_margin(self):
        return self.margin + INLINE - ceil(self.em)

    @property
    def frame(self):
        return max(1, self.width - 2 * self.margin)

    @property
    def inner(self):
        return max(1, self.frame - 2 * (self.padding + 1))

    @property
    def columns(self):
        return max(1, int(self.inner / self.em) - 2)

    @property
    def origin(self):
        return self.margin + self.fold

    @property
    def text_left(self):
        return self.origin + self.padding + 1

    @property
    def total(self):
        return self.width + self.fold

    @property
    def right(self):
        return self.total - self.margin - 1

    @property
    def preview_width(self):
        # Reserve the caret and both inline insets once. The negative CSS
        # margin already removes part of the painted width from the row.
        available = self.width - 2 * INLINE - ceil(self.em) - 1
        return max(1, available + CANVAS_OVERLAP)

    @property
    def preview_content_width(self):
        return max(
            1,
            min(
                self.output_width - 16,
                self.preview_width - 2 * (self.margin + self.padding + 1),
            ),
        )

    @property
    def output_width(self):
        return max(1, self.right - self.text_left - INLINE - 11)

    @property
    def ruler(self):
        return self.canvas_ruler(CANVAS_BLEED)

    def canvas_ruler(self, bleed):
        if not self.margin:
            return []
        # Start two pixels under the frame to absorb Sublime's ruler
        # rounding. The border is drawn on top. The scrollbar clips the
        # far side, even while the viewport grows between callbacks.
        width = self.margin + bleed
        left = self.right + INLINE - 1
        return [[(left + width / 2) / self.em, "solid", width]]

    @property
    def held_columns(self):
        # A fixed wrap column includes one more em and a pixel of caret
        # space than automatic wrapping. Fractional columns keep both
        # native breaks and elastic panels at the last painted width.
        return max(1, (self.total + INLINE - self.em - 1) / self.em)

    @property
    def panel_overlap(self):
        # A constant wrap width permits horizontal scrolling. Leave room for
        # Sublime's trailing inset and caret within the existing canvas margin.
        return min(max(CANVAS_OVERLAP, self.margin), INLINE + ceil(self.em))

    def covered_ruler(self, previous):
        """Keep the ruler underneath the overlapping panel and annotation."""
        if not previous or self.guide is None:
            return self.ruler
        # Annotations stop at the native inset. Guides also reserve the
        # caret width. Leave another inset to absorb motion between draws.
        overlap = min(self.guide_margin, self.margin - INLINE - 1)
        slack = min(8, overlap - INLINE)
        center, _, width = previous[0]
        if slack < 1 or width != self.margin + CANVAS_BLEED:
            return self.ruler
        left = self.right + INLINE - 1
        offset = round(center * self.em - width / 2) - left
        if 0 <= offset <= slack:
            return previous
        # Reset on the leading side so a reversal can reuse the same ruler.
        if offset < 0:
            left += slack
        return [[(left + width / 2) / self.em, "solid", width]]

    @property
    def stripe_left(self):
        return self.fold + self.margin // 2

    @property
    def stripe_width(self):
        return min(3, self.origin - self.stripe_left) if self.stripe else 0


def wrap_position(prefix, limit):
    """Choose a word break, falling back to a hard break for wide tokens."""
    cut = prefix.rfind(" ")
    return limit if cut < 0 else limit - len(prefix) + cut + 1
