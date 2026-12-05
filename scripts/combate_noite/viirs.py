"""
Crescimento observado dos incêndios AA2026 a partir dos focos VIIRS (FIRMS).

Descarrega os focos VIIRS (S-NPP, NOAA-20, NOAA-21; produto SP até
31-08-2026, NRT depois) numa caixa à volta de cada perímetro final, do dia do
alerta ao dia da extinção. Cache em validacao_out/combate_noite/viirs/.

Área "observada" em cada passagem do satélite: união dos píxeis dos focos
detetados até essa passagem (quadrados de 375 m), dentro do perímetro
final. É uma aproximação: a área sobe aos saltos (duas a seis passagens
por dia) e não chega a 100 % quando há partes ardidas entre passagens.
Por isso dá-se também em fração da área final.

    FIRMS_MAP_KEY=... python scripts/combate_noite/viirs.py
Saída: validacao_out/combate_noite/viirs_crescimento.csv
"""
from __future__ import annotations

import io
import os
import sys
import time
from datetime import timedelta
from pathlib import Path

import geopandas as gpd
import httpx
import pandas as pd
import shapely

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "scripts" / "comparacao_anepc"))
import anepc_comum as C  # noqa: E402

from fogos_triage.solar import lisboa_para_utc  # noqa: E402

PASTA = RAIZ / "validacao_out" / "combate_noite" / "viirs"
URL = "https://firms.modaps.eosdis.nasa.gov/api/area/csv/{key}/{src}/{bbox}/{dias}/{data}"
SATELITES = ("VIIRS_SNPP", "VIIRS_NOAA20", "VIIRS_NOAA21")
FIM_SP = pd.Timestamp("2026-08-31")
MEIO_PIXEL_M = 187.5
MARGEM_M = 3000


def descarrega(codigo: str, bbox: str, ini: pd.Timestamp, fim: pd.Timestamp, chave: str) -> pd.DataFrame:
    cache = PASTA / f"{codigo}.csv"
    if cache.exists():
        return pd.read_csv(cache)
    partes = []
    with httpx.Client(timeout=120) as cl:
        for sat in SATELITES:
            d = ini
            while d <= fim:
                dias = min(5, (fim - d).days + 1)
                src = f"{sat}_{'SP' if d + timedelta(days=dias - 1) <= FIM_SP else 'NRT'}"
                if d <= FIM_SP < d + timedelta(days=dias - 1):  # bloco a cavalo: parte-se
                    dias = (FIM_SP - d).days + 1
                    src = f"{sat}_SP"
                r = cl.get(URL.format(key=chave, src=src, bbox=bbox, dias=dias, data=d.date().isoformat()))
                r.raise_for_status()
                if r.text.strip() and not r.text.startswith("Invalid"):
                    x = pd.read_csv(io.StringIO(r.text))
                    if len(x):
                        x["fonte"] = src
                        partes.append(x)
                d += timedelta(days=dias)
                time.sleep(0.5)
    out = pd.concat(partes, ignore_index=True) if partes else pd.DataFrame()
    out.to_csv(cache, index=False)
    return out


def crescimento(f, focos: pd.DataFrame) -> pd.DataFrame:
    obs = C.perimetro_final(f.codigo)
    if focos.empty:
        return pd.DataFrame()
    t_utc = pd.to_datetime(focos.acq_date + " " + focos.acq_time.astype(int).astype(str).str.zfill(4),
                           format="%Y-%m-%d %H%M", utc=True)
    focos = focos.assign(t=t_utc.dt.tz_convert("Europe/Lisbon").dt.tz_localize(None))
    alerta_utc = lisboa_para_utc(f.alerta.to_pydatetime())
    g = gpd.GeoDataFrame(focos, geometry=gpd.points_from_xy(focos.longitude, focos.latitude),
                         crs="EPSG:4326").to_crs(C.CRS_PT)
    g = g[g.t >= f.alerta - pd.Timedelta(hours=1)]
    g["px"] = g.geometry.buffer(MEIO_PIXEL_M, cap_style="square")
    linhas, acum = [], shapely.Polygon()
    for t, s in g.sort_values("t").groupby("t"):
        acum = shapely.union_all([acum, *s.px.values])
        dentro = acum.intersection(obs).area
        linhas.append({"codigo": f.codigo, "concelho": f.concelho, "t": t,
                       "h": (t - f.alerta).total_seconds() / 3600, "satelite": s.fonte.iloc[0],
                       "n_focos": len(s), "frp_soma": s.frp.sum(),
                       "area_viirs_ha": dentro / 1e4, "frac_final": dentro / obs.area,
                       "fora_ha": (acum.area - dentro) / 1e4})
    _ = alerta_utc
    return pd.DataFrame(linhas)


def main() -> None:
    chave = os.environ.get("FIRMS_MAP_KEY")
    if not chave:
        sys.exit("Falta FIRMS_MAP_KEY no ambiente")
    PASTA.mkdir(parents=True, exist_ok=True)
    tudo = []
    for f in C.le_fogos().itertuples():
        obs = C.perimetro_final(f.codigo)
        b = gpd.GeoSeries([obs.buffer(MARGEM_M)], crs=C.CRS_PT).to_crs("EPSG:4326").total_bounds
        bbox = ",".join(f"{v:.4f}" for v in b)
        fim = max(f.extincao, f.alerta + pd.Timedelta(days=3)).normalize() + pd.Timedelta(days=1)
        focos = descarrega(f.codigo, bbox, f.alerta.normalize(), fim, chave)
        c = crescimento(f, focos)
        tudo.append(c)
        u = c.iloc[-1] if len(c) else None
        print(f"{f.concelho:20s} {len(focos):5d} focos, {len(c):3d} passagens; "
              + (f"última às {u.h:.1f} h: {u.area_viirs_ha:.0f} ha ({100 * u.frac_final:.0f}% da final)" if u is not None else "sem focos"))
    pd.concat(tudo, ignore_index=True).to_csv(PASTA.parent / "viirs_crescimento.csv", index=False)


if __name__ == "__main__":
    main()
