"""Regenerate the example screenshots used in the docs.

Renders every ``docs/examples/**/<name>.py`` with compas_viewer and writes
``docs/assets/images/example_<name>.jpg``. ``Viewer.show`` is replaced by
``Viewer.save_image``, which renders the scene without opening the viewer window.
Rendering needs an OpenGL context, so run this on a machine with a display (the Qt
``offscreen`` platform provides none).

Usage (needs ``compas_viewer``)::

    python docs/screenshots.py            # render every example
    python docs/screenshots.py <py> <jpg> # render one example (used internally per subprocess)
"""

import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "docs" / "examples"
IMAGES = ROOT / "docs" / "assets" / "images"

WIDTH = 1280
HEIGHT = 832


def _render_one(example: str, out: str) -> None:
    import os
    import runpy

    from compas_viewer import viewer as viewer_module

    from compas_occt.brep import OCCBrep
    from compas_occt.geometry import OCCNurbsCurve
    from compas_occt.geometry import OCCNurbsSurface

    # Examples write their output files next to themselves; keep the committed data untouched.
    def noop(self, *args, **kwargs):
        return None

    for cls in (OCCBrep, OCCNurbsCurve, OCCNurbsSurface):
        for method in ("to_step", "to_iges", "to_stl", "to_brep", "to_obj", "to_json"):
            if hasattr(cls, method):
                setattr(cls, method, noop)

    def show(self):
        self.save_image(out, WIDTH, HEIGHT, zoom_extents=True)

    viewer_module.Viewer.show = show

    os.chdir(pathlib.Path(example).parent)
    runpy.run_path(example, run_name="__main__")


def _render_all() -> None:
    for example in sorted(EXAMPLES.rglob("*.py")):
        if "__temp" in example.parts:
            continue
        out = IMAGES / ("example_" + example.stem + ".jpg")
        proc = subprocess.run([sys.executable, __file__, str(example), str(out)], capture_output=True)
        ok = out.exists() and proc.returncode == 0
        print(("ok   " if ok else "FAIL ") + str(example.relative_to(EXAMPLES)))


if __name__ == "__main__":
    if len(sys.argv) == 3:
        _render_one(str(pathlib.Path(sys.argv[1]).resolve()), str(pathlib.Path(sys.argv[2]).resolve()))
    else:
        _render_all()
