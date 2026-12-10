import pytest

from compas.geometry import Box
from compas.geometry import Line
from compas.geometry import Point
from compas.geometry import Sphere
from compas_occt.brep import OCCBrep
from compas_occt.files import read_brep
from compas_occt.files import read_iges
from compas_occt.files import read_step
from compas_occt.files import write_brep
from compas_occt.files import write_iges
from compas_occt.files import write_step
from compas_occt.geometry import OCCNurbsCurve


def _geometries():
    return [OCCBrep.from_box(Box(1)), OCCBrep.from_sphere(Sphere(0.5))]


def test_iges_roundtrip_preserves_multiple_geometries(tmp_path):
    filepath = tmp_path / "multiple.iges"

    write_iges(filepath, _geometries())
    document = read_iges(filepath)

    assert len(document.geometries) == 2
    assert sorted(len(geometry.faces) for geometry in document.geometries) == [1, 6]

    compound = OCCBrep.from_iges(filepath, solid=False)
    assert len(compound.faces) == 7


def test_iges_roundtrip_preserves_all_faces(tmp_path):
    filepath = tmp_path / "multiple.iges"

    write_iges(filepath, _geometries())
    document = read_iges(filepath)

    assert sum(len(geometry.faces) for geometry in document.geometries) == 7


def test_iges_writer_validates_document_and_mode(tmp_path):
    with pytest.raises(ValueError):
        write_iges(tmp_path / "empty.iges", [])

    with pytest.raises(ValueError):
        write_iges(tmp_path / "invalid-mode.iges", [OCCBrep.from_box(Box(1))], mode=2)


def test_iges_writer_supports_brep_mode_and_units(tmp_path):
    filepath = tmp_path / "brep-mode.iges"

    write_iges(filepath, [OCCBrep.from_box(Box(1))], unit="M", mode=1)

    assert read_iges(filepath).geometries


def test_brep_file_roundtrip_preserves_multiple_geometries(tmp_path):
    filepath = tmp_path / "multiple.brep"

    write_brep(filepath, _geometries())
    document = read_brep(filepath)

    assert len(document.geometries) == 2
    assert all(geometry.is_solid for geometry in document.geometries)


def test_brep_writer_rejects_empty_documents(tmp_path):
    with pytest.raises(ValueError):
        write_brep(tmp_path / "empty.brep", [])


@pytest.mark.parametrize("reader", [read_brep, read_step, read_iges])
def test_readers_reject_missing_files(tmp_path, reader):
    with pytest.raises(ValueError):
        reader(tmp_path / "missing.file")


def test_step_roundtrip_preserves_multiple_geometries(tmp_path):
    filepath = tmp_path / "multiple.step"

    write_step(filepath, _geometries(), name="Multiple geometries")
    document = read_step(filepath)

    assert len(document.geometries) == 2
    assert sorted(len(geometry.faces) for geometry in document.geometries) == [1, 6]

    compound = OCCBrep.from_step(filepath)
    assert len(compound.faces) == sum(len(geometry.faces) for geometry in document.geometries)


def test_step_writer_writes_header_metadata(tmp_path):
    filepath = tmp_path / "header.step"

    write_step(filepath, _geometries(), author="COMPAS", name="Multiple geometries", description="STEP roundtrip", organization="compas.dev")

    text = filepath.read_text()
    assert "COMPAS" in text
    assert "compas.dev" in text
    assert "STEP roundtrip" in text
    assert len(read_step(filepath).geometries) == 2


def test_step_roundtrip_accepts_mixed_occ_geometries(tmp_path):
    filepath = tmp_path / "mixed.step"
    curve = OCCNurbsCurve.from_line(Line(Point(0, 0, 0), Point(1, 0, 0)))
    brep = OCCBrep.from_box(Box(1))

    write_step(filepath, [curve, brep])
    document = read_step(filepath)

    assert len(document.geometries) == 2
    assert sorted(len(geometry.faces) for geometry in document.geometries) == [0, 6]
    assert any(len(geometry.edges) == 1 for geometry in document.geometries)


def test_writers_reject_geometry_without_native_shape(tmp_path):
    with pytest.raises(TypeError):
        write_step(tmp_path / "invalid.step", [object()])
    with pytest.raises(TypeError):
        write_brep(tmp_path / "invalid.brep", [object()])
