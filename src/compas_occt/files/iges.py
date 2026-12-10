"""IGES file reading and writing through Open CASCADE."""

from dataclasses import dataclass
from typing import Iterable

from compas_occt import _occt

from ._geometry import FileGeometry
from ._geometry import FilePath
from ._geometry import read_native
from ._geometry import shape_from_geometry


@dataclass
class IGESDocument:
    """Collection of geometries stored as separate IGES roots.

    Parameters
    ----------
    geometries
        The geometries in the document.

    """

    geometries: list[FileGeometry]


class IGESReader:
    """Read all root geometries from an IGES file."""

    def __init__(self, source: FilePath) -> None:
        self.source = source

    def read(self) -> IGESDocument:
        """Read the IGES document.

        Returns
        -------
        IGESDocument
            The geometries stored as separate roots.

        Raises
        ------
        ValueError
            If the file cannot be read.

        """
        from compas_occt.brep import OCCBrep

        shapes = read_native(_occt.read_iges_roots, self.source, "IGES")
        return IGESDocument([OCCBrep.from_native(shape) for shape in shapes])


class IGESWriter:
    """Write geometries as separate roots of an IGES file."""

    def __init__(self, target: FilePath) -> None:
        self.target = target

    def write(self, document: IGESDocument, unit: str = "MM", mode: int = 0) -> None:
        """Write an IGES document.

        Parameters
        ----------
        document
            The document to write.
        unit
            Base unit for the geometry.
        mode
            IGES write mode: `0` writes faces and `1` writes BReps.

        Raises
        ------
        ValueError
            If the mode is invalid, the document is empty, or the file cannot be written.

        """
        if mode not in (0, 1):
            raise ValueError("IGES write mode must be 0 (faces) or 1 (BRep).")
        if not document.geometries:
            raise ValueError("An IGES document requires at least one geometry.")

        shapes = [shape_from_geometry(geometry, "IGES") for geometry in document.geometries]
        try:
            written = _occt.write_iges_shapes(shapes, str(self.target), unit, mode)
        except RuntimeError as error:
            raise ValueError("A geometry could not be transferred to the IGES document.") from error
        if not written:
            raise ValueError("The IGES file could not be written: {}".format(self.target))


def read_iges(source: FilePath) -> IGESDocument:
    """Read all geometries from an IGES file."""
    return IGESReader(source).read()


def write_iges(
    target: FilePath,
    geometries: Iterable[FileGeometry],
    unit: str = "MM",
    mode: int = 0,
) -> None:
    """Write multiple geometries to an IGES file."""
    IGESWriter(target).write(IGESDocument(list(geometries)), unit=unit, mode=mode)
