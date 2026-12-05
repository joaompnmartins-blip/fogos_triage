"""
Intensidade e crescimento em área do modelo vs FRE e FGR do PT-FireSprd (L2).

1. INTENSIDADE (por progressão, Fase 1). O PT-FireSprd não mede a
   intensidade de Byram; tem a FRE (energia radiativa, TJ) do MSG-SEVIRI
   por progressão (Benali et al. 2023, ESSD 15:3791, secção 2.4). Daqui:

       energia por área (radiada)  E_rad = FRE / área            [kJ/m²]
       energia por área (total)    HPA_obs = E_rad / f_rad
       intensidade de Byram        I_obs = HPA_obs · ROS_obs     [kW/m]

   com f_rad = 0.15 (fração radiativa; Wooster et al. 2005: 0.368 kg de
   combustível por MJ de FRE × ~18 MJ/kg → total ≈ 6.6 × FRE). O valor
   absoluto tem incerteza grande (f_rad entre ~0.1 e 0.2, e o SEVIRI a
   4 km perde a FRP fraca), por isso as métricas principais são de
   ORDENAÇÃO (Spearman) e a razão mediana mostra só a ordem de grandeza.

   Modelo: `fli_total_mediana_*` e `hpa_total_mediana_*` de ros_ponto.py
   (superfície + copa ardida por crown_fire.py, a cadeia da triagem).

2. CRESCIMENTO EM ÁREA (por intervalo de instantâneos, Fase 2). Entre dois
   instantâneos consecutivos de um período, FGR = Δárea / Δt (ha/h), para
   o observado (união das progressões) e para o simulado (perímetro do
   simulador), com as mesmas subtrações da Fase 2.

    python scripts/validacao_ptfiresprd/fre_fgr.py [--ros ros_landscape+borda_chuva+copas.csv]

Saída: validacao_out/relatorio_fre_fgr.txt (+ fre_casos.csv, fgr_intervalos.csv)
"""
from __future__ import annotations

import argparse
import io
import sys
from contextlib import redirect_stdout
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from comum import SAIDA, le_l2  # noqa: E402

F_RAD = 0.15
# Tedim et al. 2018 (severity.py): limiares de FLI das categorias
LIMIARES_FLI = [500, 2000, 4000, 10000, 30000, 100000]


def categoria(fli):
    return np.searchsorted(LIMIARES_FLI, np.asarray(fli), side="right") + 1


def razao(a, b):
    lr = np.log(a / b)
    return np.exp(lr.median()), 100 * (lr.abs() <= np.log(2)).mean(), 100 * (lr.abs() <= np.log(5)).mean()


def intensidade(ros_csv: Path) -> pd.DataFrame:
    l2 = le_l2()
    l2 = l2[(l2["type"] == "p") & (l2["FRE"] > 0) & (l2["area"] > 0)][
        ["fname", "id", "area", "duration_p", "growth_rat", "FRE", "FRE_flux", "FRE_perc", "ros_p"]]
    ros = pd.read_csv(ros_csv)
    d = ros.merge(l2, on=["fname", "id"])
    d["e_rad_kj_m2"] = d["FRE"] * 1e9 / (d["area"] * 1e4)
    d["hpa_obs"] = d["e_rad_kj_m2"] / F_RAD
    d["consumo_obs_kg_m2"] = d["hpa_obs"] / 18000.0
    d["fli_obs"] = d["hpa_obs"] * d["ros_obs_m_min"] / 60.0
    print(f"== 1. INTENSIDADE vs FRE ({len(d)} progressões com FRE, {d.fname.nunique()} fogos; "
          f"f_rad = {F_RAD})")
    print(f"Observado: energia total/área mediana {d.hpa_obs.median():.0f} kJ/m² "
          f"(consumo ~{d.consumo_obs_kg_m2.median():.2f} kg/m²; P10–P90 "
          f"{d.consumo_obs_kg_m2.quantile(.1):.2f}–{d.consumo_obs_kg_m2.quantile(.9):.2f}); "
          f"I_obs mediana {d.fli_obs.median():.0f} kW/m (P10–P90 {d.fli_obs.quantile(.1):.0f}–"
          f"{d.fli_obs.quantile(.9):.0f})")
    print("Spearman com a FRE só (sem área): área "
          f"{d[['FRE', 'area']].corr('spearman').iloc[0, 1]:.2f}, ROS obs "
          f"{d[['FRE_flux', 'ros_obs_m_min']].corr('spearman').iloc[0, 1]:.2f} (fluxo vs ROS)")
    for cen in ("sust", "rajada"):
        fli, hpa = d[f"fli_total_mediana_{cen}"], d[f"hpa_total_mediana_{cen}"]
        ok = (fli > 0) & (hpa > 0)
        x = d[ok]
        rf, x2f, x5f = razao(x[f"fli_total_mediana_{cen}"], x.fli_obs)
        rh, x2h, x5h = razao(x[f"hpa_total_mediana_{cen}"], x.hpa_obs)
        print(f"\n[{cen}] n={ok.sum()} (FLI 0 em {(~ok).sum()})")
        print(f"  FLI modelo vs I_obs : Spearman {x[[f'fli_total_mediana_{cen}', 'fli_obs']].corr('spearman').iloc[0, 1]:.2f}; "
              f"razão mediana {rf:.2f}; dentro ×2 {x2f:.0f}%, ×5 {x5f:.0f}%")
        print(f"  FLI só superfície   : Spearman {x[[f'fli_mediana_{cen}', 'fli_obs']].corr('spearman').iloc[0, 1]:.2f}; "
              f"razão mediana {np.exp(np.log(x[f'fli_mediana_{cen}'].clip(lower=1e-3) / x.fli_obs).median()):.2f}")
        print(f"  HPA modelo vs obs   : Spearman {x[[f'hpa_total_mediana_{cen}', 'hpa_obs']].corr('spearman').iloc[0, 1]:.2f}; "
              f"razão mediana {rh:.2f}; dentro ×2 {x2h:.0f}%")
        print(f"  FLI modelo vs FRE_flux: Spearman {x[[f'fli_total_mediana_{cen}', 'FRE_flux']].corr('spearman').iloc[0, 1]:.2f}")
        cm, co = categoria(x[f"fli_total_mediana_{cen}"]), categoria(x.fli_obs)
        print(f"  Categoria Tedim (FLI): igual {100 * (cm == co).mean():.0f}%, ±1 {100 * (abs(cm - co) <= 1).mean():.0f}%; "
              f"modelo abaixo {100 * (cm < co).mean():.0f}%, acima {100 * (cm > co).mean():.0f}%")
        print("  Cruzamento (linhas = observado, colunas = modelo):")
        print("  " + pd.crosstab(pd.Series(co, name="obs"), pd.Series(cm, name="modelo")).to_string().replace("\n", "\n  "))
        # por classe de intensidade observada: o modelo acompanha?
        cl = pd.qcut(x.fli_obs, 4, labels=["Q1", "Q2", "Q3", "Q4"])
        print("  Por quartil de I_obs (mediana obs → modelo, kW/m): " + "; ".join(
            f"{q} {x.fli_obs[cl == q].median():.0f} → {x[f'fli_total_mediana_{cen}'][cl == q].median():.0f}"
            for q in cl.cat.categories))
    print("\nSensibilidade a f_rad (sust, razão mediana FLI modelo/obs): " + ", ".join(
        f"f_rad {f}: {np.exp(np.log(d.fli_total_mediana_sust[d.fli_total_mediana_sust > 0] / (d.fli_obs * F_RAD / f)[d.fli_total_mediana_sust > 0]).median()):.2f}"
        for f in (0.10, 0.15, 0.20)))
    d.to_csv(SAIDA / "fre_casos.csv", index=False)
    return d


def crescimento() -> None:
    print("\n== 2. CRESCIMENTO EM ÁREA (FGR) — intervalos entre instantâneos da Fase 2")
    for variante in ("sust", "rajadas", "sust+copas", "rajadas+copas"):
        f = SAIDA / f"perimetros_{variante}.csv"
        if not f.exists():
            continue
        p = pd.read_csv(f).sort_values(["fname", "burn_perio", "horas"])
        g = p.groupby(["fname", "burn_perio"])
        p["dt"] = g["horas"].diff().fillna(p["horas"])
        p["fgr_obs"] = g["area_obs_ha"].diff().fillna(p["area_obs_ha"]) / p["dt"]
        p["fgr_sim"] = g["area_sim_ha"].diff().fillna(p["area_sim_ha"]) / p["dt"]
        x = p[(p.dt > 0) & (p.fgr_obs > 0.1)].copy()
        sim = x.fgr_sim.clip(lower=0.01)
        lr = np.log(sim / x.fgr_obs)
        print(f"\n[{variante}] {len(x)} intervalos (FGR obs > 0.1 ha/h)")
        print(f"  Spearman {x[['fgr_sim', 'fgr_obs']].corr('spearman').iloc[0, 1]:.2f}; razão mediana "
              f"{np.exp(lr.median()):.2f}; dentro ×2 {100 * (lr.abs() <= np.log(2)).mean():.0f}%; "
              f"sim ≈ 0 (< 0.1 ha/h) em {100 * (x.fgr_sim < 0.1).mean():.0f}%")
        cl = pd.qcut(x.fgr_obs, 4, labels=["Q1", "Q2", "Q3", "Q4"])
        print("  Por quartil de FGR obs (mediana obs → sim, ha/h): " + "; ".join(
            f"{q} {x.fgr_obs[cl == q].median():.1f} → {x.fgr_sim[cl == q].median():.1f}"
            for q in cl.cat.categories))
        amp_o = np.log10(x.fgr_obs).quantile(.9) - np.log10(x.fgr_obs).quantile(.1)
        amp_s = np.log10(sim).quantile(.9) - np.log10(sim).quantile(.1)
        print(f"  Amplitude P10–P90 (ordens de grandeza): observado {amp_o:.1f}, simulado {amp_s:.1f}")
        if variante == "sust":
            x.to_csv(SAIDA / "fgr_intervalos.csv", index=False)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ros", default="ros_landscape+borda_chuva+copas.csv")
    args = ap.parse_args()
    buf = io.StringIO()
    with redirect_stdout(buf):
        intensidade(SAIDA / args.ros)
        crescimento()
    texto = buf.getvalue()
    print(texto)
    (SAIDA / "relatorio_fre_fgr.txt").write_text(texto)


if __name__ == "__main__":
    main()
