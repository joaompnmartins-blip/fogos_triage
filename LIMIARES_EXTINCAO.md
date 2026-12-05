# Limiares de Intensidade e Capacidade de Extinção (Comportamento do Fogo)

Documento de referência para classificar a intensidade da frente de chamas em classes de capacidade de extinção. Destina-se a ser usado em código (ex.: pós-processamento de outputs Rothermel/BehavePlus).

## 1. Fórmulas base

### Intensidade da frente de chamas (Byram, 1959)

```
I = H * w * R
```

| Símbolo | Significado | Unidade |
|---|---|---|
| I | Intensidade da frente de chamas | kW/m |
| H | Poder calorífico (≈ 18 000 kJ/kg; Rothermel usa 18 608 kJ/kg) | kJ/kg |
| w | Combustível consumido na frente de chamas | kg/m² |
| R | Velocidade de propagação | m/s |

### Comprimento de chama ↔ intensidade (Byram)

```
L = 0.0775 * I ** 0.46        # L em m, I em kW/m
I = (L / 0.0775) ** (1 / 0.46)   # ≈ 259.8 * L ** 2.17
```

### Intensidade crítica para fogo de copas (Van Wagner, 1977)

```
I0 = (0.010 * CBH * (460 + 25.9 * FMC)) ** 1.5
```

| Símbolo | Significado | Unidade |
|---|---|---|
| I0 | Intensidade crítica de iniciação de fogo de copas | kW/m |
| CBH | Altura da base da copa | m |
| FMC | Humidade foliar (foliar moisture content) | % |

Se I > I0, há transição para o copado (passivo ou ativo). A classe de supressão salta de forma abrupta.

## 2. Esquema principal: Alexander & Lanoville / Alexander & De Groot

É o esquema mais usado na Europa e em Portugal. **Adotar este como default.**

| Classe | Código | Intensidade (kW/m) | Chama (≈ m) | Capacidade de extinção |
|---|---|---|---|---|
| Muito baixa | 1 | < 500 | < 1,4 | Ataque direto à cabeça por pessoal apeado com ferramenta manual. As linhas manuais seguram. |
| Baixa / moderada | 2 | 500 – 2 000 | 1,4 – 2,6 | Demasiado intenso para ferramenta manual na cabeça. Ataque direto eficaz com água (VLCI/VFCI) e máquinas de rasto. |
| Elevada | 3 | 2 000 – 4 000 | 2,6 – 3,5 | Ataque à cabeça só com meios aéreos, sobretudo com retardante. Meios terrestres atacam pelos flancos. Início de focos secundários e fogo de copas passivo. |
| Muito elevada | 4 | 4 000 – 10 000 | 3,5 – 5,4 | Controlo da cabeça improvável, mesmo com meios aéreos. Estratégia indireta: flancos, contrafogo/fogo tático, pontos de ancoragem. |
| Extrema | 5 | > 10 000 | > 5,4 | Fogo de copas ativo, projeções a longa distância, comportamento eruptivo. Supressão na frente ineficaz. Prioridade: segurança, pessoas e bens. |

Os comprimentos de chama vêm da relação de Byram e estão arredondados.

Os limites das classes são intervalos fechados à esquerda e abertos à direita: `[lim_inf, lim_sup)`.

## 3. Esquema alternativo: Andrews & Rothermel (1982), "hauling chart" do BehavePlus

| Classe | Código | Chama (ft / m) | Intensidade (kW/m) | Interpretação |
|---|---|---|---|---|
| Baixa | 1 | < 4 ft / < 1,2 m | < 346 | Pessoal com ferramenta manual na cabeça e nos flancos. |
| Moderada | 2 | 4 – 8 ft / 1,2 – 2,4 m | 346 – 1 730 | Máquinas, veículos com água, retardante. |
| Elevada | 3 | 8 – 11 ft / 2,4 – 3,4 m | 1 730 – 3 460 | Problemas sérios de controlo: arborescência, copas, projeções. |
| Muito elevada | 4 | > 11 ft / > 3,4 m | > 3 460 | Controlo da cabeça ineficaz. |

## 4. Implementação de referência (Python)

```python
import numpy as np

# Esquema Alexander (default) — limites inferiores das classes 2..5
LIMIARES_ALEXANDER = [500, 2000, 4000, 10000]          # kW/m -> classes 1..5
# Esquema Andrews & Rothermel (1982)
LIMIARES_ANDREWS_ROTHERMEL = [346, 1730, 3460]         # kW/m -> classes 1..4

CLASSES_ALEXANDER = {
    1: "Muito baixa — ferramenta manual",
    2: "Baixa/moderada — água e máquinas",
    3: "Elevada — meios aéreos (retardante); terrestres pelos flancos",
    4: "Muito elevada — estratégia indireta",
    5: "Extrema — supressão na frente ineficaz",
}


def intensidade_byram(h_kj_kg: float, w_kg_m2, r_m_s):
    """Intensidade da frente de chamas (kW/m)."""
    return h_kj_kg * np.asarray(w_kg_m2) * np.asarray(r_m_s)


def chama_de_intensidade(i_kw_m):
    """Comprimento de chama (m) a partir da intensidade (Byram)."""
    return 0.0775 * np.power(np.asarray(i_kw_m, dtype=float), 0.46)


def intensidade_de_chama(l_m):
    """Intensidade (kW/m) a partir do comprimento de chama (Byram inverso)."""
    return np.power(np.asarray(l_m, dtype=float) / 0.0775, 1 / 0.46)


def intensidade_critica_copas(cbh_m, fmc_pct=100.0):
    """Intensidade crítica de iniciação de fogo de copas, Van Wagner (kW/m)."""
    return np.power(0.010 * np.asarray(cbh_m) * (460 + 25.9 * fmc_pct), 1.5)


def classe_extincao(i_kw_m, limiares=LIMIARES_ALEXANDER):
    """Classe de capacidade de extinção (1..n). Funciona com escalares e arrays/rasters.
    Intervalos [inf, sup): I = 500 -> classe 2."""
    return np.digitize(np.asarray(i_kw_m, dtype=float), limiares, right=False) + 1
```

### Testes de sanidade

```python
assert classe_extincao(499) == 1
assert classe_extincao(500) == 2
assert classe_extincao(3999) == 3
assert classe_extincao(4000) == 4
assert classe_extincao(15000) == 5
assert abs(chama_de_intensidade(4000) - 3.52) < 0.05
assert abs(chama_de_intensidade(10000) - 5.36) < 0.05
```

## 5. Cuidados na aplicação

1. **A intensidade não é o único fator.** Um fogo de 1 500 kW/m que avança a 40 m/min pode ultrapassar a capacidade de produção de linha, mesmo estando numa classe "controlável". Considerar também a velocidade de propagação e o crescimento do perímetro face ao rendimento dos meios.
2. **Os limiares referem-se à cabeça do fogo.** Nos flancos e na retaguarda a intensidade é muito menor (tipicamente 10–30 % da cabeça em fogos elípticos). O ataque pelos flancos continua viável acima dos limiares. Se o modelo produzir intensidade de flanco/retaguarda, classificar cada uma separadamente.
3. **Transição para fogo de copas.** Comparar I com I0 (Van Wagner). Acima de I0 o problema deixa de ser de superfície. Deve ser sinalizado independentemente da classe.
4. **Rothermel em matos mediterrânicos.** O modelo tende a subestimar a velocidade de propagação nestes combustíveis. Calibrar com modelos empíricos portugueses (ex.: Fernandes para matos) e com observação de comportamento.
5. **Limite prático dos meios aéreos.** Cerca de 4 000 kW/m é o limiar mais citado na literatura portuguesa como limite da eficácia dos meios aéreos na cabeça.

## 6. Referências

- Byram, G.M. (1959). Combustion of forest fuels. In: Davis, K.P. (ed.), *Forest Fire: Control and Use*. McGraw-Hill.
- Van Wagner, C.E. (1977). Conditions for the start and spread of crown fire. *Canadian Journal of Forest Research* 7: 23–34.
- Andrews, P.L.; Rothermel, R.C. (1982). Charts for interpreting wildland fire behavior characteristics. USDA Forest Service GTR INT-131.
- Alexander, M.E.; Lanoville, R.A. (1989). *Predicting fire behavior in the black spruce-lichen woodland fuel type of western and northern Canada*. Forestry Canada / Gov. NWT (poster).
- Alexander, M.E.; De Groot, W.J. (1988). *Fire behavior in jack pine stands as related to the Canadian Forest Fire Weather Index (FWI) System*. Canadian Forestry Service (poster).
- Fernandes, P.M. — vários trabalhos sobre comportamento do fogo em matos e povoamentos portugueses.
