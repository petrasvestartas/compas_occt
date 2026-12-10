"""COMPAS 3 Brep contracts, ported from ``compas_occ``'s ``tests/test_breps.py``.

Tests that monkeypatch pythonocc internals (``BRepMesh``, ``BRep_Tool``) are adapted to the
``_occt`` backend or left out; file-format round trips live with ``compas_occt.files``.
"""

import random

import pytest

from compas.geometry import Box
from compas.geometry import Brep
from compas.geometry import Circle
from compas.geometry import Cylinder
from compas.geometry import Frame
from compas.geometry import NurbsCurve
from compas.geometry import NurbsSurface
from compas.geometry import Plane
from compas.geometry import Point
from compas.geometry import Polygon
from compas.geometry import Sphere
from compas.geometry import Tessellation
from compas.geometry import Vector
from compas.geometry import area_triangle
from compas.tolerance import TOL
from compas_occt import _occt
from compas_occt.brep import OCCBrep
from compas_occt.brep import OCCBrepEdge
from compas_occt.brep import OCCBrepFace
from compas_occt.brep import OCCBrepLoop
from compas_occt.brep.errors import BrepTessellationError
from compas_occt.geometry import OCCNurbsCurve


@pytest.mark.parametrize(
    "box",
    [
        Box(1),
        Box(1, 2, 3),
        Box(random.random()),
        Box(random.random(), random.random(), random.random()),
        Box(1, frame=Frame(point=[random.random(), random.random(), random.random()])),
        Box(1, 2, 3, frame=Frame(point=[random.random(), random.random(), random.random()])),
        Box(random.random(), frame=Frame(point=[random.random(), random.random(), random.random()])),
        Box(random.random(), random.random(), random.random(), frame=Frame(point=[random.random(), random.random(), random.random()])),
    ],
)
def test_brep_from_box(box: Box):
    brep = OCCBrep.from_box(box)
    brep.heal()

    assert TOL.is_close(box.volume, brep.volume)
    assert len(box.points) == len(brep.points)
    assert box.frame.point == brep.centroid
    # assert all(a == b for a, b in zip(box.points, box.points))


def test_brep_from_cylinder():
    cylinder = Cylinder(radius=1, height=1)
    brep = OCCBrep.from_cylinder(cylinder)

    assert TOL.is_close(cylinder.volume, brep.volume)
    assert cylinder.frame.point == brep.centroid


def test_brep_from_sphere():
    sphere = Sphere(1)
    brep = OCCBrep.from_sphere(sphere)

    assert TOL.is_close(sphere.volume, brep.volume)
    assert sphere.frame.point == brep.centroid


def test_brep_tessellation_uses_compas_tessellation():
    brep = Brep.from_box(Box(1))
    tessellation = brep.to_tessellation(linear_deflection=0.01, angular_deflection=12.0)

    assert isinstance(tessellation, Tessellation)
    assert tessellation.number_of_triangles == 12
    assert len(tessellation.polylines) == 12


def test_brep_tessellation_converts_angular_deflection_to_radians(monkeypatch):
    from compas_occt.brep import brep as brep_module

    calls = []
    native = brep_module._meshing

    class Recorder:
        @staticmethod
        def tesselate(shape, linear, angular):
            calls.append((linear, angular))
            return native.tesselate(shape, linear, angular)

    monkeypatch.setattr(brep_module, "_meshing", Recorder)
    Brep.from_box(Box(1)).to_tessellation(linear_deflection=0.02, angular_deflection=180.0)

    assert calls == [(0.02, pytest.approx(3.141592653589793))]


def test_brep_tessellation_returns_fresh_results_without_mutating_source():
    brep = Brep.from_box(Box(1))
    native_brep = brep.native_brep
    area = brep.area
    volume = brep.volume

    first = brep.to_tessellation(linear_deflection=0.01, angular_deflection=12.0)
    second = brep.to_tessellation(linear_deflection=0.01, angular_deflection=12.0)

    assert first is not second
    assert first.vertices is not second.vertices
    assert first.triangles is not second.triangles
    assert _occt.shape_is_same(brep.native_brep, native_brep)
    assert brep.area == area
    assert brep.volume == volume


def test_brep_tessellation_does_not_cache_native_mesh_on_source():
    brep = OCCBrep.from_sphere(Sphere(1))

    fine = brep.to_tessellation(linear_deflection=0.01, angular_deflection=20.0)
    coarse_after_fine = brep.to_tessellation(linear_deflection=0.1, angular_deflection=20.0)
    fresh_coarse = OCCBrep.from_sphere(Sphere(1)).to_tessellation(linear_deflection=0.1, angular_deflection=20.0)

    assert fine.number_of_triangles > coarse_after_fine.number_of_triangles
    assert coarse_after_fine.number_of_triangles == fresh_coarse.number_of_triangles


@pytest.mark.parametrize(
    ("keyword", "value", "error"),
    [
        ("linear_deflection", True, TypeError),
        ("linear_deflection", "0.01", TypeError),
        ("angular_deflection", False, TypeError),
        ("angular_deflection", object(), TypeError),
        ("linear_deflection", float("nan"), ValueError),
        ("linear_deflection", float("inf"), ValueError),
        ("linear_deflection", float("-inf"), ValueError),
        ("angular_deflection", float("nan"), ValueError),
        ("angular_deflection", float("inf"), ValueError),
        ("angular_deflection", float("-inf"), ValueError),
        ("linear_deflection", 0.0, ValueError),
        ("linear_deflection", -0.01, ValueError),
        ("angular_deflection", 0.0, ValueError),
        ("angular_deflection", -1.0, ValueError),
        ("angular_deflection", 180.0001, ValueError),
    ],
)
def test_brep_tessellation_validates_before_native_dispatch(monkeypatch, keyword, value, error):
    from compas_occt.brep import brep as brep_module

    calls = []

    class Recorder:
        @staticmethod
        def tesselate(*args):
            calls.append(args)
            raise AssertionError("Native meshing should not be called for invalid values.")

    monkeypatch.setattr(brep_module, "_meshing", Recorder)
    brep = Brep.from_box(Box(1))

    with pytest.raises(error):
        brep.to_tessellation(**{keyword: value})

    assert not calls


def test_brep_tessellation_reports_meshing_failure(monkeypatch):
    from compas_occt.brep import brep as brep_module

    class Failing:
        @staticmethod
        def tesselate(*args):
            raise RuntimeError("native failure")

    monkeypatch.setattr(brep_module, "_meshing", Failing)

    with pytest.raises(BrepTessellationError) as info:
        OCCBrep.from_box(Box(1)).to_tessellation(linear_deflection=0.01, angular_deflection=12.0)
    assert isinstance(info.value.__cause__, RuntimeError)


def test_brep_tessellation_reports_missing_face_triangulation(monkeypatch):
    from compas_occt.brep import brep as brep_module

    class Empty:
        @staticmethod
        def tesselate(*args):
            return [], [], []

    monkeypatch.setattr(brep_module, "_meshing", Empty)

    with pytest.raises(BrepTessellationError):
        OCCBrep.from_box(Box(1)).to_tessellation(linear_deflection=0.01, angular_deflection=12.0)


def test_brep_tessellation_preserves_reversed_shape_winding():
    def signed_volume(tessellation):
        volume = 0.0
        for a, b, c in tessellation.triangles:
            va = tessellation.vertices[a]
            vb = tessellation.vertices[b]
            vc = tessellation.vertices[c]
            volume += va[0] * (vb[1] * vc[2] - vb[2] * vc[1])
            volume += va[1] * (vb[2] * vc[0] - vb[0] * vc[2])
            volume += va[2] * (vb[0] * vc[1] - vb[1] * vc[0])
        return volume / 6.0

    brep = OCCBrep.from_box(Box(1))
    reversed_brep = OCCBrep.from_native(_occt.shape_reversed(brep.native_brep))
    assert signed_volume(brep.to_tessellation(linear_deflection=0.01, angular_deflection=12.0)) == pytest.approx(1.0)
    assert signed_volume(reversed_brep.to_tessellation(linear_deflection=0.01, angular_deflection=12.0)) == pytest.approx(-1.0)


def test_brep_tessellation_keeps_face_local_seam_vertices():
    brep = OCCBrep.from_box(Box(1))
    tessellation = brep.to_tessellation(linear_deflection=0.01, angular_deflection=12.0)
    coordinate_counts = {tuple(vertex): 0 for vertex in tessellation.vertices}

    for vertex in tessellation.vertices:
        coordinate_counts[tuple(vertex)] += 1

    assert tessellation.number_of_vertices == 24
    assert len(coordinate_counts) == 8
    assert set(coordinate_counts.values()) == {3}
    assert not tessellation.to_polygonal_surface().is_closed


def test_brep_tessellation_refines_for_smaller_deflection():
    coarse = OCCBrep.from_sphere(Sphere(1)).to_tessellation(linear_deflection=0.1, angular_deflection=20.0)
    fine = OCCBrep.from_sphere(Sphere(1)).to_tessellation(linear_deflection=0.01, angular_deflection=20.0)

    assert fine.number_of_triangles > coarse.number_of_triangles


def test_brep_polygonal_conversion_is_explicit_result_conversion():
    brep = OCCBrep.from_box(Box(1))
    tessellation = brep.to_tessellation(linear_deflection=0.01, angular_deflection=12.0)
    polygonal = tessellation.to_polygonal_surface()
    assert len(polygonal.vertices) == 24
    assert len(polygonal.faces) == 12


def test_brep_has_no_removed_tessellation_aliases():
    brep = OCCBrep.from_box(Box(1))

    for name in (
        "tessellate",
        "polygonize",
        "to_polygonal_surface",
        "tessellation",
        "compute_tessellation",
        "to_tesselation",
        "to_viewmesh",
        "tessellation_capabilities",
    ):
        assert not hasattr(brep, name)


def test_brep_face_tessellates_through_stable_single_face_brep():
    face = OCCBrep.from_box(Box(1)).faces[0]
    tessellation = face.to_tessellation()

    assert tessellation.number_of_triangles == 2
    assert not hasattr(face, "tessellate")
    assert not hasattr(face, "polygonize")
    assert not hasattr(face, "to_polygonal_surface")


def test_extrusion_can_be_capped():
    curve = OCCNurbsCurve.from_circle(Circle(radius=1.0))
    profile = OCCBrepEdge.from_curve(curve)

    brep = OCCBrep.from_extrusion(profile, Vector(0, 0, 2), cap_ends=True)

    assert brep.is_solid
    assert len(brep.faces) == 3


def test_extrusion_can_be_left_uncapped():
    curve = OCCNurbsCurve.from_circle(Circle(radius=1.0))
    profile = OCCBrepEdge.from_curve(curve)

    brep = OCCBrep.from_extrusion(profile, Vector(0, 0, 2), cap_ends=False)

    assert not brep.is_solid
    assert len(brep.faces) == 1


def test_extrusion_accepts_stable_compas_curve():
    occ_curve = OCCNurbsCurve.from_circle(Circle(radius=1.0))
    curve = NurbsCurve(native_curve=occ_curve.native_curve)

    brep = OCCBrep.from_extrusion(curve, Vector(0, 0, 2), cap_ends=True)

    assert brep.is_solid
    assert len(brep.faces) == 3


def test_face_extrusion_can_be_left_uncapped():
    profile = OCCBrepFace.from_polygon(Polygon([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)]))

    brep = OCCBrep.from_extrusion(profile, Vector(0, 0, 2), cap_ends=False)

    assert not brep.is_solid
    assert len(brep.faces) == 4


def test_edge_from_stable_curve_embedded_on_surface():
    points = [
        [Point(0, 0, 0), Point(1, 0, 0), Point(2, 0, 0), Point(3, 0, 0)],
        [Point(0, 1, 0), Point(1, 1, 2), Point(2, 1, 2), Point(3, 1, 0)],
        [Point(0, 2, 0), Point(1, 2, 2), Point(2, 2, 2), Point(3, 2, 0)],
        [Point(0, 3, 0), Point(1, 3, 0), Point(2, 3, 0), Point(3, 3, 0)],
    ]
    surface = NurbsSurface.from_points(points=points)
    circle = Circle(0.5, frame=Frame(Point(1.5, 1.5, 1.5), Vector(1, 0, 0), Vector(0, 1, 0)))
    curve = NurbsCurve.from_circle(circle)

    loop = OCCBrepLoop.from_curves_and_surface([curve], surface)
    face = OCCBrepFace.from_surface(surface)
    face.add_loop(loop)

    assert loop.is_valid
    assert face.is_valid
    assert len(face.loops) == 2


def test_brep_loop_fix_loads_wire_before_performing():
    loop = OCCBrepLoop.from_polygon(Polygon([(0, 0, 0), (2, 0, 0), (2, 1, 0), (0, 1, 0)]))

    loop.fix()

    assert loop.is_valid
    assert len(loop.edges) == 4
    assert len(loop.vertices) == 4


def test_inner_loop_orientation_is_selected_automatically():
    hole = OCCBrepLoop.from_edges([OCCBrepEdge.from_circle(Circle(1.0))])
    face = OCCBrepFace.from_plane(Plane.worldXY(), domain_u=(-5, 5), domain_v=(-5, 5))

    face.add_loop(hole)

    assert face.is_valid
    assert face.area == pytest.approx(100 - 3.141592653589793)
    assert face.loops[0].is_same(face.outerloop)
    assert len(face.innerloops) == 1


def test_inner_loops_can_be_added_during_face_construction():
    holes = [
        OCCBrepLoop.from_edges([OCCBrepEdge.from_circle(Circle(1.0, frame=Frame([-2, 0, 0])))]),
        OCCBrepLoop.from_edges([OCCBrepEdge.from_circle(Circle(0.5, frame=Frame([2, 0, 0])))]),
    ]

    face = OCCBrepFace.from_plane(Plane.worldXY(), domain_u=(-5, 5), domain_v=(-5, 5), holes=holes)

    assert face.is_valid
    assert len(face.loops) == 3
    assert face.area == pytest.approx(100 - 1.25 * 3.141592653589793)


def test_invalid_inner_loop_does_not_modify_face():
    face = OCCBrepFace.from_plane(Plane.worldXY(), domain_u=(-5, 5), domain_v=(-5, 5))
    original = face.occ_face
    off_surface = OCCBrepLoop.from_edges([OCCBrepEdge.from_circle(Circle(1.0, frame=Frame([0, 0, 2])))])

    with pytest.raises(ValueError):
        face.add_loop(off_surface)

    assert _occt.shape_is_same(face.occ_face, original)
    assert face.is_valid
    assert len(face.loops) == 1


def test_face_boundary_options_are_unambiguous():
    boundary = OCCBrepLoop.from_edges([OCCBrepEdge.from_circle(Circle(1.0))])

    with pytest.raises(ValueError):
        OCCBrepFace.from_plane(Plane.worldXY(), domain_u=(-1, 1))

    with pytest.raises(ValueError):
        OCCBrepFace.from_plane(Plane.worldXY(), domain_u=(-1, 1), domain_v=(-1, 1), loop=boundary)

    with pytest.raises(ValueError):
        OCCBrepFace.from_plane(Plane.worldXY(), loop=boundary, boundary=boundary)


def test_face_can_be_constructed_with_boundary_and_holes():
    boundary = OCCBrepLoop.from_edges([OCCBrepEdge.from_circle(Circle(2.0))])
    hole = OCCBrepLoop.from_edges([OCCBrepEdge.from_circle(Circle(0.5))])

    face = OCCBrepFace.from_plane(Plane.worldXY(), boundary=boundary, holes=[hole])

    assert face.is_valid
    assert len(face.loops) == 2
    assert face.area == pytest.approx(3.75 * 3.141592653589793)

    tessellation = face.to_tessellation(linear_deflection=0.01, angular_deflection=12.0)
    triangulated_area = sum(area_triangle([tessellation.vertices[index] for index in triangle]) for triangle in tessellation.triangles)

    assert triangulated_area == pytest.approx(face.area, rel=0.02)
    assert len(tessellation.polylines) == 2


def test_serialized_face_rebuild_preserves_boundary_roles():
    from compas_occt.brep.builder import OCCBrepBuilder

    boundary = OCCBrepLoop.from_edges([OCCBrepEdge.from_circle(Circle(2.0))])
    hole = OCCBrepLoop.from_edges([OCCBrepEdge.from_circle(Circle(0.5))])
    face = OCCBrepFace.from_plane(Plane.worldXY(), boundary=boundary, holes=[hole])

    brep = OCCBrepBuilder(make_solid=False).build([face.__data__])
    rebuilt = brep.faces[0]

    assert rebuilt.is_valid
    assert rebuilt.loops[0].is_same(rebuilt.outerloop)
    assert len(rebuilt.innerloops) == 1
    assert rebuilt.area == pytest.approx(face.area)
