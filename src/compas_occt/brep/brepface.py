from collections.abc import Sequence
from typing import Literal
from typing import Optional
from typing import cast

import compas.geometry
from compas.geometry import Brep
from compas.geometry import BrepEdge
from compas.geometry import BrepFace
from compas.geometry import BrepLoop
from compas.geometry import BrepVertex
from compas.geometry import Cone
from compas.geometry import Cylinder
from compas.geometry import Frame
from compas.geometry import NurbsSurface
from compas.geometry import Plane
from compas.geometry import Polygon
from compas.geometry import Sphere
from compas.geometry import SurfaceType
from compas.geometry import Torus
from compas_occt import _occt as _brep
from compas_occt.conversions import cone_to_occ
from compas_occt.conversions import cylinder_to_compas
from compas_occt.conversions import cylinder_to_occ
from compas_occt.conversions import plane_to_compas
from compas_occt.conversions import plane_to_occ
from compas_occt.conversions import point_to_compas
from compas_occt.conversions import sphere_to_compas
from compas_occt.conversions import sphere_to_occ
from compas_occt.conversions import torus_to_occ
from compas_occt.geometry import OCCNurbsSurface
from compas_occt.geometry import OCCSurface

from ._element_attributes import _ElementAttributes
from .brepedge import OCCBrepEdge
from .breploop import OCCBrepLoop
from .brepvertex import OCCBrepVertex


class OCCBrepFace(BrepFace):
    """
    Class representing a face in the BRep of a geometric shape.

    Parameters
    ----------
    occ_face
        An OCC BRep face.

    Attributes
    ----------
    vertices
        List of BRep vertices.
    edges
        List of BRep edges.
    loops
        List of BRep loops.
    surface
        Surface geometry from the adaptor.

    """

    @property
    def __data__(self) -> dict:
        loops = []
        for loop in self.loops:
            edges = []
            loop = cast(OCCBrepLoop, loop)
            for edge in loop.edges:
                edge = cast(OCCBrepEdge, edge)
                edgedata = {
                    "type": edge.type,
                    "curve": edge.curve,
                    "domain": edge.domain,
                    "start": edge.first_vertex.point,
                    "end": edge.last_vertex.point,
                    "orientation": edge.orientation,
                    "dimension": 3,
                }
                edges.append(edgedata)
            loops.append(edges)

        data = {
            "type": self.type,
            "surface": self.surface,
            "domain_u": self.domain_u,
            "domain_v": self.domain_v,
            "frame": Frame.worldXY(),
            "loops": loops,
            "orientation": self.orientation,
        }
        return data

    @classmethod
    def __from_data__(cls, data: dict) -> "OCCBrepFace":
        """Construct an object of this type from the provided data.

        Parameters
        ----------
        data
            The data dictionary.

        Returns
        -------
        OCCBrepFace
            An instance of this object type if the data contained in the dict has the correct schema.

        """
        raise NotImplementedError

    def __init__(self, occ_face, *, _attributes: Optional[_ElementAttributes] = None) -> None:
        super().__init__()
        self.precision = 1e-6
        self._surface = None
        self._nurbssurface = None
        self._domain = None
        self._occ_face = occ_face
        self._attributes_owner = _attributes
        if _attributes is not None:
            _attributes.bind(self, occ_face)

    def __eq__(self, other: object) -> bool:
        return self.is_equal(other)

    def is_same(self, other: object) -> bool:
        """Check if this face is the same as another face.

        Two faces are the same if they have the same location.

        Parameters
        ----------
        other
            The other face.

        Returns
        -------
        bool
            ``True`` if the faces are the same, ``False`` otherwise.

        """
        if not isinstance(other, OCCBrepFace):
            return False
        return _brep.shape_is_same(self.occ_face, other.occ_face)

    def is_equal(self, other: object) -> bool:
        """Check if this face is equal to another face.

        Two faces are equal if they have the same location and orientation.

        Parameters
        ----------
        other
            The other face.

        Returns
        -------
        bool
            ``True`` if the faces are equal, ``False`` otherwise.

        """
        if not isinstance(other, OCCBrepFace):
            return False
        return _brep.shape_is_equal(self.occ_face, other.occ_face)

    def as_brep(self) -> Brep:
        """Return a backend-neutral BRep containing only this face.

        Returns
        -------
        Brep
            A stable COMPAS wrapper around the native single-face shape.

        """
        from .brep import OCCBrep

        brep = OCCBrep.from_brepfaces([self], solid=False)
        return Brep(native_brep=brep.native_brep)

    # ==============================================================================
    # OCC Properties
    # ==============================================================================

    @property
    def occ_shape(self):
        return self.occ_face

    @property
    def occ_face(self):
        return self._occ_face

    @property
    def native_face(self):
        return self._occ_face

    @occ_face.setter
    def occ_face(self, face) -> None:
        self._surface = None
        self._nurbssurface = None
        self._domain = None
        self._occ_face = face

    @property
    def orientation(self):
        return _brep.shape_orientation(self.occ_face)

    # remove this if possible
    @property
    def nurbssurface(self) -> NurbsSurface:
        if not self._nurbssurface:
            self._nurbssurface = OCCNurbsSurface(_brep.face_to_bspline(self.occ_face))
        return cast(NurbsSurface, self._nurbssurface)

    @property
    def surface(self):
        if self.is_plane:
            return self.to_plane()
        if self.is_cylinder:
            return self.to_cylinder()
        if self.is_cone:
            return self.to_cone()
        if self.is_sphere:
            return self.to_sphere()
        if self.is_torus:
            return self.to_torus()
        if self.is_bspline:
            return self.to_nurbs()
        raise NotImplementedError

    # ==============================================================================
    # Properties
    # ==============================================================================

    @property
    def type(self) -> Literal[0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10]:
        return cast(Literal[0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10], _brep.face_type(self.occ_face))

    @property
    def is_plane(self) -> bool:
        return self.type == SurfaceType.PLANE

    @property
    def is_cylinder(self) -> bool:
        return self.type == SurfaceType.CYLINDER

    @property
    def is_sphere(self) -> bool:
        return self.type == SurfaceType.SPHERE

    @property
    def is_torus(self) -> bool:
        return self.type == SurfaceType.TORUS

    @property
    def is_cone(self) -> bool:
        return self.type == SurfaceType.CONE

    @property
    def is_bezier(self) -> bool:
        return self.type == SurfaceType.BEZIER_SURFACE

    @property
    def is_bspline(self) -> bool:
        return self.type == SurfaceType.BSPLINE_SURFACE

    # other types of surfaces:
    # -----------------------
    # revolved
    # extruded
    # offset
    # other

    @property
    def is_polygon(self) -> bool:
        """A flat polygon: a planar face bounded by straight edges only.

        A face that merely *looks* flat is not enough. Both the underlying surface and
        every bounding edge have to carry the corresponding exact geometry, because that
        is what makes the vertices of the face a faithful description of it.

        """
        if not self.is_plane:
            return False
        return all(edge.is_line for edge in self.edges)

    @property
    def vertices(self) -> list[BrepVertex]:
        return [OCCBrepVertex(vertex, _attributes=self._attributes_owner) for vertex in _brep.shape_explore(self.occ_face, 7)]

    @property
    def edges(self) -> list[BrepEdge]:
        return [OCCBrepEdge(edge, _attributes=self._attributes_owner) for edge in _brep.shape_explore(self.occ_face, 6)]

    @property
    def loops(self) -> list[BrepLoop]:
        outerloop = self.outerloop
        loops: list[BrepLoop] = [outerloop]
        for wire in _brep.shape_explore(self.occ_face, 5):
            loop = OCCBrepLoop(wire, _attributes=self._attributes_owner)
            if not loop.is_same(outerloop):
                loops.append(loop)
        return loops

    @property
    def outerloop(self) -> OCCBrepLoop:
        return OCCBrepLoop(_brep.outer_wire(self.occ_face), _attributes=self._attributes_owner)

    @property
    def innerloops(self) -> list[OCCBrepLoop]:
        outerloop = self.outerloop
        inner = []
        for loop in self.loops:
            loop = cast(OCCBrepLoop, loop)
            if not loop.is_same(outerloop):
                inner.append(loop)
        return inner

    @property
    def area(self) -> float:
        return _brep.area(self.occ_shape)

    @property
    def centroid(self) -> compas.geometry.Point:
        return point_to_compas(_brep.centroid(self.occ_shape))

    @property
    def domain_u(self) -> tuple[float, float]:
        if self._domain is None:
            self._domain = _brep.face_domain(self.occ_face)
        umin, umax, _, _ = self._domain
        return umin, umax

    @property
    def domain_v(self) -> tuple[float, float]:
        if self._domain is None:
            self._domain = _brep.face_domain(self.occ_face)
        _, _, vmin, vmax = self._domain
        return vmin, vmax

    # ==============================================================================
    # Constructors
    # ==============================================================================

    @classmethod
    def from_polygon(
        cls,
        points: Polygon,
        holes: Optional[list[OCCBrepLoop]] = None,
    ) -> "OCCBrepFace":
        """
        Construct a BRep face from a polygon.

        Parameters
        ----------
        points : Polygon
            The boundary polygon.
        holes : list[OCCBrepLoop], optional
            Inner boundary loops.

        Returns
        -------
        OCCBrepFace

        """
        return cls._from_native_builder(lambda: _brep.make_face_polygon([list(point) for point in points]), holes=holes)

    @classmethod
    def from_plane(
        cls,
        plane: Plane,
        domain_u: Optional[tuple[float, float]] = None,
        domain_v: Optional[tuple[float, float]] = None,
        loop: Optional[OCCBrepLoop] = None,
        inside: bool = True,
        holes: Optional[list[OCCBrepLoop]] = None,
        boundary: Optional[OCCBrepLoop] = None,
    ) -> "OCCBrepFace":
        """
        Construct a face from a plane.

        Parameters
        ----------
        plane
            The plane.
        domain_u : tuple[float, float], optional
            U parameter minimum and maximum.
        domain_v : tuple[float, float], optional
            V parameter minimum and maximum.
        loop : OCCBrepLoop, optional
            A boundary loop.
        inside : bool, optional
            If True, the face is inside the boundary loop.
        holes : list[OCCBrepLoop], optional
            Inner boundary loops.
        boundary : OCCBrepLoop, optional
            The external boundary loop. This is the preferred name for
            the legacy `loop` parameter.

        Returns
        -------
        OCCBrepFace

        """
        loop = cls._select_boundary(loop, boundary)
        cls._validate_boundary_options(domain_u, domain_v, loop)
        domain = None
        if domain_u is not None and domain_v is not None:
            domain = [domain_u[0], domain_u[1], domain_v[0], domain_v[1]]
        loop_shape = loop.occ_wire if loop else None
        return cls._from_native_builder(lambda: _brep.make_face_plane(plane_to_occ(plane), domain=domain, loop=loop_shape, inside=inside), holes=holes)

    @classmethod
    def from_cylinder(
        cls,
        cylinder: Cylinder,
        loop: Optional[OCCBrepLoop] = None,
        inside: bool = True,
        holes: Optional[list[OCCBrepLoop]] = None,
        boundary: Optional[OCCBrepLoop] = None,
    ) -> "OCCBrepFace":
        """
        Construct a face from a cylinder.

        Parameters
        ----------
        cylinder
            The cylinder.
        loop : OCCBrepLoop, optional
            A boundary loop.
        inside : bool, optional
            If True, the face is inside the boundary loop.
        holes : list[OCCBrepLoop], optional
            Inner boundary loops.
        boundary : OCCBrepLoop, optional
            The external boundary loop. This is the preferred name for
            the legacy `loop` parameter.

        Returns
        -------
        OCCBrepFace

        """
        loop = cls._select_boundary(loop, boundary)
        loop_shape = loop.occ_wire if loop else None
        return cls._from_native_builder(lambda: _brep.make_face_cylinder(cylinder_to_occ(cylinder), loop=loop_shape, inside=inside), holes=holes)

    @classmethod
    def from_cone(
        cls,
        cone: Cone,
        loop: Optional[OCCBrepLoop] = None,
        inside: bool = True,
        holes: Optional[list[OCCBrepLoop]] = None,
        boundary: Optional[OCCBrepLoop] = None,
    ) -> "OCCBrepFace":
        """
        Construct a face from a cone.

        Parameters
        ----------
        cone
            The cone.
        loop : OCCBrepLoop, optional
            A boundary loop.
        inside : bool, optional
            If True, the face is inside the boundary loop.
        holes : list[OCCBrepLoop], optional
            Inner boundary loops.
        boundary : OCCBrepLoop, optional
            The external boundary loop. This is the preferred name for
            the legacy `loop` parameter.

        Returns
        -------
        OCCBrepFace

        """
        loop = cls._select_boundary(loop, boundary)
        loop_shape = loop.occ_wire if loop else None
        return cls._from_native_builder(lambda: _brep.make_face_cone(cone_to_occ(cone), loop=loop_shape, inside=inside), holes=holes)

    @classmethod
    def from_sphere(
        cls,
        sphere: Sphere,
        loop: Optional[OCCBrepLoop] = None,
        inside: bool = True,
        holes: Optional[list[OCCBrepLoop]] = None,
        boundary: Optional[OCCBrepLoop] = None,
    ) -> "OCCBrepFace":
        """
        Construct a face from a sphere.

        Parameters
        ----------
        sphere
            The sphere.
        loop : OCCBrepLoop, optional
            A boundary loop.
        inside : bool, optional
            If True, the face is inside the boundary loop.
        holes : list[OCCBrepLoop], optional
            Inner boundary loops.
        boundary : OCCBrepLoop, optional
            The external boundary loop. This is the preferred name for
            the legacy `loop` parameter.

        Returns
        -------
        OCCBrepFace

        """
        loop = cls._select_boundary(loop, boundary)
        loop_shape = loop.occ_wire if loop else None
        return cls._from_native_builder(lambda: _brep.make_face_sphere(sphere_to_occ(sphere), loop=loop_shape, inside=inside), holes=holes)

    @classmethod
    def from_torus(
        cls,
        torus: Torus,
        loop: Optional[OCCBrepLoop] = None,
        inside: bool = True,
        holes: Optional[list[OCCBrepLoop]] = None,
        boundary: Optional[OCCBrepLoop] = None,
    ) -> "OCCBrepFace":
        """
        Construct a face from a torus.

        Parameters
        ----------
        torus
            The torus.
        loop : OCCBrepLoop, optional
            A boundary loop.
        inside : bool, optional
            If True, the face is inside the boundary loop.
        holes : list[OCCBrepLoop], optional
            Inner boundary loops.
        boundary : OCCBrepLoop, optional
            The external boundary loop. This is the preferred name for
            the legacy `loop` parameter.

        Returns
        -------
        OCCBrepFace

        """
        loop = cls._select_boundary(loop, boundary)
        loop_shape = loop.occ_wire if loop else None
        return cls._from_native_builder(lambda: _brep.make_face_torus(torus_to_occ(torus), loop=loop_shape, inside=inside), holes=holes)

    @classmethod
    def from_surface(
        cls,
        surface: compas.geometry.Surface,
        domain_u: Optional[tuple[float, float]] = None,
        domain_v: Optional[tuple[float, float]] = None,
        precision: float = 1e-6,
        loop: Optional[OCCBrepLoop] = None,
        inside: bool = True,
        holes: Optional[list[OCCBrepLoop]] = None,
        boundary: Optional[OCCBrepLoop] = None,
    ) -> "OCCBrepFace":
        """
        Construct a face from a surface.

        Parameters
        ----------
        surface
            The torus.
        domain_u
            U parameter minimum and maximum.
        domain_v
            V parameter minimum and maximum.
        precision
            Precision for face construction.
        loop
            A boundary loop.
        inside
            If True, the face is inside the boundary loop.
        holes
            Inner boundary loops.
        boundary
            The external boundary loop. This is the preferred name for
            the legacy `loop` parameter.

        Returns
        -------
        OCCBrepFace

        """
        loop = cls._select_boundary(loop, boundary)
        cls._validate_boundary_options(domain_u, domain_v, loop)
        if not isinstance(surface, OCCSurface):
            native_surface = getattr(surface, "native_surface", None)
            if native_surface is None:
                raise TypeError("The surface should expose OCC geometry through native_surface.")
            surface = OCCSurface.from_native(native_surface)
        occ_surface = surface.occ_surface
        domain = None
        if domain_u is not None and domain_v is not None:
            domain = [domain_u[0], domain_u[1], domain_v[0], domain_v[1]]
        loop_shape = loop.occ_wire if loop else None
        face = cls._from_native_builder(
            lambda: _brep.make_face_surface(occ_surface, domain=domain, precision=precision, loop=loop_shape, inside=inside),
            holes=holes,
        )
        face.precision = precision
        return face

    # ==============================================================================
    # Conversions
    # ==============================================================================

    def to_polygon(self) -> Polygon:
        """
        Convert the face to a polygon without underlying geometry.

        Returns
        -------
        Polygon

        """
        return self.outerloop.to_polygon()

    def to_polygons(self) -> list[Polygon]:
        """
        Convert the face to polygons without underlying geometry.

        Returns
        -------
        list[Polygon]

        """
        return [cast(OCCBrepLoop, loop).to_polygon() for loop in self.loops]

    def to_plane(self) -> Plane:
        """
        Convert the face surface geometry to a plane.

        Returns
        -------
        Plane

        """
        if not self.is_plane:
            raise Exception("Face is not a plane.")

        return plane_to_compas(_brep.face_to_plane(self.occ_face))

    def to_cylinder(self) -> Cylinder:
        """
        Convert the face surface geometry to a cylinder.

        Returns
        -------
        Cylinder

        """
        if not self.is_cylinder:
            raise Exception("Face is not a cylinder.")

        return cylinder_to_compas(_brep.face_to_cylinder(self.occ_face))

    def to_cone(self) -> Cone:
        """
        Convert the face surface geometry to a cone.

        Returns
        -------
        Cone

        """
        raise NotImplementedError

    def to_sphere(self) -> Sphere:
        """
        Convert the face surface geometry to a sphere.

        Returns
        -------
        Sphere

        """
        if not self.is_sphere:
            raise Exception("Face is not a sphere.")

        return sphere_to_compas(_brep.face_to_sphere(self.occ_face))

    def to_torus(self) -> Torus:
        """
        Convert the face surface geometry to a torus.

        Returns
        -------
        Torus

        """
        raise NotImplementedError

    def to_nurbs(self) -> NurbsSurface:
        """
        Convert the face surface geometry to a torus.

        Returns
        -------
        NurbsSurface

        """
        if not self.is_bspline:
            raise Exception("Face is not a nurbs surface.")

        return NurbsSurface.from_native(_brep.face_to_bspline(self.occ_face))

    # ==============================================================================
    # Methods
    # ==============================================================================

    def try_get_nurbssurface(
        self,
        precision=1e-3,
        continuity_u=None,
        continuity_v=None,
        maxdegree_u=5,
        maxdegree_v=5,
        maxsegments_u=1,
        maxsegments_v=1,
    ) -> Optional[NurbsSurface]:
        """
        Try to convert the underlying geometry to a Nurbs surface.

        """
        return cast(NurbsSurface, OCCNurbsSurface(_brep.face_to_bspline(self.occ_face)))

    @property
    def is_valid(self) -> bool:
        """
        Verify that the face is valid.

        Returns
        -------
        bool

        """
        return _brep.is_valid(self.occ_face)

    def fix(self) -> None:
        """
        Try to fix the face.

        Returns
        -------
        None

        """
        self.occ_face = _brep.fix_face(self.occ_face)

    def add_loop(self, loop: BrepLoop, *args: object, **kwargs: object) -> None:
        """
        Add an inner loop to the face.

        Parameters
        ----------
        loop
            The additional loop.

        Notes
        -----
        The backend-specific ``reverse`` option may be supplied positionally
        or by keyword to force the loop orientation. By default, the valid
        orientation for an inner boundary is selected automatically.

        Returns
        -------
        None

        """
        reverse = self._reverse_option(args, kwargs)
        self.occ_face = self._face_with_inner_loop(self.occ_face, loop, reverse)

    def add_loops(
        self,
        loops: Sequence[BrepLoop],
        *args: object,
        **kwargs: object,
    ) -> None:
        """
        Add inner loops to the face.

        Parameters
        ----------
        loops
            The additional loops.

        Notes
        -----
        The backend-specific ``reverse`` option may be supplied positionally
        or by keyword to force the loop orientation. By default, the valid
        orientation for every inner boundary is selected automatically.

        Returns
        -------
        None

        """
        reverse = self._reverse_option(args, kwargs)
        face = self.occ_face
        for loop in loops:
            face = self._face_with_inner_loop(face, loop, reverse)
        self.occ_face = face

    @staticmethod
    def _reverse_option(args: tuple[object, ...], kwargs: dict[str, object]) -> Optional[bool]:
        if len(args) > 1 or any(key != "reverse" for key in kwargs) or (args and "reverse" in kwargs):
            raise TypeError("Only the backend-specific 'reverse' option is supported.")
        reverse = args[0] if args else kwargs.get("reverse")
        if reverse is not None and not isinstance(reverse, bool):
            raise TypeError("The 'reverse' option must be a bool or None.")
        return reverse

    @staticmethod
    def _face_with_inner_loop(face, loop: BrepLoop, reverse: Optional[bool]):
        orientations = [reverse] if reverse is not None else [False, True]
        for should_reverse in orientations:
            try:
                candidate = _brep.face_add_loop(face, loop.native_loop, should_reverse)
            except Exception:
                continue
            if _brep.is_valid(candidate):
                return candidate
        raise ValueError("The loop cannot be added as a valid inner boundary of this face.")

    @classmethod
    def _from_native_builder(cls, build, holes: Optional[list[OCCBrepLoop]] = None) -> "OCCBrepFace":
        try:
            native_face = build()
        except Exception as error:
            raise ValueError("The external boundary does not define a face on the surface.") from error
        face = cls(native_face)
        if not face.is_valid:
            raise ValueError("The external boundary does not define a valid face on the surface.")
        if holes:
            face.add_loops(holes)
        return face

    @staticmethod
    def _validate_boundary_options(
        domain_u: Optional[tuple[float, float]],
        domain_v: Optional[tuple[float, float]],
        loop: Optional[OCCBrepLoop],
    ) -> None:
        if (domain_u is None) != (domain_v is None):
            raise ValueError("Both domain_u and domain_v are required to bound a face by parameter domains.")
        if loop is not None and domain_u is not None:
            raise ValueError("A face cannot be bounded by both parameter domains and an external loop.")

    @staticmethod
    def _select_boundary(
        loop: Optional[OCCBrepLoop],
        boundary: Optional[OCCBrepLoop],
    ) -> Optional[OCCBrepLoop]:
        if loop is not None and boundary is not None:
            raise ValueError("Use either boundary or the legacy loop parameter, not both.")
        return boundary if boundary is not None else loop
