"""
Relatório da Fase 1: compara os CSV de ros_ponto.py (um por fonte de
combustível) com as mesmas métricas e estratos.

Métricas sobre r = ROS previsto / ROS observado:
- razão mediana (exp da mediana de ln r) — o viés;
- % dentro de um fator 2 (|ln r| ≤ ln 2) e dentro de ±35%;
- Spearman entre previsto e observado — se o motor ordena bem os casos;
- as mesmas por fogo (mediana de ln r por fogo, depois mediana entre
  fogos), porque Góis 2017 e Lousã 2017 têm 41% dos casos.

    python scripts/validacao_ptfiresprd/relatorio_ros.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from comum import SAIDA  # noqa: E402

LN2 = np.log(2)


def metricas(g: pd.DataFrame, col: str) -> pd.Series:
    ok = g[g[col] > 0]
    lr = np.log(ok[col] / ok["ros_obs_m_min"])
    rel = ok[col] / ok["ros_obs_m_min"] - 1
    por_fogo = lr.groupby(ok["fname"]).median()
    return pd.Series({
        "n": len(ok),
        "razão": np.exp(lr.median()),
        "x2_%": 100 * (lr.abs() <= LN2).mean(),
        "±35_%": 100 * (rel.abs() <= 0.35).mean(),
        "spearman": ok[[col, "ros_obs_m_min"]].corr("spearman").iloc[0, 1] if len(ok) > 2 else np.nan,
        "fogos": len(por_fogo),
        "razão_fogo": np.exp(por_fogo.median()),
        "fogos_x2_%": 100 * (por_fogo.abs() <= LN2).mean(),
    })


def estratos(d: pd.DataFrame) -> pd.DataFrame:
    meio = (d["t_ini"].dt.hour + d["duracao_h"] / 2) % 24
    d = d.assign(
        ano=np.where(d["year"] == 2017, "2017", "outros"),
        periodo=np.where(meio.between(9, 20), "dia", "noite"),
        ros_obs=pd.cut(d["ros_obs_m_min"], [0, 2, 5, 10, 20, 50, 1e4]),
        lfmc_herb=np.where(d["live_h"] >= 128, "verde fixo (fora da janela)", "curva"),
        qc_=d["qc"].astype(str),
    )
    return d


def main() -> None:
    fontes = {f.stem.removeprefix("ros_"): f for f in sorted(SAIDA.glob("ros_*.csv"))}
    dfs = {k: estratos(pd.read_csv(f, parse_dates=["t_ini", "t_fim"])) for k, f in fontes.items()}
    pd.set_option("display.width", 250)

    for col in ("ros_sust", "ros_rajada"):
        print(f"\n=== {col} — global ===")
        print(pd.DataFrame({k: metricas(d, col) for k, d in dfs.items()}).T.round(2).to_string())
        for estrato in ("ano", "periodo", "ros_obs", "lfmc_herb", "qc_"):
            linhas = []
            for k, d in dfs.items():
                for valor, g in d.groupby(estrato, observed=True):
                    linhas.append(metricas(g, col).rename((k, valor)))
            t = pd.DataFrame(linhas)
            print(f"\n--- {col} por {estrato} ---")
            print(t.round(2).to_string())

    if {"landscape", "cos2015"} <= dfs.keys():
        a, b = dfs["landscape"], dfs["cos2015"]
        m = a.merge(b, on=["fname", "id"], suffixes=("_lc", "_cos"))
        mudou = m["modelo_dominante_lc"] != m["modelo_dominante_cos"]
        print(f"\nCasos com modelo dominante diferente entre fontes: {mudou.sum()} de {len(m)}")
        print("Transições mais frequentes (landscape → cos2015):")
        print(m[mudou].groupby(["modelo_dominante_lc", "modelo_dominante_cos"]).size()
              .sort_values(ascending=False).head(12).to_string())


if __name__ == "__main__":
    main()
