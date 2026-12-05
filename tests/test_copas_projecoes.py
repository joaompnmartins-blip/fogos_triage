"""
Fogo de copas (crown_fire.py) e projeções de Albini (spotting.py).

As projeções comparam-se com os valores esperados dos testes oficiais da
biblioteca behave (github.com/firelab/behave, src/testBehave/testBehave.cpp,
`testSpotModule`). O behave dá a distância de montanha para as copas
ativas; o ajuste de montanha é reproduzido aqui só para o teste.

    python tests/test_copas_projecoes.py
"""
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fogos_triage.crown_fire import (  # noqa: E402
    chama_byram, chama_thomas, crown_fire, intensidade_critica, ros_copas_cruz,
)
from fogos_triage.schemas import FireType  # noqa: E402
from fogos_triage.spotting import (  # noqa: E402
    MILHA_M, M_PARA_FT, MS_PARA_MPH, distancia_maxima_projecao, projecao_copas_ativas,
    projecao_superficie,
)


def _montanha(plano_mi, local=3, vale_mi=1.0, desnivel_ft=2000.0):
    """spotDistanceMountainTerrain do behave (local 3 = cumeada)."""
    a1, b1 = plano_mi / vale_mi, desnivel_ft / (10.0 * math.pi) / 1000.0
    x = a1
    for _ in range(6):
        x = a1 - b1 * (math.cos(math.pi * x - local * math.pi / 2) - math.cos(local * math.pi / 2))
    return x * vale_mi


def test_copas_ativas_igual_ao_behave():
    # chama de copas 20 ft → I de Byram; árvores 30 ft, coberto fechado, 5 mph
    fli = ((20 / M_PARA_FT) / 0.0775) ** (1 / 0.46)
    r = projecao_copas_ativas(fli, 5 / MS_PARA_MPH, 30 / M_PARA_FT)
    assert round(_montanha(r.distance_m / MILHA_M), 6) == 0.400473


def test_superficie_monotona_e_plausivel():
    # 5 000 kW/m, vento 20 pés 6 m/s, coberto 10 m: centenas de metros
    r = projecao_superficie(5000.0, 6.0, 10.0)
    assert r.source == "superficie" and 100 < r.distance_m < 2000, r
    assert projecao_superficie(10000.0, 6.0, 10.0).distance_m > r.distance_m
    assert projecao_superficie(5000.0, 9.0, 10.0).distance_m > r.distance_m
    assert projecao_superficie(5000.0, 0.0, 10.0).distance_m == 0.0


def test_projecao_escolhe_a_maior_fonte():
    r = distancia_maxima_projecao(3000.0, 40000.0, True, 8.0, 15.0, 70.0)
    s = distancia_maxima_projecao(3000.0, 40000.0, False, 8.0, 15.0, 70.0)
    assert r.distance_m >= s.distance_m and s.source == "superficie"


def test_intensidade_critica_van_wagner():
    # CBH 4 m, FMC 100 %: (0.04·3050)^1.5 = 1347.6 kW/m
    assert abs(intensidade_critica(4.0) - (0.04 * 3050) ** 1.5) < 1e-6


def test_chama_thomas_metrica():
    # 0.2 ft·(Btu/ft/s)^(2/3) em métrico
    i_kw = 10000.0
    l_ft = 0.2 * (i_kw / 3.46414) ** (2 / 3)
    assert abs(chama_thomas(i_kw) - l_ft / M_PARA_FT) < 0.01


def test_sem_copado_fica_superficie():
    r = crown_fire(10.0, 3000.0, 18000.0, None, None, None, 8.0, 6.0)
    assert r.fire_type == FireType.SURFACE and r.ros_m_per_min == 10.0
    assert abs(r.flame_length_m - chama_byram(3000.0)) < 1e-9


def test_abaixo_do_limiar_fica_superficie():
    r = crown_fire(2.0, 500.0, 15000.0, 6.0, 0.15, 15.0, 8.0, 6.0)
    assert r.fire_type == FireType.SURFACE and r.ros_m_per_min == 2.0
    assert r.critical_intensity_kw_m > 500.0


def test_copas_ativo_com_vento_forte():
    # CBH 2 m, CBD 0.2, vento 10 m/s, fino morto 5 %
    r = crown_fire(20.0, 6000.0, 18000.0, 2.0, 0.2, 15.0, 10.0, 5.0)
    cros, cac = ros_copas_cruz(10.0, 0.2, 5.0)
    assert cac >= 1 and r.fire_type == FireType.CROWNING
    assert r.ros_m_per_min == max(20.0, cros) and r.crown_fraction_burned == 1.0
    # intensidade inclui a copa: (HPA + CFL·18000)·R/60
    cfl = 0.2 * (15.0 - 2.0)
    assert abs(r.fireline_intensity_kw_m - (18000.0 + cfl * 18000.0) * r.ros_m_per_min / 60) < 1e-6


def test_copas_passivo_cfb_entre_0_e_1():
    r = crown_fire(8.0, 2500.0, 18000.0, 3.0, 0.05, 12.0, 3.0, 10.0)
    assert r.fire_type == FireType.TORCHING
    assert 0.0 <= r.crown_fraction_burned < 1.0
    assert r.ros_m_per_min >= 8.0


if __name__ == "__main__":
    falhas = 0
    for nome, f in list(globals().items()):
        if nome.startswith("test_") and callable(f):
            try:
                f()
                print(f"OK    {nome}")
            except AssertionError as e:
                falhas += 1
                print(f"FALHA {nome}: {e}")
    print(f"\n{'Tudo OK' if not falhas else f'{falhas} falha(s)'}")
    sys.exit(1 if falhas else 0)
