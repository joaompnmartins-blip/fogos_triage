"""
Classes de capacidade de extinção pela intensidade da frente de chamas
(ver LIMIARES_EXTINCAO.md na raiz do repositório).

- Alexander & Lanoville (1989) / Alexander & De Groot (1988): 5 classes,
  esquema por omissão, o mais usado na Europa e em Portugal.
- Andrews & Rothermel (1982), "hauling chart" do BehavePlus: 4 classes.
  São as categorias tácticas que o projeto já usava pela chama
  (1.2 / 2.4 / 3.4 m).

Intervalos fechados à esquerda: [lim_inf, lim_sup). Os limiares referem-se
à cabeça do fogo; nos flancos e na cauda a intensidade é muito menor e
classifica-se à parte.

Funciona com escalares e com arrays (grelhas), via numpy.
"""
from __future__ import annotations

import numpy as np

# Limites inferiores das classes 2..n (kW/m)
LIMIARES_ALEXANDER = (500.0, 2000.0, 4000.0, 10000.0)
LIMIARES_ANDREWS_ROTHERMEL = (346.0, 1730.0, 3460.0)

ESQUEMAS = {
    "alexander": LIMIARES_ALEXANDER,
    "andrews_rothermel": LIMIARES_ANDREWS_ROTHERMEL,
}
ESQUEMA_OMISSAO = "alexander"

# (nome curto, capacidade de extinção) por classe
CLASSES_ALEXANDER = {
    1: ("Muito baixa", "Ataque direto à cabeça por pessoal apeado com ferramenta manual; "
                       "as linhas manuais seguram."),
    2: ("Baixa/moderada", "Demasiado intenso para ferramenta manual na cabeça; ataque direto "
                          "eficaz com água (VLCI/VFCI) e máquinas de rasto."),
    3: ("Elevada", "Ataque à cabeça só com meios aéreos, sobretudo com retardante; meios "
                   "terrestres pelos flancos. Início de focos secundários e copas passivo."),
    4: ("Muito elevada", "Controlo da cabeça improvável, mesmo com meios aéreos; estratégia "
                         "indireta: flancos, contrafogo/fogo tático, pontos de ancoragem."),
    5: ("Extrema", "Copas ativo, projeções a longa distância, comportamento eruptivo; supressão "
                   "na frente ineficaz. Prioridade: segurança, pessoas e bens."),
}
CLASSES_ANDREWS_ROTHERMEL = {
    1: ("Baixa", "Pessoal com ferramenta manual na cabeça e nos flancos."),
    2: ("Moderada", "Máquinas, veículos com água, retardante."),
    3: ("Elevada", "Problemas sérios de controlo: arborescência, copas, projeções."),
    4: ("Muito elevada", "Controlo da cabeça ineficaz."),
}
DESCRICOES = {
    "alexander": CLASSES_ALEXANDER,
    "andrews_rothermel": CLASSES_ANDREWS_ROTHERMEL,
}


def classe_extincao(i_kw_m, esquema: str = ESQUEMA_OMISSAO):
    """Classe (1..n) pela intensidade da frente (kW/m). Escalar → int;
    array → array de int. I = 500 → classe 2 (intervalos [inf, sup))."""
    limiares = ESQUEMAS[esquema]
    c = np.digitize(np.asarray(i_kw_m, dtype=float), limiares, right=False) + 1
    return int(c) if np.ndim(c) == 0 else c


def descricao(classe: int, esquema: str = ESQUEMA_OMISSAO) -> tuple[str, str]:
    """(nome curto, capacidade de extinção) de uma classe."""
    return DESCRICOES[esquema][int(classe)]


def chama_de_intensidade(i_kw_m):
    """Comprimento de chama (m) a partir da intensidade (Byram)."""
    return 0.0775 * np.power(np.asarray(i_kw_m, dtype=float), 0.46)


def intensidade_de_chama(l_m):
    """Intensidade (kW/m) a partir do comprimento de chama (Byram inverso)."""
    return np.power(np.asarray(l_m, dtype=float) / 0.0775, 1 / 0.46)
