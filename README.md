# compas_occt

Fast [OpenCASCADE (OCCT 8)](https://github.com/Open-Cascade-SAS/OCCT) geometry for COMPAS —
NURBS curves and surfaces, Breps, booleans, and STEP/IGES/STL/BREP I/O.

It's a drop-in replacement for [`compas_occ`](https://github.com/compas-dev/compas_occ) with the
same API, but links OCCT directly through one compiled [nanobind](https://github.com/wjakob/nanobind)
module instead of depending on `pythonocc-core`.

Built for **COMPAS 3** (`compas>=3,<4`) and **Python 3.12+**. Wheels are published for Linux,
macOS (Intel and Apple Silicon) and Windows.

## Install

```bash
pip install compas_occt
```

`compas_occt` registers its COMPAS plugins through the `compas.plugins` entry points, so the core
COMPAS types (`Brep`, `NurbsCurve`, `NurbsSurface`, intersections) use OCCT as soon as it is
installed. Install either `compas_occt` or `compas_occ`, not both: they provide the same plugins.

## Usage

```python
from compas.geometry import Box, Brep, NurbsCurve, Point

# COMPAS dispatches to the OCCT backend
brep = Brep.from_box(Box(1))
print(brep.volume)
brep.to_step("box.step")

curve = NurbsCurve.from_points([Point(0, 0, 0), Point(3, 6, 0), Point(6, -3, 3), Point(10, 0, 0)])
print(curve.length)

# the backend classes are available directly, too
from compas_occt.brep import OCCBrep

occbrep = OCCBrep.from_box(Box(1))
tessellation = occbrep.to_tessellation(linear_deflection=0.01, angular_deflection=10)
```

To show an `OCCBrep` in `compas_viewer`, add it as a core Brep: `Brep.from_native(occbrep.native_brep)`.

## Documentation

<https://petrasvestartas.github.io/compas_occt/>

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) and the docs for building from source with `uv sync --group dev`. Report bugs on the
[issue tracker](https://github.com/petrasvestartas/compas_occt/issues).

## License

MIT
