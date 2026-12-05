"""
Fase 0 do SIMULATION_COMBATE_NOITE_PLAN.md — estados e meios da fogos.pt.

Entrada: validacao_out/combate_noite/historico_fogospt_100ha.csv, extraído em
só-leitura da BD de produção (alto_minho, tabela occurrence_history) para os
fogos de 2026 do SGIF com ≥ 100 ha.

Por fogo:
- horas do alerta até à 1.ª passagem a "Em Resolução" (7) — o fogo dado
  como dominado — e até à última saída de "Em Curso" (5), contando com
  reativações
- horas até ao fim do SGIF (extinção)
- meios: operacionais/veículos/aéreos à 1 h, 3 h, 6 h e máximos

    python scripts/combate_noite/fase0_meios.py
Saídas: validacao_out/combate_noite/meios_por_fogo.csv, relatorio_meios.txt
"""
from __future__ import annotations

import io
from contextlib import redirect_stdout
from pathlib import Path

import numpy as np
import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
PASTA = RAIZ / "validacao_out" / "combate_noite"
SGIF = RAIZ / "data" / "Registos_Incendios_SGIF_2026.xlsx"
AA = RAIZ / "AA2026" / "AA_2026_1000ha.xlsx"
HORAS_MEIOS = (1, 3, 6, 12, 24)


def le():
    d = pd.read_csv(PASTA / "historico_fogospt_100ha.csv", dtype={"fire_id": str})
    h = d[d.tabela == "hist"].copy()
    for c in ("status_code", "operatives", "vehicles", "aerial", "heli_fight", "plane_fight"):
        h[c] = pd.to_numeric(h[c])
    h["t"] = (pd.to_datetime(h.snapshot_at, format="mixed", utc=True)
              .dt.tz_convert("Europe/Lisbon").dt.tz_localize(None))
    s = pd.read_excel(SGIF)
    s = s[s.AreaTotal_ha >= 100].copy()
    s["fire_id"] = s.Codigo_ANEPC.astype("int64").astype(str)
    for c in ("DataHoraAlerta", "DataHora_Extincao"):
        s[c] = pd.to_datetime(s[c])
    return h.sort_values(["fire_id", "t"]), s.set_index("fire_id")


def por_fogo(h, s) -> pd.DataFrame:
    linhas = []
    for fid, g in h.groupby("fire_id"):
        if fid not in s.index:
            continue
        r = s.loc[fid]
        t0 = r.DataHoraAlerta
        if (g.t.min() - t0).total_seconds() > 3600:  # histórico não apanhou o início
            continue
        hh = lambda t: (t - t0).total_seconds() / 3600 if pd.notna(t) else np.nan  # noqa: E731
        res = g[g.status_code == 7].t.min()
        curso = g[g.status_code == 5]
        # última saída de "Em Curso": o registo seguinte ao último 5
        ult5 = curso.t.max()
        depois = g[g.t > ult5].t.min() if pd.notna(ult5) else pd.NaT
        lin = {"fire_id": fid, "concelho": r.Concelho, "area_ha": r.AreaTotal_ha,
               "h_resolucao": hh(res), "h_fim_curso": hh(depois), "h_extincao": hh(r.DataHora_Extincao),
               "reativacoes": int(((g.status_code == 5) & (g.status_code.shift() == 7)).sum()),
               "op_max": g.operatives.max(), "veic_max": g.vehicles.max(), "aer_max": g.aerial.max(),
               "h_op_max": hh(g.loc[g.operatives.idxmax(), "t"])}
        for x in HORAS_MEIOS:
            ate = g[g.t <= t0 + pd.Timedelta(hours=x)]
            u = ate.iloc[-1] if len(ate) else None
            lin[f"op_{x}h"] = u.operatives if u is not None else 0
            lin[f"aer_{x}h"] = u.aerial if u is not None else 0
        linhas.append(lin)
    return pd.DataFrame(linhas)


def main() -> None:
    h, s = le()
    f = por_fogo(h, s)
    f.to_csv(PASTA / "meios_por_fogo.csv", index=False)
    aa = pd.read_excel(AA)
    aa_ids = set(aa.Codigo.astype(str))
    buf = io.StringIO()
    with redirect_stdout(buf):
        pd.set_option("display.width", 250)
        pd.set_option("display.float_format", lambda v: f"{v:.1f}")
        print(f"Fogos SGIF 2026 ≥ 100 ha: {len(s)}; com histórico da fogos.pt desde o alerta: {len(f)}")
        print(f"  dos 11 AA2026 (≥ 1000 ha): {len(aa_ids & set(f.fire_id))} — "
              f"{', '.join(f[f.fire_id.isin(aa_ids)].concelho)}")
        print("\n-- Horas desde o alerta (medianas; percentis 25–75)")
        for c in ("h_resolucao", "h_fim_curso", "h_extincao"):
            q = f[c].quantile([.25, .5, .75])
            print(f"  {c:12s} {q[.5]:6.1f}  ({q[.25]:.1f}–{q[.75]:.1f})")
        print(f"  fração do tempo alerta→extinção em 'Em Curso' (mediana): "
              f"{(f.h_fim_curso / f.h_extincao).median():.2f}")
        print(f"  fogos com reativação (Em Resolução → Em Curso): {(f.reativacoes > 0).sum()}")
        print("\n-- Por classe de área")
        f["classe"] = pd.cut(f.area_ha, [100, 500, 1000, 1e6], labels=["100–500", "500–1000", "≥1000"])
        print(f.groupby("classe", observed=True)[["area_ha", "h_resolucao", "h_fim_curso", "h_extincao",
                                                  "op_1h", "op_3h", "op_6h", "op_max", "aer_1h", "aer_max"]]
              .median().to_string())
        print("\n-- Meios (medianas, todos)")
        print(f[[f"op_{x}h" for x in HORAS_MEIOS] + ["op_max", "veic_max", "aer_max", "h_op_max"]].median().to_string())
        print("\n-- Correlação de Spearman com a área final")
        print(f[["area_ha", "h_resolucao", "h_fim_curso", "op_1h", "op_3h", "op_max", "aer_max"]]
              .corr("spearman")["area_ha"].round(2).to_string())
        print("\n-- AA2026 com histórico")
        print(f[f.fire_id.isin(aa_ids)][["concelho", "area_ha", "h_resolucao", "h_fim_curso", "h_extincao",
                                          "reativacoes", "op_1h", "op_6h", "op_max", "aer_max"]].to_string(index=False))
    txt = buf.getvalue()
    print(txt)
    (PASTA / "relatorio_meios.txt").write_text(txt)


if __name__ == "__main__":
    main()
