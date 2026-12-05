"""
Recortes das landscapes ANEPC e ICNF-50 m à volta de cada incêndio.

Para cada incêndio lê a janela do ICNF (8 bandas, 10 m) e grava duas
cópias que só diferem na banda FuelModel:
- <codigo>_anepc.tif   combustível ANEPC (50 m, UTM 29N) reprojetado para a
                       grelha do ICNF por vizinho mais próximo
- <codigo>_icnf50.tif  combustível ICNF agregado a blocos de 5×5 px (moda)

Relevo e copas ficam os do ICNF (decisão do utilizador: copas ICNF tal como
estão, mesmo onde a ANEPC não tem floresta).

    python scripts/comparacao_anepc/landscape.py [--fogo CODIGO]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import rasterio
from rasterio.warp import Resampling, reproject
from rasterio.windows import Window, from_bounds

sys.path.insert(0, str(Path(__file__).parent))
import anepc_comum as C  # noqa: E402

BANDA_COMBUSTIVEL = 4  # 'FuelModel' (descrições da landscape ICNF)


def janela(src, caixa) -> Window:
    w = from_bounds(*caixa, transform=src.transform).round_offsets().round_lengths()
    w = w.intersection(Window(0, 0, src.width, src.height))
    # múltiplo de 5 px, para a agregação a 50 m ficar alinhada
    return Window(w.col_off, w.row_off, (w.width // 5) * 5, (w.height // 5) * 5)


def moda_blocos(a: np.ndarray, k: int = 5, nodata: int = -9999) -> np.ndarray:
    """Moda em blocos k×k, devolvida já à resolução original."""
    h, w = a.shape
    b = a.reshape(h // k, k, w // k, k).transpose(0, 2, 1, 3).reshape(h // k, w // k, k * k)
    vals = np.sort(b, axis=2)
    # comprimento das corridas de valores iguais → moda (empate: o menor código)
    mud = np.concatenate([np.ones(vals.shape[:2] + (1,), bool), vals[:, :, 1:] != vals[:, :, :-1]], axis=2)
    idx = np.cumsum(mud, axis=2) - 1
    melhor = np.zeros(vals.shape[:2], dtype=a.dtype)
    melhor_n = np.zeros(vals.shape[:2], dtype=np.int16)
    for g in range(k * k):
        sel = idx == g
        n = sel.sum(axis=2)
        v = np.where(sel.any(axis=2), np.max(np.where(sel, vals, np.iinfo(a.dtype).min), axis=2), nodata)
        troca = n > melhor_n
        melhor = np.where(troca, v, melhor)
        melhor_n = np.where(troca, n, melhor_n)
    return np.repeat(np.repeat(melhor, k, axis=0), k, axis=1)


def constroi(codigo: str, fogo_xy) -> None:
    C.PASTA_LANDSCAPES.mkdir(parents=True, exist_ok=True)
    destinos = {n: C.caminho_landscape(n, codigo) for n in ("anepc", "icnf50")}
    if all(p.exists() for p in destinos.values()):
        print(f"{codigo}: já existe")
        return
    caixa = C.recorte(codigo, fogo_xy)
    with rasterio.open(C.LANDSCAPE_ICNF) as src:
        w = janela(src, caixa)
        dados = src.read(window=w)
        tr = src.window_transform(w)
        perfil = src.profile.copy()
        desc = src.descriptions
        nodata = src.nodata
    perfil.update(driver="GTiff", width=dados.shape[2], height=dados.shape[1], transform=tr,
                  compress="zstd", tiled=True, blockxsize=512, blockysize=512, BIGTIFF="IF_SAFER")
    for k in ("copy_src_overviews", "layout"):
        perfil.pop(k, None)
    fuel_icnf = dados[BANDA_COMBUSTIVEL - 1]

    # ANEPC → grelha ICNF (vizinho mais próximo)
    fuel_anepc = np.full(fuel_icnf.shape, nodata, dtype=fuel_icnf.dtype)
    with rasterio.open(C.FUELMAP_ANEPC) as a:
        reproject(source=rasterio.band(a, 1), destination=fuel_anepc,
                  src_transform=a.transform, src_crs=a.crs, src_nodata=a.nodata,
                  dst_transform=tr, dst_crs=C.CRS_PT, dst_nodata=nodata,
                  resampling=Resampling.nearest)

    variantes = {"anepc": fuel_anepc, "icnf50": moda_blocos(fuel_icnf, 5, int(nodata))}
    for nome, fuel in variantes.items():
        out = dados.copy()
        out[BANDA_COMBUSTIVEL - 1] = fuel
        with rasterio.open(destinos[nome], "w", **perfil) as dst:
            dst.write(out)
            for i, d in enumerate(desc, start=1):
                if d:
                    dst.set_band_description(i, d)
        mb = destinos[nome].stat().st_size / 1e6
        print(f"{codigo} {nome}: {out.shape[2]}×{out.shape[1]} px, {mb:.0f} MB")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fogo", default=None)
    args = ap.parse_args()
    fogos = C.le_fogos()
    if args.fogo:
        fogos = fogos[fogos.codigo == args.fogo]
    for r in fogos.itertuples():
        constroi(r.codigo, (r.x, r.y))


if __name__ == "__main__":
    main()
