# Airfoil Screening (NeuralFoil, then XFOIL)

* **Method class**: `AirfoilScreeningAnalysis` in [`analysis.py`](analysis.py)
* **Fidelity**: Level 1

Picks a section for a given lift coefficient in two steps:

1. **NeuralFoil** evaluates every candidate from -4 to 14 deg, which takes seconds.
2. **XFOIL** recomputes the `top_n` with the lowest NeuralFoil drag at `design_cl`, and the final order among them is XFOIL's.

Every number is marked with the tool that gave it: in the ranking line, in `screening.csv` (`source` column) and in `screening.png` (one colour per tool). A candidate XFOIL did not recompute is listed as `NeuralFoil only` and ranks below the checked ones.

| Setting | Meaning | Default |
| :--- | :--- | :--- |
| `surface` | Surface whose mean chord sets the Reynolds number | The only one |
| `airfoils` | Comma-separated NACA 4/5-digit names or `.dat` paths | five NACA sections |
| `design_cl` | Lift coefficient of the comparison | 0.5 |
| `top_n` | Candidates XFOIL recomputes | 3 |
| `mach`, `altitude_m`, `reynolds`, `n_crit`, `xtr_top`, `xtr_bottom` | As in the [XFOIL polar](../xfoil/README.md) | |

It needs [XFOIL](../xfoil/README.md#installing-xfoil) and NeuralFoil (`uv sync --extra neuralfoil`).

**Limits:**
* NeuralFoil is trained on XFOIL, so the two agreeing is not experimental validation.
* A candidate NeuralFoil misjudges can drop out before XFOIL sees it; raise `top_n` if the drags are close.
* Drag at one lift coefficient ignores stall, moment and structural thickness. Look at the full [XFOIL polar](../xfoil/README.md) of the winner.
