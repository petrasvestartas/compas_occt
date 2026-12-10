"""Keep element attributes attached to native topology identities.

Ported from ``compas_occ.brep._element_attributes`` to the ``_occt`` backend.

Element wrappers (`OCCBrepVertex`, `OCCBrepEdge`, `OCCBrepFace`) are created on demand,
so their identifiers and attribute dictionaries live in one registry per root shape. The
registry keys elements by native identity: two shapes match when OCCT's ``IsSame`` holds,
i.e. they share the underlying ``TShape`` and location, ignoring orientation.
"""

import json
from collections.abc import Sequence
from copy import deepcopy
from typing import TYPE_CHECKING
from typing import Any
from typing import Optional
from typing import Union
from uuid import UUID
from uuid import uuid4
from weakref import WeakKeyDictionary

from compas.geometry.brep._interchange_validation import _encode_element_attributes
from compas_occt import _occt

if TYPE_CHECKING:
    from compas.geometry import BrepEdge
    from compas.geometry import BrepFace
    from compas.geometry import BrepVertex
    from compas.geometry.brep.interchange import _ElementData

# TopAbs_ShapeEnum codes of the topology types that carry element attributes.
_VERTEX = 7
_EDGE = 6
_FACE = 4


class _ShapeIndex:
    """An insertion-ordered set of shapes compared with ``IsSame``.

    Mirrors the subset of ``TopTools_IndexedMapOfShape`` used here: lookups are bucketed by
    ``shape_hash``, which is consistent with ``IsSame``.
    """

    def __init__(self) -> None:
        self._shapes: list = []
        self._buckets: dict[int, list[int]] = {}

    def __len__(self) -> int:
        return len(self._shapes)

    def _bucket(self, shape) -> list[int]:
        return self._buckets.setdefault(_occt.shape_hash(shape), [])

    def find(self, shape) -> int:
        for index in self._bucket(shape):
            if _occt.shape_is_same(self._shapes[index], shape):
                return index
        return -1

    def add(self, shape) -> int:
        bucket = self._bucket(shape)
        for index in bucket:
            if _occt.shape_is_same(self._shapes[index], shape):
                return index
        self._shapes.append(shape)
        bucket.append(len(self._shapes) - 1)
        return len(self._shapes) - 1

    def key(self, index: int):
        return self._shapes[index]


def _unique_subshapes(root, shape_type: int) -> list:
    """The distinct sub-shapes of one type, in first-exploration order."""
    index = _ShapeIndex()
    for shape in _occt.shape_explore(root, shape_type):
        index.add(shape)
    return [index.key(i) for i in range(len(index))]


class _ElementAttributes:
    def __init__(self) -> None:
        self._shapes = _ShapeIndex()
        self._entries: dict[int, tuple[UUID, dict[str, Any]]] = {}

    def bind(self, element: "Union[BrepVertex, BrepEdge, BrepFace]", shape) -> None:
        if shape is None:
            return
        index = self._shapes.add(shape)
        entry = self._entries.get(index)
        if entry is None:
            self._entries[index] = element.guid, element.attributes
        else:
            element._bind_attributes(*entry)

    def has_attributes(self, shape) -> bool:
        entry = self._entries.get(self._shapes.find(shape))
        return bool(entry and entry[1])

    def export(self, shapes: Sequence) -> list["_ElementData"]:
        records: list["_ElementData"] = []
        for index, shape in enumerate(shapes):
            entry = self._entries.get(self._shapes.find(shape))
            if entry is None:
                continue
            identifier, attributes = entry
            record: "_ElementData" = {"index": index, "id": str(identifier)}
            if attributes:
                record["attributes_json"] = _encode_element_attributes(attributes)
            records.append(record)
        return records

    def restore(self, shapes: Sequence, records: Sequence["_ElementData"]) -> None:
        for record in records:
            shape_index = self._shapes.add(shapes[record["index"]])
            self._entries[shape_index] = UUID(record["id"]), json.loads(record.get("attributes_json", "{}"))

    def remap(self, root, target, *, copy: bool) -> "_ElementAttributes":
        """Transfer the entries of ``root`` onto ``target``, a copy or transform of it.

        ``compas_occ`` follows the ``BRepBuilderAPI_ModifyShape`` history. A copy or a
        transformation preserves the topology and its exploration order, so here each
        element is matched to the element at the same position in ``target``.
        """
        result = _ElementAttributes()
        if not self._entries:
            return result
        for shape_type in (_VERTEX, _EDGE, _FACE):
            sources = _unique_subshapes(root, shape_type)
            targets = _unique_subshapes(target, shape_type)
            if len(sources) != len(targets):
                continue
            for position, shape in enumerate(sources):
                entry = self._entries.get(self._shapes.find(shape))
                if entry is None:
                    continue
                identifier, attributes = entry
                native_index = result._shapes.add(targets[position])
                result._entries[native_index] = (uuid4(), deepcopy(attributes)) if copy else (identifier, attributes)
        return result


# The attributes of each root shape. ``_occt.Shape`` wrappers are weak-referenceable, so the
# registry follows the lifetime of the wrapper without keeping the native shape alive.
_REGISTRY: "WeakKeyDictionary[_occt.Shape, _ElementAttributes]" = WeakKeyDictionary()


def _get_element_attributes(shape) -> Optional[_ElementAttributes]:
    return _REGISTRY.get(shape)


def _attach_element_attributes(shape, attributes: _ElementAttributes) -> None:
    _REGISTRY[shape] = attributes


def _require_element_attributes(shape) -> _ElementAttributes:
    attributes = _get_element_attributes(shape)
    if attributes is None:
        attributes = _ElementAttributes()
        _attach_element_attributes(shape, attributes)
    return attributes


def _remap_element_attributes(source, target, *, copy: bool) -> None:
    attributes = _get_element_attributes(source)
    if attributes is not None:
        _attach_element_attributes(target, attributes.remap(source, target, copy=copy))
