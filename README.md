# SublBook — Jupyter Notebooks for Sublime Text

Edit and run Jupyter notebooks directly in Sublime Text, with local Python kernels, inline plots, DataFrame tables, Markdown previews and code intelligence.

![Bike Share notebook in SublBook with a rendered Markdown table and equation, Python cells, a pandas DataFrame and a Matplotlib chart comparing weekday and weekend rides](docs/images/bike-share-preview.png)

## Installation

SublBook has been tested on macOS with Sublime Text 4 build 4215 and its Python 3.14 plugin host. Install Python 3 on your PATH and either `uv` or Python 3.10+ with `pip` and `venv`.

**Install with Package Control**

1. Open the Command Palette (`⌘⇧P` on macOS) and choose **Package Control: Install Package**. If Package Control is missing, choose **Tools → Install Package Control** first.
2. Search for **SublBook** and select it. If it isn't listed yet, run **Package Control: Add Repository**, enter `https://github.com/henrii77/SublBook`, then repeat **Install Package**.
3. Open an `.ipynb` file or choose **SublBook: New Notebook**. To try the included example, open **Preferences → Browse Packages** and select [SublBook Demo.ipynb](examples/SublBook%20Demo.ipynb) in `SublBook/examples`.
4. Choose **Set Up** when prompted. SublBook downloads Jupyter, pandas, Matplotlib and its other dependencies into a private environment. Your project environments stay unchanged.

In Goto Anything (`⌘P` on macOS), browse notebook previews and press Enter to open the selected file in SublBook. Press Esc to dismiss the preview.

Saved outputs appear when you open a notebook. To run the code yourself, [choose a kernel](#kernel).

## Commands

Open **Tools → Command Palette** (`⌘⇧P` on macOS) and type `SublBook`. Notebook commands start with `SublBook:` and preferences start with `Preferences: SublBook`. Open a notebook to see the cell and kernel commands.

| Command | What it does |
| --- | --- |
| Preferences: SublBook Settings | Edit SublBook preferences alongside the defaults. |
| Preferences: SublBook Key Bindings | View SublBook shortcuts alongside your own key bindings. |
| New Notebook | Create a blank notebook. |
| Rebuild View | Redraw the notebook while keeping the kernel running. |
| Open Notebook… | Choose an existing notebook. |
| Recover Draft… | Reopen an unsaved draft stored on this computer. |
| Save Notebook | Save cells, outputs and metadata to the notebook file. |
| Save Notebook As… | Save the notebook under a new name or location. |
| Run Cell | Run the selected code cell or preview Markdown. |
| Run Cell and Advance | Run the cell and select the next one, adding a cell at the end if needed. |
| Run Cell and Insert Below | Run the cell and insert a code cell below it. |
| Run All | Run all code cells in notebook order. |
| Previous Cell | Select the cell above. |
| Next Cell | Select the cell below. |
| Insert Code Above | Add a code cell above the selection. |
| Insert Code Below | Add a code cell below the selection. |
| Insert Markdown Below | Add a Markdown cell below the selection. |
| Move Cell Up | Move the selected cell up one position. |
| Move Cell Down | Move the selected cell down one position. |
| Delete Cell | Remove the selected cell and its outputs. |
| Toggle Output | Hide or show the selected cell’s output. |
| Clear Output | Remove the selected cell’s output and execution count. |
| Select Python Kernel | Choose the Python interpreter for this notebook. |
| Interrupt Kernel | Ask the kernel to stop the current execution. |
| Restart Kernel | Start a fresh session with no live variables. |
| Shut Down Kernel | Stop the notebook’s kernel. |
| Restart Helper | Restart SublBook’s background process if it stops responding. |

## Keybinds

SublBook opens in **navigation mode** with Jupyter-style cell shortcuts. A vertical stripe on the left marks the selected cell. Press `Enter` to edit its text and `Esc` to return to navigation.

The tables use macOS key names. `Option` is `Alt`. Press keys joined by `+` together and keys separated by spaces in sequence.

| Action | Shortcut | Mode |
| --- | --- | --- |
| Edit selected cell | `Enter` | Navigation |
| Return to navigation | `Esc` | Editing |
| Move by displayed row within a cell | `↑` / `↓` (hold `Shift` to select) | Editing |
| Select previous / next cell | `↑` / `↓` or `K` / `J` | Navigation |
| Jump to previous / next cell | `Ctrl+Option+↑` / `Ctrl+Option+↓` | Either |
| Run in place | `Cmd+Enter` (macOS) or `Ctrl+Enter` | Either |
| Run and advance | `Shift+Enter` | Either |
| Run and insert below | `Option+Enter` | Either |
| Run all | `Shift+Option+Enter` | Either |
| Insert code above / below | `A` / `B` | Navigation |
| Insert Markdown below | `M` | Navigation |
| Move cell up / down | `Option+↑` / `Option+↓` | Navigation |
| Delete cell without confirmation | `X` or `D D` | Navigation |
| Toggle output | `O` | Navigation |
| Interrupt / restart kernel | `I I` / `0 0` | Navigation |
| Undo / redo cell changes | `⌘Z` / `⌘⇧Z` or `Ctrl+Z` / `Ctrl+Shift+Z` | Navigation |
| Save / save as | `⌘S` / `⌘⇧S` | Either |
| Show Python hover info | `Ctrl+Option+H` | Either, with LSP |
| Show Python hover info | `Shift+K` | Navigation, with LSP |
| Go to definition / find references | `F12` / `Shift+F12` | Either, with LSP |

<details>
<summary>Vintage shortcuts</summary>

SublBook automatically uses Vintage inside cells when Sublime Text’s built-in **Vintage** package is enabled. When it’s disabled, cells use standard text editing. The standard notebook navigation shortcuts work in both cases. Each time you press `Enter` to edit a cell, you start in insert mode, even if `vintage_start_in_command_mode` is enabled.

Press `Ctrl+[` to enter Vintage normal (command) mode. Use `i` to resume typing. `Esc` returns directly to notebook navigation from insert, normal or visual mode.

Vintage motions stay within the current cell. `gg` and `Shift+G` jump to its start and end without scrolling the notebook. With Vintage control keys enabled, `Ctrl+D` and `Ctrl+U` move the caret half a page down or up within the cell and keep the notebook view fixed. Use `j` and `k` to move by displayed row in normal mode. Wrapped rows count separately. The caret remembers its horizontal position across shorter lines. Press `Esc` first to use `j` and `k` to move between cells.

With Vintage enabled, **cell navigation** also supports `gg` for the first cell and `Shift+G` for the last. `Shift+G` scrolls to the bottom of the notebook, including the last output. Scrolling away cancels the jump while previews are loading. Press `Ctrl+W` then `v` for two side-by-side panes, or `Ctrl+W` then `q` to close the current pane.

These additional shortcuts work in Vintage command mode.

| Action | Shortcut |
| --- | --- |
| Insert code above / below | `Space n a` / `Space n b` |
| Insert Markdown below | `Space n m` |
| Move cell up / down | `Space n Shift+K` / `Space n j` |
| Delete cell | `Space n d` |
| Run all | `Space n r` |
| Select Python kernel | `Space n k` |
| Interrupt kernel | `Space n i` |
| Restart kernel | `Space n Shift+R` |
| Shut down kernel | `Space n s` |
| Toggle / clear output | `Space n o` / `Space n c` |

</details>

## Language support

SublBook currently runs **Python only**. Press `Ctrl+Enter` on a Markdown cell to preview it or `Enter` to edit the source. Markdown previews use `mdpopups` from Package Control. SublBook renders math with Matplotlib without starting a kernel.

Markdown previews wrap long web addresses while preserving the link destination. Pipe tables with a header and separator row use the same grid as DataFrame outputs. Use the arrows above a table to page through columns or move between groups of 25 rows. Editing the cell reveals the original Markdown.

For Python hover information, definitions and references, install Sublime’s **LSP** package and make `pyrefly lsp` available on your PATH. You can also set `command` in `Packages/User/SublBook.sublime-settings` to point to your Pyrefly executable. Pyrefly analyzes code cells in notebook order. When the language server starts, SublBook passes the selected Python interpreter or falls back to its bundled Python if installed. An explicit `settings.python.pythonPath` in SublBook’s LSP configuration takes precedence. Selecting a different Python interpreter automatically restarts the SublBook language server so Pyrefly can resolve imports in the new environment.

## Kernel

Each notebook has its own local Python session. Only run notebooks and interpreters you trust. Code runs with your usual file and network permissions.

**Use SublBook’s bundled Python**

1. Open a notebook and choose **SublBook: Select Python Kernel** from the Command Palette.
2. Select **SublBook • bundled Python**. It includes pandas and Matplotlib.
3. Press `Ctrl+Enter` to run a cell or choose **SublBook: Run All** to run the demo. The kernel starts on the first run.

**Use your project’s Python**

Activate your project’s virtual environment and install `ipykernel` in it.

```sh
python -m pip install ipykernel
```

Choose **SublBook: Select Python Kernel** and pick the project interpreter. If it isn’t listed, browse to its executable, such as `.venv/bin/python` on macOS. Install any packages your notebook imports in that same environment.

Cells share variables until you restart, switch or shut down the kernel. Closing the notebook also stops the session. Saved outputs and execution counts can remain visible after a restart, so rerun earlier cells to recreate their variables.

## Notebook layout

Use **Preferences: SublBook Settings** to adjust the layout. The defaults leave 24 px above the first cell (`notebook_top_padding`), 24 px on each side (`cell_margin`) and 16 px inside cells (`cell_padding`). Set `active_cell_indicator` to `"none"` to hide the stripe. Use `cell_border` and `markdown_preview` to toggle borders and rendered Markdown independently.

While you resize the window or a pane, SublBook keeps the previous cell width and line breaks. A narrower pane clips the right edge and may briefly show a horizontal scrollbar. A wider pane exposes more notebook background.

On macOS, SublBook checks for a press on the active window’s left or right edge so it can hold the frame before the first resize step. It keeps the layout through pauses and direction changes, then redraws on release. Other size changes use a short adaptive delay. Editing or clicking in the notebook applies the new layout immediately. Set `"defer_resize": false` in **Preferences: SublBook Settings** for live resizing.

**SublBook: Rebuild View** recreates decorations while keeping the kernel running. Closing the notebook or reloading the plugin ends the session.

## Development

For development, use a Git checkout in place of the Package Control installation. If you installed SublBook through Package Control, remove it with **Package Control: Remove Package** first. Open **Preferences → Browse Packages** and clone the repository there as `SublBook`. On macOS, run the following in Terminal.

```sh
cd "$HOME/Library/Application Support/Sublime Text/Packages"
git clone https://github.com/henrii77/SublBook.git SublBook
```

Open a notebook and choose **Set Up** if prompted. Save open notebooks before reloading the plugin. To check a UI change, restart Sublime Text, reopen the demo and try running, editing and saving a copy.

| Files | Responsibility |
| --- | --- |
| [sublbook.py](sublbook.py) | Sublime command registration and dispatch. |
| [core](core/) | Notebook data, cell identities, persistence and runtime settings. |
| [editor](editor/) | Notebook lifecycle, buffer projection, selection and Sublime events. |
| [rendering](rendering/) | Cell layout, themes, Markdown previews, text wrapping, tables and output rendering. |
| [kernel](kernel/) | Session state, environment selection and worker communication. |
| [backend/worker.py](backend/worker.py) | Kernel discovery, execution and notebook file handling. |
| [backend/setup_env.py](backend/setup_env.py) and [requirements.txt](backend/requirements.txt) | Private environment setup and dependencies. |
| [notebook_minimap.py](notebook_minimap.py) | Minimap visibility for notebook windows. |
| [notebook_lsp.py](notebook_lsp.py) | Pyrefly integration. |
| [Default.sublime-commands](Default.sublime-commands) and [Default.sublime-keymap](Default.sublime-keymap) | Command Palette entries and keyboard shortcuts. |

### Rendering and resize behavior

SublBook checks visible panes every 64 ms at rest and every 32 ms for one second after a redraw. When only some rows have spacers, the interval drops to 16 ms. With deferred resizing, SublBook sets the native wrap column when it draws the cells. This keeps line breaks in place even if the window snaps to a new size before the first resize callback. Sublime controls the actual timing.

With deferred resizing, visible panes get an extra viewport check every 8 ms between full passes. On macOS an independent async timer checks the primary mouse button at the same interval. Only a new press triggers a check against the bounds of the window under the pointer. A side-edge press in Sublime wakes the main thread to pin visible source-line borders. Moving an existing selection to the edge does not trigger this check.

If the initial press is missed, window geometry is unavailable, or a pane divider moves, a viewport change still starts the hold. In that case annotations can follow the viewport until the first callback. During a drag the monitor checks for release every 4 ms and requests a redraw on that pass.

For keyboard resizing, animations and systems without a button signal, SublBook waits for 50 ms of stable size when mounted cells have wrapped lines or the notebook has more than 64 cells. This covers a slow first animation step. In smaller notebooks without wrapped lines, an isolated change waits 15 ms. Repeated changes up to 50 ms apart use twice the latest interval, limited to 32–50 ms.

At the final width, SublBook removes obsolete wrap decorations before changing the native wrap column. It paints visible cells, including any newly exposed by shorter lines, before spending spare time on neighboring cells.

Notebooks above 64 cells keep the visible cells and eight neighbors on either side mounted. With live resizing enabled, SublBook targets 3 ms checks and narrows this to two neighbors on each side during the drag. Frames follow the viewport while measured text fits. Wrapped lines reuse native anchors when their source and measured positions still match. Live resizing waits for 140 ms at a stable width before the full refresh. In both modes, offscreen batches target 6 ms. A single expensive cell can exceed this budget.

In tall cells of at least 96 lines, SublBook first checks that every line fits without wrapping. It can then keep line spacers near the viewport during cell navigation and resize. Editing at a stable width restores the full set of spacers. The right margin keeps the notebook canvas color throughout the drag.

New rich outputs reserve estimated space while loading. Image heights are cached on revisits. The scrollbar can change as actual heights become known. Visible previews take priority among queued jobs, with up to four requests in flight. Stream previews use a local prefix while copying and saving retain the full output.

A single edit inside a cell updates its source and shifts positions in blocks of 128 cells. Multi-range edits, boundary changes, mini-diff mode, execution and saving use full validation. Timed recovery writes run in the background. Closing a notebook finishes its recovery synchronously.

### Measuring performance

- [tools/wrap_benchmark.py](tools/wrap_benchmark.py) measures wrapped code and text during resizing. Use `mode="snap"` to verify text positions before the first callback and `mode="deferred"` to count redraws during 60 split changes, time the first redraw after the last change and verify the final layout. Use `mode="deferred", scenarios=("edge",)` for six widening steps with a delayed second step over the Angle autolink cell in SublBook Edge Cases. Set `"defer_resize": false` in the benchmark package for live resize comparisons. The [first-response benchmark](docs/resize-latency.md) separates the wait for a redraw from the work to render it and reports the CPU cost. The [resize comparison](docs/resize-columns.md) covers the original renderer, main and the experimental branch. The [first wrapped-line experiment](docs/wrapped-resize.md) explains the cache and visual checks.
- [tools/resize_benchmark.py](tools/resize_benchmark.py) changes an actual Sublime split width on the event loop. See the [native-first experiment](docs/native-first.md) and the [original resize report](docs/performance.md) for comparison data and limitations.
- [tools/native_validation.py](tools/native_validation.py) checks cell positions, wrapped text, scrolling, native editing and spacer counts. It can also time edits next to wrapped lines.
- [tools/benchmark.py](tools/benchmark.py) times nine simulated width changes in a 200-cell scratch notebook and checks the final geometry of mounted cells.
- [tools/scale.py](tools/scale.py) runs in the Sublime console with the [comparison package](tools/compare.py) installed. It times 21 inserts and direct redraws per size from 10 through 10,000 cells. It checks source, Unicode edits, undo, redo and position consistency. Both editor benchmarks briefly block Sublime. They exclude deferred work and screen presentation.
- Run `"$PYTHON" tools/scale_io.py` with the interpreter below to check 100 MB saves, reloads and recovery snapshots in temporary directories. This exercises the file and model code outside Sublime, excluding transport and view setup.

### Running tests

After **Set Up** finishes, run the unit and integration tests from the repository root. On macOS, use the Python interpreter SublBook installed alongside the Packages directory.

```sh
PYTHON="$HOME/Library/Application Support/Sublime Text/SublBook/environment/bin/python"
"$PYTHON" -m unittest discover -s tests
"$PYTHON" tests/integration.py
```

The integration test starts local kernels and uses a temporary directory to check execution, interruption, restart, rich output, saving and file conflicts.

## License

[MIT](LICENSE)
