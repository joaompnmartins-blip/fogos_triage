"""
Compara as regras de escolha do combustível (avalia_regras.py) com a
área final do SGIF 2026.

Métricas por regra:
- sem_prev   % de ocorrências que saem como não combustível (FM98)
- AUC        da FLI do cenário central para área final ≥ 10 ha e ≥ 100 ha
- cat≥2/≥3   recall (fração dos fogos ≥ 10 / ≥ 100 ha apanhados) e
             precisão (dos alertados, quantos chegaram lá), e nº de alertas
- grandes_FM98  nº de fogos ≥ 100 ha classificados como não combustível

Regras híbridas: "ardiveis_R se a fração ardível ≥ X, senão todos_R".

    python scripts/validacao_sgif/analisa.py --triagens <csv da BD>
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

RAIZ = Path(__file__).resolve().parents[2]
SGIF = RAIZ / "data" / "Registos_Incendios_SGIF_2026.xlsx"
REGRAS = RAIZ / "validacao_out" / "sgif_regras.csv"


def hibrida(d, r, x):
    usa = d[f"frac_ardivel_{r}"] >= x
    out = {}
    for c in ("fm", "ros", "fli", "cat"):
        out[c] = np.where(usa, d[f"ardiveis_{r}_{c}"], d[f"todos_{r}_{c}"])
    return out


def metricas(nome, fm, fli, cat, area):
    fm, fli, cat = pd.Series(fm, index=area.index), pd.Series(fli, index=area.index).fillna(0), \
        pd.Series(cat, index=area.index).astype(int)
    lin = {"regra": nome, "sem_prev_%": 100 * (fm == "FM98").mean(),
           "grandes_FM98": int(((fm == "FM98") & (area >= 100)).sum())}
    for lim in (10, 100):
        y = area >= lim
        lin[f"AUC_{lim}"] = roc_auc_score(y, fli)
        for c in (2, 3):
            al = cat >= c
            lin[f"rec{lim}_c{c}"] = 100 * (al & y).sum() / y.sum()
            lin[f"prec{lim}_c{c}"] = 100 * (al & y).sum() / max(al.sum(), 1)
    lin["alertas_c2"] = int((cat >= 2).sum())
    lin["alertas_c3"] = int((cat >= 3).sum())
    return lin


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--triagens", required=True, help="CSV da 1.ª triagem por fogo (BD)")
    ap.add_argument("--desde", default=None, help="só triagens a partir desta data (UTC)")
    ap.add_argument("--regras", default=str(REGRAS))
    args = ap.parse_args()

    tri = pd.read_csv(args.triagens, dtype={"fire_id": str})
    tri = tri.loc[:, ~tri.columns.duplicated()][["fire_id", "t1", "p1", "fm1", "fli1"]]
    sgif = pd.read_excel(SGIF, "SGIF_2026", dtype={"Codigo_ANEPC": str})
    reg = pd.read_csv(args.regras, dtype={"fire_id": str})
    d = (reg.merge(tri, on="fire_id")
         .merge(sgif[["Codigo_ANEPC", "AreaTotal_ha", "AreaPov_ha", "AreaMato_ha", "Concelho",
                      "DataHoraAlerta"]], left_on="fire_id", right_on="Codigo_ANEPC"))
    d["t1"] = pd.to_datetime(d["t1"], utc=True)
    if args.desde:
        d = d[d["t1"] >= pd.Timestamp(args.desde, tz="UTC")]
    area = d["AreaTotal_ha"]
    print(f"{len(d)} ocorrências; ≥10 ha: {(area >= 10).sum()}, ≥100 ha: {(area >= 100).sum()}")

    # Fidelidade da repetição: regra atual (todos_50) vs o que a produção gravou
    p = pd.to_numeric(d["p1"], errors="coerce")
    ok = p.notna()
    print(f"repetição vs produção (todos_50): categoria igual em "
          f"{100 * (d.loc[ok, 'todos_50_cat'] == p[ok]).mean():.0f}%, "
          f"modelo igual em {100 * (d.loc[ok, 'todos_50_fm'] == d.loc[ok, 'fm1']).mean():.0f}% "
          f"(n={ok.sum()})")

    linhas = [metricas("produção (gravado)", d["fm1"], d["fli1"], p.fillna(1), area)]
    regras = [c[:-4] for c in d.columns if c.endswith("_cat") and not c.startswith("p")]
    for nome in regras:
        linhas.append(metricas(nome, d[f"{nome}_fm"], d[f"{nome}_fli"], d[f"{nome}_cat"], area))
    for r in (50, 150, 300):
        for x in (0.10, 0.25, 0.40):
            h = hibrida(d, r, x)
            linhas.append(metricas(f"híbrida_{r}_{int(x * 100)}%", h["fm"], h["fli"], h["cat"], area))
    tab = pd.DataFrame(linhas).set_index("regra").round(2)
    pd.set_option("display.width", 250)
    print(tab.to_string())
    tab.to_csv(Path(args.regras).with_name(Path(args.regras).stem + "_metricas.csv"))

    # Os grandes que a regra atual perde: o que diz cada alternativa
    g = d[(area >= 100)].sort_values("AreaTotal_ha", ascending=False)
    cols = ["Concelho", "AreaTotal_ha", "frac_ardivel_50", "todos_50_fm", "todos_50_cat",
            "ardiveis_50_fm", "ardiveis_50_cat", "ardiveis_150_fm", "ardiveis_150_cat",
            "mediana_50_fm", "mediana_50_cat"]
    print("\nFogos ≥ 100 ha:")
    print(g[cols].round(2).to_string(index=False))


if __name__ == "__main__":
    main()
