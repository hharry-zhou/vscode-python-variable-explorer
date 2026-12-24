# Changelog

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
