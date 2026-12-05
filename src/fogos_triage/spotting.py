"""
Distância máxima de projeção de faúlhas — modelos de Albini, como no BehavePlus.

Porta direta das rotinas da biblioteca `behave` do Missoula Fire Sciences
Lab (github.com/firelab/behave, `spot.cpp` e `CrownFirebrandProcessor.cpp`),
com as mesmas constantes. Só terreno plano: o ajuste de montanha precisa da
distância e do desnível cumeada–vale, que não temos por ocorrência.

Duas fontes:

1. **Fogo de superfície impelido pelo vento** — Albini (1983), na forma de
   Chase (1984). Em unidades imperiais (U a 20 pés em mph, I em Btu/ft/s,
   alturas em pés, distâncias em milhas):

       f  = 322 · (0.474 · U)^−1.01
       z  = 1.055 · √(f · I)                       altura inicial da faúlha
       H' = max(H, 2.2 · z^0.337 − 4)              altura de coberto usada
       d  = 0.000278 · U · z^0.643                 deriva
       F  = 0.000718 · U · √H' · (0.362 + ½·√(z/H')·ln(z/H')) + d

2. **Fogo de copas ativo** — Albini, Alexander & Cruz (2012), Int. J.
   Wildland Fire 21:609–627: modelo de pluma por camadas (altura da chama
   acima do copado, elevação máxima de uma faúlha que ainda chega acesa com
   0.5 mm de diâmetro, e deriva no perfil logarítmico do vento). Só se
   aplica com I ≥ 1000 kW/m.

Não incluído: árvores isoladas a arder (Albini 1979) — precisa da espécie
e do DAP, e as constantes publicadas são só de espécies norte-americanas.
O fogo de copas passivo fica, por isso, só com a fonte de superfície.

O coberto a jusante é o do próprio píxel: "aberto" (altura a metade, como
no BehavePlus) quando a cobertura é < 50 %.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

MS_PARA_MPH = 2.236936
KW_M_PARA_BTU_FT_S = 1.0 / 3.46414
M_PARA_FT = 3.280840
MILHA_M = 1609.344
ALTURA_VENTO_20FT_M = 6.096
DIAMETRO_FAULHA_MM = 0.5
COBERTURA_ABERTA_PCT = 50.0


@dataclass(frozen=True)
class SpottingResult:
    distance_m: float
    source: str                 # "superficie" | "copas_ativas" | "nenhuma"
    firebrand_height_m: float


def _altura_coberto(stand_height_m: Optional[float], canopy_cover_pct: Optional[float]) -> float:
    h = stand_height_m or 0.0
    if (canopy_cover_pct or 0.0) < COBERTURA_ABERTA_PCT:
        h *= 0.5
    return h


def projecao_superficie(fli_kw_m: float, u20_ms: float, altura_coberto_m: float) -> SpottingResult:
    """Albini (1983) / Chase (1984), terreno plano."""
    u = u20_ms * MS_PARA_MPH
    i = fli_kw_m * KW_M_PARA_BTU_FT_S
    if u <= 1e-7 or i <= 1e-7:
        return SpottingResult(0.0, "nenhuma", 0.0)
    f = 322.0 * (0.474 * u) ** -1.01
    z = 1.055 * math.sqrt(f * i)
    h_crit = 2.2 * z ** 0.337 - 4.0 if z > 1e-7 else 0.0
    h = max(altura_coberto_m * M_PARA_FT, h_crit)
    if h <= 1e-7 or z <= 1e-7:
        return SpottingResult(0.0, "nenhuma", 0.0)
    deriva = 0.000278 * u * z ** 0.643
    plano = 0.000718 * u * math.sqrt(h) * (0.362 + math.sqrt(z / h) / 2.0 * math.log(z / h)) + deriva
    return SpottingResult(max(plano, 0.0) * MILHA_M, "superficie", z / M_PARA_FT)


def projecao_copas_ativas(fli_kw_m: float, u20_ms: float, altura_copado_m: float,
                          passo: float = 0.2) -> SpottingResult:
    """Albini, Alexander & Cruz (2012) — CrownFirebrandProcessor do behave."""
    vento_kmh = u20_ms * 3.6
    hc = altura_copado_m
    if hc <= 0.1 or vento_kmh <= 0.1 or fli_kw_m < 1000.0:
        return SpottingResult(0.0, "nenhuma", 0.0)

    # vento no topo do copado (m/s)
    u_topo = vento_kmh / (3.6 * (1.0 + math.log(1.0 + 2.94 * ALTURA_VENTO_20FT_M / hc)))

    # altura da chama acima do copado: y·ln(y) = con, por bisseção
    con = 7.791e-3 * fli_kw_m / (hc * u_topo)
    ylo, yhi = 1.0, math.exp(min(con, 700.0))
    y = yhi
    for _ in range(200):
        y = 0.5 * (ylo + yhi)
        teste = y * math.log(y)
        if abs(teste - con) <= 1e-6:
            break
        if teste >= con:
            yhi = y
        else:
            ylo = y
    chama = hc * (y - 1.0) / 2.94

    # condições de fronteira da pluma (tip.for)
    hf = chama / hc
    uc = u_topo / math.sqrt(9.82 * hc)
    qfac = 0.00838 / (uc * uc)
    rfc = 1.0 + 2.94 * hf
    lrfc = math.log(rfc)
    fm = 0.468 * rfc * lrfc
    uf = 1.3765 * (hf + rfc * lrfc * lrfc) / fm
    ctn2f = rfc - 1.0 + rfc * lrfc * lrfc
    tang = 1.40 * hf / (uc * math.sqrt(ctn2f))
    ang = math.atan(tang)
    wf = tang * uf
    vf = math.hypot(uf, wf)
    rhof = 0.6
    bf = fm / (rhof * vf)

    # elevação da faúlha (prof.for / drop.for)
    eta = (DIAMETRO_FAULHA_MM + 0.064 * hc) / (0.064 * hc)
    fmadd = 0.2735 * fm
    hfarg = 1.0 + 2.94 * hf
    fmuadd = 0.3765 * (hf + hfarg * math.log(hfarg) ** 2)
    dmwfac = 2.0 * fm / (3.0 * uc * uc)
    tratf = 2.0 * fm / 3.0
    sing, cosg = math.sin(ang), math.cos(ang)
    x, z, v = hf / tang, hf, vf
    fmw = fm * wf
    xb_inf, zb_inf = 0.5 * bf * sing, 0.0
    xb_sup, zb_sup = x + 0.5 * bf * sing, z - 0.5 * bf * cosg
    q_sup = 0.5 * rhof * wf * wf
    loft_x = loft_z = 0.0
    camada = 1
    while True:
        if q_sup < qfac * (zb_sup + eta):
            loft_z, loft_x = zb_inf, xb_inf
            break
        camada += 1
        x += passo * cosg
        z += passo * sing
        zarg = 1.0 + 2.94 * z
        fm_c = 0.34 * zarg * math.log(zarg) + fmadd
        fmu = z + 0.34 * zarg * math.log(zarg) ** 2 + fmuadd
        u = fmu / fm_c
        fmw += (dmwfac / v) * passo * sing
        w = fmw / fm_c
        v = math.hypot(u, w)
        trat = 1.0 + tratf / fm_c
        b = fm_c * trat / v
        sing, cosg = w / v, u / v
        q_sup = 0.5 * w * w / trat
        xb_inf, xb_sup = xb_sup, x + 0.5 * b * sing
        zb_inf, zb_sup = zb_sup, z - 0.5 * b * cosg
        if camada * passo > 10_000.0:
            break

    # deriva (drift.for)
    f0 = 1.0 + 2.94 * loft_z
    f1 = math.sqrt(eta / (eta + loft_z))
    f2 = math.sqrt(eta / (eta - 0.34))
    f3 = f2 / f1
    f = (1.0 + math.log(f0) - f1
         + (math.log((f3 + 1.0) / (f3 - 1.0)) - math.log((f2 + 1.0) / (f2 - 1.0))) / f3)
    deriva = 10.9 * f * uc * math.sqrt(loft_z + eta)
    return SpottingResult(hc * (loft_x + deriva), "copas_ativas", hc * loft_z)


def distancia_maxima_projecao(
    surface_fli_kw_m: float,
    crown_fli_kw_m: Optional[float],
    fogo_copas_ativo: bool,
    u20_ms: float,
    stand_height_m: Optional[float],
    canopy_cover_pct: Optional[float],
) -> SpottingResult:
    """A maior das fontes aplicáveis (superfície sempre; copas se ativo)."""
    coberto = _altura_coberto(stand_height_m, canopy_cover_pct)
    melhor = projecao_superficie(surface_fli_kw_m, u20_ms, coberto)
    if fogo_copas_ativo and crown_fli_kw_m:
        copas = projecao_copas_ativas(crown_fli_kw_m, u20_ms, coberto)
        if copas.distance_m > melhor.distance_m:
            melhor = copas
    return melhor
