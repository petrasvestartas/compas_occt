# COMPAS OCCT

![COMPAS OCCT](assets/images/compas_occt.png)

COMPAS OCCT provides direct, lean nanobind bindings to the OCCT 8 geometry kernel
of [Open CasCade](https://www.opencascade.com/open-cascade-technology/).
The backend is a single compiled extension module, with no dependency on `pythonocc-core`.

`compas_occt` is built for COMPAS 3 (`compas>=3,<4`) and Python 3.12+. It registers its plugins
through the `compas.plugins` entry points, so the core COMPAS types (`Brep`, `NurbsCurve`,
`NurbsSurface`, intersections) use OCCT as soon as the package is installed.

`compas_occt.geometry` defines `OCCCurve`, `OCCNurbsCurve`, `OCCSurface` and `OCCNurbsSurface`, which are wrappers around `Geom_Curve`, `Geom_BSplineCurve`, `Geom_Surface` and `Geom_BSplineSurface` of OCC, respectively.

The `compas_occt` wrappers provide an API for working with NURBS curves and surfaces similar to the API of RhinoCommon.
`compas_occt.brep` is a package for working with Boundary Representation (Brep) objects with the NURBS curves and surfaces of `compas_occt.geometry` as underlying geometry.
