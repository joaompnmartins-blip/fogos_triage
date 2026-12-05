"""
Posição do sol — elevação acima do horizonte (aproximação NOAA, erro < 1°).

Usada para saber se é dia ou noite na humidade do combustível morto
(`weather.estimate_fine_dead_moisture_pct`): o ajuste por exposição solar
do Simard só faz sentido com o sol acima do horizonte.

Timestamps sem tzinfo são hora local de Lisboa, como tudo o que vem do
Open-Meteo neste projeto (`timezone=Europe/Lisbon`).
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone


def _ultimo_domingo(ano: int, mes: int) -> datetime:
    d = datetime(ano, mes + 1, 1) - timedelta(days=1) if mes < 12 else datetime(ano, 12, 31)
    return d - timedelta(days=(d.weekday() + 1) % 7)


def lisboa_para_utc(t: datetime) -> datetime:
    """Hora local de Lisboa (sem tzinfo) → UTC. Regra da UE: hora de verão
    (UTC+1) do último domingo de março ao último domingo de outubro, às
    01:00 UTC. Feito à mão para não depender do tzdata do sistema (a
    imagem python:3.12-slim pode não o trazer)."""
    ini = _ultimo_domingo(t.year, 3).replace(hour=1)
    fim = _ultimo_domingo(t.year, 10).replace(hour=1)
    u = t - timedelta(hours=1)
    verao = ini <= u < fim
    return (t - timedelta(hours=1 if verao else 0)).replace(tzinfo=timezone.utc)

# Centro de Portugal continental — para quando não há coordenadas. O nascer
# e o pôr do sol variam ±15 min entre o Minho e o Algarve.
LAT_PT, LON_PT = 39.6, -8.0


def elevacao_solar(t: datetime, lat: float = LAT_PT, lon: float = LON_PT) -> float:
    """Elevação solar em graus (negativa de noite)."""
    utc = lisboa_para_utc(t) if t.tzinfo is None else t.astimezone(timezone.utc)
    n = utc.timetuple().tm_yday
    g = 2 * math.pi / 365 * (n - 1 + (utc.hour + utc.minute / 60 - 12) / 24)
    decl = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g)
            - 0.006758 * math.cos(2 * g) + 0.000907 * math.sin(2 * g)
            - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    eqt = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g)
                    - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    t_sol = utc.hour * 60 + utc.minute + utc.second / 60 + eqt + 4 * lon
    ha = math.radians(t_sol / 4 - 180)
    la = math.radians(lat)
    cz = math.sin(la) * math.sin(decl) + math.cos(la) * math.cos(decl) * math.cos(ha)
    return 90 - math.degrees(math.acos(max(-1.0, min(1.0, cz))))


def e_dia(t: datetime, lat: float = LAT_PT, lon: float = LON_PT) -> bool:
    return elevacao_solar(t, lat, lon) > 0
