"""
Tiles raster (XYZ) do modelo de combustível — overlay do mapa, não
ligado a nenhuma simulação (dado do terreno, não do tempo). Sem
autenticação (mesmo padrão de qualquer servidor de tiles público — os
basemaps OSM/Satélite/Topo já usados também não pedem API key; o dado
servido, classificação de vegetação, não é sensível como as
ocorrências/triagem).
"""
from __future__ import annotations

import logging
import os
from pathlib import Path

import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Query, Response

from .deps import APIConfig, get_config

log = logging.getLogger(__name__)

router_tiles = APIRouter(prefix="/tiles", tags=["tiles"])

# Zoom mínimo servido. Esteve em 10 enquanto o landscape file nacional
# não teve overviews: sem elas cada tile obrigava a ler a janela inteira
# à resolução nativa (10 m), e a z=8 isso são 139 Mpx = 278 MB e ~11 s
# por tile — um ecrã são ~12 tiles, ~3,3 GB, ou seja OOM. Ler decimado
# também não resolvia, porque sem overviews o GDAL descomprime todos os
# blocos na mesma (medido na altura: 6,9 s → 5,5 s, uns 20%).
#
# O Landscape_PT_2026_v2_cog.tif traz pirâmide (níveis 4-256, nearest), e
# o renderizador passou a pedir leitura decimada (ver max_dim em
# _render_fuel_model_tile), portanto as duas condições estão satisfeitas.
# Medido no ficheiro v2 real, por tile:
#     z=8  → 1,5 s e 18 MB de pico   (era 278 MB)
#     z=10 → 0,13 s                  (era ~0,9 s, e 3,3 s em produção)
#     z=12 → 0,13 s
#     z=14 → 0,06 s
#
# Se algum dia se voltar a um landscape file sem overviews, isto tem de
# subir para 10 outra vez.
MIN_ZOOM = 8
MAX_ZOOM = 16
TILE_SIZE = 256

# Web Mercator — circunferência da Terra em metros (WGS84 esférico,
# convenção EPSG:3857 padrão de qualquer servidor XYZ).
_EARTH_CIRCUMFERENCE_M = 40075016.686
_ORIGIN_SHIFT_M = _EARTH_CIRCUMFERENCE_M / 2.0


def _tile_bounds_3857(z: int, x: int, y: int) -> tuple[float, float, float, float]:
    """Bounds (min_x, min_y, max_x, max_y) de um tile XYZ em EPSG:3857."""
    n = 2 ** z
    tile_size_m = _EARTH_CIRCUMFERENCE_M / n
    min_x = -_ORIGIN_SHIFT_M + x * tile_size_m
    max_x = -_ORIGIN_SHIFT_M + (x + 1) * tile_size_m
    max_y = _ORIGIN_SHIFT_M - y * tile_size_m
    min_y = _ORIGIN_SHIFT_M - (y + 1) * tile_size_m
    return min_x, min_y, max_x, max_y


_TRANSPARENT_TILE_PNG: bytes = b""  # preenchido lazy na primeira chamada


def _transparent_png() -> bytes:
    global _TRANSPARENT_TILE_PNG
    if not _TRANSPARENT_TILE_PNG:
        _TRANSPARENT_TILE_PNG = _encode_rgba_png(np.zeros((TILE_SIZE, TILE_SIZE, 4), dtype=np.uint8))
    return _TRANSPARENT_TILE_PNG


def _encode_rgba_png(rgba: np.ndarray) -> bytes:
    """RGBA (H, W, 4) uint8 -> bytes PNG, via rasterio/GDAL — evita
    acrescentar Pillow como dependência nova só para isto."""
    import rasterio
    from rasterio.io import MemoryFile

    h, w, _ = rgba.shape
    # rasterio quer bandas em (banda, linha, coluna)
    bands = np.moveaxis(rgba, -1, 0)
    with MemoryFile() as memfile:
        with memfile.open(
            driver="PNG", width=w, height=h, count=4, dtype="uint8",
        ) as dst:
            dst.write(bands)
        return memfile.read()


def _cache_version(landscape_file: str | None) -> str:
    """
    Token curto derivado de tudo o que determina o conteúdo de um tile,
    usado no caminho da cache — mudar uma cor em fuel_model_colors.py ou
    trocar o ficheiro landscape muda este token e invalida
    automaticamente todos os tiles já gravados, sem passo manual e sem
    ter de limpar o volume persistente à mão em cada deploy. (Os tiles
    antigos ficam órfãos no disco; são pequenos e podem ser apagados a
    qualquer momento.)

    O nome do ficheiro landscape entra no token porque a paleta sozinha
    não chega: ao passar do Landscape_PT_2026 v1 para o v2 mudaram
    modelos de combustível em parte do país, e com a chave só da paleta
    os tiles antigos continuariam a ser servidos — a mostrar o
    combustível errado, sem nada que o denunciasse. Da primeira vez
    escapou por acaso, porque o LANDSCAPE_DIR também mudou e a cache
    nasceu vazia.
    """
    import hashlib

    from fogos_triage.fuel_model_colors import FUEL_MODEL_RGBA

    payload = repr((sorted(FUEL_MODEL_RGBA.items()), landscape_file)).encode()
    return hashlib.sha1(payload).hexdigest()[:8]


def _cache_path(landscape_dir: str, landscape_file: str | None,
                z: int, x: int, y: int) -> Path:
    return (
        Path(landscape_dir) / "tile_cache" / "fuel-model"
        / _cache_version(landscape_file) / str(z) / str(x) / f"{y}.png"
    )


def _render_fuel_model_tile(config: APIConfig, z: int, x: int, y: int) -> bytes:
    from fogos_triage.fuel_model_colors import FUEL_MODEL_RGBA
    from fogos_triage.landscape import LandscapeRasters, ensure_landscape
    from fogos_triage.landscape import LandscapeReader
    from rasterio.transform import from_bounds as transform_from_bounds
    from rasterio.warp import Resampling, reproject, transform_bounds

    ensure_landscape(
        landscape_dir=config.landscape_dir,
        r2_account_id=config.r2_account_id,
        r2_access_key_id=config.r2_access_key_id,
        r2_secret_access_key=config.r2_secret_access_key,
        r2_bucket=config.r2_bucket,
        r2_prefix=config.r2_prefix,
        filename=config.landscape_file,
    )

    if config.landscape_file:
        rasters_kwargs = {"multiband_path": os.path.join(config.landscape_dir, config.landscape_file)}
    else:
        rasters_kwargs = {"rasters": LandscapeRasters.from_directory(config.landscape_dir)}

    min_x_merc, min_y_merc, max_x_merc, max_y_merc = _tile_bounds_3857(z, x, y)
    dst_transform = transform_from_bounds(min_x_merc, min_y_merc, max_x_merc, max_y_merc, TILE_SIZE, TILE_SIZE)

    with LandscapeReader(**rasters_kwargs) as reader:
        # Bounds do tile, no CRS nativo do landscape file, com margem
        # para cobrir bem os cantos depois da reprojecção.
        src_min_x, src_min_y, src_max_x, src_max_y = transform_bounds(
            "EPSG:3857", reader.crs, min_x_merc, min_y_merc, max_x_merc, max_y_merc,
        )
        margin_x = (src_max_x - src_min_x) * 0.1
        margin_y = (src_max_y - src_min_y) * 0.1

        # max_dim: o destino são 256x256 píxeis, por isso ler a janela à
        # resolução nativa de 10 m é desperdício puro — a zoom baixo são
        # dezenas de milhões de píxeis lidos para produzir 65 mil. Com o
        # limite, o GDAL serve-se das overviews do COG e devolve já quase
        # à escala certa: a z=8 isto passou de ~278 MB e 11s (que rebentava
        # a memória, e obrigou a limitar os tiles a zoom >= 10) para 18 MB
        # e 1.5s.
        #
        # 4x TILE_SIZE e não 2x: medido a z=10, com 2x só 56% dos píxeis
        # coincidem com a leitura nativa e com 4x são 66% (a diferença é
        # escolha de píxel dentro da mesma vizinhança — a distribuição de
        # classes desvia-se 0.5% e o conjunto de classes é o mesmo). 8x
        # aproximaria mais mas custa 6x o tempo, o que não se justifica
        # para uma diferença que não se vê.
        arrays, nodata, window_transform = reader.read_window(
            ["fuel_model"],
            src_min_x - margin_x, src_min_y - margin_y,
            src_max_x + margin_x, src_max_y + margin_y,
            max_dim=4 * TILE_SIZE,
        )
        src_arr = arrays.get("fuel_model")
        if src_arr is None:
            return _transparent_png()

        src_nodata = nodata.get("fuel_model")
        dst_arr = np.full((TILE_SIZE, TILE_SIZE), src_nodata if src_nodata is not None else -32768, dtype=src_arr.dtype)

        reproject(
            source=src_arr,
            destination=dst_arr,
            src_transform=window_transform,
            src_crs=reader.crs,
            src_nodata=src_nodata,
            dst_transform=dst_transform,
            dst_crs="EPSG:3857",
            dst_nodata=src_nodata,
            resampling=Resampling.nearest,  # dado categórico — nunca bilinear/cubic
        )

    # Sem substituição de nodata: cada código é desenhado com a sua cor
    # oficial e tudo o que não esteja no catálogo fica transparente (ver
    # fuel_model_colors.rgba_for). Em particular **não** se mapeia nodata
    # para 98 — no catálogo oficial 98 = "Planos de água" (azul), classe
    # real do território; o fundo do raster nacional é 0 (~44% dos pixels,
    # oceano/Espanha) e o nodata declarado (-32768) nem chega a ocorrer.
    # Mapear qualquer um deles para 98 pintaria meio mapa de azul.
    fuel_nums = dst_arr.astype(np.int32)

    rgba = np.zeros((TILE_SIZE, TILE_SIZE, 4), dtype=np.uint8)
    for num in np.unique(fuel_nums):
        color = FUEL_MODEL_RGBA.get(int(num))
        if color is not None:
            rgba[fuel_nums == num] = color

    return _encode_rgba_png(rgba)


@router_tiles.get(
    "/fuel-model/{z}/{x}/{y}.png",
    summary="Tile raster (PNG) do modelo de combustível — overlay independente de simulação",
)
async def get_fuel_model_tile(z: int, x: int, y: int, config: APIConfig = Depends(get_config)):
    if z < MIN_ZOOM or z > MAX_ZOOM:
        raise HTTPException(status_code=404, detail=f"Zoom fora do intervalo suportado ({MIN_ZOOM}-{MAX_ZOOM})")

    cache_path = _cache_path(config.landscape_dir, config.landscape_file, z, x, y)
    if cache_path.exists():
        return Response(content=cache_path.read_bytes(), media_type="image/png")

    if not Path(config.landscape_dir).exists() and not config.r2_account_id:
        return Response(content=_transparent_png(), media_type="image/png")

    try:
        png_bytes = await _run_in_executor(_render_fuel_model_tile, config, z, x, y)
    except Exception as exc:
        log.warning("Tile fuel-model z=%d x=%d y=%d falhou: %s", z, x, y, exc)
        return Response(content=_transparent_png(), media_type="image/png")

    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_bytes(png_bytes)
    except OSError as exc:
        log.warning("Não consegui gravar tile em cache (%s): %s", cache_path, exc)

    return Response(content=png_bytes, media_type="image/png")


def _fuel_model_at(config: APIConfig, lat: float, lon: float) -> dict:
    from fogos_triage.fuel_models import (
        NON_BURNABLE_FUEL_MODEL_NUM, normalize_fuel_model_num,
    )
    from fogos_triage.landscape import LandscapeRasters, LandscapeReader, ensure_landscape

    ensure_landscape(
        landscape_dir=config.landscape_dir,
        r2_account_id=config.r2_account_id,
        r2_access_key_id=config.r2_access_key_id,
        r2_secret_access_key=config.r2_secret_access_key,
        r2_bucket=config.r2_bucket,
        r2_prefix=config.r2_prefix,
        filename=config.landscape_file,
    )
    if config.landscape_file:
        rasters_kwargs = {"multiband_path": os.path.join(config.landscape_dir, config.landscape_file)}
    else:
        rasters_kwargs = {"rasters": LandscapeRasters.from_directory(config.landscape_dir)}

    with LandscapeReader(**rasters_kwargs) as reader:
        if not reader.contains(lat, lon):
            return {"latitude": lat, "longitude": lon, "inside": False,
                    "fuel_model": None, "burnable": False}
        bruto = reader.sample(lat, lon).fuel_model_num
    num = normalize_fuel_model_num(bruto)
    # 0 = fundo do raster nacional (oceano/Espanha) — fora, na prática.
    return {
        "latitude": lat, "longitude": lon, "inside": bruto != 0,
        "fuel_model": num if bruto != 0 else None,
        "fuel_model_raw": bruto,
        "burnable": bruto != 0 and num != NON_BURNABLE_FUEL_MODEL_NUM,
    }


@router_tiles.get(
    "/fuel-model/point",
    summary="Modelo de combustível num ponto (ex. sob o marcador de ignição da simulação)",
)
async def get_fuel_model_point(
    lat: float = Query(..., ge=-90, le=90),
    lon: float = Query(..., ge=-180, le=180),
    config: APIConfig = Depends(get_config),
):
    if not Path(config.landscape_dir).exists() and not config.r2_account_id:
        raise HTTPException(status_code=501, detail="Sem landscape (DEV_MODE)")
    try:
        info = await _run_in_executor(_fuel_model_at, config, lat, lon)
    except Exception as exc:
        log.warning("Modelo de combustível em %.5f,%.5f falhou: %s", lat, lon, exc)
        raise HTTPException(status_code=503, detail="Landscape indisponível")
    # Sem nome: o catálogo do motor só tem códigos. O frontend tem os nomes
    # da legenda (basemaps.js FUEL_MODELS), indexados pelo código bruto —
    # que distingue urbano (91), regadio (93), água (98) e rocha (99).
    return info


async def _run_in_executor(fn, *args):
    import asyncio
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, lambda: fn(*args))
