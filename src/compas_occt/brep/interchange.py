"""Translate shared COMPAS BRep JSON directly to and from native OCC topology.

This is the `compas_occt` port of `compas_occ.brep.interchange`. The native
module does the OCCT-specific work in two coarse-grained calls:

* `_occt.interchange_extract_component` indexes the vertices, edges, faces and
  shells of one face or solid and returns the raw OCC geometry of every edge,
  trim (pcurve) and support surface as plain data;
* `_occt.interchange_build_component` builds a face or solid from vertices,
  edges, pcurves and surfaces that are already expressed in native OCC
  parametrizations, without sewing.

The mapping between OCC parametrizations and the COMPAS interchange records
(UV charts, frames, arcs, knot vectors, orientation conventions) is done here,
in the same way as `compas_occ`, so that both backends produce identical data.
"""

from itertools import groupby
from math import atan2
from math import cos
from math import dist
from math import hypot
from math import pi
from math import sin
from typing import TYPE_CHECKING
from typing import Any
from typing import cast

from compas.geometry import Arc
from compas.geometry import Circle
from compas.geometry import ConicalSurface
from compas.geometry import CylindricalSurface
from compas.geometry import Frame
from compas.geometry import Line
from compas.geometry import PlanarSurface
from compas.geometry import SphericalSurface
from compas.geometry import ToroidalSurface
from compas.geometry.brep.errors import BrepInvalidError
from compas_occt import _occt

if TYPE_CHECKING:
    from compas.geometry import BrepInterchangeData

_TOLERANCE = 1e-7
_PERIOD = 2 * pi
_IDENTITY_UV = ((1.0, 0.0), (1.0, 0.0))

# TopAbs_ShapeEnum
_COMPOUND = 0
_SOLID = 2
_FACE = 4

# TopAbs_Orientation
_FORWARD = 0
_REVERSED = 1

# GeomAbs_CurveType
_LINE = 0
_CIRCLE = 1
_BSPLINE_CURVE = 6

# GeomAbs_SurfaceType
_PLANE = 0
_CYLINDER = 1
_CONE = 2
_SPHERE = 3
_TORUS = 4
_BSPLINE_SURFACE = 6

# =============================================================================
# Shared helpers
# =============================================================================


def _reversed(orientation: int) -> bool:
    if orientation not in (_FORWARD, _REVERSED):
        raise NotImplementedError("BRep interchange supports forward and reversed OCC topology.")
    return orientation == _REVERSED


def _validate_shape(shape) -> None:
    if not _occt.shape_check(shape):
        raise BrepInvalidError("The OCC boundary representation is invalid.")


def _full_knots(knots, multiplicities):
    return [knot for knot, multiplicity in zip(knots, multiplicities) for _ in range(multiplicity)]


def _split_knots(full_knots):
    groups = [(knot, sum(1 for _ in repeats)) for knot, repeats in groupby(full_knots)]
    return [knot for knot, _ in groups], [count for _, count in groups]


def _frame(axes, *, flip_y=False, offset=0.0):
    xaxis = list(axes["xaxis"])
    yaxis = list(axes["yaxis"])
    if flip_y:
        yaxis = [-value for value in yaxis]
    point = [location + direction * offset for location, direction in zip(axes["location"], axes["zaxis"])]
    return Frame(point, xaxis, yaxis)


def _uv_point(point, chart):
    return [scale * coordinate + shift for coordinate, (scale, shift) in zip(point, chart)]


def _uv_reflected(chart):
    return chart[0][0] * chart[1][0] < 0


def _inverse_chart(chart):
    return tuple((1 / scale, -shift / scale) for scale, shift in chart)


def _uv_bounds(box, chart):
    u_min, v_min, u_max, v_max = box
    return [sorted((lo * scale + shift, hi * scale + shift)) for (lo, hi), (scale, shift) in zip(((u_min, u_max), (v_min, v_max)), chart)]


# =============================================================================
# Writing: native OCC -> interchange data
# =============================================================================


def _surface_record(raw):
    kind = raw["type"]
    if kind == _PLANE:
        plane = PlanarSurface(1, 1, frame=_frame(raw))
        return {"type": "plane", "data": plane.__data__}, _IDENTITY_UV
    if kind == _SPHERE:
        sphere = SphericalSurface(raw["radius"], frame=_frame(raw))
        axis_sign = 1 if raw["direct"] else -1
        return {"type": "sphere", "data": sphere.__data__}, ((1 / _PERIOD, 0.0), (-axis_sign / pi, 0.5))
    if kind == _CYLINDER:
        cylinder = CylindricalSurface(raw["radius"], frame=_frame(raw))
        axis_sign = 1 if raw["direct"] else -1
        return {"type": "cylinder", "data": cylinder.__data__}, ((1 / _PERIOD, 0.0), (axis_sign, 0.0))
    if kind == _CONE:
        angle = raw["semi_angle"]
        base = raw["first_v"] if angle < 0 else raw["last_v"]
        radius = raw["ref_radius"] + base * sin(angle)
        slant = abs(radius / sin(angle))
        v_scale = (1 if angle < 0 else -1) / slant
        flip_y = (angle > 0) == raw["direct"]
        frame = _frame(raw, flip_y=flip_y, offset=base * cos(angle))
        cone = ConicalSurface(radius, slant * cos(angle), frame=frame)
        return {"type": "cone", "data": cone.__data__}, (((-1 if flip_y else 1) / _PERIOD, 0.0), (v_scale, -base * v_scale))
    if kind == _TORUS:
        torus = ToroidalSurface(raw["major_radius"], raw["minor_radius"], frame=_frame(raw))
        axis_sign = 1 if raw["direct"] else -1
        return {"type": "torus", "data": torus.__data__}, ((1 / _PERIOD, 0.0), (axis_sign / _PERIOD, 0.0))
    if kind != _BSPLINE_SURFACE:
        raise NotImplementedError("The OCC support surface has no exact COMPAS interchange representation.")

    # The native module returns a non-periodic copy, poles and weights indexed [u][v].
    poles, weights = raw["poles"], raw["weights"]
    nu, nv = len(poles), len(poles[0])
    return {
        "type": "nurbs",
        "data": {
            "degree_u": raw["degree_u"],
            "degree_v": raw["degree_v"],
            "knots_u": list(raw["knots_u"]),
            "knots_v": list(raw["knots_v"]),
            "mults_u": list(raw["mults_u"]),
            "mults_v": list(raw["mults_v"]),
            "control_points": [[list(poles[u][v]) for u in range(nu)] for v in range(nv)],
            "weights": [[weights[u][v] for u in range(nu)] for v in range(nv)],
            "is_periodic_u": raw["periodic_u"],
            "is_periodic_v": raw["periodic_v"],
        },
    }, _IDENTITY_UV


def _circle_record(raw, reversed_curve, chart):
    start, end = raw["first"], raw["last"]
    angle = end if reversed_curve else start
    xaxis = raw["xaxis"]
    yaxis = raw["yaxis"]
    tangent = [-x * sin(angle) + y * cos(angle) for x, y in zip(xaxis, yaxis)]
    radial = [x * cos(angle) + y * sin(angle) for x, y in zip(xaxis, yaxis)]
    if reversed_curve:
        tangent = [-value for value in tangent]
    center = list(raw["location"])
    if len(center) == 2:
        # Circular pcurves require a uniform scaling to remain circular.
        scales = [scale for scale, _ in chart]
        if abs(abs(scales[0]) - abs(scales[1])) > _TOLERANCE:
            raise NotImplementedError("A circular pcurve cannot be converted to a nonuniform UV chart.")
        center = [*_uv_point(center, chart), 0.0]
        radial = [*(value * scale for value, scale in zip(radial, scales)), 0.0]
        tangent = [*(value * scale for value, scale in zip(tangent, scales)), 0.0]
        radius = raw["radius"] * abs(scales[0])
    else:
        radius = raw["radius"]
    frame = Frame(center, radial, tangent)
    sweep = end - start
    if abs(sweep - _PERIOD) < _TOLERANCE:
        return {"type": "circle", "data": Circle(radius, frame=frame).__data__}, [0.0, _PERIOD]
    return {"type": "arc", "data": Arc(radius, 0.0, sweep, frame=frame).__data__}, [0.0, sweep]


def _curve_record(raw, *, chart=None, reversed_trim=False):
    start, end = raw["first"], raw["last"]
    kind = raw["type"]
    if kind == _LINE:
        points = [list(raw["start"]), list(raw["end"])]
        if reversed_trim:
            points.reverse()
        if chart is not None:
            points = [_uv_point(point, chart) for point in points]
            return {"type": "line", "points": points}, [0.0, dist(*points)]
        first, last = points
        return {"type": "line", "data": Line(first, last).__data__}, [0.0, dist(first, last)]
    if kind == _CIRCLE:
        return _circle_record(raw, reversed_trim, chart)
    if kind != _BSPLINE_CURVE:
        raise NotImplementedError("The OCC boundary curve has no exact COMPAS interchange representation.")

    if raw["periodic"]:
        raise NotImplementedError("Periodic OCC edge and trim curves are unsupported.")
    knots = _full_knots(raw["knots"], raw["mults"])
    points = [list(point) for point in raw["poles"]]
    weights = list(raw["weights"])
    if reversed_trim:
        # Geom_BSplineCurve::ReversedParameter(U) == FirstParameter() + LastParameter() - U
        total = raw["reversed_sum"]
        start, end = total - end, total - start
        knots = [total - knot for knot in reversed(knots)]
        points.reverse()
        weights.reverse()
    if chart is not None:
        return {
            "type": "nurbs",
            "degree": raw["degree"],
            "points": [_uv_point(point, chart) for point in points],
            "weights": weights,
            "knots": knots,
        }, [start, end]
    distinct = [(knot, sum(1 for _ in group)) for knot, group in groupby(knots)]
    return {
        "type": "nurbs",
        "data": {
            "degree": raw["degree"],
            "points": points,
            "weights": weights,
            "knots": [knot for knot, _ in distinct],
            "multiplicities": [mult for _, mult in distinct],
            "is_periodic": False,
        },
    }, [start, end]


def _edge_record(raw, vertices):
    start, end = raw["first"], raw["last"]
    curve, domain = _curve_record(raw["curve"])
    if curve["type"] == "line":
        # Lines use a canonical length interval measured between topological vertices.
        curve["data"] = Line(vertices[start], vertices[end]).__data__
        domain = [0.0, dist(vertices[start], vertices[end])]
    return {"vertices": [start, end], "curve": curve, "domain": domain}


def _pole_index(raw_edge):
    first, last = raw_edge["first"], raw_edge["last"]
    if first < 0 or first != last or raw_edge["has_curve3d"]:
        raise NotImplementedError("The OCC degenerated edge must have one pole vertex and no 3D curve.")
    return first


def _face_record(raw, raw_edges, edge_ids):
    surface, chart = _surface_record(raw["surface"])
    reflected = _uv_reflected(chart)
    loops = []
    for raw_loop in raw["loops"]:
        trims = []
        for raw_trim in raw_loop["trims"]:
            reversed_trim = _reversed(raw_trim["orientation"]) != reflected
            curve, domain = _curve_record(raw_trim["curve"], chart=chart, reversed_trim=reversed_trim)
            raw_edge = raw_edges[raw_trim["edge"]]
            if raw_edge["degenerated"]:
                topology = {"edge": None, "vertex": _pole_index(raw_edge)}
            else:
                topology = {"edge": edge_ids[raw_trim["edge"]], "reversed": reversed_trim}
            trims.append({**topology, "curve": curve, "domain": domain})
        if len(trims) != raw_loop["nb_children"]:
            raise BrepInvalidError("Could not traverse all OCC edge uses in a face loop.")
        if reflected:
            trims.reverse()
        loops.append({"role": "outer" if raw_loop["is_outer"] else "inner", "trims": trims})
    return {"surface": surface, "uv_bounds": _uv_bounds(raw["uv_box"], chart), "reversed": _reversed(raw["orientation"]) != reflected, "loops": loops}


def _shell_records(raw):
    if not raw["has_outer_shell"]:
        raise BrepInvalidError("The OCC solid has no identifiable outer shell.")
    return [{"role": "outer" if shell["is_outer"] else "inner", "faces": list(shell["faces"])} for shell in raw["shells"]]


def _component_record(shape, attributes):
    raw = _occt.interchange_extract_component(shape)
    vertices = [list(point) for point in raw["vertices"]]
    edge_ids = {}
    edges, native_edges = [], []
    for native_index, (raw_edge, edge) in enumerate(zip(raw["edges"], raw["edge_shapes"])):
        if raw_edge["degenerated"]:
            if attributes is not None and attributes.has_attributes(edge):
                raise NotImplementedError("OCC degenerate pole edge attributes have no matching interchange edge.")
            continue
        edge_ids[native_index] = len(edges)
        edges.append(_edge_record(raw_edge, vertices))
        native_edges.append(edge)
    faces = [_face_record(face, raw["edges"], edge_ids) for face in raw["faces"]]
    face_only = _occt.shape_type(shape) == _FACE
    record: dict[str, Any] = {"kind": "face" if face_only else "solid", "vertices": vertices, "edges": edges, "faces": faces}
    if not face_only:
        record["shells"] = _shell_records(raw)
    if attributes is not None:
        tables = {}
        for domain, elements in (("vertices", raw["vertex_shapes"]), ("edges", native_edges), ("faces", raw["face_shapes"])):
            records = attributes.export(elements)
            if records:
                tables[domain] = records
        if tables:
            record["element_data"] = tables
    return record


def write_brep(native: object, *, units: str) -> "BrepInterchangeData":
    """Extract indexed geometry and topology from an OCC face or solid assembly.

    Parameters
    ----------
    native
        A native `compas_occt` shape: a face, a solid, or a compound of at least two solids.
    units
        The model units. Only `"mm"` is supported.

    Returns
    -------
    BrepInterchangeData
        The interchange data.

    Raises
    ------
    TypeError
        If `native` is not a native `compas_occt` shape.
    BrepInvalidError
        If the shape is null or invalid.
    NotImplementedError
        If the units, topology or geometry have no exact interchange representation.

    """
    from ._element_attributes import _get_element_attributes

    if not isinstance(native, _occt.Shape):
        raise TypeError("OCC BRep interchange requires a native compas_occt Shape (TopoDS_Shape).")
    if _occt.shape_is_null(native):
        raise BrepInvalidError("Cannot export a null OCC boundary representation.")
    _validate_shape(native)
    if units != "mm":
        raise NotImplementedError("The OCC interchange codec currently supports millimetres.")

    kind = _occt.shape_type(native)
    if kind == _COMPOUND:
        solids = list(_occt.shape_iterator_children(native))
        if len(solids) < 2 or any(_occt.shape_type(shape) != _SOLID for shape in solids):
            raise NotImplementedError("OCC interchange compounds require at least two direct solid children.")
        label = "compound"
    elif kind in (_FACE, _SOLID):
        solids = [native]
        label = "face" if kind == _FACE else "solid"
    else:
        raise NotImplementedError("OCC BRep interchange supports faces, solids, and compounds of solids.")

    model_tolerance = max(_TOLERANCE, _occt.shape_max_tolerance(native))
    attributes = _get_element_attributes(native)
    data = {
        "schema": "compas.brep.interchange",
        "version": 1,
        "kind": label,
        "units": units,
        "tolerances": {"model": model_tolerance, "uv": _TOLERANCE},
        "components": [_component_record(shape, attributes) for shape in solids],
    }
    # The Core entry point checks the full record structure on return.
    return cast("BrepInterchangeData", data)


# =============================================================================
# Reading: interchange data -> native OCC
# =============================================================================


def _axes(frame: Frame) -> dict:
    return {"location": list(frame.point), "xaxis": list(frame.xaxis), "zaxis": list(frame.zaxis)}


def _make_surface(record):
    kind = record["type"]
    data = record["data"]
    if kind != "nurbs":
        axes = _axes(Frame.__from_data__(data["frame"]))
        if kind == "plane":
            return {"type": "plane", **axes}, _IDENTITY_UV
        if kind == "sphere":
            return {"type": "sphere", **axes, "radius": data["radius"]}, ((1 / _PERIOD, 0.0), (-1 / pi, 0.5))
        if kind == "cylinder":
            return {"type": "cylinder", **axes, "radius": data["radius"]}, ((1 / _PERIOD, 0.0), (1.0, 0.0))
        if kind == "cone":
            radius, height = data["radius"], data["height"]
            angle = -atan2(radius, height)
            return {"type": "cone", **axes, "semi_angle": angle, "radius": radius}, ((1 / _PERIOD, 0.0), (1 / hypot(radius, height), 0.0))
        if kind == "torus":
            return {"type": "torus", **axes, "major_radius": data["radius_axis"], "minor_radius": data["radius_pipe"]}, ((1 / _PERIOD, 0.0), (1 / _PERIOD, 0.0))
        raise NotImplementedError("The declared COMPAS surface is unsupported by OCC BRep interchange.")

    points, weights = data["control_points"], data["weights"]
    nu, nv = len(points[0]), len(points)
    return {
        "type": "bspline",
        "poles": [[list(points[v][u]) for v in range(nv)] for u in range(nu)],
        "weights": [[weights[v][u] for v in range(nv)] for u in range(nu)],
        "knots_u": list(data["knots_u"]),
        "knots_v": list(data["knots_v"]),
        "mults_u": list(data["mults_u"]),
        "mults_v": list(data["mults_v"]),
        "degree_u": data["degree_u"],
        "degree_v": data["degree_v"],
        "periodic_u": data["is_periodic_u"],
        "periodic_v": data["is_periodic_v"],
    }, _IDENTITY_UV


def _make_curve3d(record) -> dict:
    curve, domain = record["curve"], record["domain"]
    data = curve["data"]
    if curve["type"] == "line":
        first, last = data["start"], data["end"]
        length = dist(first, last)
        if abs(domain[0]) > _TOLERANCE or abs(domain[1] - length) > _TOLERANCE:
            raise NotImplementedError("OCC linear edges require length parameter intervals starting at zero.")
        direction = [end - start for start, end in zip(first, last)]
        return {"type": "line", "origin": list(first), "direction": direction}
    if curve["type"] in ("arc", "circle"):
        return {"type": "circle", **_axes(Frame.__from_data__(data["frame"])), "radius": data["radius"]}
    if data["is_periodic"]:
        raise NotImplementedError("Periodic OCC B-spline edges are unsupported.")
    return {
        "type": "bspline",
        "poles": [list(point) for point in data["points"]],
        "weights": list(data["weights"]),
        "knots": list(data["knots"]),
        "mults": list(data["multiplicities"]),
        "degree": data["degree"],
    }


def _make_circle2d(data, source, target, chart, reversed_curve):
    if abs((source[1] - source[0]) - (target[1] - target[0])) > _TOLERANCE:
        raise NotImplementedError("An OCC circular pcurve requires a radian interval.")
    scales = [scale for scale, _ in chart]
    if abs(abs(scales[0]) - abs(scales[1])) > _TOLERANCE:
        raise NotImplementedError("A circular pcurve cannot be converted from a nonuniform UV chart.")
    frame = data["frame"]
    sign = -1 if reversed_curve else 1
    angle = source[1] + target[0] if reversed_curve else source[0] - target[0]
    radial, tangent = [], []
    for x, y, scale in zip(frame["xaxis"], frame["yaxis"], scales):
        radial.append((x * cos(angle) + y * sin(angle)) * scale)
        tangent.append((-x * sin(angle) + y * cos(angle)) * scale * sign)
    center = _uv_point(frame["point"][:2], chart)
    return {"type": "circle", "location": center, "xaxis": radial, "yaxis": tangent, "radius": data["radius"] * abs(scales[0])}


def _make_curve2d(record, chart, domain, *, reversed_curve: bool) -> dict:
    curve, source = record["curve"], record["domain"]
    if curve["type"] in ("arc", "circle"):
        return _make_circle2d(curve["data"], source, domain, chart, reversed_curve)
    points = [_uv_point(point, chart) for point in curve["points"]]
    if curve["type"] == "line":
        if reversed_curve:
            points.reverse()
        first, last = points
        length = dist(first, last)
        if abs(domain[1] - domain[0] - length) <= _TOLERANCE:
            direction = [(end - start) / length for start, end in zip(first, last)]
            origin = [start - value * domain[0] for start, value in zip(first, direction)]
            return {"type": "line", "origin": origin, "direction": direction}
        # An exact degree-one spline supplies a different parameter speed.
        degree, knots, weights = 1, [domain[0]] * 2 + [domain[1]] * 2, [1.0, 1.0]
    else:
        degree, knots, weights = curve["degree"], curve["knots"], curve["weights"]
        if reversed_curve:
            points.reverse()
            weights = list(reversed(weights))
            knots = [source[0] + source[1] - knot for knot in reversed(knots)]
        scale = (domain[1] - domain[0]) / (source[1] - source[0])
        knots = [domain[0] + (knot - source[0]) * scale for knot in knots]
    distinct, multiplicities = _split_knots(knots)
    return {"type": "bspline", "poles": points, "weights": list(weights), "knots": distinct, "mults": multiplicities, "degree": degree}


def _face_spec(record, edges):
    surface, chart = _make_surface(record["surface"])
    reflected = _uv_reflected(chart)
    wire_to_native = _inverse_chart(chart)
    loops = []
    for loop in record["loops"]:
        trims = []
        for trim in reversed(loop["trims"]) if reflected else loop["trims"]:
            edge_id = trim["edge"]
            domain = trim["domain"] if edge_id is None else edges[edge_id]["domain"]
            reversed_trim = reflected if edge_id is None else trim["reversed"]
            trims.append(
                {
                    "edge": -1 if edge_id is None else edge_id,
                    "vertex": trim["vertex"] if edge_id is None else -1,
                    # The orientation of the edge use in the native wire.
                    "reversed": reversed_trim != reflected,
                    "domain": list(domain),
                    "pcurve": _make_curve2d(trim, wire_to_native, domain, reversed_curve=reversed_trim),
                }
            )
        loops.append({"is_outer": loop["role"] == "outer", "trims": trims})
    return {"surface": surface, "reverse": record["reversed"] != reflected, "loops": loops}, chart


def _make_component(record, tolerances, attributes):
    edges = record["edges"]
    faces, charts = [], []
    for face in record["faces"]:
        spec, chart = _face_spec(face, edges)
        faces.append(spec)
        charts.append(chart)
    spec = {
        "kind": record["kind"],
        "tolerance": tolerances["model"],
        "vertices": [list(point) for point in record["vertices"]],
        "edges": [{"vertices": list(edge["vertices"]), "domain": list(edge["domain"]), "curve": _make_curve3d(edge)} for edge in edges],
        "faces": faces,
        "shells": [{"is_outer": shell["role"] == "outer", "faces": list(shell["faces"])} for shell in record.get("shells", [])],
    }
    built = _occt.interchange_build_component(spec)

    for face, chart, info in zip(record["faces"], charts, built["faces_info"]):
        data = face["surface"]["data"] if face["surface"]["type"] == "nurbs" else None
        if data and (data["is_periodic_u"] or data["is_periodic_v"]) and _surface_record(info["surface"])[0] != face["surface"]:
            raise BrepInvalidError("OCC could not restore periodicity with the declared poles and knots.")
        if not info["outer_matches"]:
            raise ValueError("The declared outer loop differs from the native OCC outer wire.")
        for measured, declared in zip(_uv_bounds(info["uv_box"], chart), face["uv_bounds"]):
            if any(abs(actual - expected) > tolerances["uv"] for actual, expected in zip(measured, declared)):
                raise ValueError("Face uv_bounds do not match the trim extents.")
    if record["kind"] == "solid" and not built["outer_shell_matches"]:
        raise BrepInvalidError("The declared outer shell differs from the native OCC outer shell.")

    if attributes is not None:
        tables = record.get("element_data", {})
        for domain, elements in (("vertices", built["vertices"]), ("edges", built["edges"]), ("faces", built["faces"])):
            attributes.restore(elements, tables.get(domain, ()))
    return built["shape"]


def read_brep(data: "BrepInterchangeData") -> object:
    """Reconstruct semantically validated COMPAS BRep JSON without sewing.

    Parameters
    ----------
    data
        Interchange data, already validated by COMPAS.

    Returns
    -------
    Shape
        The native `compas_occt` shape.

    Raises
    ------
    BrepInvalidError
        If OCC cannot reconstruct a valid shape from the data.
    ValueError
        If declared loop roles or UV bounds contradict the native result.
    NotImplementedError
        If the units or geometry are unsupported.

    """
    from ._element_attributes import _attach_element_attributes
    from ._element_attributes import _ElementAttributes

    if data["units"] != "mm":
        raise NotImplementedError("The OCC interchange codec currently supports millimetres.")
    attributes = _ElementAttributes() if any(record.get("element_data") for record in data["components"]) else None
    try:
        parts = [_make_component(component, data["tolerances"], attributes) for component in data["components"]]
        if data["kind"] == "compound":
            shape = _occt.compound_from_shapes(parts)
        else:
            (shape,) = parts
        _validate_shape(shape)
    except NotImplementedError:
        raise
    except RuntimeError as error:
        raise BrepInvalidError(f"OCC could not reconstruct the boundary representation. {error}") from error
    if attributes is not None:
        _attach_element_attributes(shape, attributes)
    return shape


__all__ = ["read_brep", "write_brep"]
