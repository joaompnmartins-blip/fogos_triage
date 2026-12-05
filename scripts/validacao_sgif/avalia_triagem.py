"""
Avaliação fixa da triagem contra o SGIF 2026 — correr antes de cada deploy
que mexa na triagem (PORTUGAL_PLAN.md, T3).

Corre a `triage_neighbourhood` do código local (o que vai para produção),
com o raio atual (`triage.NEIGHBOURHOOD_RADIUS_M`), sobre as vizinhanças já
preparadas por prepara.py:
- validacao_out/sgif_vizinhancas.pkl         coordenada final da ocorrência
- validacao_out/sgif_vizinhancas_coord1.pkl  coordenada da 1.ª triagem

e compara com a área final do SGIF: AUC da FLI, recall/precisão das
categorias ≥ 2 e ≥ 3, fogos ≥ 100 ha dados como não combustível, e a
distribuição das classes de extinção de Alexander por classe de área.

Referência (2026-11-22, VALIDACAO_TRIAGEM_SGIF_2026.md, maioria a 300 m):
AUC ≥100 ha 0.81 na coordenada final e 0.67 na 1.ª. Uma alteração que desça
disto deve ser explicada antes de ir para produção.

    python scripts/validacao_sgif/avalia_triagem.py
Saída: validacao_out/sgif_avaliacao.txt (e .csv com a triagem por fogo)
"""
from __future__ import annotations

import io
import pickle
import sys
from contextlib import redirect_stdout
from datetime import timezone
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "src"))
sys.path.insert(0, str(Path(__file__).parent))

from analisa import SGIF, metricas  # noqa: E402
from fogos_triage import triage  # noqa: E402
from fogos_triage.extincao import classe_extincao  # noqa: E402
from fogos_triage.fuel_models import load_fuel_models_csv  # noqa: E402
from fogos_triage.schemas import Occurrence  # noqa: E402

SAIDA = RAIZ / "validacao_out"
ENTRADAS = {"final": SAIDA / "sgif_vizinhancas.pkl", "1.a": SAIDA / "sgif_vizinhancas_coord1.pkl"}
REFERENCIA_AUC100 = {"final": 0.81, "1.a": 0.67}


def corre(pkl: Path, fms) -> pd.DataFrame:
    dados = pickle.loads(pkl.read_bytes())
    dados.pop("_cache_p180", None)
    raio = int(triage.NEIGHBOURHOOD_RADIUS_M)
    linhas = []
    for fid, d in dados.items():
        viz = {int(k): v for k, v in d["viz"].items()}
        if raio not in viz:
            raise SystemExit(f"{pkl.name} não tem vizinhanças a {raio} m — refazer prepara.py")
        wx = d["wx"]
        occ = Occurrence(external_id=fid, latitude=0.0, longitude=0.0,
                         started_at=wx.timestamp.astimezone(timezone.utc), status="",
                         district="", municipality="", parish="")
        try:
            r = triage.triage_neighbourhood(occ, fms, viz[raio], wx, d["live_h"], d["live_w"])
        except Exception as exc:
            print(f"{fid}: {exc}")
            continue
        c = r.predictions[0]
        linhas.append({"fire_id": fid, "fm": r.fuel_model_used, "ros": c.ros_m_per_min,
                       "fli": c.fireline_intensity_kw_m, "cat": int(r.priority.value),
                       "ext": classe_extincao(c.fireline_intensity_kw_m),
                       "copas_aviso": c.fire_type.value in ("torching", "crowning")})
    return pd.DataFrame(linhas)


def main() -> None:
    fms = load_fuel_models_csv(RAIZ / "data" / "fuel_models_pt.csv")
    sgif = pd.read_excel(SGIF, "SGIF_2026", dtype={"Codigo_ANEPC": str})[["Codigo_ANEPC", "AreaTotal_ha"]]
    buf = io.StringIO()
    tabelas = []
    with redirect_stdout(buf):
        print(f"Triagem local, raio {triage.NEIGHBOURHOOD_RADIUS_M:.0f} m, contra a área final do SGIF 2026\n")
        for nome, pkl in ENTRADAS.items():
            if not pkl.exists():
                print(f"[{nome}] falta {pkl} — correr prepara.py")
                continue
            t = corre(pkl, fms).merge(sgif, left_on="fire_id", right_on="Codigo_ANEPC")
            t.to_csv(SAIDA / f"sgif_avaliacao_{nome.replace('.', '')}.csv", index=False)
            m = metricas(f"coordenada {nome}", t.fm, t.fli, t.cat, t.AreaTotal_ha)
            m["copas_aviso_%"] = 100 * t.copas_aviso.mean()
            tabelas.append(m)
            ref = REFERENCIA_AUC100[nome]
            print(f"[{nome}] {len(t)} fogos; AUC ≥100 ha {m['AUC_100']:.2f} (referência {ref:.2f})"
                  + ("  ⚠ ABAIXO DA REFERÊNCIA" if m["AUC_100"] < ref - 0.02 else ""))
            cls = pd.cut(t.AreaTotal_ha, [0, 1, 10, 100, 1e7], right=False,
                         labels=["<1 ha", "1–10 ha", "10–100 ha", "≥100 ha"])
            print("  classe de extinção de Alexander (% por classe de área):")
            print(pd.crosstab(cls, t.ext, normalize="index").mul(100).round(1).to_string()
                  .replace("\n", "\n    ").join(["    ", ""]))
            print()
        pd.set_option("display.width", 220)
        print(pd.DataFrame(tabelas).set_index("regra").round(2).to_string())
    txt = buf.getvalue()
    print(txt)
    (SAIDA / "sgif_avaliacao.txt").write_text(txt)


if __name__ == "__main__":
    main()
