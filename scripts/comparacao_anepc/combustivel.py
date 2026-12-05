"""
Combustível dentro do perímetro final de cada incêndio, por landscape, contra
a divisão povoamento / mato / agrícola do SGIF (independente dos dois mapas).

Grupos:
- povoamento   211–227 e 4 (NFFL4, regeneração de pinhal / árvores tombadas)
- mato         233–237
- agricola     231, 232 (herbáceas) e 93 (regadio, não combustível no ICNF)
- nao_comb     91, 98, 99, 92–97 exceto 93, e sem dados
Discordância = metade da soma das diferenças absolutas das frações
(0 = mesma composição que o SGIF, 1 = nada em comum).

    python scripts/comparacao_anepc/combustivel.py
Saída: validacao_out/anepc/combustivel_perimetro.csv (+ _classes.csv)
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio
from rasterio.features import geometry_mask
from rasterio.windows import from_bounds

sys.path.insert(0, str(Path(__file__).parent))
import anepc_comum as C  # noqa: E402

GRUPOS = ("povoamento", "mato", "agricola", "nao_comb")


def grupo(codigo: int) -> str:
    if codigo == 4 or 211 <= codigo <= 227:
        return "povoamento"
    if 233 <= codigo <= 237:
        return "mato"
    if codigo in (231, 232, 93):
        return "agricola"
    return "nao_comb"


def classes_no_perimetro(path: Path, geom) -> pd.Series:
    with rasterio.open(path) as src:
        w = from_bounds(*geom.bounds, transform=src.transform).round_offsets().round_lengths()
        a = src.read(4, window=w, boundless=True, fill_value=-9999)
        m = geometry_mask([geom], out_shape=a.shape, transform=src.window_transform(w), invert=True)
        area_px = abs(src.res[0] * src.res[1]) / 1e4
    v, c = np.unique(a[m], return_counts=True)
    return pd.Series(c * area_px, index=v)


def main() -> None:
    fogos = C.le_fogos()
    linhas, classes = [], []
    for r in fogos.itertuples():
        geom = C.perimetro_final(r.codigo)
        sgif = {"povoamento": r.pov_ha, "mato": r.mato_ha, "agricola": r.agric_ha, "nao_comb": 0.0}
        tot_s = sum(sgif.values())
        for land in C.LANDSCAPES:
            s = classes_no_perimetro(C.caminho_landscape(land, r.codigo), geom)
            for cod, ha in s.items():
                classes.append({"codigo": r.codigo, "landscape": land, "classe": int(cod), "ha": ha})
            g = s.groupby([grupo(int(k)) for k in s.index]).sum().reindex(GRUPOS, fill_value=0.0)
            tot = g.sum()
            lin = {"codigo": r.codigo, "concelho": r.concelho, "landscape": land, "area_ha": tot}
            disc = 0.0
            for k in GRUPOS:
                lin[f"{k}_pct"] = 100 * g[k] / tot
                lin[f"sgif_{k}_pct"] = 100 * sgif[k] / tot_s
                disc += abs(g[k] / tot - sgif[k] / tot_s)
            lin["discordancia"] = disc / 2
            lin["nffl4_pct"] = 100 * s.get(4, 0.0) / tot
            linhas.append(lin)
    d = pd.DataFrame(linhas)
    d.to_csv(C.SAIDA / "combustivel_perimetro.csv", index=False)
    pd.DataFrame(classes).to_csv(C.SAIDA / "combustivel_perimetro_classes.csv", index=False)
    pd.set_option("display.width", 250)
    cols = ["concelho", "landscape", "povoamento_pct", "mato_pct", "agricola_pct", "nao_comb_pct",
            "sgif_povoamento_pct", "sgif_mato_pct", "sgif_agricola_pct", "discordancia", "nffl4_pct"]
    print(d[cols].round(1).to_string(index=False))
    print("\nDiscordância mediana com o SGIF por landscape:")
    print(d.groupby("landscape")["discordancia"].agg(["median", "mean"]).round(3))


if __name__ == "__main__":
    main()
