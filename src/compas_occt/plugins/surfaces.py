"""Surface plugin registrations for COMPAS."""

import os
from collections.abc import Sequence
from typing import TYPE_CHECKING
from typing import Literal
from typing import Union
from typing import cast

from compas.geometry._typing import TransformationType
from compas.geometry.surfaces.nurbs_operations import ControlPointGrid
from compas.geometry.surfaces.nurbs_operations import WeightGrid
from compas.geometry.surfaces.surface import SurfaceType
from compas.plugins import plugin
from compas.typing import FilePath
from compas.typing import PointLike

if TYPE_CHECKING:
    from compas.geometry import Brep
    from compas.geometry import Curve
    from compas.geometry import Frame
    from compas.geometry import Line
    from compas.geometry import NurbsCurve
    from compas.geometry import NurbsSurface
    from compas.geometry import Plane
    from compas.geometry import Point
    from compas.geometry import Vector


@plugin(category="factories", requires=["compas_occt"])
def surface_from_native(cls: type[SurfaceType], *args: object, **kwargs: object) -> SurfaceType:
    from compas_occt.geometry import OCCSurface

    return cast(SurfaceType, OCCSurface.from_native(*args, **kwargs))


def _occ(surface):
    from compas_occt.geometry import OCCNurbsSurface

    if isinstance(surface, OCCNurbsSurface):
        return surface
    return OCCNurbsSurface.from_native(surface.native_surface)


def _wrap(surface):
    from compas.geometry import NurbsSurface

    return NurbsSurface(native_surface=surface.native_surface)


def _wrap_curve(curve):
    from compas.geometry import NurbsCurve

    return NurbsCurve(native_curve=curve.native_curve)


def _new(method, *args, **kwargs):
    from compas_occt.geometry import OCCNurbsSurface

    return _wrap(getattr(OCCNurbsSurface, method)(*args, **kwargs))


def _occ_curve(curve):
    from compas_occt.geometry import OCCNurbsCurve

    if isinstance(curve, OCCNurbsCurve):
        return curve
    return OCCNurbsCurve.from_native(curve.native_curve)


@plugin(category="nurbssurface-factories", requires=["compas_occt"])
def from_extrusion(curve: "Curve", vector: "Vector") -> "NurbsSurface":
    return _new("from_extrusion", _occ_curve(curve), vector)


@plugin(category="nurbssurface-factories", requires=["compas_occt"])
def from_fill(
    curve1: "NurbsCurve",
    curve2: "NurbsCurve",
    curve3: "Union[NurbsCurve, None]" = None,
    curve4: "Union[NurbsCurve, None]" = None,
    style: Literal["stretch", "coons", "curved"] = "stretch",
) -> "NurbsSurface":
    curves = [_occ_curve(curve) if curve is not None else None for curve in (curve1, curve2, curve3, curve4)]
    return _new("from_fill", *curves, style=style)


@plugin(category="nurbssurface-factories", requires=["compas_occt"])
def from_interpolation(points: ControlPointGrid, precision: float = 1e-3) -> "NurbsSurface":
    return _new("from_interpolation", points, precision=precision)


@plugin(category="nurbssurface-factories", requires=["compas_occt"])
def from_frame(frame: "Frame") -> "NurbsSurface":
    from compas.geometry import Plane

    return _new("from_plane", Plane.from_frame(frame))


@plugin(category="nurbssurface-factories", requires=["compas_occt"])
def from_native(native_surface: object) -> "NurbsSurface":
    return _new("from_native", native_surface)


@plugin(category="nurbssurface-factories", requires=["compas_occt"])
def from_parameters(
    points: ControlPointGrid,
    weights: WeightGrid,
    knots_u: Sequence[float],
    knots_v: Sequence[float],
    mults_u: Sequence[int],
    mults_v: Sequence[int],
    degree_u: int,
    degree_v: int,
    is_periodic_u: bool = False,
    is_periodic_v: bool = False,
) -> "NurbsSurface":
    return _new(
        "from_parameters",
        points,
        weights,
        knots_u,
        knots_v,
        mults_u,
        mults_v,
        degree_u,
        degree_v,
        is_periodic_u=is_periodic_u,
        is_periodic_v=is_periodic_v,
    )


@plugin(category="nurbssurface-factories", requires=["compas_occt"])
def from_plane(plane: "Plane") -> "NurbsSurface":
    return _new("from_plane", plane)


@plugin(category="nurbssurface-factories", requires=["compas_occt"])
def from_points(points: ControlPointGrid, degree_u: int = 3, degree_v: int = 3) -> "NurbsSurface":
    return _new("from_points", points, degree_u=degree_u, degree_v=degree_v)


@plugin(category="nurbssurface-io", requires=["compas_occt"])
def from_step(filepath: FilePath) -> "NurbsSurface":
    from compas_occt.brep import OCCBrep

    brep = OCCBrep.from_step(os.fspath(filepath), solid=False)
    if not brep.faces:
        raise ValueError("The STEP file does not contain a surface.")
    return _wrap(brep.faces[0].nurbssurface)


@plugin(category="nurbssurface-queries", requires=["compas_occt"])
def surface_points(surface: "NurbsSurface") -> Sequence[Sequence["Point"]]:
    return _occ(surface).points.points


@plugin(category="nurbssurface-queries", requires=["compas_occt"])
def surface_weights(surface: "NurbsSurface") -> Sequence[Sequence[float]]:
    return _occ(surface).weights


@plugin(category="nurbssurface-queries", requires=["compas_occt"])
def surface_knots_u(surface: "NurbsSurface") -> Sequence[float]:
    return _occ(surface).knots_u


@plugin(category="nurbssurface-queries", requires=["compas_occt"])
def surface_knots_v(surface: "NurbsSurface") -> Sequence[float]:
    return _occ(surface).knots_v


@plugin(category="nurbssurface-queries", requires=["compas_occt"])
def surface_mults_u(surface: "NurbsSurface") -> Sequence[int]:
    return _occ(surface).mults_u


@plugin(category="nurbssurface-queries", requires=["compas_occt"])
def surface_mults_v(surface: "NurbsSurface") -> Sequence[int]:
    return _occ(surface).mults_v


@plugin(category="nurbssurface-queries", requires=["compas_occt"])
def surface_degree_u(surface: "NurbsSurface") -> int:
    return _occ(surface).degree_u


@plugin(category="nurbssurface-queries", requires=["compas_occt"])
def surface_degree_v(surface: "NurbsSurface") -> int:
    return _occ(surface).degree_v


@plugin(category="nurbssurface-queries", requires=["compas_occt"])
def surface_domain_u(surface: "NurbsSurface") -> tuple[float, float]:
    return _occ(surface).domain_u


@plugin(category="nurbssurface-queries", requires=["compas_occt"])
def surface_domain_v(surface: "NurbsSurface") -> tuple[float, float]:
    return _occ(surface).domain_v


@plugin(category="nurbssurface-queries", requires=["compas_occt"])
def surface_is_periodic_u(surface: "NurbsSurface") -> bool:
    return _occ(surface).is_periodic_u


@plugin(category="nurbssurface-queries", requires=["compas_occt"])
def surface_is_periodic_v(surface: "NurbsSurface") -> bool:
    return _occ(surface).is_periodic_v


@plugin(category="nurbssurface-evaluation", requires=["compas_occt"])
def surface_isocurve_u(surface: "NurbsSurface", u: float) -> "Union[Curve, Line]":
    return _wrap_curve(_occ(surface).isocurve_u(u))


@plugin(category="nurbssurface-evaluation", requires=["compas_occt"])
def surface_isocurve_v(surface: "NurbsSurface", v: float) -> "Union[Curve, Line]":
    return _wrap_curve(_occ(surface).isocurve_v(v))


@plugin(category="nurbssurface-evaluation", requires=["compas_occt"])
def surface_boundary(surface: "NurbsSurface") -> "list[Union[Curve, Line]]":
    return [_wrap_curve(curve) for curve in _occ(surface).boundary()]


@plugin(category="nurbssurface-evaluation", requires=["compas_occt"])
def surface_point_at(surface: "NurbsSurface", u: float, v: float) -> "Point":
    return _occ(surface).point_at(u, v)


@plugin(category="nurbssurface-evaluation", requires=["compas_occt"])
def surface_normal_at(surface: "NurbsSurface", u: float, v: float) -> "Vector":
    return _occ(surface).normal_at(u, v)


@plugin(category="nurbssurface-evaluation", requires=["compas_occt"])
def surface_frame_at(surface: "NurbsSurface", u: float, v: float) -> "Frame":
    return _occ(surface).frame_at(u, v)


@plugin(category="nurbssurface-evaluation", requires=["compas_occt"])
def surface_closest_point(surface: "NurbsSurface", point: PointLike, return_parameters: bool = False) -> "Union[Point, tuple[Point, tuple[float, float]], None]":
    return _occ(surface).closest_point(point, return_parameters=return_parameters)


@plugin(category="nurbssurface-operations", requires=["compas_occt"])
def surface_transform(surface: "NurbsSurface", transformation: TransformationType) -> None:
    _occ(surface).transform(transformation)


@plugin(category="nurbssurface-operations", requires=["compas_occt"])
def surface_to_brep(surface: "NurbsSurface") -> "Brep":
    from compas.geometry import Brep
    from compas_occt.brep import OCCBrep

    brep = OCCBrep.from_surface(_occ(surface))
    return Brep(native_brep=brep.native_brep)


@plugin(category="nurbssurface-io", requires=["compas_occt"])
def surface_to_step(surface: "NurbsSurface", filepath: FilePath, schema: str = "AP203") -> None:
    _occ(surface).to_step(str(filepath), schema=schema)
