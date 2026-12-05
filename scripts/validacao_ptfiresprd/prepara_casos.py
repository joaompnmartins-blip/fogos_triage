"""
Fase 0a — casos de validação a partir do L2 do PT-FireSprd.

Para cada polígono de progressão (`type == 'p'`) com ROS válido e
`qc >= 3`, reconstrói o eixo de propagação da cabeça tal como Benali et
al. (2023, §2.4) o definem: entre o polígono anterior N_i e este N_j, a
maior das distâncias mínimas de cada vértice de N_j a N_i. O vértice de
chegada é esse vértice de N_j; o de partida, o ponto de N_i mais perto.

O polígono anterior não vem no L2 — reconstrói-se pelo grafo do paper:
mesmo fogo, mesmo `zp_link`, contíguo, e cuja hora (fim de um `p`,
início de um `z`) é igual à hora de início deste.

O eixo reconstruído é verificado contra o `ros_p` e o `spdir_p`
publicados. A distância do paper é medida sobre um DEM a 50 m e a nossa
é plana, por isso a nossa sai ligeiramente menor em terreno inclinado.

Saída: validacao_out/casos.gpkg (camada `eixos`, uma linha por caso) e
um resumo no ecrã.

    python scripts/validacao_ptfiresprd/prepara_casos.py
"""
from __future__ import annotations

import logging
import math
import sys

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from shapely.geometry import LineString, Point
from shapely.ops import nearest_points

sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent))
from comum import QC_MINIMO, SAIDA, angulo_diff, le_l2  # noqa: E402

log = logging.getLogger("validacao.casos")


def _vertices(geom) -> np.ndarray:
    """Todos os vértices dos anéis exteriores de um (Multi)Polygon."""
    polys = getattr(geom, "geoms", [geom])
    pts = [np.asarray(p.exterior.coords) for p in polys if p.geom_type == "Polygon"]
    return np.vstack(pts) if pts else np.empty((0, 2))


def eixo(anterior, atual) -> tuple[Point, Point, float] | None:
    """(partida, chegada, distância plana em m) da cabeça entre dois polígonos."""
    verts = _vertices(atual)
    if len(verts) == 0:
        return None
    dist = shapely.distance(shapely.points(verts), anterior)
    k = int(np.argmax(dist))
    if dist[k] <= 0:
        return None
    chegada = Point(verts[k])
    partida = nearest_points(anterior, chegada)[0]
    return partida, chegada, float(dist[k])


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    l2 = le_l2()
    nos = l2[l2["t_no"].notna() & (l2["zp_link"] > 0)]

    alvo = l2[
        (l2["type"] == "p") & (l2["ros_p"] > 0) & (l2["qc"] >= QC_MINIMO)
        & l2["t_ini"].notna() & l2["t_fim"].notna() & (l2["zp_link"] > 0)
    ]
    log.info("Polígonos alvo: %d em %d fogos", len(alvo), alvo["fname"].nunique())

    linhas, falhas = [], {"geometria_vazia": 0, "sem_anterior": 0, "eixo_nulo": 0}
    nos = nos[nos.geometry.notna() & ~nos.geometry.is_empty]
    for _, p in alvo.iterrows():
        if p.geometry is None or p.geometry.is_empty:
            falhas["geometria_vazia"] += 1
            continue
        cand = nos[
            (nos["fname"] == p["fname"]) & (nos["zp_link"] == p["zp_link"])
            & (nos["t_no"] == p["t_ini"]) & (nos["id"] != p["id"])
        ]
        cand = cand[cand.geometry.distance(p.geometry) < 1.0]
        if cand.empty:
            falhas["sem_anterior"] += 1
            continue
        anterior = shapely.union_all(cand.geometry.values)
        r = eixo(anterior, p.geometry)
        if r is None:
            falhas["eixo_nulo"] += 1
            continue
        partida, chegada, dist_m = r
        dx, dy = chegada.x - partida.x, chegada.y - partida.y
        linhas.append({
            "fname": p["fname"], "id": int(p["id"]), "year": int(p["year"]),
            "qc": int(p["qc"]), "burn_perio": int(p["burn_perio"]),
            "zp_link": int(p["zp_link"]),
            "t_ini": p["t_ini"], "t_fim": p["t_fim"],
            "duracao_h": float(p["duration_p"]),
            "ros_obs_m_min": float(p["ros_p"]) / 60.0,
            "spdir_obs": float(p["spdir_p"]),
            "n_anteriores": len(cand),
            "anterior_tipo": "".join(sorted(set(cand["type"]))),
            "dist_m": dist_m,
            "ros_eixo_m_min": dist_m / (float(p["duration_p"]) * 60.0),
            "dir_eixo": math.degrees(math.atan2(dx, dy)) % 360.0,
            "geometry": LineString([partida, chegada]),
        })

    casos = gpd.GeoDataFrame(linhas, crs=l2.crs)
    casos["razao_ros"] = casos["ros_eixo_m_min"] / casos["ros_obs_m_min"]
    casos["erro_dir"] = angulo_diff(casos["dir_eixo"], casos["spdir_obs"])

    SAIDA.mkdir(exist_ok=True)
    casos.to_file(SAIDA / "casos.gpkg", layer="eixos", driver="GPKG")

    log.info("Casos com eixo: %d (%d fogos). Falhas: %s",
             len(casos), casos["fname"].nunique(), falhas)
    log.info("Verificação contra o publicado:")
    log.info("  razão ROS (nosso/paper): mediana %.3f, P10 %.3f, P90 %.3f",
             *casos["razao_ros"].quantile([0.5, 0.1, 0.9]))
    log.info("  dentro de ±5%%: %.0f%%  |  erro de direção: mediana %.1f°, P90 %.1f°",
             100 * ((casos["razao_ros"] - 1).abs() <= 0.05).mean(),
             *casos["erro_dir"].quantile([0.5, 0.9]))


if __name__ == "__main__":
    main()
