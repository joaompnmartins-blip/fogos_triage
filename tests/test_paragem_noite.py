"""
Testes da paragem em "Em Resolução" e da correção noturna da humidade do
morto fino (weather + solar).

    python tests/test_paragem_noite.py
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fogos_triage.paragem import hora_dominado  # noqa: E402
from fogos_triage.solar import elevacao_solar, lisboa_para_utc  # noqa: E402
from fogos_triage.weather import estimate_fine_dead_moisture_pct  # noqa: E402

ok = falhas = 0


def check(nome, cond):
    global ok, falhas
    print(f"  [{'OK' if cond else 'FAIL'}] {nome}")
    if cond:
        ok += 1
    else:
        falhas += 1


t0 = datetime(2026, 8, 1, 12, tzinfo=timezone.utc)
print("=== Paragem em 'Em Resolução' ===")
h = [(t0 - timedelta(hours=1), 5), (t0 + timedelta(hours=3), 7), (t0 + timedelta(hours=5), 5)]
check("para na 1.ª passagem a 7 depois do início", hora_dominado(h, t0) == t0 + timedelta(hours=3))
check("já dominado no início → devolve o início", hora_dominado([(t0 - timedelta(hours=1), 7)], t0) == t0)
check("sempre em curso → None", hora_dominado([(t0, 5), (t0 + timedelta(hours=2), 6)], t0) is None)
check("vigilância também conta", hora_dominado([(t0 + timedelta(hours=1), 9)], t0) == t0 + timedelta(hours=1))

print("\n=== Noite na humidade do morto fino ===")
check("hora de verão: 14 h em Lisboa = 13 h UTC", lisboa_para_utc(datetime(2026, 8, 1, 14)).hour == 13)
check("hora de inverno: 14 h = 14 h UTC", lisboa_para_utc(datetime(2026, 1, 15, 14)).hour == 14)
check("sol acima ao meio-dia de agosto", elevacao_solar(datetime(2026, 8, 1, 14)) > 60)
check("sol abaixo às 23 h", elevacao_solar(datetime(2026, 8, 1, 23)) < 0)
dia = estimate_fine_dead_moisture_pct(20, 60, 0, dia=True)
noite = estimate_fine_dead_moisture_pct(20, 60, 0, dia=False)
check(f"céu limpo: noite sem o desconto de sol (dia {dia:.1f}, noite {noite:.1f})", abs(noite - dia - 2.0) < 1e-6)
check("por omissão (dia=True) igual ao comportamento antigo", estimate_fine_dead_moisture_pct(20, 60, 0) == dia)

print(f"\n{'=' * 40}\nRESULTADO: {ok} passados, {falhas} falhados\n{'=' * 40}")
sys.exit(1 if falhas else 0)
