import random

from compas_viewer import Viewer

from compas.colors import Color
from compas.geometry import NurbsSurface
from compas.geometry import Pointcloud
from compas.geometry import Polyline
from compas.itertools import flatten

U = 10
V = 20

grid = NurbsSurface.from_meshgrid(nu=U, nv=V)

# ==============================================================================
# Update
# ==============================================================================

# COMPAS 3 NURBS surfaces are immutable: lift the interior control points of the
# meshgrid surface and rebuild it with the same knots, weights and degrees.

points = [[point.copy() for point in row] for row in grid.control_points]
for row in points[1:-1]:
    for point in row[1:-1]:
        point.z = random.choice([+1, -1]) * random.random()

surface = NurbsSurface.from_parameters(
    points,
    grid.weights,
    grid.knots_u,
    grid.knots_v,
    grid.mults_u,
    grid.mults_v,
    grid.degree_u,
    grid.degree_v,
)

# ==============================================================================
# Visualisation
# ==============================================================================

viewer = Viewer()

viewer.scene.add(surface)

# control polygon

points = surface.control_points
for row in points:
    viewer.scene.add(Polyline(row), linewidth=1, linecolor=Color(0.3, 0.3, 0.3))
for col in zip(*points):
    viewer.scene.add(Polyline(col), linewidth=1, linecolor=Color(0.3, 0.3, 0.3))
viewer.scene.add(Pointcloud(list(flatten(points))), pointsize=10)

# isocurves

u_curves = []
for u in surface.space_u(53):
    u_curves.append(surface.isocurve_u(u).to_polyline())

v_curves = []
for v in surface.space_v(53):
    v_curves.append(surface.isocurve_v(v).to_polyline())

for curve in u_curves:
    viewer.scene.add(curve, linecolor=Color(0.8, 0.8, 0.8), linewidth=3)
for curve in v_curves:
    viewer.scene.add(curve, linecolor=Color(0.8, 0.8, 0.8), linewidth=3)

viewer.show()
