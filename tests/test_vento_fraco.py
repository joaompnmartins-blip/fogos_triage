"""
Aviso de direção do vento incerta (S3): simulation.vento_fraco.

    python tests/test_vento_fraco.py
"""
import sys
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "src"))

from fogos_triage.schemas import WeatherConditions  # noqa: E402
from fogos_triage.simulation import VENTO_FRACO_MS, vento_fraco  # noqa: E402

passou = falhou = 0


def check(nome, cond, extra=""):
    global passou, falhou
    print(f"  [{'OK' if cond else 'FAIL'}] {nome}" + (f" — {extra}" if extra and not cond else ""))
    if cond:
        passou += 1
    else:
        falhou += 1


def wx(v, rajada=None):
    return WeatherConditions(
        timestamp=datetime(2026, 8, 12, 13, tzinfo=timezone.utc), temperature_c=35.0,
        relative_humidity_pct=20.0, wind_speed_10m_ms=v, wind_gust_10m_ms=rajada or 3 * v,
        wind_direction_deg=270.0, precipitation_mm_24h=0.0, cloud_cover_pct=0.0,
    )


def main() -> int:
    print("vento_fraco")
    check("limiar 3 m/s", VENTO_FRACO_MS == 3.0)
    check("vento forte: sem aviso", vento_fraco([wx(6.0)] * 4, 3.0) is None)
    a = vento_fraco([wx(1.0), wx(2.0), wx(5.0), wx(9.0)], 3.0)
    check("média só das horas simuladas (1, 2, 5 → 2.67)", a is not None and a["media_ms"] == 2.67, str(a))
    check("horas fracas e total", a["horas_fracas"] == [0, 1] and a["horas_total"] == 3, str(a))
    check("usa o vento sustentado, não a rajada", vento_fraco([wx(1.0, rajada=15.0)] * 3, 2.0) is not None)
    check("duração fracionária arredonda para cima", vento_fraco([wx(1.0)] * 5, 2.5)["horas_total"] == 3)
    check("exatamente no limiar: sem aviso", vento_fraco([wx(3.0)] * 2, 2.0) is None)
    print(f"\n{'='*44}\nRESULTADO: {passou} passados, {falhou} falhados\n{'='*44}")
    return 1 if falhou else 0


if __name__ == "__main__":
    sys.exit(main())
