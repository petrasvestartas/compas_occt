"""STEP file reading and writing through Open CASCADE."""

from dataclasses import dataclass
from typing import Iterable
from typing import Optional

from compas_occt import _occt

from ._geometry import FileGeometry
from ._geometry import FilePath
from ._geometry import read_native
from ._geometry import shape_from_geometry


@dataclass
class STEPDocument:
    """Collection of geometries stored as separate STEP roots.

    Parameters
    ----------
    geometries
        The geometries in the document.

    """

    geometries: list[FileGeometry]


class STEPReader:
    """Read all root geometries from a STEP file."""

    def __init__(self, source: FilePath) -> None:
        self.source = source

    def read(self) -> STEPDocument:
        """Read the STEP document.

        Returns
        -------
        STEPDocument
            The geometries stored as separate STEP roots.

        Raises
        ------
        ValueError
            If the file cannot be read.

        """
        from compas_occt.brep import OCCBrep

        shapes = read_native(_occt.read_step_roots, self.source, "STEP")
        return STEPDocument([OCCBrep.from_native(shape) for shape in shapes])


class STEPWriter:
    """Write geometries as separate roots of a STEP file."""

    def __init__(self, target: FilePath) -> None:
        self.target = target

    def write(
        self,
        document: STEPDocument,
        unit: str = "MM",
        author: Optional[str] = None,
        name: Optional[str] = None,
        description: Optional[str] = None,
        organization: Optional[str] = None,
    ) -> None:
        """Write a STEP document.

        Parameters
        ----------
        document
            The document to write.
        unit
            Base unit for the geometry.
        author
            File author.
        name
            Product name.
        description
            File description.
        organization
            Author organization.

        Raises
        ------
        ValueError
            If the document is empty or the file cannot be written.

        """
        if not document.geometries:
            raise ValueError("A STEP document requires at least one geometry.")
        shapes = [shape_from_geometry(geometry, "STEP") for geometry in document.geometries]
        try:
            _occt.write_step_shapes(shapes, str(self.target), unit, name or "", author or "", organization or "", description or "")
        except RuntimeError as error:
            raise ValueError("The STEP file could not be written: {}".format(self.target)) from error


def read_step(source: FilePath) -> STEPDocument:
    """Read all geometries from a STEP file."""
    return STEPReader(source).read()


def write_step(
    target: FilePath,
    geometries: Iterable[FileGeometry],
    unit: str = "MM",
    author: Optional[str] = None,
    name: Optional[str] = None,
    description: Optional[str] = None,
    organization: Optional[str] = None,
) -> None:
    """Write multiple geometries to a STEP file."""
    document = STEPDocument(list(geometries))
    STEPWriter(target).write(document, unit, author, name, description, organization)
