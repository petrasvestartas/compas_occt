from math import isfinite
from math import radians
from os import PathLike
from typing import Literal
from typing import Optional
from typing import Union
from typing import cast

import compas.datastructures
import compas.geometry
from compas.data import Data
from compas.datastructures import Mesh
from compas.geometry import Box
from compas.geometry import BrepVertex
from compas.geometry import Curve
from compas.geometry import Frame
from compas.geometry import Plane
from compas.geometry import Point
from compas.geometry import Polygon
from compas.geometry import Polyline
from compas.geometry import Tessellation
from compas.geometry import Translation
from compas.geometry import Vector
from compas.geometry import is_point_behind_plane
from compas.tolerance import TOL
from compas_occt import _occt as _brep
from compas_occt import _occt as _io
from compas_occt import _occt as _meshing
from compas_occt.conversions import aabb_to_compas
from compas_occt.conversions import compas_transformation_to_trsf
from compas_occt.conversions import frame_to_occ_ax2
from compas_occt.conversions import location_to_compas
from compas_occt.conversions import ngon_to_face
from compas_occt.conversions import obb_to_compas
from compas_occt.conversions import point_to_compas
from compas_occt.conversions import quad_to_face
from compas_occt.conversions import triangle_to_face
from compas_occt.conversions import vector_to_occ
from compas_occt.geometry import OCCCurve
from compas_occt.geometry import OCCNurbsSurface
from compas_occt.geometry import OCCSurface
from compas_occt.occ import COMPOUND
from compas_occt.occ import COMPSOLID
from compas_occt.occ import FACE
from compas_occt.occ import SHELL
from compas_occt.occ import SOLID
from compas_occt.occ import compute_shape_centreofmass
from compas_occt.occ import split_shapes

from ._element_attributes import _attach_element_attributes
from ._element_attributes import _remap_element_attributes
from ._element_attributes import _require_element_attributes
from .brepedge import OCCBrepEdge
from .brepface import OCCBrepFace
from .breploop import OCCBrepLoop
from .brepvertex import OCCBrepVertex
from .errors import BrepBooleanError
from .errors import BrepError
from .errors import BrepFilletError
from .errors import BrepTessellationError

FilePath = Union[str, PathLike[str]]


def _shape_list(items) -> list:
    if isinstance(items, list):
        return [item.native_brep for item in items]
    return [items.native_brep]


def _edge_endpoint_key(edge: OCCBrepEdge) -> Optional[tuple]:
    """The unordered endpoint coordinates of an edge, or None if it has none."""
    try:
        a = TOL.geometric_key(edge.first_vertex.point)
        b = TOL.geometric_key(edge.last_vertex.point)
    except RuntimeError:
        # An unbounded edge -- one built from an infinite line, say -- has vertices
        # without a point. There is nothing to key on, and such edges are rare enough
        # that sharing a single bucket costs nothing.
        return None
    return (a, b) if a <= b else (b, a)


def _unique_edges(edges: list[OCCBrepEdge]) -> list[OCCBrepEdge]:
    """Filter out the repeated occurrences of the same edge.

    Exploring a shape for edges visits every face, so an edge shared by two faces
    comes back twice. Identity is decided by :meth:`OCCBrepEdge.is_same`, but calling
    that against everything seen so far is quadratic, which is painful on large models.
    Edges are therefore bucketed first by their (unordered) endpoint coordinates, and
    ``is_same`` only has to separate the few edges that land in the same bucket.
    Repeated occurrences share a single underlying shape, so their coordinates -- and
    hence their bucket -- are identical.

    """
    buckets: dict[Optional[tuple], list[OCCBrepEdge]] = {}
    unique = []
    for edge in edges:
        bucket = buckets.setdefault(_edge_endpoint_key(edge), [])
        if any(edge.is_same(other) for other in bucket):
            continue
        bucket.append(edge)
        unique.append(edge)
    return unique


def _finalize_boolean(brep: "OCCBrep") -> "OCCBrep":
    """Post-process the result of an OCCT boolean operation.

    An OCCT boolean already returns a valid shape - normally a COMPOUND holding
    one solid per connected piece of the result. Sewing that is not a repair, it
    is damage: ``sew()`` flattens the compound into loose shells, and
    ``make_solid()`` only rewraps a shape whose own type is SHELL, so a compound
    is skipped entirely. The result is a Brep whose ``.solids`` is empty and
    whose ``.is_solid`` is False, even though the operation succeeded.

    That matters most for a cut that fragments its target - a carved part plus
    slivers - because selecting the real body out of the pieces is impossible
    once ``.solids`` reports nothing, and ``.volume`` then silently sums every
    fragment instead of measuring the part.

    So a result that carries solids is left as the kernel produced it, with one
    exception: a compound holding exactly one solid is unwrapped to that solid.
    That is the common case, and returning the solid itself rather than a
    compound wrapping it is what makes ``.is_solid`` and ``.volume`` answer
    correctly.

    A result with NO solids is a different matter. Boolean operands are not
    always closed - cutting one open shell with another gives back loose faces,
    which have no solid structure to preserve and genuinely do want sewing into
    a shell. That case keeps the original heal-then-solidify behaviour, so open
    input behaves exactly as it did before.

    Parameters
    ----------
    brep
        The Brep wrapping the raw boolean result.

    Returns
    -------
    OCCBrep

    """
    if brep.type == SHELL:
        # A shell result is the one case that genuinely needs rewrapping.
        brep.make_solid()
        return brep

    solids = _brep.shape_explore(brep.occ_shape, 2)

    if not solids:
        # No solid structure to protect: this is the open-shape case, where
        # sewing the loose faces back into a shell is the right thing to do.
        brep.heal()
        brep.make_solid()
        return brep

    if len(solids) == 1 and brep.type == COMPOUND:
        return type(brep).from_native(solids[0])

    return brep


def _planar_face_from_wire(wire):
    """Build a planar face bounded by a closed wire (``BRepBuilderAPI_MakeFace(wire, true)``)."""
    try:
        return _brep.make_face_wire(wire)
    except RuntimeError as error:
        raise ValueError("Capped extrusions require a closed planar profile.") from error


class OCCBrep(Data):
    """
    Class for Boundary Representation of geometric entities.

    Attributes
    ----------
    vertices
        The vertices of the Brep.
    edges
        The edges of the Brep.
    loops
        The loops of the Brep.
    faces
        The faces of the Brep.
    frame
        The local coordinate system of the Brep.
    area
        The surface area of the Brep.
    volume
        The volume of the regions contained by the Brep.

    """

    @property
    def __data__(self) -> dict:
        return self.to_data(include_native=True)

    @classmethod
    def __from_data__(cls, data: dict) -> "OCCBrep":
        """Construct an OCCBrep from its data representation.

        Parameters
        ----------
        data
            The data dictionary.

        Returns
        -------
        OCCBrep

        """
        return cls.from_data(data)

    def __init__(self) -> None:
        super().__init__()
        self._vertices = None
        self._edges = None
        self._loops = None
        self._faces = None
        self._shells = None
        self._solids = None

        self._aabb = None
        self._obb = None
        self._area = None
        self._volume = None
        self._centroid = None

    def __sub__(self, other: "OCCBrep") -> "OCCBrep":
        """Compute the boolean difference using the "-" operator."""
        return self.boolean_difference(other)

    def __and__(self, other: "OCCBrep") -> "OCCBrep":
        """Compute the boolean intersection using the "&" operator."""
        return self.boolean_intersection(other)

    def __add__(self, other: "OCCBrep") -> "OCCBrep":
        """Compute the boolean union using the "+" operator."""
        return self.boolean_union(other)

    def copy(self, cls: Optional[type] = None, copy_guid: bool = False) -> "OCCBrep":
        """Deep-copy this BRep using the native OCC copying mechanism.

        Parameters
        ----------
        cls
            The type of BRep implementation to return.
        copy_guid
            If `True`, copy the data object identifier.

        Returns
        -------
        OCCBrep

        """
        target_cls = cls or type(self)
        shape = _brep.copy(self.occ_shape)
        _remap_element_attributes(self.occ_shape, shape, copy=True)
        brep = target_cls.from_native(shape)
        brep.name = self.name
        if copy_guid:
            brep._guid = self.guid
        return brep

    # ==============================================================================
    # Customization
    # ==============================================================================

    # ==============================================================================
    # OCC Properties
    # ==============================================================================

    @property
    def occ_shape(self):
        return self._occ_shape

    @occ_shape.setter
    def occ_shape(self, shape) -> None:
        self._occ_shape = shape
        self._vertices = None
        self._edges = None
        self._loops = None
        self._faces = None
        self._shells = None
        self._solids = None
        self._aabb = None
        self._obb = None
        self._area = None
        self._volume = None
        self._centroid = None

    @property
    def native_brep(self):
        return self.occ_shape

    @native_brep.setter
    def native_brep(self, shape) -> None:
        self.occ_shape = shape

    @property
    def orientation(self) -> Literal[0, 1, 2, 3]:
        return cast(Literal[0, 1, 2, 3], _brep.shape_orientation(self.occ_shape))

    # ==============================================================================
    # Properties
    # ==============================================================================

    @property
    def type(self) -> int:
        return _brep.shape_type(self.occ_shape)

    @property
    def is_shell(self):
        return self.type == SHELL

    @property
    def is_solid(self):
        return self.type == SOLID

    @property
    def is_compound(self):
        return self.type == COMPOUND

    @property
    def is_compoundsolid(self):
        return self.type == COMPSOLID

    @property
    def is_valid(self) -> bool:
        return _brep.is_valid(self.occ_shape)

    @property
    def is_orientable(self) -> bool:
        """Whether the BRep is orientable.

        Raises
        ------
        NotImplementedError
            OCC does not currently compute this semantic property.

        """
        raise NotImplementedError("OCC does not compute whether a BRep is orientable.")

    @property
    def is_closed(self) -> bool:
        """Whether the BRep has no naked boundaries.

        Raises
        ------
        NotImplementedError
            OCC does not currently compute this semantic property.

        """
        raise NotImplementedError("OCC does not compute whether a BRep has naked boundaries.")

    @property
    def is_infinite(self) -> bool:
        """Whether the BRep is infinite.

        Raises
        ------
        NotImplementedError
            OCC does not currently compute this semantic property.

        """
        raise NotImplementedError("OCC does not compute whether a BRep is infinite.")

    @property
    def is_convex(self) -> bool:
        """Whether the BRep is convex.

        Raises
        ------
        NotImplementedError
            OCC does not currently compute this semantic property.

        """
        raise NotImplementedError("OCC does not compute whether a BRep is convex.")

    @property
    def is_manifold(self) -> bool:
        """Whether the BRep is manifold.

        Raises
        ------
        NotImplementedError
            OCC does not currently compute this semantic property.

        """
        raise NotImplementedError("OCC does not compute whether a BRep is manifold.")

    @property
    def is_surface(self) -> bool:
        """Whether the BRep consists of a single face."""
        return self.type == FACE

    @property
    def is_polygonal(self) -> bool:
        """True if every face of the Brep is a flat polygon.

        This is the precondition of :meth:`to_polylines`: a Brep whose faces are all
        planar and bounded by straight edges is fully described by the vertices of its
        loops, so nothing is lost by reducing it to polylines. A Brep without faces is
        not polygonal.

        """
        faces = self.faces
        if not faces:
            return False
        return all(face.is_polygon for face in faces)

    # ==============================================================================
    # Geometric Components
    # ==============================================================================

    @property
    def points(self) -> list[Point]:
        points = []
        seen = []
        for vertex in self.vertices:
            if any(vertex.is_same(test) for test in seen):
                continue
            seen.append(vertex)
            points.append(vertex.point)
        return points

    @property
    def curves(self) -> list[OCCCurve]:
        curves = []
        for edge in self.edges:
            curves.append(edge.curve)
        return curves

    @property
    def surfaces(self) -> list[OCCSurface]:
        surfaces = []
        for face in self.faces:
            surfaces.append(face.surface)
        return surfaces

    # ==============================================================================
    # Topological Components
    # ==============================================================================

    @property
    def vertices(self) -> list[OCCBrepVertex]:
        if self._vertices is None:
            attributes = _require_element_attributes(self.occ_shape)
            self._vertices = [OCCBrepVertex(vertex, _attributes=attributes) for vertex in _brep.shape_explore(self.occ_shape, 7)]
        return self._vertices

    @property
    def edges(self) -> list[OCCBrepEdge]:
        if self._edges is None:
            attributes = _require_element_attributes(self.occ_shape)
            self._edges = [OCCBrepEdge(edge, _attributes=attributes) for edge in _brep.shape_explore(self.occ_shape, 6)]
        return self._edges

    @property
    def loops(self) -> list[OCCBrepLoop]:
        if self._loops is None:
            attributes = _require_element_attributes(self.occ_shape)
            self._loops = [OCCBrepLoop(wire, _attributes=attributes) for wire in _brep.shape_explore(self.occ_shape, 5)]
        return self._loops

    @property
    def faces(self) -> list[OCCBrepFace]:
        if self._faces is None:
            attributes = _require_element_attributes(self.occ_shape)
            self._faces = [OCCBrepFace(face, _attributes=attributes) for face in _brep.shape_explore(self.occ_shape, 4)]
        return self._faces

    @property
    def shells(self) -> list["OCCBrep"]:
        if self._shells is None:
            self._shells = [self._subbrep(shell) for shell in _brep.shape_explore(self.occ_shape, 3)]
        return self._shells

    @property
    def solids(self) -> list["OCCBrep"]:
        if self._solids is None:
            self._solids = [self._subbrep(solid) for solid in _brep.shape_explore(self.occ_shape, 2)]
        return self._solids

    def _subbrep(self, shape) -> "OCCBrep":
        _attach_element_attributes(shape, _require_element_attributes(self.occ_shape))
        return OCCBrep.from_native(shape)

    # ==============================================================================
    # Geometric Properties
    # ==============================================================================

    @property
    def frame(self) -> Frame:
        return location_to_compas(_brep.location_frame(self.occ_shape))

    @property
    def area(self) -> float:
        if self._area is None:
            self._area = _brep.area(self.native_brep)
        return self._area

    @property
    def volume(self) -> float:
        if self._volume is None:
            self._volume = _brep.volume(self.occ_shape)
        return self._volume

    @property
    def centroid(self) -> Point:
        if self._centroid is None:
            self._centroid = point_to_compas(_brep.centroid(self.occ_shape))
        return self._centroid

    @property
    def aabb(self) -> Box:
        if self._aabb is None:
            self._aabb = aabb_to_compas(_brep.aabb(self.native_brep, False))
        return self._aabb

    @property
    def obb(self) -> Box:
        if self._obb is None:
            self._obb = obb_to_compas(_brep.obb(self.native_brep))
        return self._obb

    @property
    def convex_hull(self) -> Mesh:
        raise NotImplementedError

    # ==============================================================================
    # Read/Write
    # ==============================================================================

    def to_data(self, include_native: bool = False, units: Optional[str] = None) -> dict:
        """Convert the BRep to versioned JSON-compatible data.

        Parameters
        ----------
        include_native
            If `True`, include an exact Base64-encoded OCC BREP payload.
        units
            The unit identifier associated with the coordinates.

        Returns
        -------
        dict
            The versioned neutral schema and optional native payload.

        """
        from .serialization import brep_to_data

        return brep_to_data(self, include_native=include_native, units=units)

    @classmethod
    def from_data(
        cls,
        data: dict,
        prefer_native: bool = True,
        validate: bool = True,
        heal: bool = False,
    ) -> "OCCBrep":
        """Construct a BRep from versioned or legacy serialization data.

        Parameters
        ----------
        data
            The serialization data.
        prefer_native
            If `True`, use a compatible native payload when available.
        validate
            If `True`, reject an invalid reconstructed shape.
        heal
            If `True`, heal a neutral reconstruction before validation.

        Returns
        -------
        OCCBrep
            The reconstructed BRep.

        """
        from .serialization import brep_from_data

        brep = brep_from_data(data, prefer_native=prefer_native, validate=validate, heal=heal)
        if cls is OCCBrep:
            return brep
        return cls.from_native(brep.native_brep)

    @classmethod
    def from_brep(cls, filename: FilePath) -> "OCCBrep":
        """Construct a BRep from a native Open CASCADE BREP file.

        Parameters
        ----------
        filename
            The file path.

        Returns
        -------
        OCCBrep
            The geometry stored in the file.

        """
        return cls.from_native(_io.read_brep(str(filename)))

    @classmethod
    def from_step(
        cls,
        filename: FilePath,
        heal: bool = False,
        solid: bool = False,
    ) -> "OCCBrep":
        """
        Conctruct a BRep from the data contained in a STEP file.

        Parameters
        ----------
        filename
            The file.
        solid
            If True, convert shells to solids when possible.

        Returns
        -------
        OCCBrep

        """
        shape = _io.read_step(str(filename))
        brep = cls.from_native(shape)
        if heal:
            brep.heal()
        if solid:
            brep.make_solid()
        return brep

    @classmethod
    def from_step_with_attributes(cls, filename: FilePath) -> list[tuple["OCCBrep", str, dict]]:
        """Read a STEP file together with the name and attributes of each top-level shape.

        Parameters
        ----------
        filename
            The file.

        Returns
        -------
        list[tuple[OCCBrep, str, dict]]
            For every free shape in the file: the Brep, its name, and a dict with its
            string, integer, and real attributes (see :meth:`to_step_with_attributes`).

        """
        records = _io.read_step_with_attributes(str(filename))
        return [(cls.from_native(shape), name, {**strings, **integers, **reals}) for shape, name, strings, integers, reals in records]

    def to_step_with_attributes(
        self,
        filepath: FilePath,
        name: Optional[str] = None,
        attributes: Optional[dict] = None,
    ) -> None:
        """Write the BRep to a STEP file with a name and custom attributes.

        The attributes are stored as user-defined properties (``general_property``
        entities) following the OCCT extended data exchange (XDE) conventions.

        Parameters
        ----------
        filepath
            Location of the file.
        name
            The name of the shape in the STEP file.
        attributes
            A mapping of attribute names to ``str``, ``int``, or ``float`` values.

        Returns
        -------
        None

        """
        strings: dict[str, str] = {}
        integers: dict[str, int] = {}
        reals: dict[str, float] = {}
        for key, value in (attributes or {}).items():
            if isinstance(value, bool):
                integers[key] = int(value)
            elif isinstance(value, int):
                integers[key] = value
            elif isinstance(value, float):
                reals[key] = value
            else:
                strings[key] = str(value)
        _io.write_step_with_attributes(self.occ_shape, str(filepath), name or self.name or "", strings, integers, reals)

    @classmethod
    def from_iges(cls, filename: FilePath, solid: bool = True) -> "OCCBrep":
        """
        Conctruct a BRep from the data contained in a IGES file.

        Parameters
        ----------
        filename
            The file.
        solid
            If True, convert shells to solids when possible.

        Returns
        -------
        OCCBrep

        """
        shape = _io.read_iges(str(filename))
        brep = cls.from_native(shape)
        brep.heal()
        if solid:
            brep.make_solid()
        return brep

    def to_brep(
        self,
        filepath: FilePath,
    ) -> None:
        """
        Write the BRep shape to a BREP file.

        Parameters
        ----------
        filepath
            Location of the file.

        Returns
        -------
        None

        """
        _io.write_brep(self.native_brep, str(filepath))

    def to_step(
        self,
        filepath: FilePath,
        unit: str = "MM",
        author: Optional[str] = None,
        name: Optional[str] = None,
        description: Optional[str] = None,
        organization: Optional[str] = None,
    ) -> None:
        """
        Write the BRep shape to a STEP file.

        Parameters
        ----------
        filepath
            Location of the file.
        unit
            Base units for the geometry in the file.

        Returns
        -------
        None

        """
        _io.write_step(
            self.occ_shape,
            str(filepath),
            unit,
            name or self.name or "",
            author or "",
            organization or "",
            description or "",
        )

    def to_stl(
        self,
        filepath: FilePath,
        linear_deflection: float = 1e-3,
        angular_deflection: float = 0.5,
    ) -> bool:
        """
        Write the BRep shape to a STL file.

        Parameters
        ----------
        filepath
            Location of the file.
        linear_deflection
            Allowable deviation between curved geometry and mesh discretisation.
        angular_deflection
            Maximum angle between two adjacent facets.

        Returns
        -------
        None

        """
        return _io.write_stl(self.occ_shape, str(filepath), linear_deflection, angular_deflection)

    def to_iges(self, filepath: FilePath) -> bool:
        """
        Write the BRep shape to a IGES file.

        Parameters
        ----------
        filepath
            Location of the file.

        Returns
        -------
        None

        """
        return _io.write_iges(self.occ_shape, str(filepath))

    # ==============================================================================
    # Constructors
    # ==============================================================================

    @classmethod
    def from_box(cls, box: compas.geometry.Box) -> "OCCBrep":
        """
        Construct a BRep from a COMPAS box.

        Parameters
        ----------
        box

        Returns
        -------
        OCCBrep

        """
        xaxis = box.frame.xaxis.scaled(-0.5 * box.xsize)
        yaxis = box.frame.yaxis.scaled(-0.5 * box.ysize)
        zaxis = box.frame.zaxis.scaled(-0.5 * box.zsize)
        frame = box.frame.transformed(Translation.from_vector(xaxis + yaxis + zaxis))
        shape = _brep.make_box(frame_to_occ_ax2(frame), box.xsize, box.ysize, box.zsize)
        return cls.from_native(shape)

    @classmethod
    def from_brepfaces(cls, faces: list[OCCBrepFace], solid: bool = True) -> "OCCBrep":
        """
        Make a BRep from a list of BRep faces forming an open or closed shell.

        Parameters
        ----------
        faces
            The input faces.
        solid
            Flag indicating that if the resulting shape should be converted to a solid, if possible.

        Returns
        -------
        OCCBrep

        """
        occ_faces = []
        for face in faces:
            if not face.is_valid:
                face.fix()
            occ_faces.append(face.occ_face)
        shell = _brep.shell_from_faces(occ_faces)
        brep = cls.from_native(shell)
        brep.heal()
        if solid:
            brep.make_solid()
        return brep

    @classmethod
    def from_breps(cls, breps: list["OCCBrep"]) -> "OCCBrep":
        """
        Construct one compound BRep out of multiple individual BReps.
        """
        compound = _brep.compound_from_shapes([brep.native_brep for brep in breps])
        return cls.from_native(compound)

    @classmethod
    def from_cone(cls, cone: compas.geometry.Cone) -> "OCCBrep":
        """
        Construct a BRep from a COMPAS cone.

        Parameters
        ----------
        cone
            A COMPAS cone.

        Returns
        -------
        OCCBrep

        """
        raise NotImplementedError

    @classmethod
    def from_curves(cls, curves: list[compas.geometry.NurbsCurve]) -> "OCCBrep":
        """
        Construct a BRep from a set of curves.

        Parameters
        ----------
        curves
            The input curves.

        Returns
        -------
        OCCBrep
            The resulting BRep.

        """
        raise NotImplementedError

    @classmethod
    def from_cylinder(cls, cylinder: compas.geometry.Cylinder) -> "OCCBrep":
        """
        Construct a BRep from a COMPAS cylinder.

        Parameters
        ----------
        cylinder
            A COMPAS cylinder.

        Returns
        -------
        OCCBrep

        """
        height = cylinder.height
        radius = cylinder.radius
        frame = cylinder.frame
        shape = _brep.make_cylinder(frame_to_occ_ax2(frame), radius, height)
        return cls.from_native(shape)

    @classmethod
    def from_extrusion(
        cls,
        profile: Union[Curve, Polyline, OCCBrepEdge, OCCBrepFace],
        vector: Vector,
        cap_ends: bool = True,
    ) -> "OCCBrep":
        """
        Construct a BRep by extruding a closed curve along a direction vector.

        Parameters
        ----------
        profile
            The base profile of the extrusion.
        vector
            The extrusion vector.
            The extrusion has the same height as the length vector.
        cap_ends
            If ``True``, cap the planar ends of the extrusion when possible.

        Returns
        -------
        OCCBrep

        """
        if isinstance(profile, OCCBrepFace):
            if cap_ends:
                shape = profile.occ_face
            else:
                shape = _brep.compound_from_shapes([cast(OCCBrepLoop, loop).occ_wire for loop in profile.loops])
        else:
            if isinstance(profile, Polyline):
                wire = OCCBrepLoop.from_polyline(profile).occ_wire
                shape = wire
            else:
                if isinstance(profile, OCCBrepEdge):
                    edge = profile.occ_edge
                elif isinstance(profile, OCCCurve):
                    edge = OCCBrepEdge.from_curve(profile).occ_edge
                else:
                    native_curve = getattr(profile, "native_curve", None)
                    if native_curve is None:
                        raise TypeError("The extrusion profile should be a curve, polyline, BRep edge, or BRep face.")
                    edge = OCCBrepEdge.from_curve(OCCCurve.from_native(native_curve)).occ_edge
                shape = edge
                try:
                    wire = _brep.make_wire([edge])
                except Exception as error:
                    raise ValueError("The extrusion profile could not be converted to a wire.") from error
            if cap_ends:
                shape = _planar_face_from_wire(wire)

        brep = cls()
        brep.native_brep = _brep.make_prism(shape, vector_to_occ(vector))
        return brep

    @classmethod
    def from_loft(
        cls,
        curves: list[OCCCurve],
        start: Optional[Point] = None,
        end: Optional[Point] = None,
    ) -> "OCCBrep":
        """Construct a Brep by lofing through a sequence of curves.

        Parameters
        ----------
        curves
            The loft curves.
        start
            The start point of the loft.
        end
            The end point of the loft.

        Returns
        -------
        OCCBrep

        """
        if start or end:
            raise NotImplementedError
        wires = [OCCBrepLoop.from_edges([OCCBrepEdge.from_curve(curve)]).occ_wire for curve in curves]
        shape = _brep.make_thrusections(wires, False, False)
        return OCCBrep.from_native(shape)

    @classmethod
    def from_mesh(cls, mesh: compas.datastructures.Mesh, solid: bool = True) -> "OCCBrep":
        """
        Construct a BRep from a COMPAS mesh.

        Parameters
        ----------
        mesh
            The input mesh.
        solid
            Flag indicating that if the resulting shape should be converted to a solid, if possible.

        Returns
        -------
        OCCBrep

        """
        faces = []
        for face in mesh.faces():
            points = mesh.face_polygon(face)
            if len(points) == 3:
                faces.append(triangle_to_face(points))
            elif len(points) == 4:
                faces.append(quad_to_face(points))
            else:
                faces.append(ngon_to_face(points))
        shell = _brep.shell_from_faces(faces)
        brep = cls.from_native(shell)
        brep.heal()
        if solid:
            brep.make_solid()
        return brep

    @classmethod
    def from_native(cls, shape) -> "OCCBrep":
        """
        Construct a BRep from an OCC shape.

        Parameters
        ----------
        shape
            The OCC shape.

        Returns
        -------
        OCCBrep

        """
        return cls.from_shape(shape)

    @classmethod
    def from_polygons(cls, polygons: list[compas.geometry.Polygon], solid: bool = True) -> "OCCBrep":
        """
        Construct a BRep from a set of polygons.

        Parameters
        ----------
        polygons
            The input polygons.
        solid
            Flag indicating that if the resulting shape should be converted to a solid, if possible.

        Returns
        -------
        OCCBrep

        """
        faces = []
        for points in polygons:
            if len(points) == 3:
                faces.append(triangle_to_face(points))
            elif len(points) == 4:
                faces.append(quad_to_face(points))
            else:
                faces.append(ngon_to_face(points))
        shell = _brep.shell_from_faces(faces)
        brep = cls.from_native(shell)
        brep.heal()
        if solid:
            brep.make_solid()
        return brep

    # @classmethod
    # def from_pipe(cls) -> "OCCBrep":
    #     pass

    @classmethod
    def from_plane(
        cls,
        plane: Plane,
        domain_u: tuple[float, float] = (-1.0, +1.0),
        domain_v: tuple[float, float] = (-1.0, +1.0),
    ) -> "OCCBrep":
        """
        Make a BRep from a plane.

        Parameters
        ----------
        plane
            A COMPAS plane.
        domain_u
            The domain of the plane in the U direction.
        domain_v
            The domain of the plane in the V direction.

        Returns
        -------
        OCCBrep

        """
        return cls.from_brepfaces([OCCBrepFace.from_plane(plane, domain_u=domain_u, domain_v=domain_v)])

    @classmethod
    def from_planes(cls, planes: list[Plane], solid: bool = True) -> "OCCBrep":
        """
        Make a BRep from a list of planes.

        Parameters
        ----------
        planes
            The input planes.
        solid
            Flag indicating that if the resulting shape should be converted to a solid, if possible.

        Returns
        -------
        OCCBrep

        """
        faces = []
        for plane in planes:
            faces.append(OCCBrepFace.from_plane(plane))
        return cls.from_brepfaces(faces, solid=solid)

    @classmethod
    def from_shape(cls, shape) -> "OCCBrep":
        """
        Construct a BRep from an OCC shape.

        Parameters
        ----------
        shape
            The OCC shape.

        Returns
        -------
        OCCBrep

        """
        brep = cls()
        brep.native_brep = shape
        return brep

    @classmethod
    def from_sphere(cls, sphere: compas.geometry.Sphere) -> "OCCBrep":
        """
        Construct a BRep from a COMPAS sphere.

        Parameters
        ----------
        sphere
            A COMPAS sphere.

        Returns
        -------
        OCCBrep

        """
        shape = _brep.make_sphere(list(sphere.frame.point), sphere.radius)
        return cls.from_native(shape)

    @classmethod
    def from_surface(
        cls,
        surface: Union[compas.geometry.Surface, OCCNurbsSurface],
        domain_u: Optional[tuple[float, float]] = None,
        domain_v: Optional[tuple[float, float]] = None,
        precision: float = 1e-6,
        loop: Optional[OCCBrepLoop] = None,
        inside: bool = True,
        holes: Optional[list[OCCBrepLoop]] = None,
        boundary: Optional[OCCBrepLoop] = None,
    ) -> "OCCBrep":
        """
        Construct a BRep from a COMPAS surface.

        Parameters
        ----------
        surface
            The input surface.
        domain_u
            The domain of the surface in the U direction.
        domain_v
            The domain of the surface in the V direction.
        precision
            The precision of the discretisation of the surface.
        loop
            The loop to trim the surface with.
        inside
            Whether to keep the inside or outside of the loop.
        holes
            Inner boundary loops.
        boundary
            The external boundary loop. This is the preferred name for
            the legacy `loop` parameter.

        Returns
        -------
        OCCBrep

        """
        face = OCCBrepFace.from_surface(
            surface,
            domain_u=domain_u,
            domain_v=domain_v,
            precision=precision,
            loop=loop,
            inside=inside,
            holes=holes,
            boundary=boundary,
        )
        return cls.from_brepfaces([face])

    @classmethod
    def from_sweep(
        cls,
        profile: Union[OCCBrepEdge, OCCBrepFace],
        path: OCCBrepLoop,
    ) -> "OCCBrep":
        """
        Construct a BRep by sweeping a profile along a path.

        References
        ----------
        https://dev.opencascade.org/doc/occt-7.4.0/refman/html/class_b_rep_prim_a_p_i___make_sweep.html
        https://dev.opencascade.org/doc/occt-7.4.0/refman/html/class_b_rep_offset_a_p_i___make_pipe.html
        https://dev.opencascade.org/doc/occt-7.4.0/refman/html/class_b_rep_offset_a_p_i___make_pipe_shell.html

        """
        brep = cls()
        brep.native_brep = _brep.make_pipe(path.occ_wire, profile.occ_shape)
        return brep

    @classmethod
    def from_torus(cls, torus: compas.geometry.Torus) -> "OCCBrep":
        """
        Construct a BRep from a COMPAS torus.

        Parameters
        ----------
        torus
            A COMPAS torus.

        Returns
        -------
        OCCBrep

        """
        frame = torus.frame
        shape = _brep.make_torus(frame_to_occ_ax2(frame), torus.radius_axis, torus.radius_pipe)
        return cls.from_native(shape)

    # create patch
    # create offset

    # ==============================================================================
    # Boolean Constructors
    # ==============================================================================

    @classmethod
    def from_boolean_difference(
        cls,
        A: Union["OCCBrep", list["OCCBrep"]],
        B: Union["OCCBrep", list["OCCBrep"]],
        tol=None,
    ) -> "OCCBrep":
        """
        Construct a BRep from the boolean difference of two other BReps.

        Parameters
        ----------
        A
            A OCCBrep or list of OCCBreps to subtract from.
        B
            A OCCBrep or list of OCCBreps to subtract.

        Returns
        -------
        OCCBrep

        """
        tol = tol or TOL.absolute
        shape = _brep.boolean_difference(_shape_list(A), _shape_list(B), tol)
        brep = cls.from_native(shape)
        return _finalize_boolean(brep)

    @classmethod
    def from_boolean_intersection(
        cls,
        A: Union["OCCBrep", list["OCCBrep"]],
        B: Union["OCCBrep", list["OCCBrep"]],
        tol=None,
    ) -> "OCCBrep":
        """
        Construct a BRep from the boolean intersection of two other BReps.

        Parameters
        ----------
        A
            A OCCBrep or list of OCCBreps.
        B
            A OCCBrep or list of OCCBreps.

        Returns
        -------
        OCCBrep

        Raises
        ------
        BrepBooleanError

        """
        tol = tol or TOL.absolute
        try:
            shape = _brep.boolean_intersection(_shape_list(A), _shape_list(B), tol)
        except RuntimeError as e:
            raise BrepBooleanError(str(e))
        brep = cls.from_native(shape)
        return _finalize_boolean(brep)

    @classmethod
    def from_boolean_union(
        cls,
        A: Union["OCCBrep", list["OCCBrep"]],
        B: Union["OCCBrep", list["OCCBrep"]],
        tol=None,
    ) -> "OCCBrep":
        """
        Construct a BRep from the boolean union of two other BReps.

        Parameters
        ----------
        A
            A OCCBrep or list of OCCBreps.
        B
            A OCCBrep or list of OCCBreps.

        Returns
        -------
        OCCBrep

        Raises
        ------
        BrepBooleanError

        """
        tol = tol or TOL.absolute
        try:
            shape = _brep.boolean_union(_shape_list(A), _shape_list(B), tol)
        except RuntimeError as e:
            raise BrepBooleanError(str(e))
        brep = cls.from_native(shape)
        return _finalize_boolean(brep)

    # ==============================================================================
    # Converters
    # ==============================================================================

    def to_tessellation(
        self,
        *,
        linear_deflection: float,
        angular_deflection: float,
    ) -> Tessellation:
        """Create a triangular tessellation of the trimmed BRep boundary.

        Parameters
        ----------
        linear_deflection
            The positive finite linear deflection in model units.
        angular_deflection
            The positive finite angular deflection in degrees, no greater
            than 180.

        Returns
        -------
        Tessellation
            The indexed triangles and discretized BRep edges.

        Notes
        -----
        The core `Brep.to_tessellation` facade resolves defaults and validates
        both values before plugin dispatch. This native adapter converts the
        angular value to radians exactly once at the Open CASCADE boundary.
        A copy of the shape is meshed, so the triangulation stored in this
        BRep is not modified. Boundary polylines use the face triangulation
        where available; free edges are discretized along their curves. An
        edge shared by several faces is returned once.

        Raises
        ------
        BrepTessellationError
            If Open CASCADE raises while meshing, or produces no triangles for
            a BRep that has faces. Native exceptions are available as the
            exception cause.

        """
        if not isfinite(linear_deflection) or not isfinite(angular_deflection):
            raise ValueError("The deflection values should be finite.")
        angular_deflection_radians = radians(angular_deflection)

        try:
            meshing_shape = _brep.copy(self.occ_shape)
            vertices, triangles, edges = _meshing.tesselate(meshing_shape, linear_deflection, angular_deflection_radians)
        except Exception as error:
            raise BrepTessellationError("Open CASCADE could not mesh the BRep.") from error

        if len(triangles) == 0 and _brep.shape_explore(meshing_shape, FACE):
            raise BrepTessellationError("Open CASCADE produced no triangulation for the BRep faces.")

        polylines = []
        seen = set()
        for polyline in edges:
            points = [tuple(point) for point in polyline]
            key = tuple(TOL.geometric_key(point) for point in points)
            if key in seen or key[::-1] in seen:
                continue
            seen.add(key)
            polylines.append(points)

        return Tessellation(vertices, triangles, polylines=polylines)

    def to_polygons(self) -> list[Polygon]:
        """
        Convert the faces of the BRep to simple polygons without underlying geometry.

        Returns
        -------
        list[Polygon]

        """
        polygons = []
        for face in self.faces:
            points = []
            for vertex in face.loops[0].vertices:
                points.append(vertex.point)
            polygons.append(Polygon(points))
        return polygons

    def to_curves(self) -> list[compas.geometry.Curve]:
        """
        Convert the edges of the BRep to curves.

        Every edge is converted to the COMPAS geometry matching its underlying curve:
        a :class:`compas.geometry.LineCurve` for a straight edge, a
        :class:`compas.geometry.Circle` for a circular one, and so on, falling back to a
        :class:`compas.geometry.NurbsCurve` for a general B-spline edge. Trimming is
        respected -- the curve spans the edge, not the full underlying geometry.

        Unlike the :attr:`edges` and :attr:`curves` attributes, each edge is reported
        once, even where it is shared by two faces.

        Returns
        -------
        list[compas.geometry.Curve]
            One curve per unique edge.

        Raises
        ------
        NotImplementedError
            If an edge has a curve type that cannot be converted.

        Examples
        --------
        >>> from compas.geometry import Box
        >>> from compas_occt.brep import OCCBrep
        >>> brep = OCCBrep.from_box(Box(1))
        >>> curves = brep.to_curves()
        >>> len(curves)
        12

        """
        return [edge.curve for edge in _unique_edges(self.edges)]

    def to_polylines(self) -> list[Polyline]:
        """
        Convert the faces of the BRep to closed polylines.

        One polyline is produced per loop of every face, in face order, with the outer
        loop of a face preceding its inner loops (the holes). Each polyline is closed:
        its last point repeats its first.

        The conversion is only lossless if every face is a flat polygon, so it is
        refused otherwise. Use :attr:`is_polygonal` to check up front, or
        :meth:`to_polygons` to reduce the faces regardless of their geometry.

        Returns
        -------
        list[Polyline]
            One closed polyline per face loop.

        Raises
        ------
        BrepError
            If the Brep has no faces, or if any of them is not a flat polygon.

        Examples
        --------
        >>> from compas.geometry import Box
        >>> from compas_occt.brep import OCCBrep
        >>> brep = OCCBrep.from_box(Box(1))
        >>> polylines = brep.to_polylines()
        >>> len(polylines)
        6
        >>> all(polyline.is_closed for polyline in polylines)
        True

        """
        faces = self.faces
        if not faces:
            raise BrepError("The Brep has no faces to convert to polylines.")

        polylines = []
        for index, face in enumerate(faces):
            if not face.is_polygon:
                raise BrepError(f"Face {index} is not a flat polygon, so the Brep cannot be converted to polylines.")
            for loop in [face.outerloop] + face.innerloops:
                points = [vertex.point for vertex in loop.vertices]
                polylines.append(Polyline(points + [points[0]]))
        return polylines

    # ==============================================================================
    # Relationships
    # ==============================================================================

    def vertex_neighbors(self, vertex: BrepVertex) -> list[OCCBrepVertex]:
        """
        Identify the neighbouring vertices of a given vertex.

        Parameters
        ----------
        vertex
            A vertex of the Brep.

        Returns
        -------
        list[OCCBrepVertex]
            The neighbouring vertices of the given vertex.

        """
        results = _brep.ancestors(self.occ_shape, vertex.native_vertex, 7, 6)
        attributes = _require_element_attributes(self.occ_shape)
        vertices = []
        for occ_edge in results:
            edge = OCCBrepEdge(occ_edge, _attributes=attributes)
            if not _brep.shape_is_same(edge.first_vertex.occ_vertex, vertex.native_vertex):
                vertices.append(edge.first_vertex)
            else:
                vertices.append(edge.last_vertex)
        return vertices

    def vertex_edges(self, vertex: BrepVertex) -> list[OCCBrepEdge]:
        """
        Identify the edges connected to a given vertex.

        Parameters
        ----------
        vertex
            A vertex of the Brep

        Returns
        -------
        list[OCCBrepEdge]
            The edges connected to the given vertex.

        """
        attributes = _require_element_attributes(self.occ_shape)
        return [OCCBrepEdge(edge, _attributes=attributes) for edge in _brep.ancestors(self.occ_shape, vertex.native_vertex, 7, 6)]

    def vertex_faces(self, vertex: OCCBrepVertex) -> list[OCCBrepFace]:
        """
        Identify the faces connected to a vertex.

        Parameters
        ----------
        vertex
            A vertex of the Brep.

        Returns
        -------
        list[OCCBrepFace]
            The faces connected to the given vertex.

        """
        attributes = _require_element_attributes(self.occ_shape)
        return [OCCBrepFace(face, _attributes=attributes) for face in _brep.ancestors(self.occ_shape, vertex.occ_vertex, 7, 4)]

    def edge_faces(self, edge: OCCBrepEdge) -> list[OCCBrepFace]:
        """
        Identify the faces connected to an edge.

        Parameters
        ----------
        edge
            An edge of the Brep.

        Returns
        -------
        list[OCCBrepFace]
            The faces connected to the given edge.

        """
        attributes = _require_element_attributes(self.occ_shape)
        return [OCCBrepFace(face, _attributes=attributes) for face in _brep.ancestors(self.occ_shape, edge.occ_edge, 6, 4)]

    def edge_loops(self, edge: OCCBrepEdge) -> list[OCCBrepLoop]:
        """Identify the parent loops of an edge.

        Parameters
        ----------
        edge
            An edge of the Brep.

        Returns
        -------
        list[OCCBrepLoop]
            The loops containing the given edge.

        """
        attributes = _require_element_attributes(self.occ_shape)
        return [OCCBrepLoop(wire, _attributes=attributes) for wire in _brep.ancestors(self.occ_shape, edge.occ_edge, 6, 5)]

    # ==============================================================================
    # Other Methods
    # ==============================================================================

    def boolean_difference(self, *others: "OCCBrep", tol=None) -> "OCCBrep":
        """Return the boolean difference of this shape and a collection of other shapes.

        Parameters
        ----------
        others
            A collection of other BRep shapes to subtract from the current shape.

        Results
        -------
        OCCBrep
            The difference between the current shape and the other shapes.

        Raises
        ------
        BrepBooleanError

        """
        tol = tol or TOL.absolute
        try:
            shape = _brep.boolean_difference([self.native_brep], [b.native_brep for b in others], tol)
        except RuntimeError as e:
            raise BrepBooleanError(str(e))
        cls = type(self)
        brep = cls.from_native(shape)
        return _finalize_boolean(brep)

    def boolean_intersection(self, *others: "OCCBrep", tol=None) -> "OCCBrep":
        """Return the boolean intersection of the current shape and a collection of other shapes.

        Parameters
        ----------
        others
            A collection of other BRep shapes to intersect with the current shape.

        Returns
        -------
        OCCBrep
            The intersection between the current shape and the others.

        Raises
        ------
        BrepBooleanError

        """
        tol = tol or TOL.absolute
        try:
            shape = _brep.boolean_intersection([self.native_brep], [b.native_brep for b in others], tol)
        except RuntimeError as e:
            raise BrepBooleanError(str(e))
        cls = type(self)
        brep = cls.from_native(shape)
        return _finalize_boolean(brep)

    def boolean_union(self, *others: "OCCBrep", tol=None) -> "OCCBrep":
        """Return the boolean union of the current shape and a collection of other shapes.

        Parameters
        ----------
        others
            A collection of other BRep shapes to unite with the current shape.

        Returns
        -------
        OCCBrep
            The union between the current shape and the others.

        Raises
        ------
        BrepBooleanError

        """
        tol = tol or TOL.absolute
        try:
            shape = _brep.boolean_union([self.native_brep], [b.native_brep for b in others], tol)
        except RuntimeError as e:
            raise BrepBooleanError(str(e))
        cls = type(self)
        brep = cls.from_native(shape)
        return _finalize_boolean(brep)

    def check(self):
        """
        Check the shape.

        Returns
        -------
        None

        """
        if self.type == SHELL:
            print(_brep.is_valid(self.occ_shape))

    def contours(self, planes: list[compas.geometry.Plane]) -> list[list[compas.geometry.Polyline]]:
        """
        Generate contour lines by slicing the BRep shape with a series of planes.

        Parameters
        ----------
        planes
            The slicing planes.

        Returns
        -------
        list[list[compas.geometry.Polyline]]
            A list of polylines per plane.

        """
        raise NotImplementedError

    def cull_unused_vertices(self) -> None:
        """
        Remove all unused vertices.

        Returns
        -------
        None

        """
        raise NotImplementedError

    def cull_unused_edges(self) -> None:
        """
        Remove all unused edges.

        Returns
        -------
        None

        """
        raise NotImplementedError

    def cull_unused_loops(self) -> None:
        """
        Remove all unused loops.

        Returns
        -------
        None

        """
        raise NotImplementedError

    def cull_unused_faces(self) -> None:
        """
        Remove all unused faces.

        Returns
        -------
        None

        """
        raise NotImplementedError

    def fillet(
        self,
        radius: float,
        exclude: Optional[list[OCCBrepEdge]] = None,
    ) -> None:
        """Fillet the edges of a BRep.

        Parameters
        ----------
        radius
            The radius of the fillet.
        exclude
            A list of edges to exclude from the fillet operation.

        Raises
        ------
        BrepFilletError
            If the fillet operation could not be completed.

        Returns
        -------
        None
            the Brep is modified in-place.

        """
        exclude_shapes = [edge.occ_edge for edge in exclude] if exclude else []
        try:
            self.occ_shape = _brep.fillet(self.occ_shape, radius, exclude_shapes)
        except RuntimeError as e:
            raise BrepFilletError(str(e))

    def filleted(self, radius: float, exclude: Optional[list[OCCBrepEdge]] = None) -> "OCCBrep":
        """Construct a copy of a Brep with filleted edges.

        Parameters
        ----------
        radius
            The radius of the fillet.
        exclude
            A list of edges to exclude from the fillet operation.

        Returns
        -------
        OCCBrep

        """
        brep = self.copy()
        brep.fillet(radius, exclude=exclude)
        return brep

    def fix(self):
        """
        Fix the shell.

        Returns
        -------
        None

        """
        if self.type == SHELL:
            self.occ_shape = _brep.fix_shell(self.occ_shape)

    def heal(self):
        """
        Heal the shape.

        Returns
        -------
        None

        """
        self.sew()
        self.fix()

    def intersect(self, other: "OCCBrep") -> Union["OCCBrep", None]:
        """Intersect this Brep with another.

        Parameters
        ----------
        other
            The other brep.

        Returns
        -------
        OCCBrep
            If it exists, the intersection is a curve
            that can be accessed via the edges of the returned brep.

        """
        try:
            occ_shape = _brep.section(self.occ_shape, other.occ_shape)
        except RuntimeError:
            return None
        return OCCBrep.from_native(occ_shape)

    def make_positive(self):
        """Make the volume of a closed brep positive if it is not.

        Returns
        -------
        None

        """
        if _brep.is_closed(self.occ_shape):
            if self.volume < 0.0:
                self.native_brep = _brep.shape_reversed(self.occ_shape)

    def make_solid(self):
        """
        Convert the current shape to a solid if it is a shell.

        Returns
        -------
        None

        """
        if self.type == SHELL:
            self.occ_shape = _brep.solid_from_shell(self.occ_shape)

    def overlap(
        self,
        other: "OCCBrep",
        linear_deflection: Optional[float] = None,
        angular_deflection: Optional[float] = None,
        tolerance: float = 0.0,
        relative: bool = False,
    ) -> tuple[list[OCCBrepFace], list[OCCBrepFace]]:
        """
        Compute the overlap between this BRep and another.

        Parameters
        ----------
        other
            The other brep.
        linear_deflection
            Maximum linear deflection for shape approximation.
        angular_deflection
            Maximum angular deflection for shape approximation.
        tolerance
            Allowable deviation between shapes.

        Other Parameters
        ----------------
        relative
            If True, linear deflection used for faces is the maximum linear deflection of their edges.

        Returns
        -------
        tuple[list[OCCBrepFace], list[OCCBrepFace]]

        """
        linear_deflection = linear_deflection or TOL.lineardeflection
        angular_deflection = angular_deflection or TOL.angulardeflection

        faces1, faces2 = _brep.overlap(
            self.native_brep,
            other.native_brep,
            linear_deflection,
            angular_deflection,
            relative,
            tolerance,
        )
        attributes1 = _require_element_attributes(self.occ_shape)
        attributes2 = _require_element_attributes(other.occ_shape)
        return (
            [OCCBrepFace(face, _attributes=attributes1) for face in faces1],
            [OCCBrepFace(face, _attributes=attributes2) for face in faces2],
        )

    def overlap_intersection(
        self,
        other: "OCCBrep",
        linear_deflection: Optional[float] = None,
        angular_deflection: Optional[float] = None,
        tolerance: float = 0.0,
        relative: bool = False,
    ) -> Union["OCCBrep", None]:
        """Compute the common (shared) region of the faces where this BRep overlaps another.

        :meth:`overlap` reports *which* faces of the two Breps coincide; this returns the actual
        common geometry between them (the boolean intersection of those overlapping faces).

        Parameters
        ----------
        other
            The other brep.

        Returns
        -------
        OCCBrep | None
            The common region, or None if the breps do not overlap.

        """
        faces1, faces2 = self.overlap(
            other,
            linear_deflection=linear_deflection,
            angular_deflection=angular_deflection,
            tolerance=tolerance,
            relative=relative,
        )
        if not faces1 or not faces2:
            return None
        shape = _brep.boolean_intersection(
            [face.occ_shape for face in faces1],
            [face.occ_shape for face in faces2],
            0.0,
        )
        brep = OCCBrep.from_native(shape)
        return brep if brep.faces else None

    def sew(self):
        """
        Sew together the individual parts of the shape.

        Returns
        -------
        None

        """
        if len(self.faces) > 1:
            self.occ_shape = _brep.sew(self.occ_shape)

    def simplify(
        self,
        merge_edges: bool = True,
        merge_faces: bool = True,
        lineardeflection: Optional[float] = None,
        angulardeflection: Optional[float] = None,
    ):
        """Simplify the shape by merging colinear edges and coplanar faces.

        Parameters
        ----------
        merge_edges
            Merge edges with the same underlying geometry.
        merge_faces
            Merge faces with the same underlying geometry.
        lineardeflection
            Default is `compas.tolerance.Tolerance.lineardeflection`.
        angulardeflection
            Default is `compas.tolerance.Tolerance.angulardeflection`.

        Returns
        -------
        None

        """
        if not merge_edges and not merge_faces:
            return

        lineardeflection = lineardeflection or TOL.lineardeflection
        angulardeflection = angulardeflection or TOL.angulardeflection

        self.native_brep = _brep.simplify(self.native_brep, merge_edges, merge_faces, lineardeflection, angulardeflection)

    def slice(self, plane: compas.geometry.Plane) -> Union["OCCBrep", None]:
        """Slice a BRep with a plane.

        Parameters
        ----------
        plane
            The slicing plane.

        Returns
        -------
        OCCBrep | None
            The resulting Brep slice or None if the plane does not intersect the Brep.

        """
        if isinstance(plane, Frame):
            plane = Plane.from_frame(plane)

        face = OCCBrepFace.from_plane(plane)
        try:
            occ_shape = _brep.section(self.occ_shape, face.occ_face)
        except RuntimeError:
            return None
        return OCCBrep.from_native(occ_shape)

    def split(self, other: "OCCBrep") -> list["OCCBrep"]:
        """Split a BRep using another BRep as splitter.

        Parameters
        ----------
        other
            Another brep.

        Returns
        -------
        list[OCCBrep]

        """
        results = _brep.split([self.occ_shape], [other.occ_shape])
        return [OCCBrep.from_shape(shape) for shape in results]

    def transform(self, matrix: compas.geometry.Transformation) -> None:
        """
        Transform this Brep.

        Parameters
        ----------
        matrix
            A transformation matrix.

        Returns
        -------
        None

        """
        shape = _brep.transform(self.occ_shape, compas_transformation_to_trsf(matrix), True)
        _remap_element_attributes(self.occ_shape, shape, copy=False)
        self.occ_shape = shape

    def transformed(self, matrix: compas.geometry.Transformation) -> "OCCBrep":
        """
        Return a transformed copy of the Brep.

        Parameters
        ----------
        matrix
            A transformation matrix.

        Returns
        -------
        OCCBrep

        """
        shape = _brep.transform(self.occ_shape, compas_transformation_to_trsf(matrix), True)
        _remap_element_attributes(self.occ_shape, shape, copy=True)
        return OCCBrep.from_shape(shape)

    def trim(self, plane: compas.geometry.Plane) -> None:
        """Trim a Brep with a plane.

        Parameters
        ----------
        plane
            The slicing plane.

        Returns
        -------
        None

        """
        if isinstance(plane, Frame):
            plane = Plane.from_frame(plane)

        arguments = [self.occ_shape]
        tools = [OCCBrepFace.from_plane(plane).occ_shape]
        results = split_shapes(arguments, tools)

        shapes = []
        for test in results:
            point = compute_shape_centreofmass(test)
            if is_point_behind_plane(point, plane):
                shapes.append(test)
        if shapes:
            if len(shapes) > 1:
                self.occ_shape = _brep.compound_from_shapes(shapes)
            else:
                self.occ_shape = shapes[0]

    def trimmed(self, plane: compas.geometry.Plane) -> "OCCBrep":
        """Construct a copy of a Brep trimmed with a plane.

        Parameters
        ----------
        plane
            The slicing plane.

        Returns
        -------
        OCCBrep

        """
        brep = self.copy()
        brep.trim(plane)
        return brep

    def offset(self, distance: float) -> "OCCBrep":
        """Construct a thickened copy of the brep.

        Parameters
        ----------
        distance
            The thickness in the form of an offset distance.

        Returns
        -------
        OCCBrep

        """
        return OCCBrep.from_native(_brep.offset(self.native_brep, distance))
