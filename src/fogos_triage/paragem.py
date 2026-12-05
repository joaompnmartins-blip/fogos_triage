"""
Paragem da propagação quando a ocorrência fica dominada na fogos.pt
(SIMULATION_COMBATE_NOITE_PLAN.md, Fase 0).

Simular até à extinção do SGIF metia o rescaldo e multiplicava a área por
~3 nos incêndios AA2026: com paragem no 1.º estado dominado, a razão de
área desceu de ×8.1 para ×2.35.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

# Estados da fogos.pt em que o fogo está dominado: 7 Em Resolução,
# 8 Conclusão, 9 Vigilância.
ESTADOS_DOMINADO = frozenset({7, 8, 9})


def hora_dominado(historico: list[tuple[datetime, int]], inicio: datetime) -> Optional[datetime]:
    """Primeira hora ≥ `inicio` em que o fogo está num estado dominado.

    `historico`: (instante, status_code) por ordem cronológica, com o mesmo
    tipo de datetime que `inicio`. Se o fogo já estava dominado no início,
    devolve `inicio`. Uma reativação posterior (de volta a "Em Curso") não
    retoma a propagação: o simulador não sabe onde o fogo reacendeu.
    """
    estado = None
    for t, s in historico:
        if t <= inicio:
            estado = s
            continue
        if estado in ESTADOS_DOMINADO:
            return inicio
        if s in ESTADOS_DOMINADO:
            return t
        estado = s
    if estado in ESTADOS_DOMINADO:
        return inicio
    return None
