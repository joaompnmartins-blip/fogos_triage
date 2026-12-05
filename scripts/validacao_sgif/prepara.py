"""
Prepara a repetição offline da triagem sobre os incêndios do SGIF 2026.

Para cada ocorrência do SGIF com triagem na BD de produção (ambiente
Railway `alto_minho`):
- vizinhanças do landscape de produção (Landscape_COS_2025) a 50, 150 e
  300 m (LandscapeReader.sample_neighbourhood);
- a meteo Open-Meteo que o worker gravou na primeira triagem
  (weather_snapshots, exportado para CSV);
- a precipitação acumulada a 180 dias (arquivo Open-Meteo, em cache por
  célula de 0.5° e semana) para a climatologia de LFMC.

Entradas (exportadas da BD em modo só-leitura, ver memória do projeto):
    --triagens CSV com fire_id, latitude, longitude, t1, … (1.ª triagem)
    --meteo    CSV com a 1.ª weather_snapshot open_meteo por fire_id

Saída: validacao_out/sgif_vizinhancas.pkl (ou --saida). Com --coords usa as
coordenadas da 1.ª triagem (triage_results.latitude/longitude): a fogos.pt
corrige muitas vezes a localização depois, e a 1.ª coordenada é
frequentemente o centro da localidade.

    python scripts/validacao_sgif/prepara.py --triagens … --meteo …
"""
from __future__ import annotations

import argparse
import asyncio
import pickle
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "src"))

from fogos_triage.landscape import LandscapeReader  # noqa: E402
from fogos_triage.lfmc_climatologia import lfmc_climatologia  # noqa: E402
from fogos_triage.schemas import WeatherConditions  # noqa: E402
from fogos_triage.weather import fetch_precipitation_sum  # noqa: E402

SGIF = RAIZ / "data" / "Registos_Incendios_SGIF_2026.xlsx"
LANDSCAPE = RAIZ / "data" / "landscape_pt" / "Landscape_COS_2025_cog.tif"
SAIDA = RAIZ / "validacao_out" / "sgif_vizinhancas.pkl"
RAIOS_M = (50.0, 150.0, 300.0)


def _f(x, omissao=0.0):
    return omissao if pd.isna(x) else float(x)


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--triagens", required=True)
    ap.add_argument("--meteo", required=True)
    ap.add_argument("--coords", default=None,
                    help="CSV fire_id,tlat,tlon: coordenadas da 1.ª triagem (por omissão, as finais)")
    ap.add_argument("--saida", default=str(SAIDA))
    args = ap.parse_args()
    saida_path = Path(args.saida)

    tri = pd.read_csv(args.triagens, dtype={"fire_id": str})
    tri = tri.loc[:, ~tri.columns.duplicated()]
    met = pd.read_csv(args.meteo, dtype={"fire_id": str}).set_index("fire_id")
    sgif = pd.read_excel(SGIF, "SGIF_2026", dtype={"Codigo_ANEPC": str})
    j = sgif.merge(tri[tri["p1"].notna()], left_on="Codigo_ANEPC", right_on="fire_id")
    j = j[j["fire_id"].isin(met.index)]
    if args.coords:
        c = pd.read_csv(args.coords, dtype={"fire_id": str}).dropna(subset=["tlat", "tlon"])
        j = j.merge(c[["fire_id", "tlat", "tlon"]], on="fire_id")
        j["latitude"], j["longitude"] = j["tlat"], j["tlon"]
    print(f"{len(j)} ocorrências SGIF com triagem e meteo")

    saida = pickle.loads(saida_path.read_bytes()) if saida_path.exists() else {}
    cache_p180: dict = saida.pop("_cache_p180", {})
    inicio = time.time()
    with LandscapeReader(multiband_path=str(LANDSCAPE)) as rd:
        for k, r in enumerate(j.itertuples()):
            if r.fire_id in saida:
                continue
            m = met.loc[r.fire_id]
            ts = pd.Timestamp(m["forecast_for"] if pd.notna(m["forecast_for"]) else r.t1)
            ts = ts.tz_convert("UTC").to_pydatetime()
            wx = WeatherConditions(
                timestamp=ts, temperature_c=_f(m["temperature_c"], 25.0),
                relative_humidity_pct=_f(m["relative_humidity_pct"], 50.0),
                wind_speed_10m_ms=_f(m["wind_speed_ms"], 3.0),
                wind_gust_10m_ms=_f(m["wind_gust_ms"], _f(m["wind_speed_ms"], 3.0) * 1.5),
                wind_direction_deg=_f(m["wind_direction_deg"]),
                precipitation_mm_24h=_f(m["precipitation_24h_mm"]),
                cloud_cover_pct=_f(m["cloud_cover_pct"], 30.0),
            )
            chave = (round(r.latitude * 2) / 2, round(r.longitude * 2) / 2, ts.isocalendar()[:2])
            if chave not in cache_p180:
                cache_p180[chave] = await fetch_precipitation_sum(r.latitude, r.longitude, ts)
            p180 = cache_p180[chave]
            live_h, live_w = lfmc_climatologia(ts.timetuple().tm_yday, p180) if p180 is not None else (None, None)
            saida[r.fire_id] = {
                "viz": {raio: rd.sample_neighbourhood(r.latitude, r.longitude, radius_m=raio)
                        for raio in RAIOS_M},
                "wx": wx, "live_h": live_h, "live_w": live_w, "p180": p180,
            }
            if k % 200 == 0:
                print(f"{k}/{len(j)}  {time.time() - inicio:.0f}s  p180 em cache: {len(cache_p180)}", flush=True)
                saida_path.write_bytes(pickle.dumps({**saida, "_cache_p180": cache_p180}))
    saida_path.write_bytes(pickle.dumps({**saida, "_cache_p180": cache_p180}))
    print(f"feito: {len(saida)} em {time.time() - inicio:.0f}s")


if __name__ == "__main__":
    asyncio.run(main())
