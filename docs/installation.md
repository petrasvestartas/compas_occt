# Installation

## Stable

```bash
pip install compas_occt
```

`compas_occt` requires Python 3.12 or newer and COMPAS 3 (`compas>=3,<4`). It registers its
COMPAS plugins through the `compas.plugins` entry-point group, so it must be *installed* (a
regular or editable install), not just put on `sys.path`.

`compas_occt` and `compas_occ` implement the same COMPAS plugins at the same priority. Install
only one of them in an environment: with both, COMPAS raises a `PluginConflictError`.

Several examples use the COMPAS Viewer for visualisation.
To install `compas_viewer` in the same environment

```bash
pip install compas_viewer
```

## Development

Build from a local clone of the repo.

```bash
git clone https://github.com/petrasvestartas/compas_occt.git
cd compas_occt
pip install -ve .
```

### Build requirements

A C++17 compiler, CMake ≥ 3.15, and Ninja. On Windows, run the command from a Visual Studio
"x64 Native Tools" prompt (or after calling `vcvars64.bat`).

The first build downloads and compiles OCCT 8 from source (~30–60 min). It is then cached in
`external/occt`, so later builds take only a few minutes.

### With [uv](https://github.com/astral-sh/uv)

The development environment is locked in `uv.lock`:

```bash
uv sync --group dev            # add --group docs / --group viz as needed

uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest
uv run --group docs mkdocs serve
```

To run the viewer examples on Python 3.14, also `uv pip install compas_viewer` and apply the
one-line upstream fix with `python tools/patch_compas_viewer.py` (idempotent; only needed for the
visualisation examples, not the core API).