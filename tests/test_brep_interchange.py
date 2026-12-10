import json

import pytest

from compas.geometry import Arc
from compas.geometry import Brep
from compas.geometry import Sphere
from compas.geometry import brep_json_context
from compas.geometry.brep.interchange import validate_brep_interchange_data
from compas.geometry.brep.errors import BrepInvalidError
from compas_occt import _occt
from compas_occt.brep import OCCBrep
from compas_occt.brep.interchange import read_brep
from compas_occt.brep.interchange import write_brep


def _box(minimum, maximum):
    size = [b - a for a, b in zip(minimum, maximum)]
    return _occt.make_box((tuple(minimum), (1, 0, 0), (0, 1, 0)), *size)


def _round_trip(native):
    data = write_brep(native, units="mm")
    data = json.loads(json.dumps(data, allow_nan=False))
    validate_brep_interchange_data(data)
    return data, read_brep(data)


def test_box_round_trip():
    data, restored = _round_trip(_box((0, 0, 0), (1, 2, 3)))

    assert data["schema"] == "compas.brep.interchange"
    assert data["kind"] == "solid"
    assert len(data["components"][0]["edges"]) == 12
    assert _occt.is_valid(restored)
    assert _occt.area(restored) == pytest.approx(22)
    assert _occt.volume(restored) == pytest.approx(6)


def test_shared_occ_interchange_through_compas():
    brep = Brep(native_brep=_box((0, 0, 0), (1, 2, 3)), units="mm")

    data = brep.to_interchange_data(backend="occ", units="mm")
    restored = Brep.from_interchange_data(json.loads(json.dumps(data, allow_nan=False)), backend="occ")

    assert type(restored) is Brep
    assert restored.is_valid
    assert restored.volume == pytest.approx(6)
    assert brep.__data__ == data
    with brep_json_context(backend="occ"):
        assert Brep.from_jsonstring(brep.to_jsonstring()).volume == pytest.approx(6)


def test_compound_preserves_distinct_solids_and_the_inner_shell():
    outer = OCCBrep.from_native(_box((0, 0, 0), (8, 7, 6)))
    cavity = OCCBrep.from_native(_box((1, 1, 1), (4, 4, 3)))
    nested = OCCBrep.from_boolean_difference(outer, cavity).native_brep
    disjoint = _box((10, 0, 0), (15, 4, 3))
    assembly = _occt.compound_from_shapes([nested, disjoint])

    data, restored = _round_trip(assembly)

    assert data["kind"] == "compound"
    assert [len(part["shells"]) for part in data["components"]] == [2, 1]
    assert [shell["role"] for shell in data["components"][0]["shells"]] == ["outer", "inner"]
    assert _occt.shape_type(restored) == 0
    first, second = _occt.shape_iterator_children(restored)
    assert _occt.volume(first) == pytest.approx(318)
    assert _occt.volume(second) == pytest.approx(60)


def test_occ_rejects_contradictory_uv_bounds():
    data = write_brep(_box((0, 0, 0), (1, 2, 3)), units="mm")
    data["components"][0]["faces"][0]["uv_bounds"] = [[100, 101], [102, 103]]

    with pytest.raises(ValueError, match="uv_bounds"):
        read_brep(data)


def test_occ_identifies_unsupported_topology_and_invalid_native_type():
    shell = OCCBrep.from_sphere(Sphere(2)).shells[0].native_brep
    with pytest.raises(NotImplementedError, match="supports faces, solids"):
        write_brep(shell, units="mm")

    with pytest.raises(TypeError, match="TopoDS_Shape"):
        write_brep(object(), units="mm")

    with pytest.raises(NotImplementedError, match="millimetres"):
        write_brep(_box((0, 0, 0), (1, 1, 1)), units="m")


def test_sphere_round_trip_retains_arcs_and_poles():
    sphere = OCCBrep.from_sphere(Sphere(2)).native_brep

    data, restored = _round_trip(sphere)

    part = data["components"][0]
    arcs = [edge for edge in part["edges"] if edge["curve"]["type"] == "arc"]
    assert arcs
    for edge in arcs:
        arc = Arc.__from_data__(edge["curve"]["data"])
        assert arc.angle == pytest.approx(edge["domain"][1] - edge["domain"][0])
    poles = [trim for face in part["faces"] for loop in face["loops"] for trim in loop["trims"] if trim["edge"] is None]
    assert len(poles) == 2
    assert _occt.is_valid(restored)
    assert _occt.volume(restored) == pytest.approx(_occt.volume(sphere))


def test_trimmed_sphere_round_trip():
    sphere = OCCBrep.from_sphere(Sphere(2))
    cut = OCCBrep.from_native(_box((-3, -3, -1.3), (3, 3, 0.9)))
    result = OCCBrep.from_boolean_intersection(sphere, cut).native_brep
    (trimmed,) = _occt.shape_explore(result, 2)

    data, restored = _round_trip(trimmed)

    types = sorted(edge["curve"]["type"] for edge in data["components"][0]["edges"])
    assert types == ["arc", "circle", "circle"]
    assert _occt.is_valid(restored)
    assert _occt.volume(restored) == pytest.approx(_occt.volume(trimmed))


def test_occ_rejects_noncanonical_linear_parameter_intervals():
    data = write_brep(_box((0, 0, 0), (1, 2, 3)), units="mm")
    part = data["components"][0]
    for edge in part["edges"]:
        edge["domain"] = [value + 10 for value in edge["domain"]]
    for face in part["faces"]:
        for loop in face["loops"]:
            for trim in loop["trims"]:
                trim["domain"] = [value + 10 for value in trim["domain"]]

    with pytest.raises(NotImplementedError, match="starting at zero"):
        read_brep(data)


def test_face_with_hole_round_trip_and_contradictory_loop_roles():
    face = _occt.make_face_polygon([(1, 2, 0), (8, 2, 0), (8, 7, 0), (1, 7, 0)])
    hole = _occt.outer_wire(_occt.make_face_polygon([(2, 3, 0), (2, 5, 0), (4, 5, 0), (4, 3, 0)]))
    face = _occt.face_add_loop(face, hole)

    data, restored = _round_trip(face)
    assert data["kind"] == "face"
    assert _occt.area(restored) == pytest.approx(31)

    loops = data["components"][0]["faces"][0]["loops"]
    loops[0]["role"], loops[1]["role"] = loops[1]["role"], loops[0]["role"]
    with pytest.raises(ValueError, match="declared outer loop"):
        read_brep(data)


def test_null_shape_is_rejected():
    null = _occt.Shape()
    with pytest.raises(BrepInvalidError, match="null"):
        write_brep(null, units="mm")


def test_writer_backend_claims_native_shapes():
    from compas_occt.plugins.brep import brep_interchange_writer_backend

    assert brep_interchange_writer_backend(_box((0, 0, 0), (1, 1, 1))) is not None
    assert brep_interchange_writer_backend(object()) is None
