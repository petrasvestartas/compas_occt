import os
from typing import Literal
from typing import Optional
from typing import Self
from typing import Union
from typing import cast
from typing import overload

from compas.data import Data
from compas.geometry import Box
from compas.geometry import Curve
from compas.geometry import Frame
from compas.geometry import Line
from compas.geometry import Point
from compas.geometry import Surface
from compas.geometry import Vector
from compas.geometry._typing import TransformationType
from compas.typing import FilePath
from compas.typing import PointLike
from compas_occt import _occt as _surfaces
from compas_occt.conversions import ax3_to_compas
from compas_occt.conversions import compas_transformation_to_trsf
from compas_occt.conversions import direction_to_compas
from compas_occt.conversions import point_to_compas
from compas_occt.conversions import vector_to_compas
from compas_occt.geometry.curves.curve import OCCCurve


class OCCSurface(Surface):
    """Class representing a general surface object.

    Parameters
    ----------
    native_surface
        The native OCC surface handle wrapper.
    name
        The name of the surface.

    Attributes
    ----------
    continuity
        The degree of continuity of the surface.
    degree_u
        The degree of the surface in the U direction.
    degree_v
        The degree of the surface in the V direction.
    domain_u
        The parameter domain of the surface in the U direction.
    domain_v
        The parameter domain of the surface in the V direction.
    is_periodic_u
        Flag indicating if the surface is periodic in the U direction.
    is_periodic_v
        Flag indicating if the surface is periodic in the V direction.

    """

    def __init__(self, native_surface, name: Optional[str] = None):
        super().__init__(name=name)
        self.native_surface = native_surface

    @property
    def native_surface(self):
        return self._native_surface

    @native_surface.setter
    def native_surface(self, surface) -> None:
        self._native_surface = surface

    @property
    def occ_surface(self):
        return self._native_surface

    # ==============================================================================
    # OCC Properties
    # ==============================================================================

    @property
    def occ_shape(self):
        return _surfaces.surface_to_face(self._native_surface)

    @property
    def occ_face(self):
        return _surfaces.surface_to_face(self._native_surface)

    # ==============================================================================
    # Properties
    # ==============================================================================

    @property
    def domain_u(self) -> tuple[float, float]:
        umin, umax, _, _ = _surfaces.surface_bounds(self._native_surface)
        return umin, umax

    @property
    def domain_v(self) -> tuple[float, float]:
        _, _, vmin, vmax = _surfaces.surface_bounds(self._native_surface)
        return vmin, vmax

    @property
    def is_periodic_u(self) -> bool:
        return _surfaces.surface_is_periodic_u(self._native_surface)

    @property
    def is_periodic_v(self) -> bool:
        return _surfaces.surface_is_periodic_v(self._native_surface)

    # ==============================================================================
    # Constructors
    # ==============================================================================

    @classmethod
    def from_face(cls, face) -> "OCCSurface":
        """Construct a surface from an existing OCC TopoDS_Face (``Shape``)."""
        return cls.from_native(_surfaces.surface_from_face(face))

    @classmethod
    def from_native(cls, surface: object) -> Self:
        """Construct a surface from an existing OCC surface handle.

        Parameters
        ----------
        surface
            A native ``_occt.GeomSurface`` handle.

        Returns
        -------
        OCCSurface
            The constructed surface.

        """
        return cls(surface)

    @classmethod
    def from_occ(cls, native_surface) -> "OCCSurface":
        """Construct a surface from an existing OCC surface handle.

        .. deprecated:: 1.3
            Use `from_native` instead

        """
        return cls(native_surface)

    # ==============================================================================
    # Conversions
    # ==============================================================================

    def to_step(self, filepath: FilePath, schema: str = "AP203") -> None:
        """Write the surface geometry to a STP file.

        Parameters
        ----------
        filepath
            The path to the output file.
        schema
            The STEP schema to use.

        """
        from compas_occt import _occt as _io

        _io.face_to_step(self.occ_face, os.fspath(filepath), schema)

    # ==============================================================================
    # Methods
    # ==============================================================================

    def copy(self, cls: type[Data] | None = None, copy_guid: bool = False) -> Self:
        """Make an independent copy of the current surface.

        Parameters
        ----------
        cls
            The type of the copy. Defaults to the type of this surface.
        copy_guid
            If True, the copy keeps the GUID of this surface.

        Returns
        -------
        OCCSurface

        """
        surface_cls = cast(type[OCCSurface], cls or type(self))
        surface = surface_cls.from_native(_surfaces.surface_copy(self._native_surface))
        if self._name is not None:
            surface._name = self.name
        if copy_guid:
            surface._guid = self.guid
        return cast(Self, surface)

    def transform(self, transformation: TransformationType) -> None:
        """Transform this surface.

        Parameters
        ----------
        transformation
            A transformation or a nested transformation matrix.

        Raises
        ------
        ValueError
            If the transformation contains shear, nonuniform scaling, or a
            projective component that Open CASCADE cannot represent.

        """
        _surfaces.surface_transform(self._native_surface, compas_transformation_to_trsf(transformation))

    def isocurve_u(self, u: float) -> OCCCurve:
        """Compute the isoparametric curve at parameter u."""
        return OCCCurve.from_native(_surfaces.surface_uiso(self._native_surface, u))

    def isocurve_v(self, v: float) -> OCCCurve:
        """Compute the isoparametric curve at parameter v."""
        return OCCCurve.from_native(_surfaces.surface_viso(self._native_surface, v))

    def boundary(self) -> list[Union[Curve, Line]]:
        """Compute the boundary curves of the surface."""
        umin, umax, vmin, vmax = _surfaces.surface_bounds(self._native_surface)
        curves = [
            self.isocurve_v(vmin),
            self.isocurve_u(umax),
            self.isocurve_v(vmax),
            self.isocurve_u(umin),
        ]
        curves[-2].reverse()
        curves[-1].reverse()
        return cast(list[Union[Curve, Line]], curves)

    def point_at(self, u: float, v: float) -> Point:
        """Compute a point on the surface."""
        return point_to_compas(_surfaces.surface_point_at(self._native_surface, u, v))

    def curvature_at(self, u: float, v: float) -> Vector:
        """Compute the curvature at a point on the surface."""
        return direction_to_compas(_surfaces.surface_normal_at(self._native_surface, u, v))

    def normal_at(self, u: float, v: float) -> Vector:
        """Compute the unit normal at surface parameters U and V.

        Parameters
        ----------
        u
            The U parameter.
        v
            The V parameter.

        Returns
        -------
        Vector
            The unit surface normal.

        """
        return direction_to_compas(_surfaces.surface_normal_at(self._native_surface, u, v))

    def gaussian_curvature_at(self, u: float, v: float) -> float:
        """Compute the Gaussian curvature at a point on the surface."""
        return _surfaces.surface_gaussian_curvature_at(self._native_surface, u, v)

    def mean_curvature_at(self, u: float, v: float) -> float:
        """Compute the mean curvature at a point on the surface."""
        return _surfaces.surface_mean_curvature_at(self._native_surface, u, v)

    def frame_at(self, u: float, v: float) -> Frame:
        """Compute the local frame at a point on the surface."""
        point, uvec, vvec = _surfaces.surface_frame_at(self._native_surface, u, v)
        return Frame(point_to_compas(point), vector_to_compas(uvec), vector_to_compas(vvec))

    @property
    def aabb(self) -> Box:
        """The axis aligned bounding box of the surface."""
        cmin, cmax = _surfaces.surface_aabb(self._native_surface, 0.0, False)
        return Box.from_diagonal((point_to_compas(cmin), point_to_compas(cmax)))

    @overload
    def closest_point(self, point: PointLike, return_parameters: Literal[False] = False) -> Optional[Point]: ...

    @overload
    def closest_point(
        self,
        point: PointLike,
        return_parameters: Literal[True],
    ) -> Optional[tuple[Point, tuple[float, float]]]: ...

    def closest_point(
        self,
        point: PointLike,
        return_parameters: bool = False,
    ) -> Optional[Union[Point, tuple[Point, tuple[float, float]]]]:
        """Compute the closest point on the surface to a given point.

        Parameters
        ----------
        point
            The test point.
        return_parameters
            If True, return the UV parameters in addition to the closest point.

        Returns
        -------
        Point | tuple[Point, tuple[float, float]] | None
            If `return_parameters` is False, the nearest point on the surface.
            If `return_parameters` is True, the UV parameters in addition to the nearest point on the surface.
            If the projection fails, `None`.

        """
        result = _surfaces.surface_closest_point(self._native_surface, [float(point[0]), float(point[1]), float(point[2])])
        if result is None:
            return None
        nearest, u, v = result
        closest = point_to_compas(nearest)
        if not return_parameters:
            return closest
        return closest, (u, v)

    @property
    def obb(self) -> Box:
        """The oriented bounding box of the surface."""
        frame, xh, yh, zh = _surfaces.surface_obb(self._native_surface)
        return Box(xh, yh, zh, frame=ax3_to_compas(frame))

    def intersections_with_line(self, line: Line) -> list[Point]:
        """Compute the intersections with a line."""
        points = _surfaces.surface_intersections_with_line(self._native_surface, list(line.start), list(line.direction))
        return [point_to_compas(p) for p in points]

    def intersections_with_curve(self, curve: OCCCurve) -> list[Point]:
        """Compute the intersections with a curve."""
        points = _surfaces.surface_intersections_with_curve(self._native_surface, curve.occ_curve)
        return [point_to_compas(p) for p in points]
