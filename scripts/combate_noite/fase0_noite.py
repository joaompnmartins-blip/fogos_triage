"""
Fase 0 do SIMULATION_COMBATE_NOITE_PLAN.md — o simulador deixa o fogo correr
de noite como de dia?

Usa as corridas por período da Fase 2 do PT-FireSprd (perimetros_<variante>.csv):
cada período começa no perímetro observado e tem instantâneos nas horas das
isócronas, com a área nova observada e a simulada desde o início do período.
Diferenças entre instantâneos consecutivos dão o crescimento em cada
intervalo [t_ant, t], observado e simulado, partindo do mesmo ponto.

Cada intervalo é classificado pela fração de horas com o sol abaixo do
horizonte (posição solar NOAA, no centróide do fogo): dia (< 25 %),
noite (> 75 %), misto. Horas do PT-FireSprd em hora local (LT), como o
ERA5 em cache (Europe/Lisbon).

Também, por intervalo, a meteorologia ERA5 média e as humidades do morto
fino: Simard instantâneo (como o simulador) e um modelo de resposta com
inércia (dM/dt = (EMC − M)/τ, τ = 1 h e 10 h — a ideia base de Byram/Fosberg
e do Nelson 2000, sem a física completa deste).

    python scripts/combate_noite/fase0_noite.py
Saídas: validacao_out/combate_noite/intervalos_<variante>.csv, relatorio_noite.txt
"""
from __future__ import annotations

import io
import math
import sys
from contextlib import redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "scripts" / "validacao_ptfiresprd"))
from comum import CRS_PT, SAIDA, le_era5, le_l2  # noqa: E402

from fogos_triage.weather import estimate_fine_dead_moisture_pct  # noqa: E402

VARIANTES = ["sust", "rajadas+borda_chuva+alexander_10m"]
PASTA = SAIDA / "combate_noite"


def elevacao_solar(lat: float, lon: float, t_local: datetime) -> float:
    """Elevação solar (graus), aproximação NOAA. Hora local de Lisboa no verão = UTC+1."""
    utc = t_local - timedelta(hours=1 if 3 <= t_local.month <= 10 else 0)
    n = utc.timetuple().tm_yday
    g = 2 * math.pi / 365 * (n - 1 + (utc.hour + utc.minute / 60 - 12) / 24)
    decl = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g)
            + 0.000907 * math.sin(2 * g) - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    eqt = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g)
                    - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    t_sol = utc.hour * 60 + utc.minute + eqt + 4 * lon
    ha = math.radians(t_sol / 4 - 180)
    la = math.radians(lat)
    cz = math.sin(la) * math.sin(decl) + math.cos(la) * math.cos(decl) * math.cos(ha)
    return 90 - math.degrees(math.acos(max(-1, min(1, cz))))


def serie_meteo(nome: str) -> pd.DataFrame:
    """ERA5 horário do fogo + humidades: Simard instantâneo e com inércia (τ 1 h, 10 h)."""
    h = le_era5(nome)["horario"]["hourly"]
    d = pd.DataFrame({"t": pd.to_datetime(h["time"]), "temp": h["temperature_2m"],
                      "hr": h["relative_humidity_2m"], "vento": h["wind_speed_10m"],
                      "rajada": h["wind_gusts_10m"], "nuvens": h["cloud_cover"]}).dropna()
    d["emc"] = [estimate_fine_dead_moisture_pct(t, r, c) for t, r, c in zip(d.temp, d.hr, d.nuvens)]
    for tau in (1, 10):
        m, out = d.emc.iloc[0], []
        k = math.exp(-1 / tau)
        for e in d.emc:
            m = e + (m - e) * k
            out.append(m)
        d[f"m_tau{tau}"] = out
    return d.set_index("t")


def intervalos(variante: str, centros: dict) -> pd.DataFrame:
    p = pd.read_csv(SAIDA / f"perimetros_{variante}.csv")
    for c in ("t0", "t"):
        p[c] = pd.to_datetime(p[c], format="mixed")
    linhas, cache = [], {}
    for (nome, per), g in p.sort_values("horas").groupby(["fname", "burn_perio"]):
        lat, lon = centros[nome]
        if nome not in cache:
            cache[nome] = serie_meteo(nome)
        met = cache[nome]
        a_obs = a_sim = 0.0
        t_ant = g.t0.iloc[0]
        for r in g.itertuples():
            dh = (r.t - t_ant).total_seconds() / 3600
            if dh <= 0:
                continue
            horas = pd.date_range(t_ant, r.t, freq="15min")[:-1]
            sol = np.array([elevacao_solar(lat, lon, x.to_pydatetime()) for x in horas])
            m = met.loc[(met.index >= t_ant.floor("h")) & (met.index < r.t)]
            linhas.append({
                "fname": nome, "burn_perio": per, "t_ini": t_ant, "t_fim": r.t, "horas": dh,
                "intervalo_n": len(linhas), "primeiro": t_ant == g.t0.iloc[0],
                "dA_obs": max(r.area_obs_ha - a_obs, 0.0), "dA_sim": max(r.area_sim_ha - a_sim, 0.0),
                "frac_noite": float((sol < 0).mean()), "hora_meio": (t_ant + (r.t - t_ant) / 2).hour,
                "hr": m.hr.mean(), "temp": m.temp.mean(), "vento": m.vento.mean(), "rajada": m.rajada.mean(),
                "m1h_simard": m.emc.mean(), "m1h_inercia": m.m_tau1.mean(), "m10h_simulador": 1.28 * m.emc.mean(),
                "m10h_inercia": m.m_tau10.mean(),
            })
            a_obs, a_sim, t_ant = max(a_obs, r.area_obs_ha), max(a_sim, r.area_sim_ha), r.t
    d = pd.DataFrame(linhas)
    d["classe"] = pd.cut(d.frac_noite, [-0.01, 0.25, 0.75, 1.01], labels=["dia", "misto", "noite"])
    d["v_obs"], d["v_sim"] = d.dA_obs / d.horas, d.dA_sim / d.horas
    return d


def resumo(d: pd.DataFrame, por: str | list) -> pd.DataFrame:
    def f(x):
        ok = (x.dA_obs > 0.5) & (x.dA_sim > 0.5)
        return pd.Series({
            "n": len(x), "horas": x.horas.sum(),
            "obs_ha_h_med": x.v_obs.median(), "sim_ha_h_med": x.v_sim.median(),
            "obs_ha_h_soma": x.dA_obs.sum() / x.horas.sum(), "sim_ha_h_soma": x.dA_sim.sum() / x.horas.sum(),
            "razao_somas": x.dA_sim.sum() / x.dA_obs.sum(),
            "razao_mediana": float(np.exp(np.log(x.dA_sim[ok] / x.dA_obs[ok]).median())) if ok.any() else np.nan,
            "obs_parado_pct": 100 * (x.dA_obs < 0.5).mean(), "sim_parado_pct": 100 * (x.dA_sim < 0.5).mean(),
            "hr": x.hr.mean(), "vento": x.vento.mean(),
        })
    return d.groupby(por, observed=True).apply(f, include_groups=False)


def periodos_ativos(l2, centros: dict) -> pd.DataFrame:
    """Por fogo: horas com propagação mapeada (dentro de um período do L2) e
    horas de pausa entre períodos, com a fração noturna de cada uma.
    As pausas são o tempo em que o fogo esteve 'deitado' ou foi contido nos
    flancos — o simulador nunca para entre períodos."""
    p = l2[(l2["type"] == "p") & (l2["burn_perio"] > 0) & l2.t_ini.notna() & l2.t_fim.notna()]
    linhas = []
    for nome, g in p.groupby("fname"):
        lat, lon = centros[nome]
        per = g.groupby("burn_perio").agg(ini=("t_ini", "min"), fim=("t_fim", "max")).sort_values("ini")
        ativo = [(r.ini, r.fim) for r in per.itertuples()]
        pausas = [(a[1], b[0]) for a, b in zip(ativo, ativo[1:]) if b[0] > a[1]]

        def horas_e_noite(janelas):
            pts = [x for a, b in janelas for x in pd.date_range(a, b, freq="15min")[:-1]]
            if not pts:
                return 0.0, np.nan
            sol = np.array([elevacao_solar(lat, lon, x.to_pydatetime()) for x in pts])
            return len(pts) / 4, float((sol < 0).mean())

        ha, na = horas_e_noite(ativo)
        hp, npau = horas_e_noite(pausas)
        linhas.append({"fname": nome, "periodos": len(ativo), "horas_ativas": ha, "noite_ativas": na,
                       "horas_pausa": hp, "noite_pausa": npau,
                       "duracao_total": (ativo[-1][1] - ativo[0][0]).total_seconds() / 3600})
    return pd.DataFrame(linhas)


def main() -> None:
    PASTA.mkdir(parents=True, exist_ok=True)
    l2 = le_l2()
    c = l2.dissolve("fname").centroid.to_crs("EPSG:4326")
    centros = {k: (p.y, p.x) for k, p in c.items()}
    buf = io.StringIO()
    with redirect_stdout(buf):
        pd.set_option("display.width", 250)
        pd.set_option("display.float_format", lambda v: f"{v:.2f}")
        pa = periodos_ativos(l2, centros)
        pa.to_csv(PASTA / "periodos_ativos.csv", index=False)
        multi = pa[pa.periodos > 1]
        print(f"======== Períodos ativos vs pausas no L2 ({len(pa)} fogos, {len(multi)} com mais de um período)")
        print(f"Fogos com >1 período: duração total mediana {multi.duracao_total.median():.1f} h, "
              f"ativa {multi.horas_ativas.median():.1f} h, pausa {multi.horas_pausa.median():.1f} h; "
              f"fração ativa (somas) {multi.horas_ativas.sum() / multi.duracao_total.sum():.2f}")
        na = (multi.horas_ativas * multi.noite_ativas).sum() / multi.horas_ativas.sum()
        npau = (multi.horas_pausa * multi.noite_pausa).sum() / multi.horas_pausa.sum()
        print(f"Fração noturna: nas horas ativas {na:.2f}; nas pausas {npau:.2f}")
        print("(o L2 só mapeia propagação significativa — as pausas são horas sem crescimento mapeado)")
        for var in VARIANTES:
            d = intervalos(var, centros)
            d.to_csv(PASTA / f"intervalos_{var}.csv", index=False)
            print(f"\n======== Variante {var}: {len(d)} intervalos, {d.fname.nunique()} fogos")
            print("\n-- Crescimento por classe de luz (ha/h; razão = sim/obs)")
            print(resumo(d, "classe").to_string())
            print("\n-- Noite/dia: razão entre as taxas de crescimento (soma ha / soma h)")
            r = resumo(d, "classe")
            for k in ("obs", "sim"):
                print(f"   {k}: noite/dia = {r.loc['noite', f'{k}_ha_h_soma'] / r.loc['dia', f'{k}_ha_h_soma']:.2f}"
                      f"   (medianas: {r.loc['noite', f'{k}_ha_h_med'] / r.loc['dia', f'{k}_ha_h_med']:.2f})")
            print("\n-- Excluindo o 1.º intervalo de cada período (o simulador começa com a frente estabelecida)")
            print(resumo(d[~d.primeiro], "classe")[["n", "obs_ha_h_soma", "sim_ha_h_soma", "razao_somas", "razao_mediana"]].to_string())
            print("\n-- Sem 2017 (15 de outubro e Pedrógão dominam as noites: 70 % dos intervalos noturnos)")
            s17 = d[~d.fname.str.contains("2017")]
            r = resumo(s17, "classe")
            print(r[["n", "horas", "obs_ha_h_soma", "sim_ha_h_soma", "razao_somas", "razao_mediana"]].to_string())
            for k in ("obs", "sim"):
                print(f"   {k}: noite/dia = {r.loc['noite', f'{k}_ha_h_soma'] / r.loc['dia', f'{k}_ha_h_soma']:.2f}")
            n = d[d.classe == "noite"].copy()
            n["hr_classe"] = pd.cut(n.hr, [0, 50, 70, 101], labels=["HR<50 (noite seca)", "HR 50–70", "HR>70"])
            print("\n-- Só noite, por humidade relativa média")
            print(resumo(n, "hr_classe")[["n", "horas", "obs_ha_h_soma", "sim_ha_h_soma", "razao_somas", "razao_mediana", "obs_parado_pct", "sim_parado_pct"]].to_string())
            print("\n-- Por hora local do meio do intervalo (intervalos ≤ 4 h)")
            curtos = d[d.horas <= 4].copy()
            curtos["bloco"] = pd.cut(curtos.hora_meio, [-1, 5, 9, 13, 17, 21, 24], labels=["0–5", "6–9", "10–13", "14–17", "18–21", "22–23"])
            print(resumo(curtos, "bloco")[["n", "obs_ha_h_soma", "sim_ha_h_soma", "razao_somas", "razao_mediana"]].to_string())
            if var == VARIANTES[0]:
                print("\n-- Humidade do morto (médias por classe): Simard instantâneo vs resposta com inércia")
                print(d.groupby("classe", observed=True)[["hr", "temp", "vento", "m1h_simard", "m1h_inercia",
                                                          "m10h_simulador", "m10h_inercia"]].mean().to_string())
    txt = buf.getvalue()
    print(txt)
    (PASTA / "relatorio_noite.txt").write_text(txt)


if __name__ == "__main__":
    main()
