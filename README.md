# Python Workspace Panel

VS Code extension (prototype) that runs Python scripts like MATLAB: one button starts the
script, all output appears in a terminal, and a view shows every variable with its value,
size and class. The variables stay after the script ends; commands typed in the terminal
update the view as well.

## How it works

- **Run in Workspace** (circle play button in the editor title of a Python file) saves the
  file and starts `python/runner.py` as the process of the terminal *Python Workspace*.
  The runner runs the script in a persistent IPython shell and keeps the prompt open.
- After every executed cell the runner writes a JSON summary of the user variables to a
  temporary file; the extension watches it and fills the view **Workspace → Variables**.
- Pressing the button again types `%wsrun "<script>"` into the same terminal:
  modules below the workspace folder are imported fresh (edits take effect), the script
  folder is put first on `sys.path` (as with plain `python`), then IPython's `%run` executes
  the script. Its variables replace those of the same name; others stay.
- If the script has a function `main()`, its local variables are copied into the workspace when it
  ends, also after an error. They can be used at the prompt and are removed before the next run.
- **Clear Workspace** (button in the view title) sends `%reset -f`.
- Typing `exit` in the terminal ends the session.
- Hidden in the view: names starting with `_`, modules, functions, classes, typing constructs.
- Click a row to see the full value (arrays up to 400 elements; larger ones show their first
  and last 10 elements per axis); click again to close it.
- The layout follows the width of the view: four columns (Name, Value, Size, Class) from 480 px,
  e.g. in the bottom panel; below that, e.g. in the side bar, Name and Value only, with size and
  type in grey in front of the value.

## Requirements

- IPython in the Python interpreter used (`python -m pip install ipython`).
- Interpreter: setting `workspacePanel.pythonPath`; if empty, the interpreter selected in the
  Python extension; else `python` from PATH.
- Conda environments: the terminal gets the PATH entries of `conda activate` (`<prefix>`,
  `Library\bin`, ...). Without them Windows may load wrong DLLs, and Python crashes at the first
  numpy matrix product (exit code 0xC06D007F). Scripts in `activate.d` of the environment are
  not run.
- If the Python process crashes, the terminal closes and an error message with the exit code
  appears; *Show Details* shows the Python stack written by `faulthandler`.

## Install

```powershell
python build_vsix.py
code --install-extension vscode-workspace-panel-<version>.vsix --force
```

Then reload the window (*Developer: Reload Window*). To uninstall: Extensions view →
*Python Workspace Panel* → Uninstall.

For development, open this folder in VS Code and press F5 (*Run Extension*): a second window
with the extension loaded opens.

Optional: F5 as run key for Python files (keybindings.json):

```json
{ "key": "f5", "command": "workspacePanel.run", "when": "editorLangId == python && !inDebugMode" }
```

## Limits

- The view updates when a run or command has finished, not while a script is running.
- Local variables of functions other than `main()` are not visible.
- `plt.show()` blocks until the figure windows are closed, as with plain `python`.
