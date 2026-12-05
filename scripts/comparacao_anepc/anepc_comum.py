"""
Comum à comparação de combustíveis ICNF vs ANEPC (COMPARACAO_ANEPC_PLAN.md).

Três landscapes, a mesma grelha de 10 m (EPSG:3763), as mesmas 7 camadas de
relevo e copas do ICNF; só a banda do combustível muda:
- icnf     a landscape de produção (Landscape_COS_2025_cog.tif), nacional
- anepc    combustível ANEPC (fuelmap.tif, 50 m, UTM 29N) reprojetado por
           vizinho mais próximo; copas do ICNF tal como estão (decisão do
           utilizador, 2026-12-02)
- icnf50   combustível ICNF agregado a 50 m (moda) — separa o efeito da
           resolução do efeito da classificação
As duas últimas são recortes à volta de cada incêndio (o disco não comporta
cópias nacionais); fora do recorte o simulador vê nodata = não combustível.
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

import geopandas as gpd
import pandas as pd
import shapely
from pyproj import Transformer

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "scripts" / "validacao_ptfiresprd"))

LANDSCAPE_ICNF = RAIZ / "data" / "landscape_pt" / "Landscape_COS_2025_cog.tif"
FUELMAP_ANEPC = RAIZ / "fuel_models_ANEPC" / "fuelmap.tif"
FUEL_MODELS_CSV = RAIZ / "data" / "fuel_models_pt.csv"
PASTA_AA = RAIZ / "AA2026"
LISTA_AA = PASTA_AA / "AA_2026_1000ha.xlsx"

SAIDA = RAIZ / "validacao_out" / "anepc"
PASTA_LANDSCAPES = SAIDA / "landscapes"
CRS_PT = "EPSG:3763"

# Margem dos recortes à volta do perímetro final. Sem combate nem paragem
# noturna, uma simulação de vários dias pode sair muito para além do que
# ardeu; quem toca a borda do recorte fica marcado na análise.
MARGEM_RECORTE_M = 25_000

LANDSCAPES = ("icnf", "anepc", "icnf50")
CLASSES_FLORESTA = (4, 211, 212, 213, 214, 221, 222, 223, 224, 225, 226, 227)

# NFFL 4 (Anderson 1982, "chaparral, 6 ft"), nas unidades do CSV PT:
# cargas t/ha, SAV 1/m, profundidade cm, humidade de extinção %, calor kJ/kg.
# A ANEPC usa-o em regeneração densa de pinheiro-bravo e em áreas com árvores
# tombadas pela tempestade Kristin (2026).
NFFL4 = {
    "FMNum": 4, "FMCode": "NFFL4", "1H_FL": 11.24, "10H_FL": 9.0, "100H_FL": 4.49,
    "LiveH_FL": 0.0, "LiveW_FL": 11.24, "FMType": "static", "1HSAV": 6562,
    "LiveHSAV": 0, "LiveWSAV": 4921, "Depth": 182.9, "XtMoist": 20, "DHt": 18608, "LHt": 18608,
}

_PTTM06_OFFSET = (200_000.0, 300_000.0)   # x/y do SGIF = PT-TM06 + offset
_para_wgs84 = Transformer.from_crs(CRS_PT, "EPSG:4326", always_xy=True)


def fuel_models():
    """Catálogo PT + NFFL4 (só para esta comparação, não toca no CSV)."""
    from fogos_triage.fuel_models import load_fuel_models_csv
    csv = SAIDA / "fuel_models_pt_nffl4.csv"
    if not csv.exists():
        SAIDA.mkdir(parents=True, exist_ok=True)
        df = pd.read_csv(FUEL_MODELS_CSV)
        df = pd.concat([df, pd.DataFrame([NFFL4])[df.columns]], ignore_index=True)
        df.to_csv(csv, index=False)
    return load_fuel_models_csv(csv)


def _hora(d, h) -> datetime:
    return datetime.combine(pd.Timestamp(d).date(), pd.Timestamp(str(h)).time())


def le_fogos() -> pd.DataFrame:
    """Os 11 incêndios ≥ 1000 ha, com ignição em PT-TM06 e WGS84 e a duração."""
    x = pd.read_excel(LISTA_AA)
    linhas = []
    # As colunas lat/lon do Excel vêm estragadas (convertidas em horas);
    # usa-se o x/y.
    for _, d in x.iterrows():
        ex, ey = float(d["x"]) - _PTTM06_OFFSET[0], float(d["y"]) - _PTTM06_OFFSET[1]
        lon, lat = _para_wgs84.transform(ex, ey)
        alerta = _hora(d["Data Alerta"], d["Hora Alerta"])
        extincao = _hora(d["Data Extincao"], d["Hora Extincao"])
        linhas.append({
            "codigo": str(d["Codigo"]), "concelho": d["Concelho"],
            "alerta": alerta, "extincao": extincao,
            "duracao_h": (extincao - alerta).total_seconds() / 3600,
            "x": ex, "y": ey, "lat": lat, "lon": lon,
            "area_ha": float(d["Área Total"]), "pov_ha": float(d["Área Pov."]),
            "mato_ha": float(d["Área Mato"]), "agric_ha": float(d["Área Agrícola"]),
        })
    return pd.DataFrame(linhas)


def perimetro_final(codigo: str):
    """Perímetro final (KML do ICNF), em EPSG:3763, num só (Multi)Polygon."""
    f = next(PASTA_AA.glob(f"{codigo}*.kml"))
    g = gpd.read_file(f)
    g = g[g.geometry.geom_type.isin(["Polygon", "MultiPolygon"])].to_crs(CRS_PT)
    geoms = [shapely.make_valid(shapely.force_2d(x)) for x in g.geometry.values]
    geoms = [shapely.set_precision(x, 0.01) for x in geoms]
    return shapely.make_valid(shapely.union_all(geoms))


def caminho_landscape(nome: str, codigo: str) -> Path:
    if nome == "icnf":
        return LANDSCAPE_ICNF
    return PASTA_LANDSCAPES / f"{codigo}_{nome}.tif"


def recorte(codigo: str, fogo_xy=None):
    """Caixa (EPSG:3763) do recorte: perímetro final + ignição + margem."""
    g = perimetro_final(codigo)
    if fogo_xy is not None:
        g = g.union(shapely.Point(fogo_xy))
    minx, miny, maxx, maxy = g.bounds
    m = MARGEM_RECORTE_M
    return (minx - m, miny - m, maxx + m, maxy + m)
