"""Optional macOS button state for a resize already observed by Sublime."""

import sys
from functools import cache


@cache
def _button_reader():
    if sys.platform != "darwin":
        return None
    try:
        import ctypes

        quartz = ctypes.CDLL(
            "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics"
        )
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
