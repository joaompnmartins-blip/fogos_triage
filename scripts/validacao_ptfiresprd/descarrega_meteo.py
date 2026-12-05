"""
Fase 0d — descarrega e guarda em cache a meteorologia ERA5 de cada fogo.

Um ponto por fogo (centróide dos eixos de propagação) e todos os dias do
fogo, mais a precipitação diária dos 181 dias anteriores (P180 para a
humidade viva). O ERA5 tem malha de ~9–31 km, portanto um ponto por fogo
não perde resolução real.

Idempotente: o que já está em validacao_out/cache_era5/ não é pedido
outra vez.

    python scripts/validacao_ptfiresprd/descarrega_meteo.py
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

import geopandas as gpd

sys.path.insert(0, str(Path(__file__).parent))
from comum import SAIDA, era5_fogo  # noqa: E402

log = logging.getLogger("validacao.meteo")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    casos = gpd.read_file(SAIDA / "casos.gpkg", layer="eixos")
    for nome, g in casos.groupby("fname"):
        c = g.to_crs("EPSG:4326").geometry.union_all().centroid
        inicio = g["t_ini"].min().date()
        fim = g["t_fim"].max().date()
        era5_fogo(nome, round(c.y, 4), round(c.x, 4), inicio, fim)
        log.info("%-32s %.4f,%.4f  %s → %s", nome, c.y, c.x, inicio, fim)


if __name__ == "__main__":
    main()
