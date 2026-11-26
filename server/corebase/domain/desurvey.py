"""Minimum-curvature desurvey (pure). Converts collar + survey stations into a 3D trace.

Conventions: azimuth in degrees clockwise from grid north; dip in degrees from horizontal.
With `negative_dip_down` a dip of -60 points 60° below horizontal (else +60 does). Elevation
decreases downwards. A hole without stations is treated as vertical.
"""
from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass
class Station:
    depth: float
    dip: float
    azimuth: float


def _vector(dip: float, az: float, negative_dip_down: bool) -> tuple[float, float, float]:
    down = -dip if negative_dip_down else dip           # degrees below horizontal
    inc = math.radians(90.0 - down)                      # inclination from vertical-down
    a = math.radians(az)
    return math.sin(inc) * math.sin(a), math.sin(inc) * math.cos(a), -math.cos(inc)  # (east, north, up)


def desurvey(collar: tuple[float, float, float], stations: list[Station], end_depth: float | None = None,
             negative_dip_down: bool = True, step: float | None = None) -> list[tuple[float, float, float, float]]:
    """Return [(depth, x, y, z)] at each station (plus 0 and end_depth)."""
    st = sorted(stations, key=lambda s: s.depth)
    if not st:
        st = [Station(0.0, -90.0 if negative_dip_down else 90.0, 0.0)]
    if st[0].depth > 0:
        st.insert(0, Station(0.0, st[0].dip, st[0].azimuth))
    if end_depth is not None and end_depth > st[-1].depth:
        st.append(Station(end_depth, st[-1].dip, st[-1].azimuth))
    x, y, z = collar
    out = [(st[0].depth, x, y, z)]
    for a, b in zip(st, st[1:]):
        md = b.depth - a.depth
        if md <= 0:
            continue
        v1, v2 = _vector(a.dip, a.azimuth, negative_dip_down), _vector(b.dip, b.azimuth, negative_dip_down)
        cos_dl = max(-1.0, min(1.0, sum(p * q for p, q in zip(v1, v2))))
        dl = math.acos(cos_dl)
        rf = 1.0 if dl < 1e-9 else (2.0 / dl) * math.tan(dl / 2.0)
        x += md / 2.0 * (v1[0] + v2[0]) * rf
        y += md / 2.0 * (v1[1] + v2[1]) * rf
        z += md / 2.0 * (v1[2] + v2[2]) * rf
        out.append((b.depth, x, y, z))
    return out
