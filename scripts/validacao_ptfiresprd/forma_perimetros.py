"""
Forma dos perímetros da Fase 2: compara variantes do simulador (ficheiros
validacao_out/perimetros_<variante>.{csv,gpkg} de perimetros.py).

Por período de queima, no último instantâneo:
- Sørensen, Sørensen do anel nulo, razão de áreas (do CSV);
- alongamento da área nova, observado e simulado:
    * desvio = |centróide(área nova) − centróide(ignição)| / raio equivalente
    * C/L    = comprimento/largura do retângulo mínimo da área nova
- erro de direção: ângulo entre os vetores ignição→centróide (sim vs obs).

    python scripts/validacao_ptfiresprd/forma_perimetros.py sust sust+alexander_10m ...

Saída: validacao_out/relatorio_forma.txt (+ forma_<variante>.csv)
"""
from __future__ import annotations

import io
import math
import sys
from contextlib import redirect_stdout
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

sys.path.insert(0, str(Path(__file__).parent))
from comum import QC_MINIMO, SAIDA, le_l2  # noqa: E402
from perimetros import periodos  # noqa: E402


def ignicoes() -> dict:
    l2 = le_l2()
    l2 = l2[l2["fname"].isin(set(l2.loc[l2["qc"] >= QC_MINIMO, "fname"]))]
    return {(nome, per): ign.centroid for nome, per, _, ign, _, _ in periodos(l2)}


def c_l(g) -> float:
    if g.is_empty or g.area <= 0:
        return np.nan
    r = shapely.minimum_rotated_rectangle(g)
    xy = np.asarray(r.exterior.coords)
    lados = np.hypot(*np.diff(xy[:3], axis=0).T)
    return lados.max() / max(lados.min(), 1e-6)


def desvio(g, c0):
    if g.is_empty or g.area <= 0:
        return np.nan, np.nan
    c = g.centroid
    dx, dy = c.x - c0.x, c.y - c0.y
    return math.hypot(dx, dy) / math.sqrt(g.area / math.pi), math.degrees(math.atan2(dx, dy))


def forma(variante: str, ign: dict) -> pd.DataFrame:
    df = pd.read_csv(SAIDA / f"perimetros_{variante}.csv")
    ult = df.sort_values("horas").groupby(["fname", "burn_perio"]).tail(1)
    gp = gpd.read_file(SAIDA / f"perimetros_{variante}.gpkg")
    gp["horas"] = gp["horas"].round(3)
    geo = {(r.fname, r.burn_perio, r.tipo): r.geometry
           for r in gp.itertuples() if (r.fname, r.burn_perio) in ign}
    linhas = []
    for r in ult.itertuples():
        c0 = ign.get((r.fname, r.burn_perio))
        sub = gp[(gp.fname == r.fname) & (gp.burn_perio == r.burn_perio) & (gp.horas == round(r.horas, 3))]
        if c0 is None or len(sub) < 2:
            continue
        obs = sub[sub.tipo == "observado"].geometry.iloc[0]
        sim = sub[sub.tipo == "simulado"].geometry.iloc[0]
        do, ao = desvio(obs, c0)
        ds, as_ = desvio(sim, c0)
        erro = abs((as_ - ao + 180) % 360 - 180) if not (np.isnan(ao) or np.isnan(as_)) else np.nan
        linhas.append({"fname": r.fname, "burn_perio": r.burn_perio, "area_obs_ha": r.area_obs_ha,
                       "razao_area": r.razao_area, "sorensen": r.sorensen, "nulo": r.sorensen_nulo,
                       "desvio_obs": do, "desvio_sim": ds, "cl_obs": c_l(obs), "cl_sim": c_l(sim),
                       "erro_dir": erro})
    del geo
    return pd.DataFrame(linhas)


def resumo(nome: str, d: pd.DataFrame) -> None:
    print(f"\n[{nome}] {len(d)} períodos")
    print(f"  Sørensen {d.sorensen.median():.2f} (nulo {d.nulo.median():.2f}); > nulo "
          f"{100 * (d.sorensen > d.nulo).mean():.0f}%; razão de áreas {d.razao_area.median():.2f}, "
          f"dentro ×2 {100 * (np.log(d.razao_area).abs() <= np.log(2)).mean():.0f}%")
    print(f"  Desvio centróide/raio: obs {d.desvio_obs.median():.2f}, sim {d.desvio_sim.median():.2f}; "
          f"C/L retângulo: obs {d.cl_obs.median():.2f}, sim {d.cl_sim.median():.2f}")
    print(f"  Erro de direção mediano {d.erro_dir.median():.0f}°; < 45° {100 * (d.erro_dir < 45).mean():.0f}%")
    b = d[d.erro_dir < 45]
    print(f"  Com direção certa (< 45°, n={len(b)}): Sørensen {b.sorensen.median():.2f} "
          f"(nulo {b.nulo.median():.2f}), > nulo {100 * (b.sorensen > b.nulo).mean():.0f}%, "
          f"razão {b.razao_area.median():.2f}, desvio sim {b.desvio_sim.median():.2f}")
    t = pd.qcut(d.area_obs_ha, 3, labels=["pequenos", "médios", "grandes"])
    print("  Por tercil de área obs: " + "; ".join(
        f"{k} razão {d.razao_area[t == k].median():.2f} S {d.sorensen[t == k].median():.2f}"
        for k in t.cat.categories))


def main() -> None:
    variantes = sys.argv[1:] or ["sust", "rajadas"]
    ign = ignicoes()
    buf = io.StringIO()
    with redirect_stdout(buf):
        for v in variantes:
            if not (SAIDA / f"perimetros_{v}.csv").exists():
                print(f"\n[{v}] sem ficheiro")
                continue
            d = forma(v, ign)
            d.to_csv(SAIDA / f"forma_{v}.csv", index=False)
            resumo(v, d)
    print(buf.getvalue())
    (SAIDA / "relatorio_forma.txt").write_text(buf.getvalue())


if __name__ == "__main__":
    main()
