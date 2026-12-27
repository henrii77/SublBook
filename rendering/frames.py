"""Frame timing and viewport priority without editor dependencies."""

from bisect import bisect_right

# Small notebooks keep their native decorations. Larger ones retain a
# sliding window with extra room on either side to absorb short scrolls.
WINDOW_THRESHOLD = 64
PREFETCH = 8
FRAME_MS = 16
RESIZE_MS = 3
PROBE_MS = 8
DRAG_MS = 4
ACTIVE_MS = 32
IDLE_MS = 64
SETTLE = 0.14
DEFER_SETTLE = 0.015
MAX_DEFER_SETTLE = 0.050
BUDGET = 0.006


class Motion:
    def __init__(self):
        self.size = None
        self.until = 0
        self.active_until = 0
        self.held = None
        self.dragging = False
        self.last_change = None

    def release(self):
        if self.held is not None:
            held, self.held = self.held, None
            self.dragging = False
            self.until = 0
            held.restore()

    def defer(self, now, pressed):
        """Called on a size change or while tracking a drag. True ends the hold."""
        if pressed:
            self.dragging = True
            self.last_change = None
            self.until = float("inf")
            return False
        if self.dragging:
            # Mouse-up wins even when the final size arrives on this tick.
            self.dragging = False
            self.until = 0
            return True

        # A late probe followed by a short one can underestimate the frame
        # interval. During an animation allow at least two frame intervals.
        pause = DEFER_SETTLE
        if self.held is not None and self.held.wait_for_animation:
            # Protect expensive frames even on the first step, before
            # there's a cadence to measure.
            pause = MAX_DEFER_SETTLE
        elif self.last_change is not None:
            gap = now - self.last_change
            if gap <= MAX_DEFER_SETTLE:
                pause = min(MAX_DEFER_SETTLE, 2 * max(FRAME_MS / 1000, gap))
        self.last_change = now
        self.until = now + pause
        return False

    def interval(self, now):
        if self.dragging:
            return DRAG_MS
        if self.until:
            if self.held is not None:
                # A deferred draw can be due before the next regular probe.
                remaining = round((self.until - now) * 1000)
                return max(1, min(PROBE_MS, remaining))
            return RESIZE_MS
        return ACTIVE_MS if now < self.active_until else IDLE_MS

    def sample(self, size, now):
        changed = self.size is not None and size != self.size
        if changed:
            self.until = now + SETTLE
        settled = bool(self.until and now >= self.until)
        if settled:
            self.until = 0
        self.size = size
        return changed, settled


def visible_range(parts, start, end, overscan=2):
    def locate(point):
        return max(0, bisect_right(parts, point, key=lambda part: part[1]) - 1)

    return range(
        max(0, locate(start) - overscan), min(len(parts), locate(end) + overscan + 1)
    )


def can_defer_insert(doc, change):
    # Native annotations track ordinary typing. A new row or a moved
    # continuation spacer must be painted before Sublime presents the edit.
    layout = doc.renderer.layout
    if not layout or change.a.pt != change.b.pt or "\n" in change.str:
        return False
    view = doc.view
    line = view.line(change.a.pt)
    x, y = view.text_to_layout(line.end())
    return x <= layout.right - layout.padding and y == view.text_to_layout(line.begin())[1]
