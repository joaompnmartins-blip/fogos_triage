"""
Análise das simulações ICNF vs ANEPC vs ICNF-50 m (simula.py).

Por incêndio × landscape × configuração:
- no fim (hora da extinção): área simulada / observada, precisão (fração da
  área simulada dentro do perímetro final), recall (fração do perímetro final
  coberta), Sørensen com o perímetro final
- às 24 h (ou na extinção, se antes): precisão e recall
- erro de direção: ignição → centróide da área simulada vs observada
- toca_borda: a simulação chegou à borda do recorte das landscapes
  ANEPC/ICNF-50 (aí o combustível acaba e a comparação deixa de ser justa)
Entre landscapes (mesma configuração e hora): razão de áreas e Sørensen.

    python scripts/comparacao_anepc/analisa.py [--mapas]
Saídas: validacao_out/anepc/metricas.csv, entre_landscapes.csv,
        relatorio.txt, mapas/<codigo>.png
"""
from __future__ import annotations

import argparse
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
import anepc_comum as C  # noqa: E402


def carrega():
    csvs = sorted(C.SAIDA.glob("sim_corridas.parte*.csv"))
    d = pd.concat([pd.read_csv(f, dtype={"codigo": str}) for f in csvs], ignore_index=True)
    d["t_h"] = d["t_h"].round(2)
    d = d.drop_duplicates(["codigo", "landscape", "config", "t_h"])
    g = pd.concat([gpd.read_file(f) for f in sorted(C.SAIDA.glob("sim_perimetros.parte*.gpkg"))],
                  ignore_index=True)
    g["t_h"] = g["t_h"].round(2)
    g = g.drop_duplicates(["codigo", "landscape", "config", "t_h"])
    g = gpd.GeoDataFrame(g, crs=C.CRS_PT)
    return d, g


def sorensen(a, b):
    s = a.area + b.area
    return 2 * a.intersection(b).area / s if s > 0 else np.nan


def angulo(p0, a, b):
    if a.is_empty or b.is_empty:
        return np.nan
    ca, cb = a.centroid, b.centroid
    t1 = math.atan2(ca.x - p0.x, ca.y - p0.y)
    t2 = math.atan2(cb.x - p0.x, cb.y - p0.y)
    return abs((math.degrees(t1 - t2) + 180) % 360 - 180)


def metricas(fogos, d, g):
    linhas = []
    geo = {(r.codigo, r.landscape, r.config, r.t_h): shapely.make_valid(r.geometry) for r in g.itertuples()}
    for f in fogos.itertuples():
        obs = C.perimetro_final(f.codigo)
        p0 = shapely.Point(f.x, f.y)
        caixa = shapely.box(*C.recorte(f.codigo, (f.x, f.y))).boundary
        sub = d[d.codigo == f.codigo]
        for (land, cfg), s in sub.groupby(["landscape", "config"]):
            t_fim = s.t_h.max()
            t24 = min(24.0, t_fim)
            t24 = s.t_h.iloc[(s.t_h - t24).abs().argmin()]
            sim, sim24 = geo[(f.codigo, land, cfg, t_fim)], geo[(f.codigo, land, cfg, t24)]
            inter, inter24 = sim.intersection(obs).area, sim24.intersection(obs).area
            linhas.append({
                "codigo": f.codigo, "concelho": f.concelho, "landscape": land, "config": cfg,
                "duracao_h": f.duracao_h, "area_obs_ha": obs.area / 1e4, "area_sim_ha": sim.area / 1e4,
                "razao_area": sim.area / obs.area, "precisao": inter / sim.area if sim.area else np.nan,
                "recall": inter / obs.area, "sorensen": sorensen(sim, obs),
                "t24_h": t24, "area24_ha": sim24.area / 1e4,
                "precisao24": inter24 / sim24.area if sim24.area else np.nan, "recall24": inter24 / obs.area,
                "erro_dir": angulo(p0, sim, obs), "erro_dir24": angulo(p0, sim24, obs),
                "toca_borda": sim.distance(caixa) < 200,
                **{c: s.iloc[0][c] for c in s.columns if c.startswith("grelha_")},
            })
    return pd.DataFrame(linhas)


def entre_landscapes(d, g):
    geo = {(r.codigo, r.landscape, r.config, r.t_h): shapely.make_valid(r.geometry) for r in g.itertuples()}
    linhas = []
    for (cod, cfg, t), s in d.groupby(["codigo", "config", "t_h"]):
        lands = set(s.landscape)
        for a, b in (("icnf", "anepc"), ("icnf", "icnf50")):
            if {a, b} <= lands:
                ga, gb = geo[(cod, a, cfg, t)], geo[(cod, b, cfg, t)]
                linhas.append({"codigo": cod, "config": cfg, "t_h": t, "par": f"{b}/{a}",
                               "razao_area": gb.area / ga.area if ga.area else np.nan,
                               "sorensen": sorensen(ga, gb)})
    return pd.DataFrame(linhas)


def relatorio(fogos, m, e):
    pd.set_option("display.width", 250)
    print(f"== {m.codigo.nunique()} incêndios; corridas por configuração/landscape:")
    print(m.groupby(["config", "landscape"]).size().unstack().to_string())
    for cfg in ("melhor", "producao"):
        x = m[m.config == cfg]
        if x.empty:
            continue
        print(f"\n== Configuração {cfg} — medianas por landscape")
        print(x.groupby("landscape")[["razao_area", "precisao", "recall", "sorensen", "precisao24",
                                      "recall24", "erro_dir", "erro_dir24"]].median().round(2).to_string())
        print(f"\n-- por incêndio ({cfg})")
        t = x.pivot_table(index="concelho", columns="landscape",
                          values=["razao_area", "precisao24", "recall24", "sorensen"])
        print(t.round(2).to_string())
        bordas = x[x.toca_borda & (x.landscape != "icnf")]
        if len(bordas):
            print("\nAtenção — chegaram à borda do recorte:", ", ".join(f"{r.concelho} {r.landscape}" for r in bordas.itertuples()))
    print("\n== ICNF vs outras landscapes (Sørensen e razão de áreas entre simulações, medianas)")
    e = e.copy()
    e["janela"] = pd.cut(e.t_h, [0, 3.5, 12.5, 24.5, 1e9], labels=["≤3 h", "6–12 h", "24 h", ">24 h"])
    print(e.groupby(["config", "par", "janela"], observed=True)[["sorensen", "razao_area"]].median().round(2).to_string())
    cols = [c for c in m.columns if c.startswith("grelha_")]
    if cols:
        print("\n== Comportamento na 1.ª hora (grelha dentro do perímetro simulado, medianas)")
        print(m[m.config == "melhor"].groupby("landscape")[cols].median().round(2).to_string())


def mapas(fogos, g):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    pasta = C.SAIDA / "mapas"
    pasta.mkdir(exist_ok=True)
    cores = {"icnf": "#1f6fd1", "anepc": "#E4572E", "icnf50": "#3F6B4F"}
    for f in fogos.itertuples():
        obs = C.perimetro_final(f.codigo)
        fig, axs = plt.subplots(1, 2, figsize=(12, 6), dpi=150)
        for ax, cfg in zip(axs, ("melhor", "producao")):
            s = g[(g.codigo == f.codigo) & (g.config == cfg)]
            if s.empty:
                ax.set_axis_off(); continue
            t24 = s.t_h[s.t_h <= 24.01].max()
            ext = shapely.union_all([obs, *s[s.t_h == t24].geometry]).bounds
            for land, c in cores.items():
                sl = s[s.landscape == land]
                if sl.empty:
                    continue
                sl[sl.t_h == sl.t_h.max()].boundary.plot(ax=ax, color=c, lw=0.8, ls="--")
                sl[sl.t_h == t24].boundary.plot(ax=ax, color=c, lw=1.6, label=f"{land} ({t24:g} h)")
            gpd.GeoSeries([obs]).plot(ax=ax, fc="#00000014", ec="black", lw=1.2)
            ax.plot(f.x, f.y, "k*", ms=10)
            pad = 0.1 * max(ext[2] - ext[0], ext[3] - ext[1])
            ax.set_xlim(ext[0] - pad, ext[2] + pad); ax.set_ylim(ext[1] - pad, ext[3] + pad)
            ax.set_aspect("equal"); ax.set_xticks([]); ax.set_yticks([])
            ax.set_title(f"{cfg} — tracejado: fim ({f.duracao_h:.0f} h)", fontsize=9)
            ax.legend(fontsize=8, loc="lower left")
        fig.suptitle(f"{f.concelho} ({f.codigo}) — perímetro final {f.area_ha:.0f} ha", fontsize=11)
        fig.savefig(pasta / f"{f.codigo}.png", bbox_inches="tight")
        plt.close(fig)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mapas", action="store_true")
    args = ap.parse_args()
    fogos = C.le_fogos()
    d, g = carrega()
    m = metricas(fogos, d, g)
    e = entre_landscapes(d, g)
    m.to_csv(C.SAIDA / "metricas.csv", index=False)
    e.to_csv(C.SAIDA / "entre_landscapes.csv", index=False)
    buf = io.StringIO()
    with redirect_stdout(buf):
        relatorio(fogos, m, e)
    print(buf.getvalue())
    (C.SAIDA / "relatorio.txt").write_text(buf.getvalue())
    if args.mapas:
        mapas(fogos, g)


if __name__ == "__main__":
    main()
