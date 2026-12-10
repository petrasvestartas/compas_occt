"""Open CASCADE BREP file reading and writing."""

from dataclasses import dataclass
from typing import Iterable

from compas_occt import _occt

from ._geometry import FileGeometry
from ._geometry import FilePath
from ._geometry import read_native
from ._geometry import shape_from_geometry
from ._geometry import top_level_shapes


@dataclass
class BREPDocument:
    """Collection of geometries stored in a native Open CASCADE BREP file.

    Multiple geometries are represented by direct children of a compound.

    Parameters
    ----------
    geometries
        The geometries in the document.

    """

    geometries: list[FileGeometry]


class BREPReader:
    """Read geometries from a native Open CASCADE BREP file."""

    def __init__(self, source: FilePath) -> None:
        self.source = source

    def read(self) -> BREPDocument:
        """Read the BREP document.

        Returns
        -------
        BREPDocument
            The top-level geometries in the document.

        Raises
        ------
        ValueError
            If the file cannot be read.

        """
        from compas_occt.brep import OCCBrep

        shape = read_native(_occt.read_brep, self.source, "BREP")
        return BREPDocument([OCCBrep.from_native(item) for item in top_level_shapes(shape)])


class BREPWriter:
    """Write geometries to a native Open CASCADE BREP file."""

    def __init__(self, target: FilePath) -> None:
        self.target = target

    def write(self, document: BREPDocument) -> None:
        """Write a BREP document.

        Parameters
        ----------
        document
            The document to write.

        Raises
        ------
        ValueError
            If the document is empty or the file cannot be written.

        """
        if not document.geometries:
            raise ValueError("A BREP document requires at least one geometry.")

        shapes = [shape_from_geometry(geometry, "BREP") for geometry in document.geometries]
        shape = shapes[0] if len(shapes) == 1 else _occt.compound_from_shapes(shapes)
        try:
            _occt.write_brep(shape, str(self.target))
        except RuntimeError as error:
            raise ValueError("The BREP file could not be written: {}".format(self.target)) from error


def read_brep(source: FilePath) -> BREPDocument:
    """Read all top-level geometries from a BREP file."""
    return BREPReader(source).read()


def write_brep(target: FilePath, geometries: Iterable[FileGeometry]) -> None:
    """Write geometries to a BREP file."""
    BREPWriter(target).write(BREPDocument(list(geometries)))
