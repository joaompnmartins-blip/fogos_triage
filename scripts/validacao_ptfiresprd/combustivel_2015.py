"""
Fase 0b — combustível pré-fogo a partir da COS 2015, e diagnóstico.

Para cada fogo de ano Y, grava validacao_out/combustivel_2015/<fogo>.tif
na grelha de 10 m do landscape (EPSG:3763), com as bandas e codificações
do landscape (`FuelModel`, `CanopyCover`, `StandHeigth` e
`CanopyBaseHeigth` em dm, `CanopyBulkDensity` ×100):

- píxel ardido entre Y e 2024 (data/AA_2015_2024) → o landscape 2026 mostra
  o que regenerou depois do fogo; usa-se o combustível reconstruído da
  COS 2015;
- restantes píxeis → landscape 2026 v2 sem alterações.

Combustível reconstruído (VALIDACAO_PTFIRESPRD_PLAN.md):
1. Tabela `Equivalencia_COS2018_ModelosCombustivel.xlsx` (folha
   cos2018_legenda; os códigos de nível 4 são os mesmos da COS 2015).
2. Agricultura que a tabela põe em 231 (culturas temporárias, culturas
   associadas, pastagens melhoradas): 231, exceto regadio. A COS 2015
   não separa sequeiro de regadio; o regadio vem do landscape 2026
   (código 93), que depende de infraestrutura e muda pouco.
3. Refinamento regional de Matos, Pinheiro-bravo e Eucalipto: o modelo
   combustível mais frequente dessa classe COS no landscape 2026, em
   píxeis NÃO ardidos desde 2015, num raio de 15 km do fogo.
4. Copado: mediana regional por classe COS, também em píxeis não ardidos.

Diagnóstico (validacao_out/diagnostico_combustivel_*.csv):
- concordância tabela × landscape, por classe COS, em píxeis não
  ardidos (diz se os dois mapas foram feitos pelo mesmo método);
- nos píxeis ardidos desde Y: que fração era floresta em 2015 e está
  hoje num modelo de mato ou herbáceo.

    python scripts/validacao_ptfiresprd/combustivel_2015.py
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pyogrio
import rasterio
import shapely
from rasterio.features import rasterize
from rasterio.windows import Window, from_bounds

sys.path.insert(0, str(Path(__file__).parent))
from comum import (  # noqa: E402
    AREAS_ARDIDAS, COS2015, CRS_PT, EQUIVALENCIAS, LANDSCAPE, QC_MINIMO, SAIDA, le_l2,
)

log = logging.getLogger("validacao.combustivel")

DESTINO = SAIDA / "combustivel_2015"
MARGEM_FOGO_M = 1_000.0
RAIO_REGIAO_M = 15_000.0
RES_REGIAO_M = 50.0

# Classes COS (nível 4, como inteiro: 5.1.2.1 -> 5121)
MATOS, PINHEIRO_BRAVO, EUCALIPTO = 6111, 5121, 5115
REFINADAS = (MATOS, PINHEIRO_BRAVO, EUCALIPTO)
# Agricultura que a tabela põe em 231: aplica-se a regra do regadio.
AGRICULTURA_231 = (2111, 2311, 2312, 2313, 3111)
REGADIO = 93

BANDAS = {  # nome no landscape → índice (1-based) no landscape 2026 v2
    "fuel": 4, "cover": 5, "height": 6, "cbh": 7, "cbd": 8,
}
NODATA = -32768


def codigo_int(c: str) -> int:
    return int(str(c).replace(".", ""))


def tabela_equivalencias() -> dict[int, int]:
    t = pd.read_excel(EQUIVALENCIAS, sheet_name="cos2018_legenda")
    eq = {codigo_int(c): int(m) for c, m in zip(t["COS18n4_C"], t["Modelo de combustível (Farsite)"])}
    eq[9341] = 98  # Oceano, ausente da tabela
    return eq


def combustivel(m: np.ndarray) -> np.ndarray:
    """Máscara de modelos combustíveis (exclui 0, nodata e NB 91–99)."""
    return (m > 100) & (m < 300)


def familia(m: np.ndarray) -> np.ndarray:
    """21x/22x/23x ou 9 (não combustível) — para a concordância por família."""
    f = np.where(combustivel(m), m // 10, 9)
    return f


def le_landscape(ds, bounds, res=None) -> tuple[dict, rasterio.Affine]:
    win = from_bounds(*bounds, ds.transform).round_offsets().round_lengths()
    tr = rasterio.windows.transform(win, ds.transform)
    shape = None
    if res is not None and res != ds.res[0]:
        f = res / ds.res[0]
        shape = (max(1, int(win.height / f)), max(1, int(win.width / f)))
        tr = tr * rasterio.Affine.scale(win.width / shape[1], win.height / shape[0])
    arr = {k: ds.read(b, window=win, boundless=True, fill_value=NODATA, out_shape=shape,
                      resampling=rasterio.enums.Resampling.nearest)
           for k, b in BANDAS.items()}
    return arr, tr


def rasteriza_cos(bounds, shape, tr) -> np.ndarray:
    cos = pyogrio.read_dataframe(COS2015, bbox=bounds, columns=["COS15n4_C"])
    if cos.empty:
        return np.zeros(shape, dtype=np.int16)
    formas = ((g, codigo_int(c)) for g, c in zip(cos.geometry, cos["COS15n4_C"]) if g is not None)
    return rasterize(formas, out_shape=shape, transform=tr, fill=0, dtype="int16")


def rasteriza_ardido(aa: gpd.GeoDataFrame, ano_min: int, bounds, shape, tr) -> np.ndarray:
    sel = aa[(aa["ano"] >= ano_min) & aa.intersects(shapely.box(*bounds))]
    if sel.empty:
        return np.zeros(shape, dtype=bool)
    return rasterize(((g, 1) for g in sel.geometry), out_shape=shape, transform=tr,
                     fill=0, dtype="uint8").astype(bool)


def le_areas_ardidas() -> gpd.GeoDataFrame:
    partes = []
    for f in sorted(AREAS_ARDIDAS.glob("*.shp")):
        g = gpd.read_file(f)
        partes.append(gpd.GeoDataFrame({"ano": g["Ano"].astype(int)}, geometry=g.geometry, crs=g.crs))
    aa = pd.concat(partes, ignore_index=True).to_crs(CRS_PT)
    aa["geometry"] = shapely.make_valid(aa.geometry.values)
    return aa


def estatisticas_regionais(cos, lc, nao_ardido) -> tuple[dict, dict]:
    """(modelo mais frequente por classe refinada, medianas de copado por classe)."""
    modo, copado = {}, {}
    for classe in np.unique(cos[nao_ardido]):
        sel = nao_ardido & (cos == classe)
        if classe in REFINADAS:
            m = lc["fuel"][sel & combustivel(lc["fuel"])]
            if m.size:
                v, n = np.unique(m, return_counts=True)
                modo[int(classe)] = int(v[np.argmax(n)])
        med = {}
        for k in ("cover", "height", "cbh", "cbd"):
            v = lc[k][sel]
            v = v[v != NODATA]
            med[k] = int(np.median(v)) if v.size else 0
        copado[int(classe)] = med
    return modo, copado


def reconstroi(cos, fuel_2026, eq, modo) -> np.ndarray:
    base = np.vectorize(lambda c: eq.get(int(c), 98), otypes=[np.int16])(cos)
    for classe, m in modo.items():
        base[cos == classe] = m
    agri = np.isin(cos, AGRICULTURA_231)
    base[agri & (fuel_2026 == REGADIO)] = REGADIO
    return base


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    DESTINO.mkdir(parents=True, exist_ok=True)
    eq = tabela_equivalencias()
    aa = le_areas_ardidas()
    log.info("Áreas ardidas 2015–2024: %d polígonos", len(aa))

    l2 = le_l2()
    l2 = l2[(l2["qc"] >= QC_MINIMO) & l2.geometry.notna() & ~l2.geometry.is_empty]

    concord, transicao = [], []
    with rasterio.open(LANDSCAPE) as ds:
        perfil = ds.profile
        for nome, g in l2.groupby("fname"):
            ano = int(g["year"].iloc[0])
            x0, y0, x1, y1 = g.total_bounds
            fogo = (x0 - MARGEM_FOGO_M, y0 - MARGEM_FOGO_M, x1 + MARGEM_FOGO_M, y1 + MARGEM_FOGO_M)
            regiao = (fogo[0] - RAIO_REGIAO_M, fogo[1] - RAIO_REGIAO_M,
                      fogo[2] + RAIO_REGIAO_M, fogo[3] + RAIO_REGIAO_M)

            # --- Estatísticas regionais a 50 m, em píxeis não ardidos desde 2015
            lr, trr = le_landscape(ds, regiao, RES_REGIAO_M)
            shr = lr["fuel"].shape
            cos_r = rasteriza_cos(regiao, shr, trr)
            nao_ardido = ~rasteriza_ardido(aa, 2015, regiao, shr, trr) & (cos_r > 0) & (lr["fuel"] != NODATA)
            modo, copado = estatisticas_regionais(cos_r, lr, nao_ardido)

            tabela_r = np.vectorize(lambda c: eq.get(int(c), 98), otypes=[np.int16])(cos_r)
            for classe in np.unique(cos_r[nao_ardido]):
                sel = nao_ardido & (cos_r == classe)
                concord.append({
                    "fname": nome, "classe": int(classe), "n": int(sel.sum()),
                    "igual_tabela": int((tabela_r[sel] == lr["fuel"][sel]).sum()),
                    "igual_familia": int((familia(tabela_r[sel]) == familia(lr["fuel"][sel])).sum()),
                    "modo_regional": modo.get(int(classe)),
                })

            # --- Fogo a 10 m
            lf, trf = le_landscape(ds, fogo)
            shf = lf["fuel"].shape
            cos_f = rasteriza_cos(fogo, shf, trf)
            refazer = rasteriza_ardido(aa, ano, fogo, shf, trf) & (cos_f > 0)

            novo = reconstroi(cos_f, lf["fuel"], eq, modo)
            out = {k: v.copy() for k, v in lf.items()}
            out["fuel"][refazer] = novo[refazer]
            for classe in np.unique(cos_f[refazer]):
                sel = refazer & (cos_f == classe)
                med = copado.get(int(classe), {"cover": 0, "height": 0, "cbh": 0, "cbd": 0})
                for k in ("cover", "height", "cbh", "cbd"):
                    out[k][sel] = med[k]

            floresta_2015 = refazer & (cos_f // 1000 == 5)
            transicao.append({
                "fname": nome, "ano": ano,
                "px_refeitos": int(refazer.sum()),
                "px_floresta_2015": int(floresta_2015.sum()),
                "floresta_2015_hoje_mato_herb": int((floresta_2015 & (lf["fuel"] // 10 == 23)).sum()),
                "floresta_2015_hoje_nao_comb": int((floresta_2015 & ~combustivel(lf["fuel"])).sum()),
                "px_modelo_mudou": int((refazer & (out["fuel"] != lf["fuel"])).sum()),
            })

            p = perfil | {"driver": "GTiff", "height": shf[0], "width": shf[1], "transform": trf,
                          "count": 5, "compress": "deflate", "tiled": True,
                          "blockxsize": 256, "blockysize": 256}
            p.pop("photometric", None)
            with rasterio.open(DESTINO / f"{nome}.tif", "w", **p) as dst:
                for i, (k, desc) in enumerate([("fuel", "FuelModel"), ("cover", "CanopyCover"),
                                                ("height", "StandHeigth"), ("cbh", "CanopyBaseHeigth"),
                                                ("cbd", "CanopyBulkDensity")], start=1):
                    dst.write(out[k], i)
                    dst.set_band_description(i, desc)
            t = transicao[-1]
            log.info("%-30s %d  refeitos %7d px  floresta2015→mato/herb hoje %5.1f%%  modelo mudou %5.1f%%",
                     nome, ano, t["px_refeitos"],
                     100 * t["floresta_2015_hoje_mato_herb"] / max(1, t["px_floresta_2015"]),
                     100 * t["px_modelo_mudou"] / max(1, t["px_refeitos"]))

    c = pd.DataFrame(concord)
    c.to_csv(SAIDA / "diagnostico_combustivel_concordancia.csv", index=False)
    tr = pd.DataFrame(transicao)
    tr.to_csv(SAIDA / "diagnostico_combustivel_transicao.csv", index=False)

    por_classe = c.groupby("classe")[["n", "igual_tabela", "igual_familia"]].sum()
    por_classe = por_classe[por_classe["n"] > 1000]
    por_classe["%_igual"] = 100 * por_classe["igual_tabela"] / por_classe["n"]
    por_classe["%_familia"] = 100 * por_classe["igual_familia"] / por_classe["n"]
    log.info("\nConcordância tabela × landscape 2026 (píxeis 50 m não ardidos, classes com >1000 px):\n%s",
             por_classe.sort_values("n", ascending=False).round(1).to_string())
    tot = c[["n", "igual_tabela", "igual_familia"]].sum()
    log.info("Global: igual %.1f%%, mesma família %.1f%%",
             100 * tot["igual_tabela"] / tot["n"], 100 * tot["igual_familia"] / tot["n"])
    s = tr[["px_refeitos", "px_floresta_2015", "floresta_2015_hoje_mato_herb", "px_modelo_mudou"]].sum()
    log.info("Nos píxeis refeitos: floresta em 2015 = %.1f%%; dessa, hoje mato/herbáceo = %.1f%%; "
             "modelo alterado em %.1f%% dos píxeis refeitos",
             100 * s["px_floresta_2015"] / s["px_refeitos"],
             100 * s["floresta_2015_hoje_mato_herb"] / s["px_floresta_2015"],
             100 * s["px_modelo_mudou"] / s["px_refeitos"])


# ---------------------------------------------------------------------------
# Fonte de combustível para ros_ponto.py --combustivel cos2015
# ---------------------------------------------------------------------------

_ROS_CAMPOS = {"fuel_model": 1, "canopy_cover": 2, "stand_height": 3,
               "canopy_base_height": 4, "canopy_bulk_density": 5}


def fonte_combustivel_2015():
    """Devolve f(fname, arrays, nodata, transform) que troca as bandas de
    combustível e copado pelas do .tif reconstruído desse fogo, na mesma
    janela (as grelhas estão alinhadas: ambas são a do landscape)."""
    abertos: dict[str, rasterio.DatasetReader] = {}

    def f(fname, arrays, nodata, tr):
        ds = abertos.get(fname)
        if ds is None:
            ds = abertos[fname] = rasterio.open(DESTINO / f"{fname}.tif")
        h, w = arrays["fuel_model"].shape
        col = round((tr.c - ds.transform.c) / ds.transform.a)
        row = round((tr.f - ds.transform.f) / ds.transform.e)
        win = Window(col, row, w, h)
        novos = dict(arrays)
        for campo, banda in _ROS_CAMPOS.items():
            novos[campo] = ds.read(banda, window=win, boundless=True, fill_value=NODATA)
        return novos, nodata

    return f


if __name__ == "__main__":
    main()
