"""Verify that a compas_occt wheel contains its typed native module and plugin entry points."""

from __future__ import annotations

import argparse
from pathlib import Path
from zipfile import ZipFile

NATIVE_MODULES = ("_occt",)

PLUGIN_MODULES = (
    "compas_occt.plugins.brep",
    "compas_occt.plugins.curves",
    "compas_occt.plugins.intersections",
    "compas_occt.plugins.surfaces",
)


def verify_wheel(wheel: Path) -> None:
    """Verify typed-package files, native extensions and entry points in ``wheel``."""
    with ZipFile(wheel) as archive:
        names = set(archive.namelist())
        entry_points = next((archive.read(name).decode() for name in names if name.endswith(".dist-info/entry_points.txt")), "")

    required = {"compas_occt/py.typed"}
    required.update(f"compas_occt/{module}.pyi" for module in NATIVE_MODULES)
    missing = sorted(required.difference(names))
    if missing:
        raise SystemExit(f"{wheel} is missing typed-package files: {missing}")

    missing_extensions = []
    for module in NATIVE_MODULES:
        prefix = f"compas_occt/{module}."
        if not any(name.startswith(prefix) and name.endswith((".so", ".pyd")) for name in names):
            missing_extensions.append(module)
    if missing_extensions:
        raise SystemExit(f"{wheel} is missing native extensions: {missing_extensions}")

    if "[compas.plugins]" not in entry_points:
        raise SystemExit(f"{wheel} does not declare compas.plugins entry points")
    missing_plugins = [module for module in PLUGIN_MODULES if module not in entry_points]
    if missing_plugins:
        raise SystemExit(f"{wheel} is missing plugin entry points: {missing_plugins}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("wheels", nargs="+", type=Path)
    args = parser.parse_args()
    for wheel in args.wheels:
        verify_wheel(wheel)


if __name__ == "__main__":
    main()
