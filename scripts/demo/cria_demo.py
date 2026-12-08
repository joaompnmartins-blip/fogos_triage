"""
Ficheiros para recriar um incêndio real no Simulador Livre (demonstração).

A partir da lista de incêndios ≥ 1000 ha de 2026 (`AA2026/AA_2026_1000ha.xlsx`)
e da série ERA5 em cache (`validacao_out/cache_era5/aa2026_<código>.json`,
descarregada do arquivo Open-Meteo se faltar), escreve em `demo/<nome>/`:

- `ignicao.geojson`: ponto de ignição (coordenada do alerta), para o botão
  "Importar";
- `meteo_rajadas.wxs`: Weather Stream (FARSITE, METRIC), hora 0 = hora do
  alerta arredondada. O WindSpd é a RAJADA: o .WXS não tem coluna de rajada
  e o simulador ignora "Usar rajadas" com .WXS; pôr a rajada na coluna do
  vento dá o mesmo que a opção (rajadas é a omissão validada no PT-FireSprd);
- `meteo_sustentado.wxs`: o mesmo com o vento sustentado;
- `humidades.fms`: Initial Fuel Moistures por modelo de combustível. Mortas
  de Simard à hora 0; vivas da climatologia borda_chuva para a data. ATENÇÃO:
  o simulador usa-as constantes em toda a simulação (sem ciclo dia/noite);
- `LEIA-ME.txt`: como usar.

    python scripts/demo/cria_demo.py [--codigo 20261314087] [--horas 30]
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "src"))
sys.path.insert(0, str(RAIZ / "scripts" / "validacao_ptfiresprd"))
sys.path.insert(0, str(RAIZ / "scripts" / "comparacao_anepc"))

from anepc_comum import le_fogos  # noqa: E402  (ignição em WGS84 a partir do x/y)
from comum import era5_fogo, horas_era5  # noqa: E402

from fogos_triage.lfmc_climatologia import lfmc_borda_chuva  # noqa: E402
from fogos_triage.weather import derive_fire_weather  # noqa: E402

LISTA = RAIZ / "AA2026" / "AA_2026_1000ha.xlsx"
FUEL_MODELS_CSV = RAIZ / "data" / "fuel_models_pt.csv"


def _nome(r) -> str:
    base = f"{r['Concelho']}_{pd.Timestamp(r['Data Alerta']):%Y%m%d}"
    return base.replace(" ", "_").replace("-", "_")


def _linha_wxs(w, vento_kmh: float, pcp: float) -> str:
    t = w.timestamp
    return (f"{t.year} {t.month} {t.day} {t.hour:02d}00 {round(w.temperature_c)} "
            f"{round(w.relative_humidity_pct)} {pcp:.1f} {round(vento_kmh)} "
            f"{round(w.wind_direction_deg) % 360} {round(w.cloud_cover_pct)}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--codigo", default="20261314087", help="código SGIF/ANEPC (omissão: Portel)")
    ap.add_argument("--horas", type=int, default=30, help="horas de meteorologia no .WXS")
    args = ap.parse_args()

    aa = pd.read_excel(LISTA)
    r = aa[aa["Codigo"].astype(str) == args.codigo]
    if r.empty:
        sys.exit(f"código {args.codigo} não está em {LISTA.name}")
    r = r.iloc[0]
    # As colunas lat/lon do Excel vêm estragadas; le_fogos usa o x/y, como
    # a validação.
    f = le_fogos().set_index("codigo").loc[args.codigo]
    alerta, lat, lon = f["alerta"].to_pydatetime(), float(f["lat"]), float(f["lon"])
    nome = _nome(r)
    saida = RAIZ / "demo" / nome
    saida.mkdir(parents=True, exist_ok=True)

    dados = era5_fogo(f"aa2026_{args.codigo}", round(lat, 4), round(lon, 4),
                      alerta.date(), alerta.date() + timedelta(days=math.ceil(args.horas / 24) + 1))
    # Hora 0: a hora cheia mais próxima do alerta (como a validação, que
    # começa na 1.ª hora ≥ alerta − 30 min).
    t0 = alerta - timedelta(minutes=30)
    serie = [w for t, w in horas_era5(dados) if t >= t0][:args.horas + 1]
    if len(serie) < args.horas + 1:
        sys.exit(f"a cache ERA5 só tem {len(serie) - 1} h depois do alerta")
    pcp = dados["horario"]["hourly"]["precipitation"]
    tempos = dados["horario"]["hourly"]["time"]
    pcp_h = {datetime.fromisoformat(t): (v or 0.0) for t, v in zip(tempos, pcp)}

    cab = ["RAWS_ELEVATION: {:.0f}".format(dados["horario"].get("elevation", 0)), "RAWS_UNITS: METRIC",
           "Year Mth Day Time Temp RH HrlyPcp WindSpd WindDir CloudCov"]
    for ficheiro, vento in (("meteo_rajadas.wxs", lambda w: w.wind_gust_10m_ms * 3.6),
                            ("meteo_sustentado.wxs", lambda w: w.wind_speed_10m_ms * 3.6)):
        linhas = cab + [_linha_wxs(w, vento(w), pcp_h.get(w.timestamp, 0.0)) for w in serie]
        (saida / ficheiro).write_text("\n".join(linhas) + "\n")

    # Humidade viva do dia (borda_chuva, como o simulador) e mortas à hora 0.
    chuva = [(date.fromisoformat(t), v or 0.0) for t, v in
             zip(dados["chuva"]["daily"]["time"], dados["chuva"]["daily"]["precipitation_sum"])
             if date.fromisoformat(t) <= alerta.date()]
    live_h, live_w, p180 = lfmc_borda_chuva(alerta.date(), chuva[-181:])
    w0 = derive_fire_weather(serie[0], live_h_pct=live_h, live_w_pct=live_w)
    m1, m10, m100 = w0.fuel_moisture_1h_pct, w0.fuel_moisture_10h_pct, w0.fuel_moisture_100h_pct
    modelos = pd.read_csv(FUEL_MODELS_CSV)["FMNum"].astype(int).tolist()
    fms = ["! FuelMod 1Hour 10Hour 100Hour LiveH LiveW 1000Hour",
           f"! {nome}: mortas de Simard às {serie[0].timestamp:%d/%m %H:%M} "
           f"({serie[0].temperature_c:.0f} °C, {serie[0].relative_humidity_pct:.0f}%); "
           f"vivas borda_chuva (P180 = {p180:.0f} mm)"]
    linha = f"{round(m1)} {round(m10)} {round(m100)} {round(live_h)} {round(live_w)} {round(m100) + 2}"
    fms += [f"0 {linha}"] + [f"{m} {linha}" for m in modelos if m != 98]
    (saida / "humidades.fms").write_text("\n".join(fms) + "\n")

    (saida / "ignicao.geojson").write_text(json.dumps({
        "type": "FeatureCollection",
        "features": [{"type": "Feature",
                      "properties": {"nome": nome, "alerta": alerta.isoformat(),
                                     "area_final_ha": round(float(r["Área Total"]), 1)},
                      "geometry": {"type": "Point", "coordinates": [round(lon, 6), round(lat, 6)]}}],
    }, ensure_ascii=False, indent=1))

    ext = f["extincao"].strftime("%d/%m/%Y %H:%M")
    (saida / "LEIA-ME.txt").write_text(f"""Demonstração: {r['Local']} ({r['Freguesia']}, {r['Concelho']}, {r['Distrito']})
Código {args.codigo}. Alerta {alerta:%d/%m/%Y %H:%M}. Área final {float(r['Área Total']):.0f} ha. Extinção {ext}.
Ignição {lat:.5f}, {lon:.5f}.

Simulador Livre:
1. "Importar" → ignicao.geojson (ponto de ignição).
2. Weather Stream (.WXS) → meteo_rajadas.wxs. A hora 0 é {serie[0].timestamp:%d/%m %H:%M}
   (hora local); o ficheiro cobre {args.horas} h. O vento já é a rajada: a opção
   "Usar rajadas" não se aplica com .WXS. meteo_sustentado.wxs tem o vento médio.
3. Humidades iniciais (.FMS): opcional. Sem .FMS, as mortas seguem a meteorologia
   hora a hora (Simard) e as vivas vêm da climatologia para a data do .WXS.
   Com humidades.fms ficam fixas em toda a simulação (sem a subida noturna):
   {round(m1)}/{round(m10)}/{round(m100)} % mortas, {round(live_h)}/{round(live_w)} % vivas.
4. Duração: 6 h para uma demonstração rápida; até 24 h a 10 m (alguns minutos);
   acima de 24 h corre a 30 m.

Meteorologia: reanálise ERA5 (arquivo Open-Meteo) no ponto de ignição.
""")
    print(f"escrito em {saida}")
    for f in sorted(saida.iterdir()):
        print(" ", f.name)


if __name__ == "__main__":
    main()
