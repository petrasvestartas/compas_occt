"""Intersection operations implemented with Open CASCADE.

Curves and surfaces are infinite or bounded exactly as their native OCC
geometry is: a `Line` is treated as an infinite line and a `Plane` as an
infinite plane. BRep intersections consider the boundary of the BRep.
"""

from typing import Optional

from compas.geometry import IntersectionResult
from compas.geometry import Line
from compas.geometry import NurbsCurve
from compas.geometry import Plane
from compas.geometry import Point
from compas.geometry import Vector
from compas.tolerance import TOL
from compas_occt import _occt
from compas_occt.conversions import line_to_occ
from compas_occt.conversions import plane_to_occ
from compas_occt.conversions import point_to_compas

_EDGE = 6


def intersection_line_surface(line: Line, surface, tol: Optional[float] = None) -> IntersectionResult:
    """Compute the intersection points of an infinite line and a surface."""
    location, direction = line_to_occ(line)
    points = _occt.surface_intersections_with_line(_native_surface(surface), location, direction)
    return IntersectionResult(tuple(point_to_compas(point) for point in points))


def intersection_plane_surface(plane: Plane, surface, tol: Optional[float] = None) -> IntersectionResult:
    """Compute the intersection curves of an infinite plane and a surface."""
    return _intersection_surfaces(_occt.geom_plane(plane_to_occ(plane)), _native_surface(surface), tol)


def intersection_curve_surface(curve, surface, tol: Optional[float] = None) -> IntersectionResult:
    """Compute the intersection points of a curve and a surface."""
    native_surface = _native_surface(surface)
    if isinstance(curve, Line):
        return intersection_line_surface(curve, surface, tol)
    points = _occt.surface_intersections_with_curve(native_surface, _native_curve(curve))
    return IntersectionResult(tuple(point_to_compas(point) for point in points))


def intersection_surface_surface(surface_a, surface_b, tol: Optional[float] = None) -> IntersectionResult:
    """Compute the intersection curves of two surfaces."""
    return _intersection_surfaces(_native_surface(surface_a), _native_surface(surface_b), tol)


def intersection_line_brep(line: Line, brep, tol: Optional[float] = None) -> IntersectionResult:
    """Compute the intersection points of an infinite line and a BRep boundary."""
    tolerance = TOL.absolute if tol is None else tol
    shape = _native_brep(brep)
    location, direction = line_to_occ(line)
    points = _occt.brep_intersections_with_line(shape, location, direction, tolerance)
    return IntersectionResult(tuple(_unique_points(points, tolerance)))


def intersection_plane_brep(plane: Plane, brep, tol: Optional[float] = None) -> IntersectionResult:
    """Compute the intersection curves of an infinite plane and a BRep boundary."""
    tolerance = TOL.absolute if tol is None else tol
    shape = _native_brep(brep)
    return _section_curves(_occt.section_with_plane(shape, plane_to_occ(plane), tolerance))


def intersection_curve_brep(curve, brep, tol: Optional[float] = None) -> IntersectionResult:
    """Compute the intersection points of a curve and a BRep boundary."""
    if isinstance(curve, Line):
        return intersection_line_brep(curve, brep, tol)
    tolerance = TOL.absolute if tol is None else tol
    native_curve = _native_curve(curve)
    shape = _native_brep(brep)
    points = _occt.brep_intersections_with_curve(shape, native_curve, tolerance)
    return IntersectionResult(tuple(_unique_points(points, tolerance)))


def intersection_surface_brep(surface, brep, tol: Optional[float] = None) -> IntersectionResult:
    """Compute the intersection curves of a surface and a BRep boundary."""
    tolerance = TOL.absolute if tol is None else tol
    native_surface = _native_surface(surface)
    shape = _native_brep(brep)
    face = _occt.surface_to_face(native_surface)
    return _section_curves(_occt.section_with_fuzzy(shape, face, tolerance))


# =============================================================================
# Helpers
# =============================================================================


def _intersection_surfaces(surface_a, surface_b, tolerance: Optional[float]) -> IntersectionResult:
    tolerance = TOL.absolute if tolerance is None else tolerance
    curves = _occt.surface_intersections_with_surface(surface_a, surface_b, tolerance)
    return IntersectionResult(tuple(_curve_from_native(curve) for curve in curves))


def _section_curves(section) -> IntersectionResult:
    from compas_occt.brep import OCCBrepEdge

    return IntersectionResult(tuple(OCCBrepEdge(edge).curve for edge in _occt.shape_explore(section, _EDGE)))


def _unique_points(points, tolerance: float) -> list[Point]:
    unique: list[Point] = []
    for point in points:
        point = point if isinstance(point, Point) else point_to_compas(point)
        if not any(TOL.is_allclose(point, other, rtol=0, atol=tolerance) for other in unique):
            unique.append(point)
    return unique


def _native_brep(brep):
    from compas_occt.brep import OCCBrep

    if isinstance(brep, OCCBrep):
        return brep.occ_shape
    native_brep = getattr(brep, "native_brep", None)
    if not isinstance(native_brep, _occt.Shape):
        raise TypeError("The BRep should expose compas_occt geometry through native_brep.")
    return native_brep


def _native_curve(curve):
    native_curve = getattr(curve, "native_curve", None)
    if not isinstance(native_curve, _occt.GeomCurve):
        raise TypeError("The curve should expose compas_occt geometry through native_curve.")
    return native_curve


def _native_surface(surface):
    if isinstance(surface, Plane):
        return _occt.geom_plane(plane_to_occ(surface))
    native_surface = getattr(surface, "native_surface", None)
    if not isinstance(native_surface, _occt.GeomSurface):
        raise TypeError("The surface should expose compas_occt geometry through native_surface.")
    return native_surface


def _curve_from_native(curve):
    """Convert a native curve to the matching COMPAS curve."""
    from compas_occt.brep import OCCBrepEdge

    edge = _occt.curve_to_edge(curve)
    kind = _occt.edge_type(edge)
    if kind == 0:  # GeomAbs_Line: possibly infinite, so build it from its native parametrization.
        start = point_to_compas(_occt.curve_point_at(curve, 0.0))
        x, y, z = _occt.curve_tangent_at(curve, 0.0)
        return Line(start, start + Vector(x, y, z))
    if kind in (1, 2, 3, 4):  # circle, ellipse, hyperbola, parabola
        return OCCBrepEdge(edge).curve
    if kind == 6:  # GeomAbs_BSplineCurve
        return NurbsCurve(native_curve=curve)
    return NurbsCurve(native_curve=_occt.edge_to_bspline(_occt.nurbsconvert(edge)))


__all__ = [
    "intersection_curve_brep",
    "intersection_curve_surface",
    "intersection_line_brep",
    "intersection_line_surface",
    "intersection_plane_brep",
    "intersection_plane_surface",
    "intersection_surface_brep",
    "intersection_surface_surface",
]
