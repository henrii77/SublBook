"""Coordinate the notebook model, editor adapter, renderer and kernel."""

import hashlib
import json
import os
import uuid
from pathlib import Path
from time import monotonic

import sublime

from ..core import persistence
from ..core.notebook import Model, blank, text
from ..core.recovery import Draft
from ..core.runtime import BOOKS, COMMAND, RECOVERY, pref
from ..kernel.protocol import Worker
from ..kernel.session import Session
from ..rendering.frames import ACTIVE_MS, FRAME_MS, IDLE_MS, PROBE_MS, Motion
from ..rendering.hold import HeldFrame
from ..rendering.layout import INLINE
from ..rendering.markdown_preview import render_markdown
from ..rendering.renderer import Renderer
from ..rendering.theme import refresh_scheme, scheme_key
from . import projection, selection
from .keyboard import sync_keyboard
from .movement import Movement
from .pointer import ResizeWatch, primary_button_down

R = sublime.Region


class Notebook:
    def __init__(self, view, book, path, digest):
        self.view = view
        self.model = book if isinstance(book, Model) else Model(book)
        self.path = path
        self.digest = digest
        self.session = Session(Worker(self))
        self.renderer = Renderer(self)
        self.markdown_previews = {}
        self.revision = 0
        self.saved = 0 if path else -1
        self.saving = False
        self.closing = False
        self.invalid = ""
        self.structural = set()
        self.known = set(self.model.keys())
        self.redraw = False
        self.motion = Motion()
        self.movement = Movement(self)
        self.draft = Draft()
        self.recovery = RECOVERY / (uuid.uuid4().hex + ".json")
        self.folded = set()
        self.muting = False

    def notebook_gutter(self):
        self.view.settings().set("line_numbers", False)
        gutter = pref("notebook_gutter", False)
        self.view.settings().set("gutter", gutter)
        self.view.settings().set("mini_diff", gutter)
        self.view.settings().set("fold_buttons", False)
        # Move the leading transparent inset of inline phantoms off the canvas.

        self.view.settings().set("margin", -INLINE)
        self.view.settings().set("scroll_past_end", False)

    def set_notebook_path(self):
        settings = self.view.settings()
        settings.set("subl_book_path", self.path or "")
        # A virtual .py URI lets Pyrefly resolve local imports without a disk copy.
        name = Path(self.path).stem if self.path else "untitled"
        virtual = Path(self.folder()) / f"{name}_subl_book_{self.view.id()}.py"
        settings.set("lsp_uri", virtual.as_uri().replace("file:", "sublbook:", 1))

    def init(self, restored=False):
        v = self.view
        if not BOOKS:
            start_monitor()
        BOOKS[v.id()] = self
        self.notebook_gutter()
        v.set_scratch(True)
        v.settings().set("subl_book_recovery", self.recovery.name)
        v.settings().set("subl_book", True)
        v.settings().set(COMMAND, True)
        v.settings().set("translate_tabs_to_spaces", True)
        v.settings().set("tab_size", 4)
        v.settings().set("word_wrap", True)
        # Native continuation indentation also shifts the inline cell border.
        v.settings().set("indent_subsequent_lines", False)
        v.settings().set("wrap_width", 0)
        v.assign_syntax("Packages/SublBook/SublBook.sublime-syntax")
        refresh_scheme(self)
        v.settings().set("highlight_line", False)
        v.settings().set("draw_indent_guides", False)
        v.settings().set("line_padding_top", 0)
        v.settings().set("line_padding_bottom", 0)
        v.run_command(COMMAND + "_mode", dict(nav=True))
        if restored:
            # Session buffers retain the text and selection, but lose named
            # regions, change listeners and all renderer decorations.
            projection.bind_regions(self)
            self.draw()
        else:
            self.replace(self.model.keys(), self.model.keys()[0])
        # LSP reads the syntax and projects code regions when the URI changes.
        self.set_notebook_path()
        v.clear_undo_stack()
        self.changes = projection.Changes(self)
        # The first viewport has already been painted.
        self.motion.size = tuple(map(int, v.viewport_extent()))

    def replace(self, keys, target):
        projection.replace(self, keys, target)

    def focus(self, key, scroll=True):
        selection.focus(self, key, scroll)

    def current(self):
        return selection.current(self)

    def align_cell(self):
        selection.align_cell(self)

    def body(self):
        return projection.body(self)

    def sync(self):
        return projection.sync(self)

    def backup(self):
        persistence.backup(self)

    def draw(self):
        self.redraw = False
        if self.view.is_valid() and BOOKS.get(self.view.id()) is self:
            resizing = self.motion.held is not None
            if resizing:
                self.motion.release()
            # Respond quickly to the next drag after opening, scrolling or
            # editing. Return to the normal idle rate after a quiet second.
            self.motion.active_until = monotonic() + 1
            self.status()
            self.renderer.draw()
            if resizing:
                sync_height(self)

    def rebuild(self):
        self.renderer.clear()
        self.renderer = Renderer(self)
        self.draw()

    def clear_marker(self, body=None):
        # Programmatic revert_hunk bypasses command listeners. Never leave a
        # synthetic diff in a writable editor.
        self.view.set_reference_document(self.body() if body is None else body)
        self.marker_state = None

    def modified(self):
        if self.muting:
            return
        self.sync()
        self.changed(immediate=True)

    def changed(self, *, immediate=False):
        self.revision += 1
        if immediate:
            # Reposition continuation spacers before Sublime displays the edit.
            self.draw()
        else:
            self.status()
            self.schedule()
        revision = self.revision
        sublime.set_timeout(
            lambda: (
                persistence.backup(self, background=True)
                if revision == self.revision and BOOKS.get(self.view.id()) is self
                else None
            ),
            650,
        )

    def status(self):
        label = os.path.basename(self.path) if self.path else "Untitled.ipynb"
        name = ("● " if self.saved != self.revision else "") + label
        if self.view.name() != name:
            self.view.set_name(name)
        status = self.invalid or (
            (self.session.choice or {}).get("label", "Select Python")
            + " · "
            + self.session.state
        )
        if self.view.get_status("subl_book") != status:
            self.view.set_status("subl_book", status)

    def schedule(self):
        if not self.redraw:
            self.redraw = True
            sublime.set_timeout(self.draw_scheduled, FRAME_MS)

    def draw_scheduled(self):
        # Preview completions and kernel updates can share the release draw.
        # Text commands and immediate edits still call draw() directly.
        if self.redraw and self.motion.held is None:
            self.draw()

    def edit_markdown(self, key):
        if key not in self.markdown_previews:
            return
        self.markdown_previews.pop(key)
        if key in self.model.parts.indices:
            _, _, start, end = self.model.parts[self.model.parts.indices[key]]
            self.view.unfold(R(start, end))
            if self.view.is_read_only() and self.current() == key:
                self.focus(key, scroll=False)
        self.schedule()

    def preview_markdown(self, key):
        if not pref("markdown_preview", True):
            return
        source = text(self.model.cells[key]["source"])
        if not source.strip():
            return
        try:
            markup = render_markdown(source, self.renderer.measure().columns)
        except ImportError:
            sublime.status_message(
                "SublBook • Install mdpopups with Package Control to preview Markdown"
            )
            return
        except Exception as exc:
            sublime.status_message("SublBook • Markdown preview unavailable: " + str(exc))
            return
        if markup.strip():
            self.markdown_previews[key] = source
            if self.current() == key:
                self.focus(key, scroll=False)
                self.align_pending = True
            self.schedule()

    def copy(self, key, i):
        outputs = self.model.cells[key].get("outputs", [])
        if i < len(outputs):
            self.session.worker.send("copy", key=key, output=outputs[i])

    def folder(self):
        folders = self.view.window().folders()
        return (
            os.path.dirname(self.path)
            if self.path
            else (folders[0] if folders else str(Path.home()))
        )

    def choose(self, after):
        self.session.pending = after
        self.session.worker.send("discover", folder=self.folder())

    def selected(self, choice):
        if (
            self.session.choice != choice
            and self.session.choice
            and self.session.state != "Stopped"
        ):
            if not sublime.ok_cancel_dialog(
                "Switching kernels will clear live variables. Saved outputs will remain.",
                "Switch",
            ):
                return
        previous_exe = (self.session.choice or {}).get("exe")
        self.session.choice = choice
        # Pyrefly reads the interpreter at startup. Restart only the notebook
        # server, after publishing the new choice and before any queued run.
        if previous_exe != choice.get("exe") and self.view.settings().get("lsp_active"):
            self.view.run_command("lsp_restart_server", {"config_name": "SublBook"})
        after = self.session.pending
        self.session.pending = None
        if after:
            after()
        else:
            self.submit("start")

    def submit(self, op, cells=None):

        self.session.submit(op, self.folder(), cells)
        self.schedule()

    def finish_execution(self):
        self.session.finish()
        self.schedule()

    def action(self, action, key=None):
        if action == "noop":
            return
        if action == "select_cell_source":
            key = self.current()
            self.edit_markdown(key)
            _, _, start, end = self.model.parts[self.model.parts.indices[key]]
            self.view.sel().clear()
            self.view.sel().add(R(start, end))
            return
        if action == "helper":
            self.finish_execution()
            self.session.worker.close()
            self.session.worker = Worker(self)
            self.session.busy = 0
            self.saving = False
            self.session.state = "Stopped"
            self.rebuild()
            self.schedule()
            return
        if action == "interrupt":
            self.session.worker.send("interrupt")
            return
        if action in ("restart", "stop"):
            if self.session.choice and sublime.ok_cancel_dialog(
                "This clears the kernel’s live variables.",
                "Restart" if action == "restart" else "Shut Down",
            ):
                self.submit(action)
            return
        if action in ("first", "last"):
            if self.invalid or not self.model.parts:
                return
            target = self.model.parts[0 if action == "first" else -1][0]
            if action == "last" and self.view.settings().get("subl_book_command"):
                # show() animates through intermediate cells. Jump directly
                # to the end and let the renderer follow late output heights.
                self.focus(target, scroll=False)
                self.align_pending = False
                self.renderer.jump_to_bottom()
                self.schedule()
            else:
                self.focus(target)
            return
        if action in ("next", "previous") and not self.invalid:
            parts = self.model.parts
            at = parts.indices.get(key or self.current())
            if at is None:
                return
            if not self.view.settings().get("subl_book_command"):
                self.view.run_command(COMMAND + "_mode", dict(nav=True))
            target = at + (1 if action == "next" else -1)
            self.focus(parts[max(0, min(target, len(parts) - 1))][0])
            return
        if not self.sync():
            sublime.status_message(self.invalid)
            return
        if action in ("save", "save_as"):
            persistence.save(self, action == "save_as")
            return
        if action == "kernel":
            if self.session.busy:
                sublime.status_message("Interrupt execution before changing the kernel.")
                return
            self.choose(None)
            return
        keys = self.model.keys()
        k = key or self.current()
        if k not in keys:
            return
        i = keys.index(k)
        cell = self.model.cells[k]
        if action in ("run", "advance", "run_add", "all"):
            if self.session.busy and (action == "all" or cell["cell_type"] == "code"):
                sublime.status_message("SublBook is busy. Wait or interrupt the current run.")
                return
            todo = [
                dict(cell=c, source=text(self.model.cells[c]["source"]))
                for c in (keys if action == "all" else [k])
                if self.model.cells[c]["cell_type"] == "code"
            ]
            if todo:
                if not self.session.choice:
                    self.choose(lambda: self.action(action, k))
                    return
                self.submit("run", todo)
            if action in ("advance", "run_add") or (
                action == "run" and cell["cell_type"] == "markdown"
            ):
                self.view.run_command(COMMAND + "_mode", dict(nav=True))
            if action != "all" and cell["cell_type"] == "markdown":
                self.preview_markdown(k)
            if action == "run_add" or (action == "advance" and i == len(keys) - 1):
                self.action("add", k)
            elif action == "advance":
                self.action("next", k)
        elif action == "fold":
            self.folded.symmetric_difference_update([k])
            self.schedule()
        elif action == "clear" and cell["cell_type"] == "code":
            self.session.failed.discard(k)
            self.session.forget(k)
            self.session.revisions[k] += 1
            self.renderer.outputs.forget(k)
            cell.update(outputs=[], execution_count=None)
            self.changed()
        elif action in ("above", "add", "markdown", "delete", "up", "down"):
            target = k
            if action == "delete":
                self.structural.add(k)
                keys.remove(k)
                if not keys:
                    keys.append(self.model.add(blank()))
                target = keys[min(i, len(keys) - 1)]
            elif action in ("up", "down"):
                j = i + (1 if action == "down" else -1)
                if j not in range(len(keys)):
                    return
                keys[i], keys[j] = keys[j], keys[i]
            else:
                target = self.model.add(blank("markdown" if action == "markdown" else "code"))
                keys.insert(i if action == "above" else i + 1, target)
            self.replace(keys, target)
            self.changed()

    def receive(self, t):
        ev = t["event"]
        if ev == "choices":
            choices = t["choices"]
            w = self.view.window()

            def pick(i):
                if i == len(choices):
                    sublime.open_dialog(
                        lambda p: (
                            self.selected(dict(label=Path(p).parent.parent.name, exe=p))
                            if p
                            else None
                        )
                    )
                elif i >= 0:
                    self.selected(choices[i])

            w.show_quick_panel(
                [[c["label"], c["exe"]] for c in choices]
                + [["Choose interpreter…", "Select a trusted Python executable"]],
                pick,
            )
        elif ev == "saved":
            self.path, self.digest, self.saved = t["path"], t["sha"], t["revision"]
            if self.revision == self.saved:
                self.known = set(self.model.keys())
                self.structural.clear()
            self.set_notebook_path()
            self.saving = False
            self.backup()
            self.status()
            sublime.status_message("SublBook • Saved " + self.path)
            if self.closing and self.revision == self.saved:
                self.view.close()
            self.closing = False
        elif ev == "copy":
            sublime.set_clipboard(t.get("text", ""))
            sublime.status_message("SublBook • Copied available data")
        elif ev == "render":
            if self.renderer.outputs.complete(t):
                self.schedule()
        elif ev in ("error", "lost"):
            if t.get("op") == "render":
                if self.renderer.outputs.complete(
                    dict(key=t["key"], text="Preview unavailable • " + t["message"])
                ):
                    self.schedule()
                return
            if t.get("op") == "save" or ev == "lost":
                self.saving = self.closing = False
            if ev == "lost" or (self.session.running and not t.get("op")):
                self.finish_execution()
            if ev == "lost":
                self.session.state = "Disconnected"
                self.session.busy = 0
            sublime.error_message("SublBook\n" + t["message"])
        elif ev == "finished":
            self.session.busy = max(0, self.session.busy - 1)
            self.finish_execution()
        elif ev == "state":
            self.session.state = t["state"]
            self.schedule()
        elif t.get("cell") in self.model.cells:
            k = t["cell"]

            if ev in ("begin", "clear"):
                self.folded.discard(k)
                self.renderer.outputs.forget(k)
            self.session.apply(self.model.cells, t)
            self.changed()


def new_notebook():
    return dict(
        nbformat=4,
        nbformat_minor=5,
        metadata={"kernelspec": dict(name="python3", display_name="Python 3", language="python")},
        cells=[blank()],
    )


def read_notebook(path):
    raw = Path(path).read_bytes()
    source = raw.decode("utf-8-sig")
    # Preserve the original digest even for a zero-byte file.
    book = json.loads(source) if source.strip() else new_notebook()
    digest = hashlib.sha256(raw).hexdigest()
    return book, digest


def restore_book(v):
    """Reattach a hot-exit scratch tab without replacing its contents."""
    if not v.is_valid() or v.id() in BOOKS or v.is_loading() or v.file_name():
        return
    settings = v.settings()
    if not v.is_scratch() or not settings.get(COMMAND) or (
        COMMAND == "subl_book" and settings.get("subl_book_next")
    ):
        return
    path = settings.get("subl_book_path") or None
    name = settings.get("subl_book_recovery")
    try:
        backup = RECOVERY / name if name and Path(name).name == name else None
        if backup and backup.is_file():
            data = json.loads(backup.read_text(encoding="utf-8"))
            if data["path"] != path or data.get("body"):
                raise ValueError("Draft contains unmatched edits")
            book, digest = data["book"], data["digest"]
        else:
            backup = None
            if not path or v.name().startswith("● "):
                raise ValueError("Missing notebook draft")
            book, digest = read_notebook(path)
        model = Model(book)
        if model.compose(model.keys()) != v.substr(R(0, v.size())):
            raise ValueError("Notebook source differs from the restored tab")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        v.set_status("subl_book", "SublBook • Tab left unchanged: " + str(error))
        return
    doc = Notebook(v, model, path, digest)
    if backup:
        doc.recovery = backup
        doc.saved = -1
    doc.init(restored=True)


def open_book(window, path=None, original=None, backup=None):
    if not window or not window.is_valid():
        return
    if path:
        path = os.path.realpath(path)
        for doc in BOOKS.values():
            if doc.path == path:
                doc.view.window().focus_view(doc.view)
                if original and not original.is_dirty():
                    original.close()
                return
    try:
        if backup:
            data = json.loads(backup.read_text(encoding="utf-8"))
            book = data["book"]
            digest = data["digest"]
        elif path and (original is None or Path(path).exists()):
            book, digest = read_notebook(path)
        else:
            book = new_notebook()
            digest = None
        if original and (not original.is_valid() or original.is_dirty()):
            return
        if original:
            for other in BOOKS.values():
                if other.view == original:
                    return
        model = Model(book)  # Validate before creating a tab.
        v = window.new_file()
        doc = Notebook(v, model, path, digest)
        if backup:
            doc.recovery = backup
        doc.init()
        if backup:
            doc.saved = -1
            if data.get("body"):
                # The last valid snapshot is in book. Keep any unassignable
                # edits available separately, including pre-region drafts.
                raw = window.new_file()
                raw.set_name("SublBook recovery — unassigned edits")
                raw.run_command("append", {"characters": data["body"]})
            doc.changed()
        if original and original.is_valid() and not original.is_dirty():
            original.close()
        window.focus_view(v)

        def focus_first():
            # A navigation command can run while the file is opening.
            if (
                v.is_valid()
                and not doc.revision
                and v.sel()
                and doc.current() == model.parts[0][0]
                and v.viewport_position()[1] == 0
            ):
                doc.focus(model.parts[0][0])

        sublime.set_timeout(focus_first, 180)
    except Exception as e:
        sublime.error_message("Could not open notebook. Original file unchanged.\n" + str(e))


_monitor = 0
_resize_watch = ResizeWatch()


def sync_height(doc):
    # A horizontal scrollbar can disappear when the last wide panel is
    # replaced, even in a later batch. Avoid treating that as another drag.
    width, height = map(int, doc.view.viewport_extent())
    if doc.motion.size and width == doc.motion.size[0]:
        doc.motion.size = (width, height)
        doc.renderer.viewport_height = height


def start_monitor():
    # A quick close/reopen may leave a callback from the previous notebook.
    global _monitor
    _monitor += 1
    _resize_watch.watch(None, resize_pressed, PROBE_MS)
    sublime.set_timeout(lambda token=_monitor: refresh_layout(token), PROBE_MS)


def resize_pressed(window):
    # An immediate wake can run before the first viewport change, even when
    # live resizing delays the pending timer. Replace that timer's chain.
    global _monitor
    if BOOKS and window == sublime.active_window():
        _monitor += 1
        refresh_layout(_monitor, resize_window=window)


def refresh_layout(token, watched=(), deadline=0, interval=0, *, resize_window=None):
    if token != _monitor:
        return
    if not BOOKS:
        _resize_watch.watch(None, resize_pressed, PROBE_MS)
        return
    now = monotonic()
    # Only read the last visible views' sizes between monitor passes.
    # Leave changes for the full pass, which checks visibility again and
    # starts the normal resize path on this same tick.
    if watched and now < deadline:
        for d in watched:
            v = d.view
            if BOOKS.get(v.id()) is not d or not v.is_valid():
                break
            if tuple(map(int, v.viewport_extent())) != d.motion.size:
                break
        else:
            remaining = round(1000 * (deadline - now))
            if remaining > 0:
                sublime.set_timeout(
                    lambda: refresh_layout(token, watched, deadline, interval),
                    min(interval, remaining),
                )
                return

    visible = []
    deferred = set()
    button_window = resize_window
    delay = IDLE_MS
    for d in list(BOOKS.values()):
        v = d.view
        window = v.window() if v.is_valid() else None
        if not window:
            continue
        group = window.get_view_index(v)[0]
        if group < 0 or window.active_view_in_group(group) != v:
            if d.motion.held is not None:
                d.motion.release()
                # Refresh at the actual size the next time the tab is visible.
                d.motion.until = now
            continue
        visible.append(d)
        if d.renderer.defer_resize and not d.invalid:
            deferred.add(window)
        changed, settled = d.motion.sample(tuple(map(int, v.viewport_extent())), now)
        if d.motion.dragging or (
            (changed or window == resize_window)
            and d.renderer.layout
            and not d.invalid
            and (d.motion.held is not None or pref("defer_resize", True))
        ):
            # A viewport change is also sufficient without an edge signal
            # (split dividers, animations and other platforms).
            if button_window is None:
                button_window = primary_button_down() and sublime.active_window()
            if d.motion.held is None:
                d.motion.held = HeldFrame(d.renderer)
            settled = d.motion.defer(now, window == button_window and not d.invalid)
        delay = min(delay, d.motion.interval(now))
        if d.motion.held is not None and not settled:
            # Native wrapping and the mounted decorations stay at their
            # previous width until the last size change has settled.
            continue
        if d.renderer.row_windows:
            delay = min(delay, FRAME_MS)
        if changed or settled or (not d.invalid and d.renderer.scrolled(now)):
            d.draw()
        elif (
            d.renderer.pending and not d.redraw and not d.invalid and not d.motion.until
        ):
            d.renderer.drain()
            if d.renderer.wrap_width.columns is not None:
                sync_height(d)
        if now >= getattr(d, "next_check", 0) and not d.motion.until:
            d.next_check = now + 0.5
            sync_keyboard(d)
            check_style(d)
        if (d.renderer.pending and not d.motion.until) or now < d.renderer.scroll_until:
            delay = min(delay, FRAME_MS)
    front = sublime.active_window() if deferred else None
    _resize_watch.watch(front if front in deferred else None, resize_pressed, PROBE_MS)
    if BOOKS:
        elapsed = int((monotonic() - now) * 1000)
        remaining = max(1, delay - elapsed)
        # Native annotations follow the viewport on its first resize step.
        # Probe visible deferred views even when idle, but keep maintenance
        # on its normal deadline.
        active = any(now < d.motion.active_until for d in visible)
        interval = PROBE_MS if deferred or active else ACTIVE_MS
        if visible and remaining > interval:
            deadline = now + delay / 1000
            sublime.set_timeout(
                lambda: refresh_layout(token, visible, deadline, interval), interval
            )
        else:
            sublime.set_timeout(lambda: refresh_layout(token), remaining)


def check_style(d):
    v = d.view

    if scheme_key(v) != d.scheme_key or (
        d.scheme_files and v.settings().get("color_scheme") not in d.scheme_files
    ):
        refresh_scheme(d)
        d.schedule()
    # Sublime may also reveal a fold without an explicit unfold command.
    if d.markdown_previews and not pref("markdown_preview", True):
        d.schedule()
    elif d.markdown_previews:
        folds = {(r.begin(), r.end()) for r in v.folded_regions()}
        if any(
            (start - 1, end + 1) not in folds
            for _, _, start, end in d.model.parts.selected(d.markdown_previews)
        ):
            d.schedule()

    if (
        d.renderer.defer_resize != pref("defer_resize", True)
        or d.renderer.layout != d.renderer.measure()
        or d.renderer.viewport_height != int(v.viewport_extent()[1])
    ):
        d.schedule()
