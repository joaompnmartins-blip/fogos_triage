# Triagem vs SGIF 2026 — regra do combustível e coordenadas (2026-11-22)

Scripts em `scripts/validacao_sgif/`, saídas em `validacao_out/sgif_*`.
Produção = ambiente Railway `alto_minho` (dados desde 2026-07-15); a BD foi
lida só para consulta. Ligação: `Codigo_ANEPC` do SGIF = `fire_id`.

## Método

- `prepara.py`: para cada fogo do SGIF com triagem, vizinhanças de 50, 150 e
  300 m no landscape de produção (`Landscape_COS_2025_cog.tif`), a meteo
  Open-Meteo que o worker gravou na 1.ª triagem, e a LFMC por climatologia.
  Com `--coords`, usa a coordenada da 1.ª triagem (`triage_results.latitude/longitude`);
  sem ela, a coordenada final da ocorrência.
- `avalia_regras.py`: corre a `triage_neighbourhood` do HEAD (código em
  produção, sem o fogo de copas novo) com várias regras de escolha do
  combustível — a regra só decide que píxeis entram.
- `analisa.py`: compara a FLI/categoria com a área final do SGIF.
- Fidelidade: na coordenada da 1.ª triagem, a regra atual reproduz a
  categoria gravada em produção em 90% dos fogos.

## Achado principal: a coordenada da 1.ª triagem

- A 1.ª triagem (a congelada para o despacho) é calculada numa coordenada
  a **625 m (mediana) do ponto do SGIF** (p75 1.45 km); a coordenada final
  da fogos.pt coincide com o SGIF (mediana 0 m). A fogos.pt corrige a
  localização em 76% dos fogos — igual nos FM98 e nos restantes.
- A re-triagem por mudança de localização existe, mas chega em mediana
  **24 min depois da 1.ª** (38 min após o alerta; 1.ª intervenção a 13 min)
  e **falta em 33% dos fogos corrigidos** (nunca houve triagem no ponto final).

## Regras comparadas (fogos ≥ 100 ha)

| Regra | Coordenada | Sem previsão | ≥100 ha como FM98 | AUC FLI ≥100 ha | Recall cat≥2 | Precisão cat≥2 | Alertas cat≥2 |
|---|---|---|---|---|---|---|---|
| Produção (gravado) | 1.ª | 49% | 15/41 | 0.60 | 39% | 2.6% | 610 |
| Maioria todos 50 m (atual) | 1.ª | 59% | 21/41 | 0.57 | 34% | 2.3% | 623 |
| Ardíveis 50 m | 1.ª | 10% | 1 | 0.62 | 54% | 1.9% | 1157 |
| Ardíveis 300 m | 1.ª | 0.2% | 0 | 0.65 | 71% | 2.0% | 1436 |
| Maioria todos 300 m | 1.ª | 66% | 16 | 0.67 | 46% | 3.5% | 551 |
| Maioria todos 50 m (atual) | final | 41% | 5/50 | 0.75 | 66% | 2.9% | 1156 |
| Ardíveis 150 m | final | 0.6% | 0 | 0.73 | 82% | 2.3% | 1771 |
| Maioria todos 300 m | final | 51% | 5 | **0.81** | 78% | **4.0%** | 984 |

(Na coordenada final, 3185 fogos; na 1.ª, 2649 — os que têm a coordenada
da triagem gravada. ≥10 ha dá o mesmo padrão.)

## Leitura

1. **Mudar a regra não resolve na coordenada errada.** Na 1.ª coordenada
   todas as regras ficam em AUC 0.57–0.67. As regras "só ardíveis" sobem o
   recall à custa de duplicar os alertas, com precisão igual ou pior — não
   distinguem melhor, só alertam mais.
2. **O ponto pesa mais do que a regra.** A mesma regra atual passa de AUC
   0.57 para 0.75 só por usar a coordenada final.
3. **Na coordenada certa, a maioria (incluindo não combustíveis) a 300 m é a
   melhor**: AUC 0.81, mais recall que a atual (78% vs 66%) com menos
   alertas (984 vs 1156). O "não combustível" à escala de 300 m é
   informativo — fogos em zonas maioritariamente não ardíveis ficam mesmo
   pequenos. A 50 m é demasiado local (estrada, casa ao lado).

## Propostas

1. **Raio da maioria 50 → 300 m** (`NEIGHBOURHOOD_RADIUS_M`; amostragem a
   30 m, ~315 píxeis, ~0.6 s/fogo no worker).
2. **Coordenada provisória**: enquanto a fogos.pt não corrigir a
   localização, marcar a triagem como provisória (e não mostrar "não
   combustível" como definitivo); a precisão da 1.ª coordenada não suporta
   uma decisão a 50 m.
3. **Investigar os 33% sem re-triagem no ponto final** (`needs_triage`,
   correções depois do congelamento / do fim da ocorrência).
