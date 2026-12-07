"""
Landscape com os modelos de combustível de 2015 (COS 2015), um por fogo
do PT-FireSprd, para simular os fogos de 2015–2021 com a vegetação de
antes do fogo e não com a de hoje.

Ao contrário de `combustivel_2015.py` (que só refazia os píxeis ardidos
depois do fogo e mantinha o resto do landscape atual), aqui o modelo de
combustível vem TODO da COS 2015:

- FuelModel: tabela `Equivalencia_COS2018_ModelosCombustivel.xlsx`
  (folha cos2018_legenda; os códigos de nível 4 são os mesmos da COS
  2015), sem refinamento pelo landscape atual. Agricultura que a tabela
  põe em 231 fica 231, exceto regadio (93), que a COS 2015 não separa e
  vem do landscape de produção (decisão de 2026-11-20). Sem COS (fora de
  Portugal, mar) → 98.
- Copado (TreeCoverDensity, StandHeigth, CanopyBaseHeigth,
  CanopyBulkDensity): a COS 2015 não o tem. Mediana de cada classe COS
  2015 nos píxeis da janela que não arderam desde 2015 (aí a ocupação
  mudou pouco), lida do landscape de produção a 50 m.
- Relevo (Elevation, Slope, Aspect): do landscape de produção — o
  terreno não muda.

Saída: validacao_out/landscape_2015/<fogo>.tif, 8 bandas com os mesmos
nomes e codificações do landscape de produção (lido pelo simulador como
qualquer landscape multibanda). Janela = extensão do fogo + MARGEM_M
(o simulador lê o terreno à volta da frente; fora do raster é não
combustível, por isso a margem tem de cobrir a sobrestimação).

    python scripts/validacao_ptfiresprd/landscape_2015.py [--fogo NOME]
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio
from rasterio.windows import from_bounds

sys.path.insert(0, str(Path(__file__).parent))
from comum import LANDSCAPE, QC_MINIMO, SAIDA, le_l2  # noqa: E402
from combustivel_2015 import (  # noqa: E402
    AGRICULTURA_231, REGADIO, le_areas_ardidas, rasteriza_ardido, rasteriza_cos,
    tabela_equivalencias,
)

log = logging.getLogger("validacao.landscape_2015")

DESTINO = SAIDA.parent / "landscape_2015"
MARGEM_M = 10_000.0
RES_COPADO_M = 50.0
# Bandas do landscape de produção (1-based)
B_FUEL, B_COPADO = 4, (5, 6, 7, 8)


def janela(ds, bounds, res=None):
    win = from_bounds(*bounds, ds.transform).round_offsets().round_lengths()
    tr = rasterio.windows.transform(win, ds.transform)
    shape = (int(win.height), int(win.width))
    if res is not None:
        f = res / ds.res[0]
        shape = (max(1, int(win.height / f)), max(1, int(win.width / f)))
        tr = tr * rasterio.Affine.scale(win.width / shape[1], win.height / shape[0])
    return win, tr, shape


def le(ds, banda, win, shape):
    return ds.read(banda, window=win, boundless=True, fill_value=ds.nodata, out_shape=shape,
                   resampling=rasterio.enums.Resampling.nearest)


def medianas_copado(ds, bounds, aa) -> dict[int, list[int]]:
    """Mediana de cada banda de copado por classe COS 2015, em píxeis não
    ardidos desde 2015 (a 50 m)."""
    win, tr, shape = janela(ds, bounds, RES_COPADO_M)
    cos = rasteriza_cos(bounds, shape, tr)
    ok = (cos > 0) & ~rasteriza_ardido(aa, 2015, bounds, shape, tr)
    bandas = [le(ds, b, win, shape) for b in B_COPADO]
    med = {}
    for classe in np.unique(cos[ok]):
        sel = ok & (cos == classe)
        vals = []
        for arr in bandas:
            v = arr[sel]
            v = v[v != ds.nodata]
            vals.append(int(np.median(v)) if v.size else 0)
        med[int(classe)] = vals
    return med


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fogo", default=None)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    DESTINO.mkdir(parents=True, exist_ok=True)
    eq = tabela_equivalencias()
    aa = le_areas_ardidas()

    l2 = le_l2()
    l2 = l2[(l2["qc"] >= QC_MINIMO) & l2.geometry.notna() & ~l2.geometry.is_empty]
    if args.fogo:
        l2 = l2[l2["fname"] == args.fogo]

    resumo = []
    with rasterio.open(LANDSCAPE) as ds:
        for nome, g in l2.groupby("fname"):
            destino = DESTINO / f"{nome}.tif"
            if destino.exists():
                log.info("%s: já existe", nome)
                continue
            x0, y0, x1, y1 = g.total_bounds
            bounds = (x0 - MARGEM_M, y0 - MARGEM_M, x1 + MARGEM_M, y1 + MARGEM_M)
            win, tr, shape = janela(ds, bounds)

            med = medianas_copado(ds, bounds, aa)
            cos = rasteriza_cos(bounds, shape, tr)
            fuel_atual = le(ds, B_FUEL, win, shape)

            tabela = np.vectorize(lambda c: eq.get(int(c), 98), otypes=[np.int16])
            classes = np.unique(cos)
            lut = {int(c): int(tabela(c)) for c in classes}
            fuel = np.full(shape, 98, dtype=np.int16)
            for c, m in lut.items():
                if c > 0:
                    fuel[cos == c] = m
            regadio = np.isin(cos, AGRICULTURA_231) & (fuel_atual == REGADIO)
            fuel[regadio] = REGADIO
            del fuel_atual

            p = ds.profile | {"driver": "GTiff", "height": shape[0], "width": shape[1],
                              "transform": tr, "compress": "deflate", "tiled": True,
                              "blockxsize": 256, "blockysize": 256, "BIGTIFF": "IF_SAFER"}
            p.pop("photometric", None)
            tmp = destino.with_suffix(".tmp.tif")
            with rasterio.open(tmp, "w", **p) as dst:
                for b in (1, 2, 3):
                    dst.write(le(ds, b, win, shape), b)
                dst.write(fuel, B_FUEL)
                for i, b in enumerate(B_COPADO):
                    arr = np.zeros(shape, dtype=np.int16)
                    for c in classes:
                        if c > 0 and int(c) in med:
                            arr[cos == c] = med[int(c)][i]
                    dst.write(arr, b)
                dst.descriptions = ds.descriptions
            tmp.rename(destino)

            comb = (fuel > 100) & (fuel < 300)
            fam = pd.Series((fuel[comb] // 10).ravel()).value_counts(normalize=True)
            resumo.append({"fname": nome, "px": fuel.size,
                           **{f"fam_{k}": round(100 * v, 1) for k, v in fam.items()}})
            log.info("%-28s %5d×%5d  povoamento %4.1f%%  mato/herb %4.1f%%  não comb %4.1f%%  regadio %4.1f%%",
                     nome, shape[1], shape[0],
                     100 * ((fuel // 10 == 21) | (fuel // 10 == 22)).mean(),
                     100 * (fuel // 10 == 23).mean(), 100 * (~comb).mean(), 100 * regadio.mean())

    if resumo:
        pd.DataFrame(resumo).to_csv(DESTINO / "resumo.csv", index=False)


if __name__ == "__main__":
    main()
