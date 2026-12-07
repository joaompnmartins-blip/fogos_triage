"""
Fase 2 — perímetros simulados vs observados, por período de queima.

Para cada período de queima (`burn_perio`) dos fogos com qc >= 3:

- Início T0 = início mais cedo das progressões `p` do período.
- Ignição = o(s) polígono(s) anterior(es) dessas primeiras progressões
  (zona ativa `z`, ou progressões já ardidas): o mesmo grafo de
  prepara_casos.py. Simula-se como frente estabelecida (sem aceleração).
- Observado em t = união das progressões do período terminadas até t.
- Simulado em t = perímetro do simulador (biblioteca, sem passar pela
  API) com instantâneos exatamente nas horas observadas.

Comparação só na ÁREA NOVA: retira-se dos dois lados a ignição, tudo o
que este fogo já tinha ardido antes de T0, e as áreas `a` (ardidas
antes do fogo). É a versão v1 sem máscara (decidido 2026-11-20): o fogo
simulado pode entrar nessas áreas, mas isso não conta contra ele.

Métricas por (período, instante):
- Sørensen  2|A∩B| / (|A|+|B|)
- razão de áreas simulada / observada
- referência nula: anel uniforme à volta da ignição com a mesma área
  nova que a observada (a mesma subtração) — mostra quanto do Sørensen
  vem só de acertar a área.

Combustível: landscape 2026 v2 (a Fase 1 mostrou que o combustível de
2015 não melhora o motor de superfície).

    python scripts/validacao_ptfiresprd/perimetros.py [--rajadas] [--lfmc borda_chuva] [--limite N]

Saída: validacao_out/perimetros_<variante>.csv e .gpkg (simulados e
observados, para o QGIS).
"""
from __future__ import annotations

import argparse
import logging
import sys
import time
from datetime import timedelta
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from shapely.geometry import shape

sys.path.insert(0, str(Path(__file__).parent))
from comum import (  # noqa: E402
    CRS_PT, FUEL_MODELS_CSV, LANDSCAPE, QC_MINIMO, SAIDA, horas_era5, le_era5, le_l2, p180,
)
from ros_ponto import lfmc_herbaceo_borda_chuva  # noqa: E402

from fogos_triage.fuel_models import load_fuel_models_csv  # noqa: E402
from fogos_triage.lfmc_climatologia import lfmc_climatologia  # noqa: E402
from fogos_triage.simulation import MODELOS_LB, run_simulation_sync  # noqa: E402

# Referência dos nomes das saídas: o LB antigo (anderson_meia_chama) não leva
# sufixo. Fixo aqui, e não a omissão do simulador (alexander_10m desde
# 2026-12-07), para os ficheiros de validacao_out/ continuarem a corresponder.
LB_SEM_SUFIXO = "anderson_meia_chama"
LANDSCAPE_2015 = SAIDA.parent / "landscape_2015"
from fogos_triage.triage import gust_weather  # noqa: E402
from fogos_triage.weather import derive_fire_weather  # noqa: E402

log = logging.getLogger("validacao.perimetros")

DURACAO_MAX_H = 24.0
RESOLUCAO_PERIMETRO_M = 20.0


def sorensen(a, b) -> float:
    s = a.area + b.area
    return 2 * a.intersection(b).area / s if s > 0 else np.nan


def dif(a, b):
    """a − b tolerante a geometrias degeneradas do L2 (repete com grelha de 1 cm)."""
    try:
        return a.difference(b)
    except shapely.errors.GEOSException:
        return shapely.make_valid(shapely.set_precision(a, 0.01)).difference(
            shapely.make_valid(shapely.set_precision(b, 0.01)))


def anel_nulo(ignicao, excluir, area_alvo: float):
    """Buffer uniforme da ignição cuja área nova (fora de `excluir`) iguala a observada."""
    if area_alvo <= 0:
        return shapely.Polygon()
    lo, hi = 0.0, 50.0
    while dif(ignicao.buffer(hi), excluir).area < area_alvo and hi < 1e5:
        hi *= 2
    for _ in range(30):
        mid = (lo + hi) / 2
        if dif(ignicao.buffer(mid), excluir).area < area_alvo:
            lo = mid
        else:
            hi = mid
    return dif(ignicao.buffer(hi), excluir)


def periodos(l2: gpd.GeoDataFrame):
    """Gera (fogo, período, T0, ignição, excluir, [(t, observado), …])."""
    validos = l2[l2.geometry.notna() & ~l2.geometry.is_empty]
    nos = validos[validos["t_no"].notna() & (validos["zp_link"] > 0)]
    for (nome, per), g in validos[
        (validos["type"] == "p") & (validos["burn_perio"] > 0) & (validos["zp_link"] > 0)
        & validos["t_ini"].notna() & validos["t_fim"].notna()
    ].groupby(["fname", "burn_perio"]):
        t0 = g["t_ini"].min()
        primeiras = g[g["t_ini"] == t0]
        anteriores = nos[(nos["fname"] == nome) & (nos["t_no"] == t0)
                         & nos["zp_link"].isin(primeiras["zp_link"])]
        anteriores = anteriores[anteriores.geometry.distance(shapely.union_all(primeiras.geometry.values)) < 1.0]
        if anteriores.empty:
            continue
        ignicao = shapely.make_valid(shapely.union_all(anteriores.geometry.values))
        fogo = validos[validos["fname"] == nome]
        antes = fogo[(fogo["t_no"] < t0) | (fogo["type"] == "a")]
        excluir = shapely.make_valid(shapely.union_all([ignicao, *antes.geometry.values]))
        observados = []
        for t in sorted(g["t_fim"].unique()):
            obs = dif(shapely.union_all(g[g["t_fim"] <= t].geometry.values), excluir)
            observados.append((pd.Timestamp(t), obs))
        yield nome, int(per), t0, ignicao, excluir, observados


def meteo_horaria(dados, t0, n_horas, lfmc_modo, rajadas):
    horas = [w for t, w in horas_era5(dados) if t >= t0 - timedelta(minutes=30)][:n_horas + 1]
    p = p180(dados, t0.date())
    live_h, live_w = lfmc_climatologia(t0.timetuple().tm_yday, p)
    if lfmc_modo == "borda_chuva":
        alt = lfmc_herbaceo_borda_chuva(dados, t0.date(), p)
        if alt is not None:
            live_h = alt
    wx = [derive_fire_weather(w, live_h_pct=live_h, live_w_pct=live_w) for w in horas]
    return [gust_weather(w) for w in wx] if rajadas else wx


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rajadas", action="store_true")
    ap.add_argument("--lfmc", default="climatologia", choices=["climatologia", "borda_chuva"])
    ap.add_argument("--limite", type=int, default=None)
    ap.add_argument("--fogo", default=None, help="só este fogo (fname)")
    ap.add_argument("--copas", action="store_true",
                    help="fogo de copas no simulador (crown_fire.py); sem isto, só superfície "
                         "como na Fase 2 v1")
    ap.add_argument("--landscape-2015", action="store_true",
                    help="landscape de cada fogo com os modelos de combustível da COS 2015 "
                         "(validacao_out/landscape_2015/<fogo>.tif, ver landscape_2015.py)")
    ap.add_argument("--lb", default=LB_SEM_SUFIXO, choices=MODELOS_LB,
                    help="modelo do alongamento da elipse (simulation.MODELOS_LB)")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("fogos_triage").setLevel(logging.WARNING)

    l2 = le_l2()
    fogos_qc = set(l2.loc[l2["qc"] >= QC_MINIMO, "fname"])
    l2 = l2[l2["fname"].isin(fogos_qc)]
    if args.fogo:
        l2 = l2[l2["fname"] == args.fogo]
    fuel_models = load_fuel_models_csv(FUEL_MODELS_CSV)

    sufixo = (("rajadas" if args.rajadas else "sust")
              + ("+borda_chuva" if args.lfmc == "borda_chuva" else "")
              + ("+copas" if args.copas else "")
              + ("" if args.lb == LB_SEM_SUFIXO else f"+{args.lb}")
              + ("+cos2015" if args.landscape_2015 else ""))
    # Com o combustível de 2015, as saídas ficam junto aos landscapes de 2015.
    saida = LANDSCAPE_2015 if args.landscape_2015 else SAIDA
    if args.fogo:
        sufixo += f"_{args.fogo}"
    # Gravação por período em ficheiros .parcial: uma corrida interrompida
    # retoma onde parou (os períodos já gravados são saltados).
    csv_parcial = saida / f"perimetros_{sufixo}.parcial.csv"
    gpkg_parcial = saida / f"perimetros_{sufixo}.parcial.gpkg"
    feitos = set()
    if csv_parcial.exists():
        anteriores = pd.read_csv(csv_parcial)
        feitos = set(zip(anteriores["fname"], anteriores["burn_perio"]))
        log.info("A retomar: %d períodos já feitos em %s", len(feitos), csv_parcial.name)

    for k, (nome, per, t0, ignicao, excluir, observados) in enumerate(periodos(l2)):
        if args.limite and k >= args.limite:
            break
        if (nome, per) in feitos:
            continue
        linhas, geoms = [], []
        t_fim = observados[-1][0]
        duracao = min((t_fim - t0).total_seconds() / 3600, DURACAO_MAX_H)
        horas_snap = [(t - t0).total_seconds() / 3600 for t, _ in observados]
        horas_snap = [h for h in horas_snap if h <= duracao]
        if not horas_snap:
            continue
        dados = le_era5(nome)
        wx = meteo_horaria(dados, t0.to_pydatetime(), int(np.ceil(duracao)), args.lfmc, args.rajadas)
        c = gpd.GeoSeries([ignicao.centroid], crs=CRS_PT).to_crs("EPSG:4326").iloc[0]
        inicio = time.time()
        try:
            res = run_simulation_sync(
                c.y, c.x, wx, fuel_models, duracao,
                multiband_path=str(LANDSCAPE_2015 / f"{nome}.tif" if args.landscape_2015 else LANDSCAPE),
                bbox_km=1.0, resolution_m=100.0,
                distance_resolution_m=RESOLUCAO_PERIMETRO_M,
                ignition_polygon=ignicao, frente_estabelecida=True,
                snapshot_hours=horas_snap, fogo_copas=args.copas, modelo_lb=args.lb,
            )
        except Exception as exc:
            log.warning("%s P%d: simulação falhou (%s)", nome, per, exc)
            continue
        seg = time.time() - inicio
        sims = {round(p["t_h"], 3): p for p in res["perimeters"]}
        for (t, obs), h in zip(observados, horas_snap):
            p = sims.get(round(h, 3))
            if p is None:
                continue
            sim = gpd.GeoSeries([shape(p["geojson"])], crs="EPSG:4326").to_crs(CRS_PT).iloc[0]
            try:
                sim_novo = dif(shapely.make_valid(sim), excluir)
                nulo = anel_nulo(ignicao, excluir, obs.area)
            except shapely.errors.GEOSException as exc:
                log.warning("%s P%d %.1fh: geometria degenerada (%s)", nome, per, h, exc)
                continue
            linhas.append({
                "fname": nome, "burn_perio": per, "t0": t0, "t": t, "horas": h,
                "area_obs_ha": obs.area / 1e4, "area_sim_ha": sim_novo.area / 1e4,
                "razao_area": sim_novo.area / obs.area if obs.area > 0 else np.nan,
                "sorensen": sorensen(sim_novo, obs), "sorensen_nulo": sorensen(nulo, obs),
                "ignicao_ha": ignicao.area / 1e4, "segundos": seg,
            })
            geoms += [{"fname": nome, "burn_perio": per, "horas": h, "tipo": "simulado", "geometry": sim_novo},
                      {"fname": nome, "burn_perio": per, "horas": h, "tipo": "observado", "geometry": obs}]
        if linhas:
            pd.DataFrame(linhas).to_csv(csv_parcial, mode="a", index=False,
                                        header=not csv_parcial.exists())
            gpd.GeoDataFrame(geoms, crs=CRS_PT).to_file(
                gpkg_parcial, driver="GPKG", mode="a" if gpkg_parcial.exists() else "w")
        u = linhas[-1] if linhas else None
        if u:
            log.info("%-28s P%-2d %4.1fh  obs %7.1f ha  sim %7.1f ha  S=%.2f (nulo %.2f)  %4.0fs",
                     nome, per, u["horas"], u["area_obs_ha"], u["area_sim_ha"],
                     u["sorensen"], u["sorensen_nulo"], seg)

    if not csv_parcial.exists():
        log.warning("Nenhum período simulado.")
        return
    df = pd.read_csv(csv_parcial)
    df.to_csv(saida / f"perimetros_{sufixo}.csv", index=False)
    gpd.read_file(gpkg_parcial).to_file(saida / f"perimetros_{sufixo}.gpkg", driver="GPKG")
    csv_parcial.unlink()
    gpkg_parcial.unlink()

    ultimo = df.sort_values("horas").groupby(["fname", "burn_perio"]).tail(1)
    log.info("\n%d períodos, %d instantâneos", len(ultimo), len(df))
    log.info("Fim de cada período: Sørensen mediano %.2f (nulo %.2f); razão de área mediana %.2f",
             ultimo["sorensen"].median(), ultimo["sorensen_nulo"].median(), ultimo["razao_area"].median())
    log.info("Todos os instantâneos: Sørensen mediano %.2f (nulo %.2f); simulador > nulo em %.0f%%",
             df["sorensen"].median(), df["sorensen_nulo"].median(),
             100 * (df["sorensen"] > df["sorensen_nulo"]).mean())


if __name__ == "__main__":
    main()
