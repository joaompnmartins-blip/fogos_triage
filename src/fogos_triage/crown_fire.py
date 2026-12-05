"""
Fogo de copas: iniciação, velocidade, fração de copa ardida e intensidade.

Cadeia (por píxel / por cenário), toda em unidades SI:

1. **Iniciação — Van Wagner (1977).** Há passagem às copas quando a
   intensidade de Byram à superfície atinge

       I₀ = (0.01 · CBH · (460 + 25.9 · FMC))^1.5        [kW/m]

   (CBH em m, FMC humidade foliar em %; limites inferiores do BehavePlus:
   CBH ≥ 0.1 m, FMC ≥ 30 %). A velocidade de superfície correspondente é
   R₀ = 60 · I₀ / HPA_sup (m/min).

2. **Velocidade — Cruz, Alexander & Wakimoto (2005)**, Can. J. For. Res.
   35:1626–1639:

       CROS_A = 11.02 · U₁₀^0.90 · CBD^0.19 · exp(−0.17 · EFFM)   [m/min]

   U₁₀ vento a 10 m em campo aberto (km/h), CBD em kg/m³, EFFM humidade do
   combustível fino morto (%). Critério ativo/passivo com a velocidade
   crítica de Van Wagner (1977), R′ = 3.0 / CBD:
   CAC = CROS_A / R′; ativo se CAC ≥ 1 (R = CROS_A), passivo senão
   (R = CROS_A · e^(−CAC)). A velocidade final é max(superfície, copas) —
   a variante validada contra o PT-FireSprd (VALIDACAO_PTFIRESPRD_PLAN.md,
   Fase 3).

3. **Fração de copa ardida (CFB).** Fogo ativo: 1. Passivo: forma do
   CFFDRS (Forestry Canada 1992; Van Wagner 1993),
   CFB = 1 − exp(−0.23 · (R_sup − R₀)), R em m/min.

4. **Intensidade e chama.** HPA = HPA_sup + CFB · CFL · 18 000 kJ/kg, com a
   carga de copa CFL = CBD · (SH − CBH) (kg/m²); I = HPA · R / 60 (Byram).
   Com copa a arder (CFB > 0) a chama é a de Thomas (1963), como no
   BehavePlus: L = 0.02663 · I^(2/3) (m, kW/m) — a forma métrica de
   L = 0.2 · I^(2/3) em pés e Btu/ft/s. Sem copa fica a de Byram.

Limites conhecidos:
- Cruz 2005 foi ajustado em coníferas (boreais e norte-americanas); aqui
  aplica-se a qualquer copado, incluindo eucalipto.
- FMC fixa (100 % por omissão): a iniciação não sente a época do ano.
- A forma da elipse continua a ser a do fogo de superfície.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

from .schemas import FireType

FMC_OMISSAO_PCT = 100.0
CALOR_COPA_KJ_KG = 18_000.0
CFB_COEF_M_MIN = 0.23       # CFFDRS, R em m/min
ROS_CRITICO_ATIVO = 3.0     # Van Wagner 1977: R′ = 3.0 / CBD (m/min, kg/m³)


@dataclass(frozen=True)
class CrownResult:
    fire_type: FireType
    ros_m_per_min: float            # velocidade final (max superfície, copas)
    fireline_intensity_kw_m: float  # com a copa ardida
    flame_length_m: float
    crown_fraction_burned: float
    crown_ros_m_per_min: Optional[float]   # Cruz 2005 (ativo ou passivo)
    critical_intensity_kw_m: float         # I₀ de Van Wagner
    canopy_fuel_load_kg_m2: float


def intensidade_critica(cbh_m: float, fmc_pct: float = FMC_OMISSAO_PCT) -> float:
    """I₀ de Van Wagner (1977), kW/m, com os limites do BehavePlus."""
    cbh = max(cbh_m, 0.1)
    fmc = max(fmc_pct, 30.0)
    return (0.01 * cbh * (460.0 + 25.9 * fmc)) ** 1.5


def ros_copas_cruz(u10_ms: float, cbd_kg_m3: float, effm_pct: float) -> tuple[float, float]:
    """(ROS de copas m/min, CAC) — Cruz, Alexander & Wakimoto (2005)."""
    if cbd_kg_m3 <= 0 or u10_ms <= 0:
        return 0.0, 0.0
    cros_a = (11.02 * (u10_ms * 3.6) ** 0.90 * cbd_kg_m3 ** 0.19
              * math.exp(-0.17 * effm_pct))
    cac = cros_a * cbd_kg_m3 / ROS_CRITICO_ATIVO
    return (cros_a if cac >= 1.0 else cros_a * math.exp(-cac)), cac


def chama_byram(fli_kw_m: float) -> float:
    return 0.0775 * fli_kw_m ** 0.46 if fli_kw_m > 0 else 0.0


# Thomas (1963) L = 0.2 · I^(2/3) em pés e Btu/ft/s, passado a m e kW/m.
_THOMAS_SI = 0.2 / 3.280840 / 3.46414 ** (2.0 / 3.0)   # ≈ 0.02663


def chama_thomas(fli_kw_m: float) -> float:
    return _THOMAS_SI * fli_kw_m ** (2.0 / 3.0) if fli_kw_m > 0 else 0.0


def crown_fire(
    surface_ros_m_min: float,
    surface_fli_kw_m: float,
    surface_hpa_kj_m2: float,
    canopy_base_height_m: Optional[float],
    canopy_bulk_density_kg_m3: Optional[float],
    stand_height_m: Optional[float],
    u10_open_ms: float,
    effm_pct: float,
    fmc_pct: float = FMC_OMISSAO_PCT,
) -> CrownResult:
    """Comportamento final de um píxel/cenário, com copas se as houver."""
    superficie = CrownResult(
        fire_type=FireType.SURFACE, ros_m_per_min=surface_ros_m_min,
        fireline_intensity_kw_m=surface_fli_kw_m, flame_length_m=chama_byram(surface_fli_kw_m),
        crown_fraction_burned=0.0, crown_ros_m_per_min=None,
        critical_intensity_kw_m=math.inf, canopy_fuel_load_kg_m2=0.0,
    )
    if (not canopy_base_height_m or canopy_base_height_m <= 0
            or not canopy_bulk_density_kg_m3 or canopy_bulk_density_kg_m3 <= 0
            or surface_fli_kw_m <= 0 or surface_ros_m_min <= 0):
        return superficie

    i0 = intensidade_critica(canopy_base_height_m, fmc_pct)
    cfl = canopy_bulk_density_kg_m3 * max((stand_height_m or 0.0) - canopy_base_height_m, 0.0)
    if surface_fli_kw_m < i0:
        return CrownResult(**{**superficie.__dict__, "critical_intensity_kw_m": i0,
                              "canopy_fuel_load_kg_m2": cfl})

    r_copas, cac = ros_copas_cruz(u10_open_ms, canopy_bulk_density_kg_m3, effm_pct)
    if cac >= 1.0:
        tipo, cfb = FireType.CROWNING, 1.0
    else:
        tipo = FireType.TORCHING
        r0 = 60.0 * i0 / surface_hpa_kj_m2 if surface_hpa_kj_m2 > 0 else surface_ros_m_min
        cfb = 1.0 - math.exp(-CFB_COEF_M_MIN * max(surface_ros_m_min - r0, 0.0))
        cfb = min(max(cfb, 0.0), 1.0)

    ros = max(surface_ros_m_min, r_copas)
    hpa = surface_hpa_kj_m2 + cfb * cfl * CALOR_COPA_KJ_KG
    fli = hpa * ros / 60.0 if hpa > 0 else surface_fli_kw_m * ros / surface_ros_m_min
    chama = chama_thomas(fli) if cfb * cfl > 0 else chama_byram(fli)
    return CrownResult(
        fire_type=tipo, ros_m_per_min=ros, fireline_intensity_kw_m=fli,
        flame_length_m=chama, crown_fraction_burned=cfb, crown_ros_m_per_min=r_copas,
        critical_intensity_kw_m=i0, canopy_fuel_load_kg_m2=cfl,
    )
