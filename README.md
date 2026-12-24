# Variable Explorer for Python Scripts

A VS Code extension that brings the MATLAB workspace to Python: start a script with one button,
read its output in a normal terminal, and see all its variables in a table.

VS Code normally shows variable values only in the debugger or in the Jupyter window. This
extension needs neither breakpoints nor notebooks.

![The variable table in a wide view and in a narrow view](docs/table.png)

## Features

- **One button to run:** the script is saved and started, and its output appears in the terminal.
- **Variables stay:** after the script has ended, you can keep working with them in the terminal
  (IPython). The table updates after every command.
- **Works with `main()`:** the local variables of `main()` are shown too.
- **Looks into functions:** below the table, each function of the script has a section with its
  local variables at the end of its last call.
- **Several scripts at once:** a script can get a terminal of its own. The table shows the variables
  of the terminal you select.
- **Useful after errors:** the variables up to the error remain visible.
- **Edits take effect:** changed modules of your project are imported again on every run.
- **Arrays and DataFrames as tables:** a click shows a NumPy vector or matrix with row and column
  numbers, a pandas DataFrame or Series with its labels.
- **Values can be edited:** double-click a number, a text or a cell and type a new value.
- **Fits the available space:** four columns in a wide view, a compact two-column layout in the
  side bar. All columns stay visible; long values are cut and shown in full on a click.

## Requirements

- VS Code 1.90 or newer
- Python 3.10 or newer with IPython (`python -m pip install ipython`)

Developed on Windows with a conda environment. The automatic tests also run on Linux, but there the
extension has not yet been used in VS Code itself. macOS is untested.

## Installation

1. Download the `.vsix` file from the
   [latest release](https://github.com/hharry-zhou/vscode-python-variable-explorer/releases/latest).
2. In VS Code, run *Extensions: Install from VSIX...* from the command palette and select the file.
3. Run *Developer: Reload Window*.

Up to version 0.3.0 the extension was called *Python Workspace Panel*. VS Code treats the new name as
another extension, so uninstall the old one first. Settings and keyboard shortcuts stay valid.

To build the file yourself, run `python build_vsix.py` in this folder. Node.js is not needed.

## Usage

1. Open a Python file and click **Run in Workspace** (circle with play symbol, top right).
2. Open **Workspace** in the activity bar to see the variables. The view can be dragged to the
   bottom panel or to the right side bar.
3. Click a row to see the full value; click its name to close it again.
4. Double-click a value to edit it. **Enter** assigns the new value; **Esc** or a click elsewhere cancels.
5. Click a function name below the table to see the local variables of its last call.

| Action | How |
| --- | --- |
| Run again, or run another script | **Run in Workspace**; it uses the same terminal |
| Run in a terminal of its own | **Run in Dedicated Workspace Terminal** in the menu of the small arrow next to the run button; running the same file this way again reuses its terminal |
| Switch between terminals | Click a terminal; the table shows its variables, and the title of the view shows the name of the script |
| Use the variables | Type in the terminal, e.g. `samples.max()` |
| Delete all variables | **Clear Workspace** above the table; affects only the terminal shown there |
| End the session | Type `exit` or close the terminal |

To run Python files with F5, add this to `keybindings.json`. It replaces F5 as the key that starts
the debugger for Python files:

```json
{ "key": "f5", "command": "workspacePanel.run", "when": "editorLangId == python && !inDebugMode" }
```

### Editing values

The input is a Python expression, so `2.5`, `np.pi / 2` and `gain * 3` all work, and texts need quotes.
The extension types the assignment into the terminal, e.g. `matrix[0, 1] = 2.5`. You can copy it from
there into your script. If Python reports an error, the value stays and a message shows the error.

Numbers, texts, `True`/`False`, `None`, lists, tuples, dicts and sets of these, and the cells of arrays,
DataFrames and Series can be edited. The script file is not changed, so the next run sets the
original values again.

### Python interpreter

The extension uses the interpreter selected in the Python extension. To use a different one, set
`workspacePanel.pythonPath`. A change applies to the next session, so type `exit` first.

## Limits

- The table updates when a script or command has finished, not while it is running.
- `plt.show()` blocks until the figure windows are closed, as with plain `python`.
- Function sections cover the functions defined at the top level of the started script. Methods,
  nested functions, generators, decorated functions and functions of imported modules are left out.
  In scripts that import numba, only `main()` is covered.
- Calls in other processes (`multiprocessing`, joblib) are not recorded. To look into such a function,
  switch parallel execution off for a run.
- Function sections are for viewing only; the variables cannot be used in the terminal. An array
  or list that was changed after the call is shown with its current content. An object that no
  longer exists is shown as `<ClassName>`.
- Recording the local variables takes about 1 µs per function call, which is noticeable only with
  millions of calls. The arrays of each function's last call stay in memory until the run ends.
- Every terminal is a separate Python process with its own memory; variables are not shared.
- Modules, functions, classes and names starting with `_` are hidden.
- Long values are shortened. Matrices and DataFrames show up to 40 columns and 2000 elements (at most
  200 rows), vectors and Series up to 400 elements; larger ones show their first and last rows and
  columns. Arrays with three or more axes are shown as text.
- Edit values only while the terminal waits for input; otherwise the assignment runs afterwards.
- An array keeps its element type: `2.5` becomes `2` in an array of integers. DataFrames follow the
  rules of pandas, which may change the type of the column or refuse the value.
- Function sections, read-only arrays, memory-mapped files, arrays with three or more axes, other
  objects and values longer than 1000 characters cannot be edited in the table.

## Troubleshooting

- **The table is empty:** the script may still be running or waiting for an open figure window.
- **The terminal closes immediately:** Python has crashed. An error message shows the exit code;
  *Show Details* shows where in the code it happened.
- **"IPython is not installed":** install it in the interpreter named in the message.

## How it works

| File | Task |
| --- | --- |
| `extension.js` | Button, terminal and table |
| `python/runner.py` | Runs the script in IPython and collects the variables |
| `build_vsix.py` | Builds the installation package |
| `build_icons.py` | Draws the icons of the run button and its menu (`media/icons.woff`) |
| `package.json` | Commands, view and settings of the extension |

1. The button starts `runner.py` as the process of the terminal. The runner executes the script in
   an IPython shell that stays open.
2. After every run or command, the runner writes a summary of the variables to a temporary JSON
   file. The extension watches this file and updates the table.
3. For further runs, the extension types `%wsrun "<script>"` into the terminal. This command
   removes the project's modules from memory and runs the script with IPython's `%run`. Variables
   from `main()` are deleted before the run; other variables stay until they are overwritten.

To reach local variables, the runner adds a hook to the end of `main()` and of the other functions
when it compiles the script. The file itself is not changed.

For conda environments, the extension adds the `PATH` entries that `conda activate` would set.
Without them, Windows may load the wrong DLLs, and Python can crash in numpy (exit code
0xC06D007F). Scripts in the environment's `activate.d` folder are not run.

## Development

Open this folder in VS Code and press F5 (*Run Extension*). A second window opens with the
extension loaded.

Tests (the first needs IPython and NumPy, and pandas for the checks of DataFrames; the second Node.js):

```powershell
python tests/test_runner.py
node tests/test_extension.js
```

GitHub Actions runs them on every push. For a new release:

1. Increase `version` in `package.json` and describe the changes in `CHANGELOG.md`.
2. Commit, then push a tag with the same version, e.g. `git tag v0.5.0` and
   `git push origin main v0.5.0`. GitHub Actions builds the package and publishes the release.

## License

[MIT](LICENSE)
