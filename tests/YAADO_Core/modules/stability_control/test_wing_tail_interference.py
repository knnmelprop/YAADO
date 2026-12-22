"""Tests for the wing-vortex tail interference of NACA Report 1307.

The validation set is Table III of the report: 15 wing-body-tail models tested
in supersonic wind tunnels (NACA Ames 1x3 ft and 6x6 ft, Langley 9 in, NACA
RM L9L28a), with the report's own estimate of every other component.
"""

from __future__ import annotations

import math
from dataclasses import replace
from itertools import pairwise
from pathlib import Path

import numpy as np
import pytest

from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.stability_control.methods.barrowman.barrowman_stability import (
    geometry_from_vehicle,
)
from YAADO_Core.modules.stability_control.methods.datcom.datcom_class_sweep import (
    datcom_build_up,
    min_mach,
    total_cp,
    wing_vortex_assumptions,
)
from YAADO_Core.modules.stability_control.methods.datcom.wing_tail_interference import (
    tail_interference_factor,
    vortex_lateral_fraction,
    wing_body_lift_ratio,
    wing_vortex_tail_cn_alpha,
)

HARPOON_PATH = Path("Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml")


def test_wing_body_lift_ratio_matches_slender_body_chart() -> None:
    """K_W(B) is 1 without a body, 2 in the limit, and 1.16 / 1.30 at r/s = 0.2 / 0.35."""
    assert wing_body_lift_ratio(0.0) == 1.0
    assert wing_body_lift_ratio(0.2) == pytest.approx(1.16, abs=0.005)
    assert wing_body_lift_ratio(0.35) == pytest.approx(1.30, abs=0.005)
    assert wing_body_lift_ratio(0.999) == pytest.approx(2.0, abs=0.01)


def test_vortex_lateral_fraction_stays_near_pi_over_four() -> None:
    """Eq. (39) gives pi/4 without a body and stays within about 3 % of it."""
    assert vortex_lateral_fraction(0.0) == pytest.approx(math.pi / 4.0)
    for t in np.linspace(0.0, 0.95, 20):
        assert vortex_lateral_fraction(float(t)) == pytest.approx(math.pi / 4.0, rel=0.04)


def _strip_theory_by_quadrature(taper: float, r: float, f: float, h: float) -> float:
    """Eq. (B1) integrated numerically on a unit tail semispan."""
    eta = np.linspace(r, 1.0, 200_001)
    chord = 1.0 - (1.0 - taper) * (eta - r) / (1.0 - r)
    d = f * f + h * h
    fi, hi = f * r * r / d, h * r * r / d
    w = (
        -(f - eta) / ((f - eta) ** 2 + h * h)
        - (eta + f) / ((eta + f) ** 2 + h * h)
        + (fi - eta) / ((fi - eta) ** 2 + hi * hi)
        + (eta + fi) / ((eta + fi) ** 2 + hi * hi)
    ) / (2.0 * math.pi)
    return float((1.0 - r) * 2.0 * math.pi * np.trapezoid(w * chord, eta) / np.trapezoid(chord, eta))


@pytest.mark.parametrize(
    ("taper", "r", "f", "h"),
    [(0.0, 0.31, 1.2, 0.1), (0.0, 0.35, 0.84, 0.2), (0.5, 0.2, 0.6, 0.3), (1.0, 0.228, 1.6, 0.05)],
)
def test_interference_factor_closed_form_matches_quadrature(
    taper: float, r: float, f: float, h: float
) -> None:
    """The closed form (B4, B13) equals the strip integral it came from."""
    assert tail_interference_factor(taper, r, f, h) == pytest.approx(
        _strip_theory_by_quadrature(taper, r, f, h), rel=1e-4
    )


def test_interference_factor_signs_and_limits() -> None:
    """Downwash on a tail inside the vortex span; less loss as the vortex rises."""
    assert tail_interference_factor(0.0, 0.35, 0.84) < 0.0
    assert abs(tail_interference_factor(0.0, 0.35, 0.84, 0.5)) < abs(
        tail_interference_factor(0.0, 0.35, 0.84, 0.0)
    )
    with pytest.raises(ValueError, match="outboard of the body"):
        tail_interference_factor(0.0, 0.35, 0.3)


# NACA R-1307 Table III. Per model: Mach, S_T/S_W, l/r_N, the wing root leading edge
# l_W/l, then for wing and tail
# (r/r_N, r/s, beta*A, taper), then (beta CL_alpha) of wing and tail alone, K_W(B),
# (beta CL_alpha)_C without interference and its CP x/l, the tail CP x/l, and the
# measured (beta CL_alpha)_C and CP x/l. Slopes refer to the larger exposed area.
TABLE_III = {
    101: (1.99, 0.309, 18.6, 0.357, (1, 0.200, 6.88, 0), (1, 0.310, 6.88, 0), 4.00, 4.00, 1.16, 7.99, 0.575, 0.951, 7.74, 0.550),
    104: (1.90, 0.392, 31.8, 0.389, (1, 0.216, 1.87, 1), (1, 0.405, 0.78, 1), 2.93, 1.50, 1.18, 5.74, 0.559, 0.864, 5.00, 0.485),
    106: (1.93, 0.931, 22.8, 0.507, (1, 0.465, 1.69, 0.323), (1, 0.333, 5.51, 1), 2.94, 3.64, 1.41, 12.87, 0.647, 0.973, 11.15, 0.599),
    107: (1.93, 1.01, 22.8, 0.507, (1, 0.465, 1.69, 0.323), (1, 0.388, 3.16, 0.352), 2.94, 3.67, 1.41, 13.81, 0.662, 0.959, 10.72, 0.555),
    109: (1.93, 23.10, 22.8, 0.404, (1, 0.579, 3.81, 0), (1, 0.356, 1.03, 0.4), 3.91, 1.94, 1.54, 4.54, 0.718, 0.830, 3.77, 0.683),
    110: (1.93, 10.30, 22.8, 0.376, (1, 0.479, 3.81, 0), (1, 0.356, 1.03, 0.4), 3.91, 1.94, 1.43, 4.92, 0.698, 0.830, 3.82, 0.663),
    112: (1.92, 0.221, 25.0, 0.408, (1, 0.140, 5.64, 1), (0.814, 0.228, 5.14, 1), 3.65, 3.60, 1.11, 5.73, 0.548, 0.954, 5.24, 0.527),
    113: (1.92, 0.221, 25.0, 0.494, (1, 0.140, 5.64, 1), (0.814, 0.228, 5.14, 1), 3.65, 3.60, 1.11, 5.73, 0.615, 0.954, 5.31, 0.599),
    114: (1.92, 0.221, 25.0, 0.648, (1, 0.140, 5.64, 1), (0.814, 0.228, 5.14, 1), 3.65, 3.60, 1.11, 5.73, 0.682, 0.954, 5.36, 0.673),
    115: (1.62, 1.0, 25.7, 0.355, (1, 0.35, 3.31, 0), (1, 0.35, 3.31, 0), 3.62, 3.62, 1.30, 14.97, 0.609, 0.914, 9.09, 0.486),
    116: (1.62, 1.0, 25.7, 0.522, (1, 0.35, 3.31, 0), (1, 0.35, 3.31, 0), 3.62, 3.62, 1.30, 14.97, 0.686, 0.914, 9.94, 0.570),
    117: (1.62, 1.0, 25.7, 0.355, (1, 0.35, 3.31, 0), (1, 0.35, 3.31, 0), 3.62, 3.62, 1.30, 14.53, 0.628, 0.914, 10.02, 0.515),
    118: (1.62, 1.0, 25.7, 0.522, (1, 0.35, 3.31, 0), (1, 0.35, 3.31, 0), 3.62, 3.62, 1.30, 14.53, 0.698, 0.914, 9.82, 0.615),
    119: (1.62, 1.0, 25.7, 0.355, (1, 0.35, 3.31, 0), (1, 0.35, 3.31, 0), 3.62, 3.62, 1.30, 13.29, 0.613, 0.954, 9.00, 0.486),
    120: (1.62, 1.0, 25.7, 0.522, (1, 0.35, 3.31, 0), (1, 0.35, 3.31, 0), 3.62, 3.62, 1.30, 13.29, 0.690, 0.954, 9.00, 0.580),
}  # fmt: skip


def _predicted(model: int, alpha_deg: float) -> tuple[float, float, float]:
    """(no-interference CP, CP with the wing-vortex term, slope with it) for one model.

    The loss is the secant slope at ``alpha_deg``, with the vortex height of eq. (41).
    """
    mach, area_ratio, l_over_rn, l_w, wing, tail, beta_w, beta_t, k_wb, slope_0, x_0, x_t, *_ = (
        TABLE_III[model]
    )
    assert k_wb == pytest.approx(wing_body_lift_ratio(wing[1]), abs=0.03)
    beta = math.sqrt(mach**2 - 1.0)
    r_n = 1.0 / l_over_rn  # lengths over the body length
    r_w, r_t = wing[0] * r_n, tail[0] * r_n
    s_w, s_t = r_w / wing[1], r_t / tail[1]
    area_w = 4.0 * (s_w - r_w) ** 2 / (wing[2] / beta)  # S = b^2 / A
    root_chord_w = 4.0 * (s_w - r_w) / (wing[2] / beta * (1.0 + wing[3]))
    vortex_height = (x_t - (l_w + root_chord_w)) * math.sin(math.radians(alpha_deg))
    # Lift on S_W. The module takes one body radius: give it the wing's and keep the
    # tail semispan s_T (models 112-114 have a thinner body at the tail).
    loss = beta * wing_vortex_tail_cn_alpha(
        wing_cn_alpha_alone=beta_w / beta,
        wing_span=s_w - r_w,
        tail_cn_alpha_alone=beta_t / beta * area_ratio,
        tail_span=s_t - r_w,
        tail_taper=tail[3],
        body_radius=r_w,
        reference_area=area_w,
        vortex_height=vortex_height,
    )
    if area_ratio > 1.0:
        loss /= area_ratio
    slope = slope_0 + loss
    return x_0, (x_0 * slope_0 + x_t * loss) / slope, slope


@pytest.mark.parametrize(
    ("alpha_deg", "mean_error", "max_error"),
    [
        (0.0, 0.015, 0.035),  # the tunnel slopes were fitted close to alpha = 0
        (4.0, 0.040, 0.075),  # the solver's reference angle
    ],
)
def test_validation_against_naca_r1307_wind_tunnel_data(
    alpha_deg: float, mean_error: float, max_error: float
) -> None:
    """The term cuts the mean CP error on 15 supersonic models from 0.07 body lengths.

    Only the new term is tested: every other component is the report's own estimate.
    """
    errors_without, errors_with = [], []
    for model, row in TABLE_III.items():
        x_measured = row[-1]
        x_0, x_with, _ = _predicted(model, alpha_deg)
        errors_without.append(abs(x_0 - x_measured))
        errors_with.append(abs(x_with - x_measured))
    assert np.mean(errors_without) > 0.06
    assert np.mean(errors_with) < mean_error
    assert max(errors_with) < max_error


def test_validation_lift_slope_tandem_models() -> None:
    """Equal wing and tail at Mach 1.62 (models 117-120): slope within 6 % of the tunnel."""
    for model in (117, 118, 119, 120):
        assert _predicted(model, 0.0)[2] == pytest.approx(TABLE_III[model][-2], rel=0.06)


#: SU2 Euler aerodynamic center of the Harpoon at Mach 2 (issue #162) and the
#: tolerance the issue sets, 0.02 body lengths.
HARPOON_SU2_X_AC = 1.892
HARPOON_TOLERANCE = 0.02 * 3.84


def test_harpoon_mach_2_matches_su2() -> None:
    """With the wing-vortex loss the Harpoon CP is within 0.02 body lengths of SU2."""
    geometry = geometry_from_vehicle(BaseVehicleConfig.from_toml(HARPOON_PATH))
    _, components = datcom_build_up(geometry, 2.0)
    assert components[-1].name == "aft_control_fins in mid_body_wings vortices"
    assert components[-1].x_cp == components[-2].x_cp
    assert total_cp(components)[1] == pytest.approx(HARPOON_SU2_X_AC, abs=HARPOON_TOLERANCE)
    notes = wing_vortex_assumptions(geometry)
    assert any("near the 'aft_control_fins' tips" in n for n in notes)


#: SU2 Euler aerodynamic center of the Harpoon from Mach 1.6 to 3 (SU2 8.5.0, 12 cells per
#: diameter, slopes fitted over 0, 2 and 4 deg).
HARPOON_SU2_X_AC_BY_MACH = {1.6: 1.875, 2.0: 1.892, 2.5: 1.916, 3.0: 1.899}


@pytest.mark.parametrize("mach", sorted(HARPOON_SU2_X_AC_BY_MACH))
def test_harpoon_matches_su2_across_mach(mach: float) -> None:
    """The Harpoon CP is within 0.02 body lengths of SU2 at each Mach number from 1.6 to 3."""
    geometry = geometry_from_vehicle(BaseVehicleConfig.from_toml(HARPOON_PATH))
    _, components = datcom_build_up(geometry, mach)
    expected = HARPOON_SU2_X_AC_BY_MACH[mach]
    assert total_cp(components)[1] == pytest.approx(expected, abs=HARPOON_TOLERANCE)


def test_harpoon_cp_is_smooth_in_tail_span() -> None:
    """No spike when the vortices cross the tail tips: CP changes by < 2 cm per 2 % of span."""
    geometry = geometry_from_vehicle(BaseVehicleConfig.from_toml(HARPOON_PATH))
    spans = np.linspace(0.80, 1.10, 16) * geometry.tail_fins.span
    cps = [total_cp(datcom_build_up(geometry.with_tail_fin_span(s), 2.0)[1])[1] for s in spans]
    assert max(abs(b - a) for a, b in pairwise(cps)) < 0.02
    assert all(1.75 < cp < 1.95 for cp in cps)


def test_sweep_starts_at_the_validated_mach_number() -> None:
    """The Harpoon sweep starts at Mach 1.6; a single fin set keeps Mach 1.2."""
    geometry = geometry_from_vehicle(BaseVehicleConfig.from_toml(HARPOON_PATH))
    assert min_mach(geometry) == 1.6
    assert min_mach(replace(geometry, fin_sets=geometry.fin_sets[:1])) == 1.2


def test_more_than_four_fins_is_rejected() -> None:
    """All front lift goes into two vortices, so 8 front fins are refused."""
    geometry = geometry_from_vehicle(BaseVehicleConfig.from_toml(HARPOON_PATH))
    eight = replace(geometry, fin_sets=(replace(geometry.fin_sets[0], count=8), geometry.fin_sets[1]))
    with pytest.raises(ValueError, match="at most 4 fins"):
        datcom_build_up(eight, 2.0)
