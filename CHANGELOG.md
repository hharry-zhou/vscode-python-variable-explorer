# Changelog

## 0.5.0 (2026-12-24)

- Added: values can be edited. Double-click a value or a cell; the assignment appears in the terminal.
- Added: pandas DataFrames and Series are shown as tables with their labels.
- Changed: vectors are shown as a table with one column instead of text.

## 0.4.0 (2026-12-24)

- Changed: the extension is now called *Variable Explorer for Python Scripts* (before: *Python Workspace Panel*).
  Uninstall the old extension before installing this version; settings and shortcuts stay valid.

## 0.3.0 (2026-12-24)

- Added: *Run in Dedicated Workspace Terminal* in a menu next to the run button. It runs each script
  in a terminal of its own; the table shows the variables of the selected terminal.
- Added: a click on a matrix shows it as a table with row and column numbers.
- Changed: in the wide layout, size and class are always visible; long values are cut.
- Fixed: arrays with fewer than 400 elements could be cut at the end.

## 0.2.0 (2026-12-24)

- Added: sections with the local variables of the script's functions at the end of their last call.

## 0.1.5 (2026-12-24)

- Fixed: a double click on the run button could open two terminals, one of them without connection
  to the table.
- Fixed: temporary files of ended sessions were left behind.
- Fixed: with another virtual environment active (`VIRTUAL_ENV`), its packages were mixed with those
  of the selected interpreter.
- Added: tests, MIT license and changelog.

## 0.1.4 (2026-12-24)

- Added: the local variables of `main()` are shown and can be used in the terminal.
- Fixed: the Python extension typed `conda activate` into the IPython prompt.

## 0.1.3 (2026-12-24)

- Added: compact layout for narrow views; a click on a row shows the full value.

## 0.1.2 (2026-12-24)

- Added: lines between rows and columns, and horizontal scrolling.

## 0.1.1 (2026-12-24)

- Fixed: crash in conda environments caused by missing `PATH` entries.
- Added: error message with details when Python crashes.

## 0.1.0 (2026-12-24)

- First version.
