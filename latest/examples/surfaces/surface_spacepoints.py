from compas_viewer import Viewer

from compas.colors import Color
from compas.geometry import NurbsSurface
from compas.geometry import Point
from compas.geometry import Pointcloud
from compas.geometry import Polyline
from compas.itertools import flatten
from compas.itertools import linspace
from compas.itertools import meshgrid

points = [
    [Point(0, 0, 0), Point(1, 0, 0), Point(2, 0, 0), Point(3, 0, 0), Point(4, 0, 0)],
    [Point(0, 1, 0), Point(1, 1, 2), Point(2, 1, 2), Point(3, 1, 0), Point(4, 1, 0)],
    [Point(0, 2, 0), Point(1, 2, 2), Point(2, 2, 2), Point(3, 2, 0), Point(4, 2, 0)],
    [Point(0, 3, 0), Point(1, 3, 0), Point(2, 3, 0), Point(3, 3, 0), Point(4, 3, 0)],
]

surface = NurbsSurface.from_points(points=points)

# ==============================================================================
# Points over UV space
# ==============================================================================

U, V = meshgrid(linspace(*surface.domain_u), linspace(*surface.domain_v), "ij")
spacepoints = [surface.point_at(u, v) for u, v in zip(flatten(U), flatten(V))]

# ==============================================================================
# Visualisation
# ==============================================================================

viewer = Viewer()

viewer.scene.add(surface)
viewer.scene.add(Pointcloud(spacepoints))

# control polygon

points = surface.control_points
for row in points:
    viewer.scene.add(Polyline(row), linewidth=1, linecolor=Color(0.3, 0.3, 0.3))
for col in zip(*points):
    viewer.scene.add(Polyline(col), linewidth=1, linecolor=Color(0.3, 0.3, 0.3))
viewer.scene.add(Pointcloud(list(flatten(points))), pointsize=10)

# isocurves

u_curves = []
for u in surface.space_u(7):
    u_curves.append(surface.isocurve_u(u).to_polyline())

v_curves = []
for v in surface.space_v(7):
    v_curves.append(surface.isocurve_v(v).to_polyline())

for curve in u_curves:
    viewer.scene.add(curve, linecolor=Color(0.8, 0.8, 0.8), linewidth=3)
for curve in v_curves:
    viewer.scene.add(curve, linecolor=Color(0.8, 0.8, 0.8), linewidth=3)

viewer.show()
