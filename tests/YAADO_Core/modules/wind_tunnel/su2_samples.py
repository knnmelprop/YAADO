"""Files in the layout that SU2 writes them, for the tests that read them."""

from __future__ import annotations

from pathlib import Path

import numpy as np

#: Part of a forces breakdown of SU2 v8.5.0: a 10 deg cone-cylinder at Mach 2.
FORCES = """Forces breakdown:

Total CL:      -0.000786 | Pressure (   99%):   -0.000778 | Friction (    0%):   -0.000008 | Momentum (    0%):    0.000000
Total CD:       0.400905 | Pressure (   91%):    0.368207 | Friction (    8%):    0.032699 | Momentum (    0%):    0.000000
Total CL/CD:   -0.001960 | Pressure (  107%):   -0.002114 | Friction (   11%):   -0.000232 | Momentum (    0%):    0.000000

Surface name: airframe

Total CD    (   34%):    0.139338 | Pressure (   76%):    0.106756 | Friction (   23%):    0.032582 | Momentum (    0%):    0.000000
"""


def write_vtu(path: Path, points: list[list[float]], fields: dict[str, list[float]]) -> None:
    """Write a surface file in the layout of SU2."""
    data = b""

    def array(name: str, width: int, values: list[float] | list[list[float]]) -> str:
        nonlocal data
        offset, raw = len(data), np.array(values, "<f4").tobytes()
        data += len(raw).to_bytes(8, "little") + raw
        return (
            f'<DataArray type="Float32" Name="{name}" NumberOfComponents= "{width}" '
            f'offset="{offset}" format="appended"/>\n'
        )

    head = (
        '<VTKFile type="UnstructuredGrid" version="1.0" byte_order="LittleEndian" '
        'header_type="UInt64">\n<UnstructuredGrid>\n<Piece>\n'
        f"<Points>\n{array('', 3, points)}</Points>\n"
        f"<PointData>\n{''.join(array(name, 1, values) for name, values in fields.items())}</PointData>\n"
        '</Piece>\n</UnstructuredGrid>\n<AppendedData encoding="raw">\n_'
    )
    path.write_bytes(head.encode() + data + b"</AppendedData>\n</VTKFile>\n")
