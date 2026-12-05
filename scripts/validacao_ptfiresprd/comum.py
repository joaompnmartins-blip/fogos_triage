"""
Peças partilhadas pela validação contra o PT-FireSprd.

Ver VALIDACAO_PTFIRESPRD_PLAN.md na raiz do repositório.

Só depende de `src/fogos_triage` (a regra de dependências do projeto) e
de bibliotecas geoespaciais. Nada aqui é importado pela aplicação.
"""
from __future__ import annotations

import json
import logging
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pyogrio
import shapely

log = logging.getLogger("validacao")

RAIZ = Path(__file__).resolve().parents[2]
DATASET = RAIZ / "PT-FireSprd_v0.08"
L2_SHP = DATASET / "L2_FireBehavior" / "PT-FireSprd_L2_FireBehavior.shp"
# Landscape de produção (Railway alto_minho/portugal). Decisão de
# 2026-12-04: todas as validações usam o mesmo landscape que a aplicação.
# Os resultados com o Landscape_PT_2026_v2_cog.tif ficaram em validacao_out/.
LANDSCAPE = RAIZ / "data" / "landscape_pt" / "Landscape_COS_2025_cog.tif"
FUEL_MODELS_CSV = RAIZ / "data" / "fuel_models_pt.csv"
COS2015 = RAIZ / "data" / "COS2015v2-S1.gpkg"
EQUIVALENCIAS = RAIZ / "data" / "Equivalencia_COS2018_ModelosCombustivel.xlsx"
AREAS_ARDIDAS = RAIZ / "data" / "AA_2015_2024"

# Entradas partilhadas (casos e meteo ERA5) ficam na raiz das saídas; os
# resultados de cada landscape numa pasta própria.
SAIDA_BASE = RAIZ / "validacao_out"
SAIDA = SAIDA_BASE / "cos2025"
CASOS = SAIDA_BASE / "casos.gpkg"
CACHE_METEO = SAIDA_BASE / "cache_era5"
SAIDA.mkdir(parents=True, exist_ok=True)

# CRS do landscape, da COS e das áreas ardidas. O PT-FireSprd vem em
# UTM 29N (EPSG:32629) e é reprojetado para este à entrada.
CRS_PT = "EPSG:3763"

QC_MINIMO = 3

ARQUIVO_URL = "https://archive-api.open-meteo.com/v1/archive"
VARIAVEIS_HORARIAS = [
    "temperature_2m", "relative_humidity_2m", "wind_speed_10m",
    "wind_gusts_10m", "wind_direction_10m", "precipitation", "cloud_cover",
]


# ---------------------------------------------------------------------------
# Leitura do L2
# ---------------------------------------------------------------------------

def le_l2() -> gpd.GeoDataFrame:
    """L2 completo, com geometrias corrigidas e reprojetado para EPSG:3763.

    O shapefile tem anéis com 2 pontos (fids 665, 688, …) que fazem o
    `gpd.read_file` rebentar. Lê-se o WKB em bruto e deixa-se o shapely
    corrigir (`on_invalid="fix"`) antes do `make_valid`.
    """
    meta, _, wkb, campos = pyogrio.raw.read(L2_SHP)
    df = pd.DataFrame({nome: valores for nome, valores in zip(meta["fields"], campos)})
    geom = shapely.make_valid(shapely.from_wkb(wkb, on_invalid="fix"))
    gdf = gpd.GeoDataFrame(df, geometry=geom, crs=meta["crs"]).to_crs(CRS_PT)
    gdf["t_ini"] = pd.to_datetime(gdf["sdate"], errors="coerce", format="%Y-%m-%d %H:%M")
    gdf["t_fim"] = pd.to_datetime(gdf["edate"], errors="coerce", format="%Y-%m-%d %H:%M")
    # Hora de cada nó do grafo: um `p` ardeu até ao seu fim, um `z`
    # (ignição / zona ativa) existe a partir do seu início.
    gdf["t_no"] = gdf["t_fim"].where(gdf["type"] == "p", gdf["t_ini"])
    return gdf


# ---------------------------------------------------------------------------
# Meteorologia ERA5 (arquivo Open-Meteo) com cache em disco
# ---------------------------------------------------------------------------

def _pede(params: dict, tentativas: int = 6) -> dict:
    import httpx
    espera = 5.0
    for tentativa in range(1, tentativas + 1):
        resp = httpx.get(ARQUIVO_URL, params=params, timeout=60.0)
        if resp.status_code == 429 and tentativa < tentativas:
            log.info("Arquivo Open-Meteo: 429, a esperar %.0f s", espera)
            time.sleep(espera)
            espera *= 2
            continue
        resp.raise_for_status()
        return resp.json()
    raise RuntimeError("inalcançável")


def era5_fogo(nome: str, lat: float, lon: float, inicio: date, fim: date) -> dict:
    """Série horária ERA5 de um fogo (um ponto, todos os dias do fogo) e
    precipitação diária dos 181 dias anteriores ao início, para o P180.

    Cache em `validacao_out/cache_era5/<nome>.json`: o arquivo devolve
    429 depois de poucos pedidos seguidos, e os dados não mudam.
    """
    CACHE_METEO.mkdir(parents=True, exist_ok=True)
    ficheiro = CACHE_METEO / f"{nome}.json"
    if ficheiro.exists():
        return json.loads(ficheiro.read_text())

    horario = _pede({
        "latitude": lat, "longitude": lon,
        "hourly": ",".join(VARIAVEIS_HORARIAS),
        "start_date": (inicio - timedelta(days=1)).isoformat(),
        "end_date": (fim + timedelta(days=1)).isoformat(),
        "timezone": "Europe/Lisbon", "wind_speed_unit": "ms",
    })
    time.sleep(1.0)
    chuva = _pede({
        "latitude": lat, "longitude": lon,
        "daily": "precipitation_sum",
        "start_date": (inicio - timedelta(days=181)).isoformat(),
        "end_date": fim.isoformat(),
        "timezone": "Europe/Lisbon",
    })
    time.sleep(1.0)
    dados = {"lat": lat, "lon": lon, "horario": horario, "chuva": chuva}
    ficheiro.write_text(json.dumps(dados))
    return dados


def le_era5(nome: str) -> dict:
    """Lê a cache de um fogo (gerada por descarrega_meteo.py)."""
    ficheiro = CACHE_METEO / f"{nome}.json"
    if not ficheiro.exists():
        raise FileNotFoundError(f"{ficheiro} — correr descarrega_meteo.py primeiro")
    return json.loads(ficheiro.read_text())


def p180(dados: dict, dia: date) -> float:
    """Precipitação acumulada (mm) nos 180 dias anteriores a `dia`,
    inclusive — a mesma janela que `weather.fetch_precipitation_sum`."""
    d = dados["chuva"]["daily"]
    inicio = dia - timedelta(days=180)
    return float(sum(
        v for t, v in zip(d["time"], d["precipitation_sum"])
        if v is not None and inicio <= date.fromisoformat(t) <= dia
    ))


def horas_era5(dados: dict):
    """Lista de (datetime, WeatherConditions) de toda a série em cache."""
    from fogos_triage.weather import _parse_open_meteo_hourly
    serie = _parse_open_meteo_hourly(dados["horario"], datetime.min, 10**6)
    return [(w.timestamp, w) for w in serie]


def angulo_diff(a: np.ndarray | float, b: np.ndarray | float):
    """Diferença angular absoluta em graus, 0–180."""
    return np.abs((np.asarray(a) - np.asarray(b) + 180.0) % 360.0 - 180.0)
