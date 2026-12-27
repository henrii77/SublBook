"""Follow Sublime's built-in Vintage package, including runtime enable/disable."""

import sys

import sublime


def vintage_enabled():
    # Vintage may still be loading or unloading after a preferences change.
    return "Vintage.vintage" in sys.modules and "Vintage" not in sublime.load_settings(
        "Preferences.sublime-settings"
    ).get("ignored_packages", [])


def vintage_editing(view):
    return not view.settings().get("subl_book_command") and vintage_enabled()


def sync_keyboard(doc, *, force=False):
    """Keep open cells in their current notebook mode when Vintage changes."""
    enabled = vintage_enabled()
    if not force and getattr(doc, "vintage_enabled", None) == enabled:
        return
    doc.vintage_enabled = enabled
    view = doc.view
    nav = view.settings().get("subl_book_command")
    if enabled and not nav:
        view.erase_status("subl_book.mode")
        view.run_command("enter_insert_mode")
    else:
        view.run_command("unmark_undo_groups_for_gluing")
        view.erase_status("mode")
        view.set_status("subl_book.mode", "Cell navigation" if nav else "Editing cell")
