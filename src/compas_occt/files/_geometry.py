"""Shared geometry types for CAD exchange files."""

import os
from os import PathLike
from typing import Callable
from typing import Protocol
from typing import TypeVar
from typing import Union

from compas_occt._occt import Shape

FilePath = Union[str, PathLike[str]]
T = TypeVar("T")


class OCCShapeProvider(Protocol):
    @property
    def occ_shape(self) -> Shape: ...


class NativeBrepProvider(Protocol):
    @property
    def native_brep(self) -> Shape: ...


FileGeometry = Union[Shape, OCCShapeProvider, NativeBrepProvider]


def shape_from_geometry(geometry: FileGeometry, format_name: str) -> Shape:
    """Extract a native `compas_occt` shape from exchange geometry.

    Parameters
    ----------
    geometry
        A native shape, or an object exposing one through `occ_shape` or `native_brep`.
    format_name
        The file format, used in the error message.

    Returns
    -------
    Shape
        The native shape.

    Raises
    ------
    TypeError
        If no native shape can be extracted.

    """
    if isinstance(geometry, Shape):
        return geometry
    shape = getattr(geometry, "occ_shape", None)
    if shape is None:
        shape = getattr(geometry, "native_brep", None)
    if not isinstance(shape, Shape):
        raise TypeError("{} geometry must be a native Shape or expose one through occ_shape or native_brep.".format(format_name))
    return shape


def read_native(reader: Callable[[str], T], source: FilePath, format_name: str) -> T:
    """Run a native reader on a file, translating missing files and native failures to `ValueError`."""
    path = os.fspath(source)
    if not os.path.isfile(path):
        raise ValueError("The {} file could not be read: {}".format(format_name, path))
    try:
        return reader(path)
    except RuntimeError as error:
        raise ValueError("The {} file could not be read: {}".format(format_name, path)) from error


def top_level_shapes(shape: Shape) -> list[Shape]:
    """Split a shape into its top-level geometries.

    A compound is split into its direct children; any other shape is returned as is.

    """
    from compas_occt import _occt

    if _occt.shape_type(shape) != 0:  # TopAbs_COMPOUND
        return [shape]
    return list(_occt.shape_iterator_children(shape))
