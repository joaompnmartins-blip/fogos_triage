"""
Fase 1 — ROS previsto pelo motor de superfície vs ROS observado (L2).

Para cada eixo de propagação de `casos.gpkg` (ver prepara_casos.py):

1. Amostra o landscape de 10 em 10 m ao longo do eixo observado.
2. Em cada passo de 30 min entre o início e o fim da progressão, com a
   meteorologia ERA5 da hora mais próxima:
   - para cada píxel, a mesma cadeia da triagem: `derive_fire_weather`
     (WAF por píxel, Simard, LFMC da climatologia) e `predict_surface_fire`;
   - converte o ROS da cabeça em ROS na direção do eixo pela elipse de
     Anderson (ignição no foco traseiro):
         R(ψ) = R_cabeça · (1 − e) / (1 − e·cos ψ),  e = √(1 − 1/LB²)
     com ψ = ângulo entre o eixo e a direção de máxima propagação;
   - ROS do passo = comprimento combustível / Σ (dx / R(ψ)) — o fogo
     atravessa os píxeis em série, logo é uma média harmónica.
3. ROS previsto = média dos passos (cada passo dura o mesmo).

Píxeis não combustíveis no eixo (estradas, linhas de água) não entram
nem no comprimento nem no tempo: o fogo real atravessou-os (por
projeção ou ao lado), e o motor não tem como os atravessar. A fração de
não combustível vai na saída para se poder filtrar.

Não há aceleração: as progressões têm em mediana 1 h e partem de uma
frente já estabelecida, não de uma ignição pontual.

Dois cenários de vento, como na triagem: sustentado e rajadas.

    python scripts/validacao_ptfiresprd/ros_ponto.py [--combustivel landscape|cos2015]

Saída: validacao_out/ros_<combustivel>.csv e resumo no ecrã.
"""
from __future__ import annotations

import argparse
import logging
import math
import sys
from datetime import datetime, timedelta
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from rasterio.transform import rowcol

sys.path.insert(0, str(Path(__file__).parent))
from comum import (  # noqa: E402
    FUEL_MODELS_CSV, LANDSCAPE, SAIDA, angulo_diff, horas_era5, le_era5, p180,
)

from fogos_triage.crown_fire import crown_fire  # noqa: E402
from fogos_triage.engine import check_crown_fire_transition, predict_surface_fire  # noqa: E402
from fogos_triage.fuel_models import load_fuel_models_csv, normalize_fuel_model_num  # noqa: E402
from fogos_triage.landscape import LandscapeReader  # noqa: E402
from fogos_triage.lfmc_climatologia import lfmc_climatologia  # noqa: E402
from fogos_triage.schemas import TerrainConditions  # noqa: E402
from fogos_triage.triage import gust_weather  # noqa: E402
from fogos_triage.weather import derive_fire_weather  # noqa: E402

log = logging.getLogger("validacao.ros")

ESPACAMENTO_M = 10.0
MAX_AMOSTRAS = 400          # eixos longos (até ~8 km) reamostrados
PASSO_MIN = 30
LB_MAX = 8.0                # o mesmo tecto da simulação

CAMPOS = ["slope", "aspect", "fuel_model", "canopy_cover", "stand_height",
          "canopy_base_height", "canopy_bulk_density", "elevation"]


def fator_direcional(u_eff_ms: float, psi_graus: float) -> float:
    """R(ψ)/R_cabeça pela elipse de Anderson (1983), ignição no foco."""
    lb = (0.936 * math.exp(0.2566 * u_eff_ms)
          + 0.461 * math.exp(-0.1548 * u_eff_ms) - 0.397)
    lb = max(1.0, min(LB_MAX, lb))
    e = math.sqrt(1.0 - 1.0 / (lb * lb))
    return (1.0 - e) / (1.0 - e * math.cos(math.radians(psi_graus)))


LIMIAR_REVERDECIMENTO_MM = 50.0


def lfmc_herbaceo_borda_chuva(dados: dict, dia, p180_mm: float,
                              limiar_mm: float = LIMIAR_REVERDECIMENTO_MM) -> float | None:
    """Variante de teste (Fase 3) para o herbáceo depois do fim da janela.

    A climatologia devolve um valor verde fixo (128.9%) a partir de 30 de
    setembro. Aqui, depois de dj_max, mantém-se o valor da curva em dj_max
    até a chuva acumulada desde essa data chegar a `limiar_mm` —
    o reverdecimento outonal precisa das primeiras chuvas. Devolve None
    quando a variante não se aplica (dentro da janela, ou antes dela).
    """
    from datetime import date as _date, timedelta as _td
    from fogos_triage.lfmc_climatologia import carrega_curvas
    curva = carrega_curvas()["herbaceo"]
    doy = dia.timetuple().tm_yday
    if doy <= curva.dj_max:
        return None
    fim_janela = _date(dia.year, 1, 1) + _td(days=curva.dj_max - 1)
    d = dados["chuva"]["daily"]
    chuva = sum(v for t, v in zip(d["time"], d["precipitation_sum"])
                if v is not None and fim_janela < _date.fromisoformat(t) <= dia)
    if chuva >= limiar_mm:
        return curva.fora_janela_pct
    return curva.avalia(curva.dj_max, p180_mm)


def ros_copas_cruz(u10_ms: float, cbd_kg_m3: float, effm_pct: float) -> float:
    """ROS de copas (m/min) de Cruz, Alexander & Wakimoto (2005), Can. J.
    For. Res. 35:1626–1639, com o critério ativo/passivo de Van Wagner:

        CROS_A = 11.02 · U10^0.90 · CBD^0.19 · exp(−0.17 · EFFM)
        R'0    = 3.0 / CBD                      (ROS crítico de fogo ativo)
        CAC    = CROS_A / R'0
        ativo (CAC ≥ 1): CROS_A ; passivo: CROS_A · exp(−CAC)

    U10 em km/h (vento a 10 m em campo aberto), CBD em kg/m³, EFFM =
    humidade do combustível fino morto (%). Ajustado em povoamentos de
    coníferas; aplicado aqui a qualquer copado, como teste.
    """
    from fogos_triage.crown_fire import ros_copas_cruz as _cruz
    return _cruz(u10_ms, cbd_kg_m3, effm_pct)[0]


def amostra_eixo(reader: LandscapeReader, linha, fonte_combustivel=None) -> list[TerrainConditions]:
    """Terreno em pontos equidistantes ao longo do eixo (CRS do landscape)."""
    comp = linha.length
    n = max(1, min(MAX_AMOSTRAS, int(math.ceil(comp / ESPACAMENTO_M))))
    dists = (np.arange(n) + 0.5) * comp / n
    pts = [linha.interpolate(d) for d in dists]
    xs = np.array([p.x for p in pts])
    ys = np.array([p.y for p in pts])

    pad = 20.0
    arrays, nodata, tr = reader.read_window(
        CAMPOS, xs.min() - pad, ys.min() - pad, xs.max() + pad, ys.max() + pad,
    )
    if fonte_combustivel is not None:
        arrays, nodata = fonte_combustivel(arrays, nodata, tr)
    rows, cols = rowcol(tr, xs, ys)

    def val(nome, r, c, escala=1.0):
        a = arrays.get(nome)
        if a is None or not (0 <= r < a.shape[0] and 0 <= c < a.shape[1]):
            return None
        v = float(a[r, c])
        nd = nodata.get(nome)
        return None if (nd is not None and v == nd) else v / escala

    out = []
    for r, c in zip(rows, cols):
        slope = val("slope", r, c) or 0.0
        fm = val("fuel_model", r, c)
        out.append(TerrainConditions(
            elevation_m=val("elevation", r, c) or 0.0,
            slope_fraction=math.tan(math.radians(slope)),
            slope_degrees=slope,
            aspect_degrees=val("aspect", r, c) or 0.0,
            fuel_model_num=int(fm) if fm is not None else 98,
            # mesmas escalas que LandscapeReader.sample_projected
            stand_height_m=val("stand_height", r, c, 10.0),
            canopy_cover_pct=val("canopy_cover", r, c),
            canopy_base_height_m=val("canopy_base_height", r, c, 10.0),
            canopy_bulk_density_kg_m3=val("canopy_bulk_density", r, c, 100.0),
        ))
    return out, comp / n


def prevê(caso, pixeis, dx, horas, fuel_models, p180_mm, dados=None,
          lfmc_modo="climatologia", copas=False) -> dict:
    """ROS previsto (m/min) na direção do eixo, para os dois cenários."""
    t0, t1 = caso["t_ini"].to_pydatetime(), caso["t_fim"].to_pydatetime()
    passos = []
    t = t0
    while t < t1:
        passos.append(t + timedelta(minutes=PASSO_MIN / 2))
        t += timedelta(minutes=PASSO_MIN)

    tempos = np.array([h[0] for h in horas], dtype="datetime64[s]")
    doy = t0.timetuple().tm_yday
    live_h, live_w = lfmc_climatologia(doy, p180_mm)
    if lfmc_modo == "borda_chuva":
        alt = lfmc_herbaceo_borda_chuva(dados, t0.date(), p180_mm)
        if alt is not None:
            live_h = alt

    modelos = [fuel_models.get(normalize_fuel_model_num(p.fuel_model_num)) for p in pixeis]
    arde = [m is not None and not m.is_empty for m in modelos]
    n_arde = sum(arde)

    res = {"n_pixeis": len(pixeis), "frac_nao_combustivel": 1 - n_arde / len(pixeis),
           "live_h": live_h, "live_w": live_w, "p180_mm": p180_mm}
    validos = [m.num for m, a in zip(modelos, arde) if a]
    res["modelo_dominante"] = (pd.Series(validos).mode().iloc[0] if validos else 98)
    res["declive_medio"] = float(np.mean([p.slope_degrees for p, a in zip(pixeis, arde) if a])) if n_arde else 0.0
    if n_arde == 0:
        return res | {f"ros_{c}": 0.0 for c in ("sust", "rajada")}

    for cenario in ("sust", "rajada"):
        ros_passos, cabeca_passos, torch, fli, vento, m1h, dirs = [], [], [], [], [], [], []
        copa_usada = []
        fli_total, hpa_total, cfb = [], [], []
        for tp in passos:
            hora = (tp + timedelta(minutes=30)).replace(minute=0, second=0, microsecond=0)
            bruto = horas[int(np.argmin(np.abs(tempos - np.datetime64(hora))))][1]
            tempo_eixo, comp, cabecas = 0.0, 0.0, []
            for p, m, a in zip(pixeis, modelos, arde):
                if not a:
                    continue
                wx = derive_fire_weather(
                    bruto, stand_height_m=p.stand_height_m or 0.0,
                    canopy_cover_pct=p.canopy_cover_pct or 0.0,
                    has_overstory=(p.canopy_cover_pct or 0) > 10,
                    live_h_pct=live_h, live_w_pct=live_w, fuel_bed_depth_ft=m.depth,
                )
                if cenario == "rajada":
                    wx = gust_weather(wx)
                pr = predict_surface_fire(m, p, wx)
                comp += dx
                if pr.ros_m_per_min <= 0:
                    tempo_eixo = math.inf
                    continue
                faz_torching = bool(
                    p.canopy_base_height_m and pr.fireline_intensity_kw_m > 0
                    and check_crown_fire_transition(pr.fireline_intensity_kw_m, p.canopy_base_height_m)[0]
                )
                if p.canopy_base_height_m and pr.fireline_intensity_kw_m > 0:
                    torch.append(faz_torching)
                r_cabeca = pr.ros_m_per_min
                if copas and faz_torching and p.canopy_bulk_density_kg_m3:
                    u10 = bruto.wind_gust_10m_ms if cenario == "rajada" else bruto.wind_speed_10m_ms
                    r_c = ros_copas_cruz(u10 or 0.0, p.canopy_bulk_density_kg_m3,
                                         wx.fuel_moisture_1h_pct)
                    copa_usada.append(r_c > r_cabeca)
                    r_cabeca = max(r_cabeca, r_c)
                psi = angulo_diff(caso["dir_eixo"], pr.direction_max_spread_deg)
                r_dir = r_cabeca * fator_direcional(pr.effective_wind_ms, psi)
                tempo_eixo += dx / r_dir
                cabecas.append(r_cabeca)
                fli.append(pr.fireline_intensity_kw_m)
                # Intensidade completa (crown_fire.py, a da triagem): superfície
                # + copa ardida. Para comparar com a FRE do PT-FireSprd.
                u10 = bruto.wind_gust_10m_ms if cenario == "rajada" else bruto.wind_speed_10m_ms
                cr = crown_fire(pr.ros_m_per_min, pr.fireline_intensity_kw_m,
                                pr.heat_per_unit_area_kj_m2, p.canopy_base_height_m,
                                p.canopy_bulk_density_kg_m3, p.stand_height_m, u10 or 0.0,
                                wx.fuel_moisture_1h_pct or 8.0)
                fli_total.append(cr.fireline_intensity_kw_m)
                hpa_total.append(pr.heat_per_unit_area_kj_m2
                                 + cr.crown_fraction_burned * cr.canopy_fuel_load_kg_m2 * 18000.0)
                cfb.append(cr.crown_fraction_burned)
                dirs.append(pr.direction_max_spread_deg)
                vento.append(wx.wind_midflame_ms)
                m1h.append(wx.fuel_moisture_1h_pct)
            ros_passos.append(comp / tempo_eixo if tempo_eixo > 0 and math.isfinite(tempo_eixo) else 0.0)
            cabeca_passos.append(len(cabecas) / sum(1 / c for c in cabecas) if cabecas else 0.0)

        res[f"ros_{cenario}"] = float(np.mean(ros_passos))
        res[f"ros_cabeca_{cenario}"] = float(np.mean(cabeca_passos))
        res[f"fli_mediana_{cenario}"] = float(np.median(fli)) if fli else 0.0
        res[f"fli_total_mediana_{cenario}"] = float(np.median(fli_total)) if fli_total else 0.0
        res[f"hpa_total_mediana_{cenario}"] = float(np.median(hpa_total)) if hpa_total else 0.0
        res[f"cfb_medio_{cenario}"] = float(np.mean(cfb)) if cfb else 0.0
        res[f"frac_torching_{cenario}"] = float(np.mean(torch)) if torch else 0.0
        res[f"vento_midflame_{cenario}"] = float(np.mean(vento)) if vento else 0.0
        res[f"frac_copas_{cenario}"] = float(np.mean(copa_usada)) if copa_usada else 0.0
        if cenario == "sust":
            res["m1h_medio"] = float(np.mean(m1h)) if m1h else None
            # direção média (circular) da máxima propagação prevista
            if dirs:
                s, c = np.mean(np.sin(np.radians(dirs))), np.mean(np.cos(np.radians(dirs)))
                res["dir_prevista"] = math.degrees(math.atan2(s, c)) % 360
    return res


def meteo_resumo(horas, t0, t1) -> dict:
    sel = [w for t, w in horas if t0 - timedelta(minutes=30) <= t <= t1]
    if not sel:
        return {}
    return {
        "vento10m_ms": float(np.mean([w.wind_speed_10m_ms for w in sel])),
        "rajada10m_ms": float(np.mean([w.wind_gust_10m_ms for w in sel])),
        "temp_c": float(np.mean([w.temperature_c for w in sel])),
        "hr_pct": float(np.mean([w.relative_humidity_pct for w in sel])),
    }


def resumo(df: pd.DataFrame, col: str) -> dict:
    ok = df[(df[col] > 0)]
    lr = np.log(ok[col] / ok["ros_obs_m_min"])
    erro_rel = (ok[col] - ok["ros_obs_m_min"]) / ok["ros_obs_m_min"]
    return {
        "n": len(ok), "n_zero": int((df[col] <= 0).sum()),
        "razao_mediana": float(np.exp(lr.median())),
        "MAPE_%": float(100 * erro_rel.abs().mean()),
        "MdAPE_%": float(100 * erro_rel.abs().median()),
        "dentro_35%": float(100 * (erro_rel.abs() <= 0.35).mean()),
        "dentro_x2_%": float(100 * (lr.abs() <= math.log(2)).mean()),
        "spearman": float(ok[[col, "ros_obs_m_min"]].corr(method="spearman").iloc[0, 1]),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--combustivel", default="landscape", choices=["landscape", "cos2015"])
    ap.add_argument("--lfmc", default="climatologia", choices=["climatologia", "borda_chuva"],
                    help="borda_chuva: herbáceo depois da janela fica no valor de dj_max até 50 mm de chuva")
    ap.add_argument("--copas", action="store_true",
                    help="ROS de copas de Cruz et al. (2005) nos píxeis com transição de Van Wagner")
    ap.add_argument("--limite", type=int, default=None, help="só os primeiros N casos (teste)")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    fonte = None
    if args.combustivel == "cos2015":
        from combustivel_2015 import fonte_combustivel_2015
        fonte = fonte_combustivel_2015()

    casos = gpd.read_file(SAIDA / "casos.gpkg", layer="eixos")
    casos["t_ini"] = pd.to_datetime(casos["t_ini"])
    casos["t_fim"] = pd.to_datetime(casos["t_fim"])
    if args.limite:
        casos = casos.head(args.limite)
    fuel_models = load_fuel_models_csv(FUEL_MODELS_CSV)

    linhas = []
    with LandscapeReader(multiband_path=LANDSCAPE) as reader:
        casos = casos.to_crs(reader.crs)
        for nome, g in casos.groupby("fname"):
            dados = le_era5(nome)
            horas = horas_era5(dados)
            fonte_fogo = (lambda a, nd, tr, _n=nome: fonte(_n, a, nd, tr)) if fonte else None
            for _, caso in g.iterrows():
                pixeis, dx = amostra_eixo(reader, caso.geometry, fonte_fogo)
                r = prevê(caso, pixeis, dx, horas, fuel_models, p180(dados, caso["t_ini"].date()),
                          dados=dados, lfmc_modo=args.lfmc, copas=args.copas)
                linhas.append({
                    k: caso[k] for k in ("fname", "id", "year", "qc", "burn_perio", "t_ini",
                                         "t_fim", "duracao_h", "ros_obs_m_min", "spdir_obs",
                                         "dir_eixo", "dist_m")
                } | meteo_resumo(horas, caso["t_ini"].to_pydatetime(), caso["t_fim"].to_pydatetime()) | r)
            log.info("%-30s %3d casos", nome, len(g))

    df = pd.DataFrame(linhas)
    df["erro_dir"] = angulo_diff(df["dir_prevista"], df["spdir_obs"])
    sufixo = args.combustivel
    if args.lfmc != "climatologia":
        sufixo += f"+{args.lfmc}"
    if args.copas:
        sufixo += "+copas"
    destino = SAIDA / f"ros_{sufixo}.csv"
    df.to_csv(destino, index=False)
    log.info("\nGravado %s (%d casos)", destino, len(df))
    for col in ("ros_sust", "ros_rajada", "ros_cabeca_sust"):
        log.info("%-16s %s", col, {k: round(v, 2) for k, v in resumo(df, col).items()})
    log.info("Erro de direção (sust): mediana %.0f°, P75 %.0f°",
             *df["erro_dir"].quantile([0.5, 0.75]))


if __name__ == "__main__":
    main()
