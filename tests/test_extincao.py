"""
Classes de capacidade de extinção (fogos_triage.extincao), com os testes de
sanidade de LIMIARES_EXTINCAO.md.

    python tests/test_extincao.py
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fogos_triage.extincao import (  # noqa: E402
    chama_de_intensidade, classe_extincao, descricao, intensidade_de_chama,
)


def test_limites_alexander():
    assert classe_extincao(0) == 1
    assert classe_extincao(499) == 1
    assert classe_extincao(500) == 2
    assert classe_extincao(3999) == 3
    assert classe_extincao(4000) == 4
    assert classe_extincao(9999.9) == 4
    assert classe_extincao(15000) == 5


def test_andrews_rothermel():
    assert classe_extincao(345, "andrews_rothermel") == 1
    assert classe_extincao(346, "andrews_rothermel") == 2
    assert classe_extincao(3460, "andrews_rothermel") == 4


def test_vetorizado():
    c = classe_extincao(np.array([100.0, 600.0, 2500.0, 5000.0, 20000.0]))
    assert list(c) == [1, 2, 3, 4, 5]


def test_chama_byram():
    assert abs(float(chama_de_intensidade(4000)) - 3.52) < 0.05
    assert abs(float(chama_de_intensidade(10000)) - 5.36) < 0.05
    assert abs(float(intensidade_de_chama(chama_de_intensidade(1234.0))) - 1234.0) < 1e-6


def test_descricoes():
    for c in range(1, 6):
        nome, texto = descricao(c)
        assert nome and texto
    assert descricao(4)[0] == "Muito elevada"
    assert "indireta" in descricao(4)[1]


if __name__ == "__main__":
    falhas = 0
    for nome, f in list(globals().items()):
        if nome.startswith("test_") and callable(f):
            try:
                f()
                print(f"OK    {nome}")
            except AssertionError as e:
                falhas += 1
                print(f"FALHA {nome}: {e}")
    print(f"\n{'Tudo OK' if not falhas else f'{falhas} falha(s)'}")
    sys.exit(1 if falhas else 0)
