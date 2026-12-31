# Supersonic Nose Wave Drag

* **Functions**: `nose_wave_drag_coefficient`, `nose_wave_drag` and `nose_wave_drag_from_body` in [`nose_wave_drag.py`](nose_wave_drag.py)
* **Fidelity**: Level 0 (correlation fitted to Euler CFD and the exact cone solution)
* **Source**: [issue #129](https://github.com/knnmelprop/YAADO/issues/129) (CFD study) and [issue #75](https://github.com/knnmelprop/YAADO/issues/75) (this code)

This module gives the supersonic wave-drag coefficient of a nose: the pressure drag of the nose alone, without skin friction, the cylinder behind it or base drag. It covers three shapes: `cone`, `tangent_ogive` and `von_karman` (LD-Haack). The coefficient is referenced to the body cross-section $`\pi d^2/4`$.

## The formula

All three shapes use one correlation in the supersonic similarity variables, with the nose fineness ratio $`f = L/d`$:

```math
\tau = \frac{1}{2f}, \qquad K = \sqrt{M^2 - 1}\,\tau, \qquad C_D = \tau^2 \left(a + b \ln K + c \sqrt{K} + d\,\tau + e\,K\right)
```

The form follows slender-body theory, where $`C_D/\tau^2`$ depends on $`K`$ alone and grows with $`\ln(1/K)`$; the $`\sqrt{K}`$, $`\tau`$ and $`K`$ terms correct for the finite thickness of real noses. Without the $`K`$ term the tangent-ogive and von Kármán errors followed one pattern (98 % correlated, up to 0.74 %); the $`K`$ term shrinks it to 0.46 %. What remains is still shared (93 % correlated) but close to the scatter of the CFD itself, and a sixth term only fits the 12 points better while predicting left-out points worse. The constants were fitted per shape so that the largest relative error is as small as possible:

| Shape | $`a`$ | $`b`$ | $`c`$ | $`d`$ | $`e`$ | Fitted to | Largest error |
| :--- | ---: | ---: | ---: | ---: | ---: | :--- | ---: |
| `cone` | −2.00566 | −2.49881 | 4.60422 | −0.492943 | −0.16243 | Exact Taylor–Maccoll solution, 142 points | 0.14 % |
| `tangent_ogive` | 6.51706 | 0.235223 | −5.7822 | −1.54373 | 2.33744 | 12 Fluent Euler cases of #129 | 0.38 % |
| `von_karman` | 5.01289 | 0.102135 | −4.09278 | −1.53608 | 1.55473 | 12 Fluent Euler cases of #129 | 0.46 % |

The 12 Fluent cone cases of #129 agree with the exact solution to within 0.3 %. Inside the valid range the fitted drag falls as $`f`$ rises and as $`M`$ rises, and the von Kármán nose has less drag than a cone or tangent ogive of the same length and diameter, as the CFD shows. The tangent ogive has less drag than the cone at low Mach and more at high Mach, also as the CFD shows.

## Valid range

The CFD covers $`f`$ = 3, 5, 7 and Mach 1.5, 2, 3, 5, so the functions accept

```math
1.5 \le M \le 5, \qquad 3 \le f \le 7
```

and raise `ValueError` outside it. They also raise `ValueError` for a hemispherical nose, which #129 did not study, and for a body without `nose_length`.

The example vehicles in `Hangar/examples/` have shorter noses (ALVRJ: $`f`$ = 2.5), so they are outside the range until CFD at $`f \lt 3`$ extends the fit.

## Use

```python
from YAADO_Core.modules.wind_tunnel.methods.wave_drag.nose_wave_drag import (
    nose_wave_drag,
    nose_wave_drag_from_body,
)

result = nose_wave_drag(2.0, "von_karman", nose_length=0.5, diameter=0.1)
result.cd              # 0.0325
result.reference_area  # 0.00785 m^2

result = nose_wave_drag_from_body(body, mach=2.5)                       # shape from body.nose_type
result = nose_wave_drag_from_body(body, mach=2.5, shape="von_karman")   # von Kármán nose
```

`nose_wave_drag_from_body` maps the body's `nose_type` `conical` to `cone` and `ogive` to `tangent_ogive`. The body schema has no von Kármán nose type yet, so pass `shape="von_karman"`. The fineness ratio uses the nose base diameter (`nose_diameter`, or `diameter` when unset); if the two differ, the coefficient is rescaled so it stays referenced to the body cross-section. The transition between the two has a wave drag of its own, which is not included.

## Not yet included

* The Flight Deck GUI and the bare CLI do not offer this method yet. A follow-up issue replaces the constant `CD_BODY_SUPERSONIC` in `drag_coefficient()` of the point-mass trajectory with this module; the method reaches the GUI through that analysis.
