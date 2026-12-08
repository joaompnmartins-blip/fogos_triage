"""
Grelha à hora de chegada do fogo (F1, ver PORTUGAL_PLAN.md).

Substitui a antiga grelha da hora 0 (`_build_ros_grid`), que calculava o
comportamento potencial sobre o bbox inteiro com a meteorologia da 1.ª
hora e o recortava ao perímetro final: ~98% do cálculo deitado fora, e um
mapa que pintava a área toda com as condições do início.

Aqui cada célula guarda o comportamento da parte da frente que de facto
lá passou, no passo em que lá passou:

- `t`: hora de chegada (h desde o início);
- `ros`: velocidade **normal** da frente nesse ponto (m/min). Não é a ROS
  de Rothermel do vértice, que é a da cabeça (direção de propagação
  máxima): é o deslocamento de Richards projetado na normal à frente. Por
  isso a cabeça, os flancos e a cauda ficam distintos sem mais nada;
- `fli`: intensidade de Byram local, I = I_cabeça × R_local / R_cabeça
  (I ∝ R, com o mesmo consumo de combustível);
- `copas`: aviso de fogo de copas, FLI local ≥ I₀ de Van Wagner (1977)
  com a CBH do píxel. É só sinal: não muda a classe nem a ROS (o copado do
  landscape de produção não é fiável, ver COPADO_PLAN.md).

A chama sai de Byram e as classes de capacidade de extinção de
`extincao.py` (Alexander por omissão, Andrews & Rothermel em alternativa).

Funcionamento: a cada passo do `_propagate`, as células ainda por arder
perto da nova frente são testadas contra o polígono acumulado; as que
ficaram dentro recebem `t` e os valores do ponto da frente mais próximo.
Em cada instantâneo do perímetro há uma varrida completa que apanha o que
o teste local deixou escapar.

A grelha cresce à medida do fogo (não depende do bbox pedido) e é
calculada só onde arde.
"""
from __future__ import annotations

import math
import warnings
from dataclasses import dataclass
from typing import Optional

import numpy as np
import shapely

from .extincao import DESCRICOES, ESQUEMA_OMISSAO, ESQUEMAS, chama_de_intensidade, classe_extincao

# Tecto de células no GeoJSON devolvido. Acima disto agregam-se blocos
# k×k (ver `geojson`); as estatísticas por período usam sempre a grelha de
# cálculo, na resolução fina. ~310 bytes por célula → ~6 MB no máximo.
MAX_CELULAS_SAIDA = 20_000

# Posição de um ponto na frente pela razão R_local / R_máx, com R_máx a
# velocidade do ponto mais rápido da frente nesse instante: cabeça ≥ 0.6,
# flancos 0.2–0.6, cauda abaixo (numa elipse com LB = 2 a cauda vai a ~7%
# da cabeça). Com vento fraco (LB ≈ 1) a frente toda é "cabeça", o que é
# fisicamente certo. Enquanto houver frente ativa há sempre cabeça.
# (A 1.ª versão comparava com a ROS potencial do próprio ponto; com vento
# fraco nenhum ponto chegava a 0.2 e a cabeça e os flancos ficavam vazios.)
RAZAO_CABECA = 0.6
RAZAO_CAUDA = 0.2

# Margem (células) acrescentada quando os arrays crescem.
_FOLGA = 64
# Acima deste nº de candidatos por passo, faz-se a varrida completa.
_MAX_CANDIDATOS = 2_000_000
# Lotes do vizinho mais próximo (células × pontos da frente).
_LOTE_NN = 2_000


@dataclass
class Frente:
    """Estado da frente num passo: um elemento por vértice."""
    x: np.ndarray
    y: np.ndarray
    ros: np.ndarray          # velocidade normal local (m/min)
    fli: np.ndarray          # intensidade local (kW/m)
    ros_cabeca: np.ndarray   # ROS da cabeça (Rothermel, já acelerada) no vértice
    copas: np.ndarray        # bool: aviso de copas

    @classmethod
    def de_listas(cls, x, y, ros, fli, ros_cabeca, copas) -> "Frente":
        return cls(np.asarray(x, float), np.asarray(y, float), np.asarray(ros, float),
                   np.asarray(fli, float), np.asarray(ros_cabeca, float),
                   np.asarray(copas, bool))

    @property
    def ativa(self) -> np.ndarray:
        """Vértices em combustível (os outros estão parados)."""
        return self.ros_cabeca > 0


class GrelhaChegada:
    """Grelha regular (CRS projetado do landscape) que cresce com o fogo."""

    def __init__(self, res_m: float, x0: float, y0: float):
        self.res = float(res_m)
        self.x0, self.y0 = float(x0), float(y0)
        # Índice global (i, j) da célula [0, 0] dos arrays; linha = j.
        self.i0, self.j0 = -_FOLGA, -_FOLGA
        forma = (2 * _FOLGA, 2 * _FOLGA)
        self.t = np.full(forma, np.nan, np.float32)
        self.ros = np.full(forma, np.nan, np.float32)
        self.fli = np.full(forma, np.nan, np.float32)
        self.copas = np.zeros(forma, bool)
        self.inicial = np.zeros(forma, bool)
        self._pendente = False
        self._frentes: list[dict] = []   # estado da frente em cada instantâneo

    # ------------------------------------------------------------ geometria
    def _indices(self, x, y):
        return (np.floor((np.asarray(x) - self.x0) / self.res).astype(np.int64),
                np.floor((np.asarray(y) - self.y0) / self.res).astype(np.int64))

    def _centros(self, i, j):
        return self.x0 + (i + 0.5) * self.res, self.y0 + (j + 0.5) * self.res

    def _garantir(self, imin, imax, jmin, jmax) -> None:
        """Faz crescer os arrays para conterem [imin..imax] × [jmin..jmax]."""
        h, w = self.t.shape
        if imin >= self.i0 and jmin >= self.j0 and imax < self.i0 + w and jmax < self.j0 + h:
            return
        ni0 = min(self.i0, imin - _FOLGA)
        nj0 = min(self.j0, jmin - _FOLGA)
        ni1 = max(self.i0 + w, imax + 1 + _FOLGA)
        nj1 = max(self.j0 + h, jmax + 1 + _FOLGA)
        forma = (nj1 - nj0, ni1 - ni0)
        di, dj = self.i0 - ni0, self.j0 - nj0
        for nome, cheio in (("t", np.nan), ("ros", np.nan), ("fli", np.nan),
                            ("copas", False), ("inicial", False)):
            velho = getattr(self, nome)
            novo = np.full(forma, cheio, velho.dtype)
            novo[dj:dj + h, di:di + w] = velho
            setattr(self, nome, novo)
        self.i0, self.j0 = ni0, nj0

    # ------------------------------------------------------------ atribuição
    def _atribuir(self, i, j, t_h: float, frente: Optional[Frente], inicial: bool = False) -> None:
        """Marca as células (i, j) como ardidas em `t_h`, com os valores do
        ponto da frente mais próximo."""
        if i.size == 0:
            return
        r, c = j - self.j0, i - self.i0
        self.t[r, c] = t_h
        if inicial:
            self.inicial[r, c] = True
            return
        if frente is None:
            # Ignição pontual/linha: os valores chegam com a 1.ª frente.
            self._pendente = True
            return
        ros, fli, cop = self._vizinho(i, j, frente)
        self.ros[r, c] = ros
        self.fli[r, c] = fli
        self.copas[r, c] = cop

    def _vizinho(self, i, j, frente: Frente):
        """Valores do ponto ativo da frente mais próximo de cada célula."""
        sel = frente.ativa if frente.ativa.any() else np.ones_like(frente.ativa)
        fx, fy = frente.x[sel], frente.y[sel]
        fros, ffli, fcop = frente.ros[sel], frente.fli[sel], frente.copas[sel]
        cx, cy = self._centros(i, j)
        idx = np.empty(cx.size, np.int64)
        for a in range(0, cx.size, _LOTE_NN):
            b = a + _LOTE_NN
            d2 = (cx[a:b, None] - fx[None]) ** 2 + (cy[a:b, None] - fy[None]) ** 2
            idx[a:b] = np.argmin(d2, axis=1)
        return fros[idx], ffli[idx], fcop[idx]

    def _por_arder_dentro(self, poly, i, j):
        """Das células (i, j), as que estão por arder e dentro de `poly`."""
        self._garantir(int(i.min()), int(i.max()), int(j.min()), int(j.max()))
        livre = np.isnan(self.t[j - self.j0, i - self.i0])
        i, j = i[livre], j[livre]
        if i.size == 0:
            return i, j
        cx, cy = self._centros(i, j)
        dentro = shapely.contains_xy(poly, cx, cy)
        return i[dentro], j[dentro]

    def marcar_poligono(self, poly, t_h: float, frente: Optional[Frente], inicial: bool = False) -> None:
        """Varrida completa: todas as células por arder dentro de `poly`."""
        if poly is None or poly.is_empty:
            return
        x0, y0, x1, y1 = poly.bounds
        (imin, imax), (jmin, jmax) = self._indices([x0, x1], [y0, y1])
        ii, jj = np.meshgrid(np.arange(imin, imax + 1), np.arange(jmin, jmax + 1))
        shapely.prepare(poly)
        i, j = self._por_arder_dentro(poly, ii.ravel(), jj.ravel())
        self._atribuir(i, j, t_h, frente, inicial)

    def atualizar(self, poly, t_h: float, frente: Frente, avanco_m: float) -> None:
        """Depois de um passo: células por arder perto da nova frente que
        ficaram dentro do polígono acumulado."""
        if poly is None or poly.is_empty or frente.x.size == 0:
            return
        if self._pendente:
            self._preencher_pendentes(frente)
        k = max(1, int(math.ceil((avanco_m + self.res) / self.res)))
        bi, bj = self._indices(frente.x, frente.y)
        # Pares (i, j) deduplicados como chaves inteiras 1D: o
        # np.unique(axis=0) sobre pares é ~50× mais lento.
        base = np.unique(_chave(bi, bj))
        if base.size * (2 * k + 1) ** 2 > _MAX_CANDIDATOS:
            self.marcar_poligono(poly, t_h, frente)
            return
        off = np.arange(-k, k + 1)
        oi, oj = np.meshgrid(off, off)
        desl = oi.ravel().astype(np.int64) * (2 * _DESLOC) + oj.ravel()
        cand = np.unique((base[:, None] + desl[None]).ravel())
        i, j = _de_chave(cand)
        shapely.prepare(poly)
        i, j = self._por_arder_dentro(poly, i, j)
        self._atribuir(i, j, t_h, frente)

    def _preencher_pendentes(self, frente: Frente) -> None:
        r, c = np.nonzero(~np.isnan(self.t) & np.isnan(self.ros) & ~self.inicial)
        if r.size:
            ros, fli, cop = self._vizinho(c + self.i0, r + self.j0, frente)
            self.ros[r, c], self.fli[r, c], self.copas[r, c] = ros, fli, cop
        self._pendente = False

    # ------------------------------------------------------------ frente
    def registar_frente(self, t_h: float, frente: Optional[Frente], poly) -> None:
        """Estado da frente e do perímetro num instantâneo (ou no início,
        com `frente=None`)."""
        reg = {"t_h": float(t_h),
               "area_ha": poly.area / 1e4 if poly is not None else 0.0,
               "perimetro_m": poly.length if poly is not None else 0.0,
               "frente": None}
        if frente is not None and frente.x.size:
            reg["frente"] = _resumo_frente(frente)
        self._frentes.append(reg)

    # ------------------------------------------------------------ saídas
    def resumo_periodos(self) -> list[dict]:
        """Um resumo por intervalo entre instantâneos (os mesmos períodos
        do seletor de perímetros)."""
        ardeu = ~np.isnan(self.t) & ~self.inicial & ~np.isnan(self.fli)
        t, ros, fli, cop = self.t[ardeu], self.ros[ardeu], self.fli[ardeu], self.copas[ardeu]
        ha_celula = self.res ** 2 / 1e4
        periodos = []
        regs = sorted(self._frentes, key=lambda r: r["t_h"])
        for anterior, atual in zip(regs, regs[1:]):
            t0, t1 = anterior["t_h"], atual["t_h"]
            if t1 <= t0:
                continue
            # 1.º período inclui t = 0 (células da ignição pontual).
            sel = (t > t0) & (t <= t1) if t0 > 0 else (t <= t1)
            dt = t1 - t0
            r_, f_ = ros[sel], fli[sel]
            ch = chama_de_intensidade(np.maximum(f_, 0.0)) if f_.size else f_
            p = {
                "t0_h": round(t0, 3), "t1_h": round(t1, 3),
                "area_ha": round(atual["area_ha"], 1),
                "area_nova_ha": round(max(atual["area_ha"] - anterior["area_ha"], 0.0), 1),
                "ha_h": round(max(atual["area_ha"] - anterior["area_ha"], 0.0) / dt, 1),
                "perimetro_m_h": round(max(atual["perimetro_m"] - anterior["perimetro_m"], 0.0) / dt),
                "celulas_ha": round(sel.sum() * ha_celula, 1),
                "ros_max_m_min": _q(r_, 1.0, 2), "ros_p90_m_min": _q(r_, 0.9, 2),
                "fli_max_kw_m": _q(f_, 1.0, 0), "fli_p90_kw_m": _q(f_, 0.9, 0),
                "chama_max_m": _q(ch, 1.0, 2), "chama_p90_m": _q(ch, 0.9, 2),
                "copas_ha": round(cop[sel].sum() * ha_celula, 1),
                "extincao": {},
            }
            frente = atual["frente"]
            for esq, limiares in ESQUEMAS.items():
                n = len(limiares) + 1
                cl = classe_extincao(f_, esq) if f_.size else np.array([], int)
                area = [round(float((cl == c).sum()) * ha_celula, 1) for c in range(1, n + 1)]
                fr = frente[esq] if frente else {"pct": [0.0] * n, "cabeca": None, "flancos": None}
                p["extincao"][esq] = {"area_ha": area, **fr}
            p["frente_parada_pct"] = frente["parada_pct"] if frente else None
            periodos.append(p)
        return periodos

    def _celulas(self, max_celulas: int):
        """(i, j, t, ros, fli, copas, inicial, res) das células ardidas, na
        resolução de cálculo ou agregadas em blocos k×k se forem demais."""
        ardeu = ~np.isnan(self.t)
        n = int(ardeu.sum())
        k = max(1, int(math.ceil(math.sqrt(n / max_celulas)))) if n > max_celulas else 1
        t, ros, fli = self.t, self.ros, self.fli
        cop, ini = self.copas, self.inicial
        i0, j0 = self.i0, self.j0
        if k > 1:
            # Alinha a blocos k×k na grelha global (para a agregação não
            # depender de onde os arrays começam).
            pi, pj = (i0 % k), (j0 % k)
            h, w = t.shape
            H = int(math.ceil((h + pj) / k)) * k
            W = int(math.ceil((w + pi) / k)) * k

            def blocos(a, cheio):
                b = np.full((H, W), cheio, a.dtype)
                b[pj:pj + h, pi:pi + w] = a
                return b.reshape(H // k, k, W // k, k).swapaxes(1, 2).reshape(H // k, W // k, k * k)

            tb = blocos(t, np.nan)
            iniciais = blocos(ini, False)
            # Valores de comportamento: média das células ardidas fora da
            # ignição (a classe da célula agregada é a do comportamento
            # médio; as estatísticas por período usam a grelha fina).
            rb = np.where(iniciais, np.nan, blocos(ros, np.nan))
            fb = np.where(iniciais, np.nan, blocos(fli, np.nan))
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                t, ros, fli = np.nanmin(tb, 2), np.nanmean(rb, 2), np.nanmean(fb, 2)
            cop = blocos(cop, False).any(axis=2)
            ini = iniciais.sum(2) == (~np.isnan(tb)).sum(2)
            i0, j0 = (self.i0 - pi) // k, (self.j0 - pj) // k
            ardeu = ~np.isnan(t)
        r, c = np.nonzero(ardeu)
        return (c + i0, r + j0, t[r, c], ros[r, c], fli[r, c], cop[r, c], ini[r, c] & ardeu[r, c],
                self.res * k)

    def geojson(self, crs, max_celulas: int = MAX_CELULAS_SAIDA) -> tuple[dict, float]:
        """FeatureCollection das células ardidas (quadrados em WGS84) e a
        resolução usada (m)."""
        from rasterio.warp import transform as rio_transform

        i, j, t, ros, fli, cop, ini, res = self._celulas(max_celulas)
        if i.size == 0:
            return {"type": "FeatureCollection", "features": []}, res
        x0 = self.x0 + i * res
        y0 = self.y0 + j * res
        cx = np.concatenate([x0, x0 + res, x0 + res, x0])
        cy = np.concatenate([y0, y0, y0 + res, y0 + res])
        lon, lat = rio_transform(crs, "EPSG:4326", cx, cy)
        lon = np.round(np.asarray(lon).reshape(4, -1), 6)
        lat = np.round(np.asarray(lat).reshape(4, -1), 6)
        fli0 = np.nan_to_num(fli, nan=0.0)
        cl_a = classe_extincao(fli0, "alexander")
        cl_ar = classe_extincao(fli0, "andrews_rothermel")
        chama = chama_de_intensidade(np.maximum(fli0, 0.0))
        feats = []
        for n in range(i.size):
            anel = [[lon[v, n], lat[v, n]] for v in (0, 1, 2, 3, 0)]
            if ini[n] or np.isnan(fli[n]):
                props = {"t_h": round(float(t[n]), 2), "inicial": 1}
            else:
                props = {
                    "t_h": round(float(t[n]), 2),
                    "ros_m_min": round(float(ros[n]), 2),
                    "fi_kw_m": round(float(fli[n])),
                    "flame_m": round(float(chama[n]), 2),
                    "classe": int(cl_a[n]),
                    "classe_ar": int(cl_ar[n]),
                    "copas": int(cop[n]),
                }
            feats.append({"type": "Feature",
                          "geometry": {"type": "Polygon", "coordinates": [anel]},
                          "properties": props})
        return {"type": "FeatureCollection", "features": feats}, res


# Chave 1D de uma célula, (i + D)·2D + (j + D): com D = 2^20 os índices vão
# até ±1 milhão de células (±10 000 km a 10 m) e a chave cabe em int64.
_DESLOC = np.int64(1 << 20)


def _chave(i, j):
    return (np.asarray(i, np.int64) + _DESLOC) * (2 * _DESLOC) + (np.asarray(j, np.int64) + _DESLOC)


def _de_chave(k):
    return k // (2 * _DESLOC) - _DESLOC, k % (2 * _DESLOC) - _DESLOC


def _q(a: np.ndarray, q: float, casas: int):
    if a.size == 0:
        return None
    v = float(np.max(a) if q >= 1.0 else np.quantile(a, q))
    return round(v, casas) if casas else round(v)


def _resumo_frente(frente: Frente) -> dict:
    """% da frente em cada classe, classe da cabeça (a pior) e dos flancos
    (a dominante), por esquema. Pontos parados (não combustível) à parte."""
    ativa = frente.ativa
    n_total = frente.x.size
    out = {"parada_pct": round(100.0 * (~ativa).sum() / n_total, 1)}
    fli = frente.fli[ativa]
    ros = frente.ros[ativa]
    razao = ros / ros.max() if ros.size and ros.max() > 0 else np.zeros_like(ros)
    cabeca = razao >= RAZAO_CABECA
    flanco = (razao >= RAZAO_CAUDA) & ~cabeca
    for esq, limiares in ESQUEMAS.items():
        n = len(limiares) + 1
        cl = classe_extincao(fli, esq) if fli.size else np.array([], int)
        pct = [round(100.0 * float((cl == c).sum()) / n_total, 1) for c in range(1, n + 1)]
        out[esq] = {
            "pct": pct,
            "cabeca": int(cl[cabeca].max()) if cabeca.any() else None,
            "flancos": int(np.bincount(cl[flanco]).argmax()) if flanco.any() else None,
        }
    return out


def info_extincao() -> dict:
    """Limiares e textos das classes, para a interface (fonte única:
    extincao.py)."""
    return {
        "esquema_omissao": ESQUEMA_OMISSAO,
        "limiares_kw_m": {k: list(v) for k, v in ESQUEMAS.items()},
        "classes": {esq: {str(c): {"nome": n, "texto": t} for c, (n, t) in d.items()}
                    for esq, d in DESCRICOES.items()},
    }
