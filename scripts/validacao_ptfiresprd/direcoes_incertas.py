"""
S3 (PORTUGAL_PLAN.md): direção do vento incerta com vento fraco.

Com vento sustentado < 3 m/s, a direção ERA5 fica a 73° (mediana) da
direção observada de propagação e só 32% dos casos caem a ±45°
(direcao_vento.csv; ao acaso seriam 25%). O simulador desenha uma cabeça
para um lado que falha na maioria das vezes.

Teste de um conjunto de direções: nas horas com vento sustentado < 3 m/s,
a direção do vento roda 0, 45, …, 315°; as horas com vento ≥ 3 m/s ficam
como estão. Por período (só os de vento médio < 3 m/s), no fim do
período, contra a área nova observada:

- `s_central`: Sørensen da simulação única (rotação 0, a de hoje);
- `s_p50`: da área ardida em ≥ 50% dos membros (mapa de probabilidade);
- `s_uniao`, `recall_uniao`: da união (envelope do que pode arder);
- `s_melhor`: do melhor membro (limite superior, oráculo);
- `s_nulo`: do anel uniforme com a área observada (oráculo de área).

Mesma configuração da validação de perímetros: COS 2025, rajadas,
borda_chuva, LB alexander_10m, 100 m / 20 m.

    python scripts/validacao_ptfiresprd/direcoes_incertas.py [--processos 3] [--limite N]
"""
from __future__ import annotations

import argparse
import dataclasses
import logging
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from shapely.geometry import shape

sys.path.insert(0, str(Path(__file__).parent))
from comum import CRS_PT, FUEL_MODELS_CSV, LANDSCAPE, QC_MINIMO, SAIDA, le_era5, le_l2  # noqa: E402
from perimetros import (  # noqa: E402
    DURACAO_MAX_H, RESOLUCAO_PERIMETRO_M, anel_nulo, dif, meteo_horaria, periodos, sorensen,
)

from fogos_triage.fuel_models import load_fuel_models_csv  # noqa: E402
from fogos_triage.simulation import run_simulation_sync  # noqa: E402

log = logging.getLogger("validacao.direcoes")

LIMIAR_VENTO_MS = 3.0
ROTACOES = tuple(range(0, 360, 45))
CSV = SAIDA / "direcoes_incertas.csv"
_FUEL = None


def _tarefa(args):
    """Um período: os 8 membros e as métricas no fim do período."""
    global _FUEL
    if _FUEL is None:
        _FUEL = load_fuel_models_csv(FUEL_MODELS_CSV)
    nome, per, t0, ignicao, excluir, t_fim, obs, duracao, wx, fracos, vento_medio = args
    c = gpd.GeoSeries([ignicao.centroid], crs=CRS_PT).to_crs("EPSG:4326").iloc[0]
    inicio = time.time()
    membros = {}
    for rot in ROTACOES:
        wx_r = [dataclasses.replace(w, wind_direction_deg=(w.wind_direction_deg + rot) % 360)
                if fraco else w for w, fraco in zip(wx, fracos)]
        try:
            res = run_simulation_sync(
                c.y, c.x, wx_r, _FUEL, duracao,
                multiband_path=str(LANDSCAPE), bbox_km=1.0, resolution_m=100.0,
                distance_resolution_m=RESOLUCAO_PERIMETRO_M,
                ignition_polygon=ignicao, frente_estabelecida=True,
                snapshot_hours=[duracao], fogo_copas=False, modelo_lb="alexander_10m",
            )
        except Exception as exc:  # noqa: BLE001
            return {"fname": nome, "burn_perio": per, "erro": str(exc)}
        sim = gpd.GeoSeries([shape(res["perimeters"][-1]["geojson"])], crs="EPSG:4326").to_crs(CRS_PT).iloc[0]
        membros[rot] = dif(shapely.make_valid(sim), excluir)

    # Contagem de membros por ponto: sobreposição exata dos polígonos.
    partes = list(membros.values())
    uniao = shapely.union_all(partes)
    # Região com ≥ 4 de 8 membros: união das interseções de 4 a 4 seria
    # combinatória; usa-se uma grelha de 20 m dentro da união.
    x0, y0, x1, y1 = uniao.bounds
    xs = np.arange(x0 + 10, x1, 20.0)
    ys = np.arange(y0 + 10, y1, 20.0)
    xx, yy = np.meshgrid(xs, ys)
    conta = np.zeros(xx.size, int)
    for p in partes:
        shapely.prepare(p)
        conta += shapely.contains_xy(p, xx.ravel(), yy.ravel())
    sel = conta >= len(partes) / 2
    p50 = shapely.union_all(shapely.box(xx.ravel()[sel] - 10, yy.ravel()[sel] - 10,
                                        xx.ravel()[sel] + 10, yy.ravel()[sel] + 10)) if sel.any() else shapely.Polygon()
    nulo = anel_nulo(ignicao, excluir, obs.area)
    s_membros = {rot: sorensen(m, obs) for rot, m in membros.items()}
    inter_u = uniao.intersection(obs).area
    return {
        "fname": nome, "burn_perio": per, "t0": t0, "horas": duracao, "vento_medio_ms": vento_medio,
        "horas_fracas_pct": 100 * float(np.mean(fracos)), "area_obs_ha": obs.area / 1e4,
        "area_central_ha": membros[0].area / 1e4, "area_p50_ha": p50.area / 1e4, "area_uniao_ha": uniao.area / 1e4,
        "s_central": s_membros[0], "s_p50": sorensen(p50, obs), "s_uniao": sorensen(uniao, obs),
        "recall_uniao": inter_u / obs.area if obs.area else np.nan,
        "recall_central": membros[0].intersection(obs).area / obs.area if obs.area else np.nan,
        "s_melhor": max(s_membros.values()), "rot_melhor": max(s_membros, key=s_membros.get),
        "s_nulo": sorensen(nulo, obs), "segundos": time.time() - inicio,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--processos", type=int, default=3)
    ap.add_argument("--limite", type=int, default=None)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("fogos_triage").setLevel(logging.WARNING)

    l2 = le_l2()
    l2 = l2[l2["fname"].isin(set(l2.loc[l2["qc"] >= QC_MINIMO, "fname"]))]
    feitos = set()
    if CSV.exists():
        feitos = set(zip(*pd.read_csv(CSV)[["fname", "burn_perio"]].values.T))

    tarefas = []
    for nome, per, t0, ignicao, excluir, observados in periodos(l2):
        if (nome, per) in feitos:
            continue
        t_fim, obs = observados[-1]
        duracao = min((t_fim - t0).total_seconds() / 3600, DURACAO_MAX_H)
        if duracao <= 0 or obs.area <= 0:
            continue
        dados = le_era5(nome)
        n = int(np.ceil(duracao))
        sust = meteo_horaria(dados, t0.to_pydatetime(), n, "borda_chuva", False)
        wx = meteo_horaria(dados, t0.to_pydatetime(), n, "borda_chuva", True)
        vento = np.array([w.wind_speed_10m_ms for w in sust[:n]])
        if vento.mean() >= LIMIAR_VENTO_MS:
            continue
        fracos = [w.wind_speed_10m_ms < LIMIAR_VENTO_MS for w in sust]
        tarefas.append((nome, per, t0, ignicao, excluir, t_fim, obs, duracao, wx, fracos, float(vento.mean())))
        if args.limite and len(tarefas) >= args.limite:
            break
    log.info("%d períodos com vento médio < %.0f m/s por simular (%d já feitos)",
             len(tarefas), LIMIAR_VENTO_MS, len(feitos))

    with ProcessPoolExecutor(args.processos) as ex:
        for k, linha in enumerate(ex.map(_tarefa, tarefas), 1):
            if "erro" in linha:
                log.warning("%s P%s: falhou (%s)", linha["fname"], linha["burn_perio"], linha["erro"])
                continue
            pd.DataFrame([linha]).to_csv(CSV, mode="a", index=False, header=not CSV.exists())
            log.info("%3d/%d %-28s P%-2d vento %.1f  S central %.2f  p50 %.2f  união %.2f (recall %.2f)  "
                     "melhor %.2f  nulo %.2f  %.0fs", k, len(tarefas), linha["fname"], linha["burn_perio"],
                     linha["vento_medio_ms"], linha["s_central"], linha["s_p50"], linha["s_uniao"],
                     linha["recall_uniao"], linha["s_melhor"], linha["s_nulo"], linha["segundos"])

    if CSV.exists():
        d = pd.read_csv(CSV)
        log.info("\n%d períodos. Medianas: S central %.2f | p50 %.2f | união %.2f | melhor %.2f | nulo %.2f",
                 len(d), d.s_central.median(), d.s_p50.median(), d.s_uniao.median(),
                 d.s_melhor.median(), d.s_nulo.median())
        log.info("p50 > central em %.0f%%; p50 > nulo em %.0f%%; central > nulo em %.0f%%; "
                 "recall: central %.2f, união %.2f",
                 100 * (d.s_p50 > d.s_central).mean(), 100 * (d.s_p50 > d.s_nulo).mean(),
                 100 * (d.s_central > d.s_nulo).mean(), d.recall_central.median(), d.recall_uniao.median())


if __name__ == "__main__":
    main()
