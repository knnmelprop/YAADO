"""Lift lost on an aft fin set in the trailing vortices of a fin set ahead of it.

Pitts, Nielsen and Kaattari, NACA Report 1307 (1957), "Lift and Center of
Pressure of Wing-Body-Tail Combinations at Subsonic, Transonic, and Supersonic
Speeds". Each exposed wing panel sheds one fully rolled-up vortex, which has an
image inside the body. The downwash of the two vortices and their images twists
the tail, and strip theory gives the tail lift it removes:

    Gamma / (V alpha) = K_W(B) CN_alpha,W A_ref / (4 (f_W - r))            eq. (38)
    dCN_alpha,T(V)    = i CN_alpha,T Gamma / (V alpha) / (2 pi (s_T - r))   eq. (42)
    i                 = tail interference factor by strip theory            eq. (B13)

``CN_alpha,W`` and ``CN_alpha,T`` are the slopes of the wing and the tail alone
(exposed panels joined), referred to ``A_ref``. ``s`` is the semispan from the
body axis, ``f`` the lateral vortex position and ``h`` its height above the tail
plane. The vortex keeps its wing lateral position (``f_T = f_W``); ``f_W`` is the
slender-body value of eq. (39). The lift acts at the tail CP (eq. 74).
"""

from __future__ import annotations

import math


def wing_body_lift_ratio(radius_semispan: float) -> float:
    """Slender-body ``K_W(B)``: wing lift in the presence of the body over wing alone.

    Args:
        radius_semispan: Body radius over the semispan from the body axis, in [0, 1).

    Returns:
        ``K_W(B)``, from 1 at ``r/s = 0`` toward 2 at ``r/s = 1``.
    """
    t = radius_semispan
    if not 0.0 <= t < 1.0:
        raise ValueError(f"radius_semispan must be in [0, 1), got {t}")
    if t == 0.0:
        return 1.0
    bracket = (1.0 + t**4) * (0.5 * math.atan(0.5 * (1.0 / t - t)) + math.pi / 4.0) - t**2 * (
        (1.0 / t - t) + 2.0 * math.atan(t)
    )
    return (2.0 / math.pi) * bracket / (1.0 - t) ** 2


def vortex_lateral_fraction(radius_semispan: float) -> float:
    """Slender-body lateral vortex position ``(f - r) / (s - r)``, eq. (39).

    Within 3 % of the wing-alone value pi/4 for any ``r/s``.
    """
    t = radius_semispan
    if not 0.0 <= t < 1.0:
        raise ValueError(f"radius_semispan must be in [0, 1), got {t}")
    a, b = 1.0 - t * t, 1.0 + t * t
    numerator = math.pi / 4.0 * a - t + b * b / (2.0 * a) * math.asin(a / b)
    return numerator / (2.0 * (1.0 - t))


def _strip_lift(taper: float, r: float, f: float, h: float) -> float:
    """``L(lambda, r/s, f/s, h/s)`` of eq. (B4), with lengths over the tail semispan."""
    span = 1.0 - r
    weight = (1.0 - r * taper) - f * (1.0 - taper)
    log_term = 0.0
    if weight != 0.0:
        inner, outer = h * h + (f - r) ** 2, h * h + (f - 1.0) ** 2
        if inner == 0.0 or outer == 0.0:
            raise ValueError("Strip theory is singular for a vortex on the tail root or tip edge")
        log_term = weight / (2.0 * span) * math.log(outer / inner)
    arc = 0.0 if h == 0.0 else h * (math.atan((f - 1.0) / h) - math.atan((f - r) / h))
    return log_term - (1.0 - taper) / span * (span + arc)


def tail_interference_factor(
    taper: float, radius_semispan: float, vortex_lateral: float, vortex_height: float = 0.0
) -> float:
    """Strip-theory tail interference factor ``i``, eq. (B13).

    Args:
        taper: Tail taper ratio ``c_t / c_r``.
        radius_semispan: Body radius over the tail semispan from the body axis.
        vortex_lateral: Vortex lateral position over the tail semispan, ``f/s``.
        vortex_height: Vortex height above the tail plane over the tail semispan, ``h/s``.

    Returns:
        ``i``; negative where the vortices wash the tail down.
    """
    r, f, h = radius_semispan, vortex_lateral, vortex_height
    if not 0.0 <= r < 1.0:
        raise ValueError(f"radius_semispan must be in [0, 1), got {r}")
    if f <= r:
        raise ValueError(f"The vortex must lie outboard of the body, got f/s={f} <= r/s={r}")
    d = f * f + h * h
    f_image, h_image = f * r * r / d, h * r * r / d
    return (2.0 / (1.0 + taper)) * (
        _strip_lift(taper, r, f, h)
        - _strip_lift(taper, r, -f, h)
        - _strip_lift(taper, r, f_image, h_image)
        + _strip_lift(taper, r, -f_image, h_image)
    )


def wing_vortex_tail_cn_alpha(
    *,
    wing_cn_alpha_alone: float,
    wing_span: float,
    tail_cn_alpha_alone: float,
    tail_span: float,
    tail_taper: float,
    body_radius: float,
    reference_area: float,
    vortex_height: float = 0.0,
) -> float:
    """Tail normal-force slope lost in the wing vortices, NACA R-1307 eq. (55).

    Args:
        wing_cn_alpha_alone: Wing-alone slope (exposed panels joined) [1/rad, on A_ref].
        wing_span: Exposed wing panel span [m].
        tail_cn_alpha_alone: Tail-alone slope (exposed panels joined) [1/rad, on A_ref].
        tail_span: Exposed tail panel span [m].
        tail_taper: Tail taper ratio.
        body_radius: Body radius at the wing and tail [m].
        reference_area: Area the slopes refer to [m^2].
        vortex_height: Vortex height above the tail plane [m]. Zero gives the slope at
            ``alpha = 0``.

    Returns:
        The slope change (negative is a loss) [1/rad, on A_ref].
    """
    r = body_radius
    s_wing, s_tail = r + wing_span, r + tail_span
    k_wb = wing_body_lift_ratio(r / s_wing)
    f = r + vortex_lateral_fraction(r / s_wing) * wing_span
    circulation = k_wb * wing_cn_alpha_alone * reference_area / (4.0 * (f - r))
    i = tail_interference_factor(tail_taper, r / s_tail, f / s_tail, vortex_height / s_tail)
    return i * tail_cn_alpha_alone * circulation / (2.0 * math.pi * tail_span)
