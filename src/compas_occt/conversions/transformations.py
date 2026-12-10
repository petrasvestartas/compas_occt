"""Transformation conversions between COMPAS and the OCC backend."""

from math import copysign
from math import isclose

from compas.geometry._typing import TransformationType


def compas_transformation_to_trsf(matrix: TransformationType) -> list[float]:
    """Convert a COMPAS transformation to OCC transformation data.

    The OCC backend builds a `gp_Trsf` from the row-major list of the first 12 values
    of the 4x4 matrix (`SetValues`). `gp_Trsf` itself never crosses into Python, so
    this returns that 12-float list, which the C++ transform functions accept directly.

    Parameters
    ----------
    matrix
        A COMPAS transformation or a nested transformation matrix.

    Returns
    -------
    list[float]
        The row-major list of the first 12 matrix values.

    Raises
    ------
    ValueError
        If the matrix is not 4x4 affine or contains a shear or nonuniform
        scale that `gp_Trsf` cannot represent exactly.

    """
    rows = [[float(value) for value in row] for row in matrix]
    if len(rows) != 4 or any(len(row) != 4 for row in rows):
        raise ValueError("An OCC transformation should be represented by a 4x4 matrix.")
    if any(not isclose(value, expected, rel_tol=1e-12, abs_tol=1e-12) for value, expected in zip(rows[3], (0.0, 0.0, 0.0, 1.0))):
        raise ValueError("Open CASCADE gp_Trsf cannot represent projective transformations.")

    # gp_Trsf stores a scale factor times an orthonormal rotation: M^T M must equal s^2 I.
    m = [row[:3] for row in rows[:3]]
    det = m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1]) - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0]) + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0])
    if isclose(det, 0.0, abs_tol=1e-15):
        raise ValueError("Open CASCADE gp_Trsf cannot represent singular transformations.")
    scale = copysign(abs(det) ** (1.0 / 3.0), det)
    s2 = scale * scale
    for i in range(3):
        for j in range(3):
            dot = sum(m[k][i] * m[k][j] for k in range(3))
            expected = s2 if i == j else 0.0
            if not isclose(dot, expected, rel_tol=1e-9, abs_tol=1e-12 * max(1.0, s2)):
                raise ValueError("Open CASCADE gp_Trsf cannot represent shear or nonuniform scaling.")

    return [value for row in rows[:3] for value in row]
