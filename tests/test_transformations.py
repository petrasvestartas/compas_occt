import numpy as np
import pytest

from compas.geometry import Rotation
from compas.geometry import Scale
from compas.geometry import Translation
from compas_occt.conversions import compas_transformation_to_trsf


def test_transformation_normalizes_numpy_scalars_at_occ_boundary():
    values = compas_transformation_to_trsf(
        [
            [np.float64(1.0), np.float64(0.0), np.float64(0.0), np.float64(2.0)],
            [np.float64(0.0), np.float64(1.0), np.float64(0.0), np.float64(3.0)],
            [np.float64(0.0), np.float64(0.0), np.float64(1.0), np.float64(4.0)],
            [np.float64(0.0), np.float64(0.0), np.float64(0.0), np.float64(1.0)],
        ]
    )

    assert all(type(value) is float for value in values)
    assert values[3] == pytest.approx(2.0)
    assert values[7] == pytest.approx(3.0)
    assert values[11] == pytest.approx(4.0)


def test_transformation_accepts_rigid_motion_with_uniform_scale():
    T = Translation.from_vector([1, 2, 3]) * Rotation.from_axis_and_angle([1, 1, 0], 0.3) * Scale.from_factors([2, 2, 2])
    assert compas_transformation_to_trsf(T) == pytest.approx(T.list[:12])


@pytest.mark.parametrize(
    ("matrix", "message"),
    [
        ([[1.0, 2.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0], [0.0, 0.0, 0.0, 1.0]], "shear or nonuniform"),
        ([[2.0, 0.0, 0.0, 0.0], [0.0, 3.0, 0.0, 0.0], [0.0, 0.0, 4.0, 0.0], [0.0, 0.0, 0.0, 1.0]], "shear or nonuniform"),
        ([[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0], [0.0, 0.0, 0.25, 1.0]], "projective"),
        ([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]], "4x4"),
    ],
)
def test_transformation_rejects_unsupported_occ_matrices(matrix, message):
    with pytest.raises(ValueError, match=message):
        compas_transformation_to_trsf(matrix)
