# Contributing

Bug reports and suggestions are welcome as [issues](https://github.com/hharry-zhou/vscode-python-variable-explorer/issues).
The section *How it works* in the [README](README.md#how-it-works) describes the structure of the code.

## Run from source

Open this folder in VS Code and press F5 (*Run Extension*). A second window opens with the
extension loaded.

## Tests

The first test needs IPython and NumPy, and pandas for the checks of DataFrames; the second needs Node.js:

```powershell
python tests/test_runner.py
node tests/test_extension.js
```

GitHub Actions runs them on every push.

## New release

1. Increase `version` in `package.json` and describe the changes in `CHANGELOG.md`.
2. Commit, then push a tag with the same version, e.g. `git tag v0.5.0` and
   `git push origin main v0.5.0`. GitHub Actions builds the package and publishes the release.
