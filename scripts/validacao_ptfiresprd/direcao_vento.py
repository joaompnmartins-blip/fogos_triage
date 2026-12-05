"""
Fase 3 — direção do vento ERA5 vs direção de propagação observada (spdir_p).

Para cada caso de cabeça (casos.gpkg, camada `eixos`):
- vento ERA5 no intervalo [t_ini, t_fim]: média vetorial das horas, pesada
  pela velocidade, convertida para direção PARA ONDE sopra (de onde vem + 180);
  estabilidade = |média vetorial| / média das velocidades (1 = constante);
- o mesmo com desfasamentos de −3 a +3 h (erro de fase de frentes/brisas);
- subida da encosta ao longo do eixo (aspeto + 180), média vetorial pesada
  pela tangente do declive, e declive médio;
- relevo: desvio-padrão da elevação num quadrado de 5 km à volta do início
  (proxy de quanto o ERA5 a 0.25° não vê).

Pergunta: a direção observada segue o vento ERA5, a encosta, ou nenhum?

    python scripts/validacao_ptfiresprd/direcao_vento.py

Saída: validacao_out/direcao_vento.csv e relatorio_direcao.txt
"""
from __future__ import annotations

import sys
from datetime import timedelta
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from rasterio.windows import from_bounds

sys.path.insert(0, str(Path(__file__).parent))
from comum import LANDSCAPE, SAIDA, angulo_diff, horas_era5, le_era5  # noqa: E402

DESFASAMENTOS_H = range(-3, 4)
LADO_RELEVO_M = 5000.0


def media_vetorial(dir_para_deg, pesos):
    th = np.radians(dir_para_deg)
    s, c = np.sum(pesos * np.sin(th)), np.sum(pesos * np.cos(th))
    return np.degrees(np.arctan2(s, c)) % 360, np.hypot(s, c)


def vento_intervalo(horas, t0, t1):
    """Direção (para onde), velocidade média, estabilidade, rajada média."""
    sel = [w for t, w in horas if t0 - timedelta(minutes=30) <= t <= t1 + timedelta(minutes=30)]
    if not sel:
        return np.nan, np.nan, np.nan, np.nan
    v = np.array([w.wind_speed_10m_ms for w in sel])
    d = (np.array([w.wind_direction_deg for w in sel]) + 180) % 360
    direcao, norma = media_vetorial(d, v)
    return direcao, v.mean(), norma / v.sum() if v.sum() > 0 else np.nan, \
        np.mean([w.wind_gust_10m_ms for w in sel])


def main() -> None:
    casos = gpd.read_file(SAIDA / "casos.gpkg", layer="eixos")
    casos["t_ini"] = pd.to_datetime(casos["t_ini"])
    casos["t_fim"] = pd.to_datetime(casos["t_fim"])
    fase1 = pd.read_csv(SAIDA / "ros_landscape.csv")[["id", "dir_prevista", "ros_obs_m_min"]]

    src = rasterio.open(LANDSCAPE)
    bandas = {d.split("_")[0]: i + 1 for i, d in enumerate(src.descriptions)}
    casos_l = casos.to_crs(src.crs)

    horas_cache: dict[str, list] = {}
    linhas = []
    for (_, c), geom in zip(casos.iterrows(), casos_l.geometry):
        if c.fname not in horas_cache:
            horas_cache[c.fname] = horas_era5(le_era5(c.fname))
        horas = horas_cache[c.fname]
        t0, t1 = c.t_ini.to_pydatetime(), c.t_fim.to_pydatetime()
        d_vento, v_med, estab, raj = vento_intervalo(horas, t0, t1)
        lin = {"id": c.id, "fname": c.fname, "year": c.year, "spdir_obs": c.spdir_obs,
               "vento_para": d_vento, "vento_ms": v_med, "rajada_ms": raj, "estabilidade": estab,
               "hora_local": t0.hour}
        for lag in DESFASAMENTOS_H:
            dl = vento_intervalo(horas, t0 + timedelta(hours=lag), t1 + timedelta(hours=lag))[0]
            lin[f"erro_lag{lag:+d}"] = angulo_diff(dl, c.spdir_obs)

        # encosta ao longo do eixo (amostragem a 10 m)
        n = max(int(geom.length / 10), 2)
        pts = [geom.interpolate(f, normalized=True) for f in np.linspace(0, 1, n)]
        xy = [(p.x, p.y) for p in pts]
        decl = np.array([v[0] for v in src.sample(xy, indexes=bandas["Slope"])], dtype=float)
        asp = np.array([v[0] for v in src.sample(xy, indexes=bandas["Aspect"])], dtype=float)
        ok = (decl >= 0) & (decl < 90) & (asp >= 0) & (asp <= 360)
        if ok.any():
            lin["encosta_para"], _ = media_vetorial((asp[ok] + 180) % 360, np.tan(np.radians(decl[ok])))
            lin["declive"] = decl[ok].mean()
        else:
            lin["encosta_para"], lin["declive"] = np.nan, np.nan

        x0, y0 = xy[0]
        h = LADO_RELEVO_M / 2
        w = from_bounds(x0 - h, y0 - h, x0 + h, y0 + h, src.transform)
        el = src.read(bandas["Elevation"], window=w, out_shape=(100, 100), masked=True)
        lin["relevo_dp_m"] = float(el.std()) if el.count() else np.nan
        linhas.append(lin)

    d = pd.DataFrame(linhas).merge(fase1, on="id", how="left")
    d["erro_vento"] = angulo_diff(d["vento_para"], d["spdir_obs"])
    d["erro_encosta"] = angulo_diff(d["encosta_para"], d["spdir_obs"])
    d["erro_previsto"] = angulo_diff(d["dir_prevista"], d["spdir_obs"])
    lags = [f"erro_lag{l:+d}" for l in DESFASAMENTOS_H]
    d["melhor_lag"] = d[lags].idxmin(axis=1).str.replace("erro_lag", "").astype(int)
    d["erro_melhor_lag"] = d[lags].min(axis=1)
    d.to_csv(SAIDA / "direcao_vento.csv", index=False)

    out = []
    p = out.append

    def bloco(g, titulo):
        f = g.groupby("fname")[["erro_vento", "erro_encosta", "erro_previsto"]].median()
        p(f"\n{titulo}: n={len(g)} casos, {g.fname.nunique()} fogos")
        for col, nome in [("erro_vento", "vento ERA5"), ("erro_encosta", "subida da encosta"),
                          ("erro_previsto", "motor (vento+declive)")]:
            e = g[col].dropna()
            p(f"  {nome:22s} mediana {e.median():5.0f}°  <45° {100*(e<45).mean():3.0f}%  "
              f">90° {100*(e>90).mean():3.0f}%   por fogo {f[col].median():5.0f}°")

    bloco(d, "TODOS")
    p("\nDesfasamento temporal (erro mediano do vento por lag):")
    p("  " + "  ".join(f"{l:+d}h {d[f'erro_lag{l:+d}'].median():.0f}°" for l in DESFASAMENTOS_H))
    p(f"  melhor lag por caso: {d.melhor_lag.value_counts().sort_index().to_dict()}")
    p(f"  oráculo do melhor lag ±3h: mediana {d.erro_melhor_lag.median():.0f}° (referência do acaso de escolher 7: ver texto)")

    estratos = {
        "vento_ms": ([0, 2, 4, 6, 99], ["<2", "2-4", "4-6", ">6"]),
        "estabilidade": ([0, .7, .9, .97, 1.01], ["<0.7", "0.7-0.9", "0.9-0.97", ">0.97"]),
        "declive": ([0, 10, 20, 90], ["<10°", "10-20°", ">20°"]),
        "relevo_dp_m": ([0, 50, 100, 200, 2000], ["<50m", "50-100", "100-200", ">200m"]),
        "ros_obs_m_min": ([0, 5, 20, 50, 1e4], ["<5", "5-20", "20-50", ">50"]),
    }
    for col, (bins, labels) in estratos.items():
        p(f"\nPor {col}:")
        for lab, g in d.groupby(pd.cut(d[col], bins, labels=labels), observed=True):
            p(f"  {lab:10s} n={len(g):4d}  vento {g.erro_vento.median():4.0f}° (<45° {100*(g.erro_vento<45).mean():3.0f}%)"
              f"  encosta {g.erro_encosta.median():4.0f}°  motor {g.erro_previsto.median():4.0f}°")
    for ano, g in d.groupby("year"):
        p(f"  ano {ano}: n={len(g):4d}  vento {g.erro_vento.median():4.0f}°  encosta {g.erro_encosta.median():4.0f}°"
          f"  motor {g.erro_previsto.median():4.0f}°")

    # quem explica melhor cada caso
    venc = np.where(d.erro_vento < d.erro_encosta, "vento", "encosta")
    p(f"\nMais perto do observado: vento {100*(venc=='vento').mean():.0f}%, encosta {100*(venc=='encosta').mean():.0f}%")
    nenhum = (d.erro_vento > 90) & (d.erro_encosta > 90)
    p(f"Nem vento nem encosta (<90°): {100*nenhum.mean():.0f}% dos casos")

    texto = "\n".join(out)
    (SAIDA / "relatorio_direcao.txt").write_text(texto)
    print(texto)


if __name__ == "__main__":
    main()
