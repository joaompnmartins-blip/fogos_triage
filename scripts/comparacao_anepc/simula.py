"""
Simula os incêndios ≥ 1000 ha de 2026 com as três landscapes (ICNF, ANEPC,
ICNF-50 m), do alerta à extinção (tabela AA_2026_1000ha.xlsx).

Configurações do simulador (iguais nas landscapes):
- melhor    rajadas + LFMC borda_chuva + LB Alexander 10 m, sem copas
            (a melhor variante da validação PT-FireSprd)
- producao  vento sustentado + LFMC climatologia + LB Anderson meia-chama,
            sem copas (o que o simulador faz hoje por omissão, sem copas)
A landscape icnf50 só corre com a configuração "melhor".

Ignição pontual no ponto do SGIF (x/y), INIT_RADIUS do simulador.
Meteorologia ERA5 horária (Open-Meteo, cache em validacao_out/cache_era5/).

Gravação por corrida (retoma): validacao_out/anepc/sim_perimetros.parcial.gpkg
e sim_corridas.csv. Para correr em paralelo: --parte k/n (k = 0..n-1); a
meteorologia tem de estar em cache antes (--so-meteo).

    python scripts/comparacao_anepc/simula.py --so-meteo
    python scripts/comparacao_anepc/simula.py --parte 0/4   (… 3/4)
"""
from __future__ import annotations

import argparse
import logging
import math
import sys
import time
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import shape

sys.path.insert(0, str(Path(__file__).parent))
import anepc_comum as C  # noqa: E402
from comum import era5_fogo, le_era5  # noqa: E402  (comum da validação PT-FireSprd)
from perimetros import meteo_horaria  # noqa: E402

from fogos_triage.simulation import run_simulation_sync  # noqa: E402

log = logging.getLogger("anepc.simula")

CONFIGS = {
    "melhor": dict(rajadas=True, lfmc="borda_chuva", modelo_lb="alexander_10m"),
    "producao": dict(rajadas=False, lfmc="climatologia", modelo_lb="anderson_meia_chama"),
}
SNAPSHOTS_H = [1, 3, 6, 12, 24, 48, 72, 96, 120]
RESOLUCAO_PERIMETRO_M = 30.0
LIMITES_FLI = [500, 2000, 4000, 10000, 30000, 100000]

CSV = C.SAIDA / "sim_corridas.csv"
GPKG = C.SAIDA / "sim_perimetros.gpkg"


def corridas(fogos: pd.DataFrame):
    for r in fogos.sort_values("duracao_h").itertuples():
        for land in C.LANDSCAPES:
            for cfg in CONFIGS:
                if land == "icnf50" and cfg != "melhor":
                    continue
                yield r, land, cfg


def nome_meteo(codigo: str) -> str:
    return f"aa2026_{codigo}"


def garante_meteo(fogos: pd.DataFrame) -> None:
    for r in fogos.itertuples():
        era5_fogo(nome_meteo(r.codigo), round(r.lat, 4), round(r.lon, 4),
                  r.alerta.date(), r.extincao.date())
        log.info("meteo %s ok", r.codigo)


def resumo_grelha(grid: dict) -> dict:
    feats = grid.get("features", []) if grid else []
    if not feats:
        return {}
    p = pd.DataFrame([f["properties"] for f in feats])
    p = p[p["fi_kw_m"] > 0]
    if p.empty:
        return {}
    cat = np.searchsorted(LIMITES_FLI, p["fi_kw_m"].values, side="right") + 1
    out = {"grelha_ros_med": p.ros_m_min.median(), "grelha_fli_med": p.fi_kw_m.median(),
           "grelha_chama_med": p.flame_m.median(), "grelha_ros_p90": p.ros_m_min.quantile(.9),
           "grelha_fli_p90": p.fi_kw_m.quantile(.9)}
    for c in range(1, 8):
        out[f"grelha_cat{c}"] = float((cat == c).mean())
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--parte", default="0/1")
    ap.add_argument("--fogo", default=None)
    ap.add_argument("--so-meteo", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("fogos_triage").setLevel(logging.WARNING)

    fogos = C.le_fogos()
    if args.fogo:
        fogos = fogos[fogos.codigo == args.fogo]
    if args.so_meteo:
        garante_meteo(fogos)
        return
    k, n = (int(x) for x in args.parte.split("/"))
    fms = C.fuel_models()
    feitos = set()
    for f in C.SAIDA.glob("sim_corridas*.csv"):
        d = pd.read_csv(f, dtype={"codigo": str})
        feitos |= set(zip(d.codigo, d.landscape, d.config))

    for i, (r, land, cfg) in enumerate(corridas(fogos)):
        if i % n != k or (r.codigo, land, cfg) in feitos:
            continue
        c = CONFIGS[cfg]
        dur = r.duracao_h
        horas = [h for h in SNAPSHOTS_H if h < dur] + [dur]
        wx = meteo_horaria(le_era5(nome_meteo(r.codigo)), r.alerta, int(math.ceil(dur)),
                           c["lfmc"], c["rajadas"])
        inicio = time.time()
        try:
            res = run_simulation_sync(
                r.lat, r.lon, wx, fms, dur,
                multiband_path=str(C.caminho_landscape(land, r.codigo)),
                bbox_km=12.0, resolution_m=100.0,
                distance_resolution_m=RESOLUCAO_PERIMETRO_M,
                snapshot_hours=horas, fogo_copas=False, modelo_lb=c["modelo_lb"],
            )
        except Exception as exc:
            log.warning("%s %s %s: falhou (%s)", r.codigo, land, cfg, exc)
            continue
        seg = time.time() - inicio
        linhas, geoms = [], []
        grelha = resumo_grelha(res.get("pixel_grid"))
        for p in res["perimeters"]:
            g = gpd.GeoSeries([shape(p["geojson"])], crs="EPSG:4326").to_crs(C.CRS_PT).iloc[0]
            linhas.append({"codigo": r.codigo, "landscape": land, "config": cfg, "t_h": p["t_h"],
                           "area_ha": g.area / 1e4, "ros_max": p["ros_max_m_min"],
                           "fli_max": p["fli_max_kw_m"], "chama_max": p["flame_max_m"],
                           "segundos": seg, **grelha})
            geoms.append({"codigo": r.codigo, "landscape": land, "config": cfg, "t_h": p["t_h"],
                          "geometry": g})
        if not linhas:
            log.warning("%s %s %s: sem perímetros", r.codigo, land, cfg)
            continue
        gpd.GeoDataFrame(geoms, crs=C.CRS_PT).to_file(
            GPKG.with_suffix(f".parte{k}.gpkg"), driver="GPKG",
            mode="a" if GPKG.with_suffix(f".parte{k}.gpkg").exists() else "w")
        # um CSV por parte e junção no fim — escrever o mesmo CSV de 4
        # processos ao mesmo tempo partia linhas
        parte_csv = CSV.with_suffix(f".parte{k}.csv")
        pd.DataFrame(linhas).to_csv(parte_csv, mode="a", index=False, header=not parte_csv.exists())
        u = linhas[-1]
        log.info("%s %-10s %-7s %-8s %6.1fh  sim %8.0f ha (obs %6.0f)  %5.0fs",
                 r.codigo, r.concelho[:10], land, cfg, u["t_h"], u["area_ha"], r.area_ha, seg)


if __name__ == "__main__":
    main()
