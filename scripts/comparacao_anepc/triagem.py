"""
Triagem no ponto de ignição de cada incêndio, com cada landscape, com o
código atual (`triage_neighbourhood`) e vizinhanças de 50 m (produção) e
300 m (a proposta da validação SGIF). Meteorologia ERA5 da hora do alerta.

    python scripts/comparacao_anepc/triagem.py
Saída: validacao_out/anepc/triagem_ignicao.csv
"""
from __future__ import annotations

import sys
from datetime import timezone
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import anepc_comum as C  # noqa: E402
from comum import horas_era5, le_era5, p180  # noqa: E402
from simula import nome_meteo  # noqa: E402

from fogos_triage.landscape import LandscapeReader  # noqa: E402
from fogos_triage.lfmc_climatologia import lfmc_climatologia  # noqa: E402
from fogos_triage.schemas import Occurrence  # noqa: E402
from fogos_triage.triage import triage_neighbourhood  # noqa: E402

RAIOS = (50, 300)


def main() -> None:
    fms = C.fuel_models()
    linhas = []
    for r in C.le_fogos().itertuples():
        dados = le_era5(nome_meteo(r.codigo))
        wx = min(horas_era5(dados), key=lambda tw: abs((tw[0] - r.alerta).total_seconds()))[1]
        lh, lw = lfmc_climatologia(r.alerta.timetuple().tm_yday, p180(dados, r.alerta.date()))
        occ = Occurrence(external_id=r.codigo, latitude=r.lat, longitude=r.lon,
                         started_at=r.alerta.replace(tzinfo=timezone.utc), status="",
                         district="", municipality=r.concelho, parish="")
        for land in C.LANDSCAPES:
            with LandscapeReader(multiband_path=str(C.caminho_landscape(land, r.codigo))) as rd:
                for raio in RAIOS:
                    viz = rd.sample_neighbourhood(r.lat, r.lon, radius_m=raio)
                    res = triage_neighbourhood(occ, fms, viz, wx, lh, lw)
                    c, g = res.predictions[0], res.predictions[1]
                    linhas.append({
                        "codigo": r.codigo, "concelho": r.concelho, "landscape": land, "raio_m": raio,
                        "modelo": res.fuel_model_used, "categoria": int(getattr(res.priority, "value", res.priority)),
                        "ros": c.ros_m_per_min, "fli": c.fireline_intensity_kw_m, "chama": c.flame_length_m,
                        "ros_rajadas": g.ros_m_per_min, "fli_rajadas": g.fireline_intensity_kw_m,
                        "notas": " | ".join(res.notes),
                    })
    d = pd.DataFrame(linhas)
    d.to_csv(C.SAIDA / "triagem_ignicao.csv", index=False)
    pd.set_option("display.width", 250)
    t = d.pivot_table(index=["concelho"], columns=["raio_m", "landscape"],
                      values=["modelo", "categoria"], aggfunc="first")
    print(t.to_string())


if __name__ == "__main__":
    main()
