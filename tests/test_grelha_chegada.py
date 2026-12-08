"""
Grelha à hora de chegada (grelha_chegada.py, F1 de PORTUGAL_PLAN.md).

Geometria sintética (círculo e elipse a crescer), sem landscape nem rede.
A simulação real é testada à parte (precisa do landscape de produção).

    python tests/test_grelha_chegada.py
"""
import math
import sys
from pathlib import Path

import numpy as np
from shapely.geometry import Point
from shapely import affinity

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "src"))

from fogos_triage.grelha_chegada import (  # noqa: E402
    Frente, GrelhaChegada, _chave, _de_chave, info_extincao,
)

passou = falhou = 0


def check(nome, cond, extra=""):
    global passou, falhou
    print(f"  [{'OK' if cond else 'FAIL'}] {nome}" + (f" — {extra}" if extra and not cond else ""))
    if cond:
        passou += 1
    else:
        falhou += 1


def frente_elipse(poly, fli_cabeca, ros_cabeca, n=200):
    """Pontos no contorno de `poly` com ROS normal decrescente da cabeça
    (este, x máximo) para a cauda (oeste): cabeça = ros_cabeca, cauda ~5%."""
    anel = np.asarray(poly.exterior.coords[:-1])
    idx = np.linspace(0, len(anel) - 1, min(n, len(anel))).astype(int)
    x, y = anel[idx, 0], anel[idx, 1]
    cx = poly.centroid.x
    larg = (x.max() - x.min()) / 2 or 1.0
    u = (x - cx) / larg                       # -1 cauda … 1 cabeça
    ros = ros_cabeca * np.clip(0.05 + 0.95 * ((u + 1) / 2) ** 2, 0, 1)
    fli = fli_cabeca * ros / ros_cabeca
    return Frente.de_listas(x, y, ros, fli, np.full(x.size, ros_cabeca), fli > 3000)


def simula(res=10.0, passos=40, ignicao_poligono=False):
    """Elipse a crescer para este a partir de (0, 0)."""
    g = GrelhaChegada(res, 0.0, 0.0)
    ign = Point(0, 0).buffer(75, quad_segs=8)
    g.marcar_poligono(ign, 0.0, None, inicial=ignicao_poligono)
    g.registar_frente(0.0, None, ign)
    poly = ign
    for k in range(1, passos + 1):
        t = k * 0.1                                   # horas
        a, b = 75 + 30 * k, 75 + 10 * k
        poly = affinity.translate(Point(0, 0).buffer(1, quad_segs=32), 0, 0)
        poly = affinity.scale(poly, a, b, origin=(0, 0))
        poly = affinity.translate(poly, a - 75, 0).union(ign)
        fr = frente_elipse(poly, fli_cabeca=12000, ros_cabeca=40)
        g.atualizar(poly, t, fr, avanco_m=30)
        if k % 10 == 0:
            g.marcar_poligono(poly, t, fr)
            g.registar_frente(t, fr, poly)
    return g, poly


def main() -> int:
    print("Chaves de célula")
    i = np.array([-5, 0, 7, -1_000_000, 999_999])
    j = np.array([3, -2, 0, 999_999, -1_000_000])
    ii, jj = _de_chave(_chave(i, j))
    check("chave ida e volta (incl. ±1 milhão de células)", (ii == i).all() and (jj == j).all())

    print("Cobertura e hora de chegada")
    g, poly = simula()
    ardeu = ~np.isnan(g.t)
    area_celulas = ardeu.sum() * g.res ** 2
    check("área das células ≈ área do polígono (±3%)",
          abs(area_celulas / poly.area - 1) < 0.03, f"{area_celulas:.0f} vs {poly.area:.0f}")
    # A hora de chegada cresce para este (a cabeça vai para x crescente).
    jj, ii = np.nonzero(ardeu)
    cx, _ = g._centros(ii + g.i0, jj + g.j0)
    t = g.t[ardeu]
    longe = cx > 0.8 * cx.max()
    perto = (cx > 100) & (cx < 300)
    check("chega mais tarde longe da ignição", t[longe].mean() > t[perto].mean() + 1.5,
          f"{t[longe].mean():.2f} vs {t[perto].mean():.2f}")
    check("células da ignição pontual: t = 0, com valores da 1.ª frente",
          (g.t[ardeu] == 0).any() and not np.isnan(g.fli[ardeu]).any())

    print("Cabeça, flanco e cauda")
    fli = g.fli[ardeu]
    check("cabeça (este) mais intensa do que a cauda (oeste)",
          fli[cx > 0.8 * cx.max()].mean() > 5 * fli[cx < -40].mean())

    print("Resumo por período")
    per = g.resumo_periodos()
    check("4 períodos (0–1, 1–2, 2–3, 3–4 h)",
          [(p["t0_h"], p["t1_h"]) for p in per] == [(0.0, 1.0), (1.0, 2.0), (2.0, 3.0), (3.0, 4.0)])
    soma = sum(p["celulas_ha"] for p in per)
    check("soma das áreas por período = área ardida", abs(soma - area_celulas / 1e4) < 0.5,
          f"{soma} vs {area_celulas / 1e4:.1f}")
    p = per[-1]
    a = p["extincao"]["alexander"]
    check("áreas por classe somam a área do período",
          abs(sum(a["area_ha"]) - p["celulas_ha"]) < 0.3)
    check("% da frente por classe + parada ≈ 100",
          abs(sum(a["pct"]) + p["frente_parada_pct"] - 100) < 0.5)
    check("cabeça na classe 5 (12 000 kW/m), flancos abaixo",
          a["cabeca"] == 5 and a["flancos"] is not None and a["flancos"] < 5, str(a))
    check("Andrews & Rothermel: cabeça na classe 4",
          p["extincao"]["andrews_rothermel"]["cabeca"] == 4)
    check("aviso de copas contado", p["copas_ha"] > 0)

    print("Frente lenta (vento fraco)")
    from fogos_triage.grelha_chegada import _resumo_frente
    n = 40
    lenta = Frente.de_listas(np.arange(n), np.zeros(n), np.linspace(0.1, 1.0, n),
                             np.linspace(50, 600, n), np.full(n, 20.0), np.zeros(n, bool))
    r = _resumo_frente(lenta)["alexander"]
    check("todos os pontos < 0.2 da ROS potencial: ainda há cabeça e flancos",
          r["cabeca"] == 2 and r["flancos"] == 1, str(r))

    print("Perímetro inicial dado")
    g2, _ = simula(ignicao_poligono=True)
    ini = g2.inicial & ~np.isnan(g2.t)
    check("células iniciais marcadas, sem comportamento",
          ini.sum() > 0 and np.isnan(g2.fli[ini]).all())
    check("ficam fora das estatísticas", abs(sum(p["celulas_ha"] for p in g2.resumo_periodos())
                                             - (~np.isnan(g2.t) & ~g2.inicial).sum() * 1e-2) < 0.5)

    print("GeoJSON")
    fc, res = g.geojson("EPSG:3763")
    check("resolução de cálculo quando cabe", res == g.res and len(fc["features"]) == ardeu.sum())
    props = fc["features"][0]["properties"]
    check("propriedades da célula", {"t_h", "ros_m_min", "fi_kw_m", "flame_m", "classe",
                                     "classe_ar", "copas"} <= set(props), str(props))
    fc2, res2 = g.geojson("EPSG:3763", max_celulas=500)
    check("agrega em blocos acima do tecto", res2 > g.res and len(fc2["features"]) <= 500,
          f"{res2} m, {len(fc2['features'])}")
    area2 = len(fc2["features"]) * res2 ** 2
    check("área agregada ≈ área fina (±15%)", abs(area2 / area_celulas - 1) < 0.15,
          f"{area2:.0f} vs {area_celulas:.0f}")
    lon, lat = fc["features"][0]["geometry"]["coordinates"][0][0]
    check("coordenadas em WGS84 (Portugal)", -10 < lon < -6 and 36 < lat < 43, f"{lon}, {lat}")
    fc3, _ = g2.geojson("EPSG:3763")
    check("célula inicial só com t_h e inicial",
          any(set(f["properties"]) == {"t_h", "inicial"} for f in fc3["features"]))

    print("Informação das classes")
    info = info_extincao()
    check("dois esquemas, 5 e 4 classes", len(info["classes"]["alexander"]) == 5
          and len(info["classes"]["andrews_rothermel"]) == 4)
    check("limiares de Alexander", info["limiares_kw_m"]["alexander"] == [500.0, 2000.0, 4000.0, 10000.0])

    print(f"\n{'='*44}\nRESULTADO: {passou} passados, {falhou} falhados\n{'='*44}")
    return 1 if falhou else 0


if __name__ == "__main__":
    sys.exit(main())
