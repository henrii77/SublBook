"""Optional macOS resize signals, independent of text commands and selections."""

import os
import sys
from functools import cache

QUARTZ = "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics"


@cache
def _button_reader():
    if sys.platform != "darwin":
        return None
    try:
        import ctypes

        quartz = ctypes.CDLL(QUARTZ)
        read = quartz.CGEventSourceButtonState
        read.argtypes = (ctypes.c_int32, ctypes.c_uint32)
        read.restype = ctypes.c_bool
        return read
    except (ImportError, AttributeError, OSError):
        return None


def primary_button_down():
    read = _button_reader()
    if read is None:
        return False
    try:
        # kCGEventSourceStateCombinedSessionState, kCGMouseButtonLeft
        return read(0, 0)
    except OSError:
        # A failed read must not leave a notebook waiting for mouse-up.
        return False


def _horizontal_edge(x, y, windows, editor_pid):
    # Stage Manager can list offscreen thumbnails ahead of the active window.
    # Stop at the first normal window under the pointer, even if it isn't ours.
    for pid, left, top, width, height in windows:
        # Both Quartz positions use global display points. Include the outside
        # grab area and only the first few points inside the frame.
        distance = min(x - left, left + width - x)
        if distance >= -5 and top - 5 <= y <= top + height + 5:
            return pid == editor_pid and distance <= 3
    return False


@cache
def _resize_reader():
    if sys.platform != "darwin" or _button_reader() is None:
        return None
    try:
        import ctypes as c

        cg = c.CDLL(QUARTZ)
        cf = c.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        ref = c.c_void_p

        class Point(c.Structure):
            _fields_ = [("x", c.c_double), ("y", c.c_double)]

        class Rect(c.Structure):
            _fields_ = [(name, c.c_double) for name in ("x", "y", "width", "height")]

        def bind(fn, result, *args):
            fn.argtypes, fn.restype = args, result
            return fn

        create = bind(cg.CGEventCreate, ref, ref)
        location = bind(cg.CGEventGetLocation, Point, ref)
        windows = bind(cg.CGWindowListCopyWindowInfo, ref, c.c_uint32, c.c_uint32)
        bounds = bind(cg.CGRectMakeWithDictionaryRepresentation, c.c_bool, ref, c.POINTER(Rect))
        count = bind(cf.CFArrayGetCount, c.c_long, ref)
        item = bind(cf.CFArrayGetValueAtIndex, ref, ref, c.c_long)
        get = bind(cf.CFDictionaryGetValue, ref, ref, ref)
        number = bind(cf.CFNumberGetValue, c.c_bool, ref, c.c_long, c.POINTER(c.c_int32))
        release = bind(cf.CFRelease, None, ref)
        layer = ref.in_dll(cg, "kCGWindowLayer")
        owner = ref.in_dll(cg, "kCGWindowOwnerPID")
        frame = ref.in_dll(cg, "kCGWindowBounds")
    except (ImportError, AttributeError, OSError, ValueError):
        return None

    def integer(window, key):
        value = get(window, key)
        out = c.c_int32()
        if value and number(value, 3, c.byref(out)):  # kCFNumberSInt32Type
            return out.value

    def frames(listing):
        for i in range(count(listing)):
            window = item(listing, i)
            if integer(window, layer) != 0:
                continue
            rect = Rect()
            data = get(window, frame)
            if data and bounds(data, c.byref(rect)):
                yield integer(window, owner), rect.x, rect.y, rect.width, rect.height

    def at_edge():
        event = create(None)
        if not event:
            return False
        try:
            point = location(event)
        finally:
            release(event)
        # On-screen, excluding desktop elements, ordered front to back.
        listing = windows(1 | 16, 0)
        if not listing:
            return False
        try:
            # Sublime owns the window. Its child plugin_host has no NSWindow.
            return _horizontal_edge(point.x, point.y, frames(listing), os.getppid())
        finally:
            release(listing)

    return at_edge


class ResizeWatch:
    """Wake the main thread once on an edge press, before live resize stalls its timers."""

    def __init__(self):
        self.window = self.poll = None

    def watch(self, window, notify, interval):
        if self.window == window:
            return
        self.window, self.poll = window, None
        at_edge = window and _resize_reader()
        if not at_edge:
            return
        import sublime

        # The session event counter can be batched for hundreds of milliseconds.
        # Watch the live button instead. Ignore a drag already underway on focus.
        press = object() if primary_button_down() else None

        def deliver(token):
            if self.poll is poll and press is token and primary_button_down():
                notify(window)

        def poll():
            nonlocal press
            if self.poll is not poll:
                return
            if not primary_button_down():
                press = None
            elif press is None:
                # Only test the start of a press. A text drag can cross an edge.
                press = object()
                try:
                    if at_edge():
                        sublime.set_timeout(lambda token=press: deliver(token))
                except OSError:
                    return  # The viewport monitor remains independent.
            sublime.set_timeout_async(poll, interval)

        self.poll = poll
        sublime.set_timeout_async(poll, interval)
