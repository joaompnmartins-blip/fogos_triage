"""
Regras de escolha do combustível da triagem, medidas contra o SGIF 2026.

Lê validacao_out/sgif_vizinhancas.pkl (prepara.py) e corre, para cada
ocorrência, a triagem do código em produção (triage.py do HEAD, carregado
do git — sem o fogo de copas novo, que ainda não está commitado) com
várias regras de escolha do combustível. Todas passam pela mesma
`triage_neighbourhood`: a regra só decide que píxeis lhe entram.

Regras (R = raio da vizinhança, m):
- todos_R        maioria sobre todos os píxeis (regra atual com R=50)
- ardiveis_R     maioria só sobre os píxeis que ardem (se houver algum)
- mediana_R      píxel de ROS mediano entre os que ardem (regra antiga,
                 anterior a 96c6395): entram só os píxeis do seu modelo

Guarda também a fração de píxeis ardíveis por raio, para as regras
híbridas ("ardíveis se pelo menos X% arder") se calcularem depois.

Saída: validacao_out/sgif_regras.csv

    python scripts/validacao_sgif/avalia_regras.py [--codigo head|local]
"""
from __future__ import annotations

import argparse
import importlib.util
import pickle
import subprocess
import sys
import time
from datetime import timezone
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "src"))

from fogos_triage.engine import predict_surface_fire  # noqa: E402
from fogos_triage.fuel_models import load_fuel_models_csv, normalize_fuel_model_num  # noqa: E402
from fogos_triage.schemas import Occurrence  # noqa: E402
from fogos_triage.weather import derive_fire_weather  # noqa: E402

ENTRADA = RAIZ / "validacao_out" / "sgif_vizinhancas.pkl"
SAIDA = RAIZ / "validacao_out" / "sgif_regras.csv"
FUEL_MODELS_CSV = RAIZ / "data" / "fuel_models_pt.csv"


def carrega_triage(codigo: str):
    """triage.py local, ou o do HEAD (o que está em produção) como submódulo."""
    if codigo == "local":
        from fogos_triage import triage
        return triage
    fonte = subprocess.run(["git", "show", "HEAD:src/fogos_triage/triage.py"], cwd=RAIZ,
                           capture_output=True, text=True, check=True).stdout
    destino = Path(__file__).parent / "_triage_head.py"
    destino.write_text(fonte)
    spec = importlib.util.spec_from_file_location("fogos_triage._triage_head", destino)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def ardiveis(terrenos, fms):
    out = []
    for t in terrenos:
        fm = fms.get(normalize_fuel_model_num(t.fuel_model_num))
        if fm is not None and not fm.is_empty:
            out.append((t, fm))
    return out


def mediana_ros(terrenos, fms, wx_raw, live_h, live_w):
    """Regra antiga: modelo do píxel de ROS mediano entre os que ardem."""
    res = []
    for t, fm in ardiveis(terrenos, fms):
        wx = derive_fire_weather(wx_raw, stand_height_m=t.stand_height_m or 0.0,
                                 canopy_cover_pct=t.canopy_cover_pct or 0.0,
                                 has_overstory=(t.canopy_cover_pct or 0) > 10,
                                 live_h_pct=live_h, live_w_pct=live_w, fuel_bed_depth_ft=fm.depth)
        try:
            res.append((predict_surface_fire(fm, t, wx, "").ros_m_per_min, fm.num))
        except Exception:
            continue
    if not res:
        return terrenos
    res.sort()
    num = res[len(res) // 2][1]
    return [t for t in terrenos if normalize_fuel_model_num(t.fuel_model_num) == num]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--codigo", default="head", choices=["head", "local"])
    ap.add_argument("--limite", type=int, default=None)
    ap.add_argument("--entrada", default=str(ENTRADA))
    ap.add_argument("--saida", default=str(SAIDA))
    args = ap.parse_args()

    triage = carrega_triage(args.codigo)
    fms = load_fuel_models_csv(FUEL_MODELS_CSV)
    dados = pickle.loads(Path(args.entrada).read_bytes())
    dados.pop("_cache_p180", None)

    linhas = []
    inicio = time.time()
    for k, (fid, d) in enumerate(dados.items()):
        if args.limite and k >= args.limite:
            break
        wx, lh, lw = d["wx"], d["live_h"], d["live_w"]
        occ = Occurrence(external_id=fid, latitude=0.0, longitude=0.0,
                         started_at=wx.timestamp.astimezone(timezone.utc), status="",
                         district="", municipality="", parish="")
        linha = {"fire_id": fid}
        for raio, terrenos in d["viz"].items():
            r = int(raio)
            arde = ardiveis(terrenos, fms)
            linha[f"frac_ardivel_{r}"] = len(arde) / len(terrenos) if terrenos else 0.0
            variantes = {f"todos_{r}": terrenos,
                         f"ardiveis_{r}": [t for t, _ in arde] or terrenos}
            if r <= 150:
                variantes[f"mediana_{r}"] = mediana_ros(terrenos, fms, wx, lh, lw)
            for nome, ts in variantes.items():
                try:
                    res = triage.triage_neighbourhood(occ, fms, ts, wx, lh, lw)
                except Exception as exc:
                    print(f"{fid} {nome}: {exc}")
                    continue
                c = res.predictions[0]
                linha[f"{nome}_fm"] = res.fuel_model_used
                linha[f"{nome}_ros"] = c.ros_m_per_min
                linha[f"{nome}_fli"] = c.fireline_intensity_kw_m
                linha[f"{nome}_cat"] = int(res.priority.value if hasattr(res.priority, "value") else res.priority)
        linhas.append(linha)
        if k % 250 == 0:
            print(f"{k}/{len(dados)}  {time.time() - inicio:.0f}s", flush=True)

    pd.DataFrame(linhas).to_csv(args.saida, index=False)
    print(f"feito: {len(linhas)} em {time.time() - inicio:.0f}s → {args.saida}")


if __name__ == "__main__":
    main()
