"""
Endpoints de suporte: fuel models, simulação ForeFire, healthcheck.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import asyncpg
from fastapi import APIRouter, Depends, HTTPException

from .deps import APIConfig, get_config, get_pool, require_api_key
from .schemas import (
    FuelModelInfo,
    HealthResponse,
    SimulationJob,
    SimulationJobDetail,
    SimulationRequest,
    SimulationResultDetail,
)

log = logging.getLogger(__name__)


router_fuels = APIRouter(prefix="/fuel-models", tags=["fuel-models"])
router_sim = APIRouter(prefix="/simulate", tags=["simulation"])
router_jobs = APIRouter(prefix="/jobs", tags=["simulation"])
router_health = APIRouter(tags=["meta"])


# ---------------------------------------------------------------------------
# Fuel models — carregados em arranque
# ---------------------------------------------------------------------------

_fuel_cache: Optional[list[FuelModelInfo]] = None


def _load_fuel_models() -> list[FuelModelInfo]:
    """Lazy load dos modelos PT. Evita importar fogos_triage no arranque
    se não for preciso."""
    global _fuel_cache
    if _fuel_cache is not None:
        return _fuel_cache

    csv_path = os.environ.get(
        "FUEL_MODELS_CSV",
        "/data/fuel_models_pt.csv",
    )
    if not Path(csv_path).exists():
        _fuel_cache = []
        return _fuel_cache

    from fogos_triage.fuel_models import load_fuel_models_csv
    models = load_fuel_models_csv(csv_path)
    _fuel_cache = [
        FuelModelInfo(
            num=m.num,
            code=m.code,
            name=m.name,
            load_dead_t_ha=m.load_total_dead_t_ha,
            load_live_t_ha=m.load_total_live_t_ha,
            depth_cm=m.depth_cm,
            moist_ext_dead_pct=m.moist_ext_dead * 100,
            is_dynamic=m.is_dynamic,
        )
        for m in sorted(models.values(), key=lambda x: x.num)
    ]
    return _fuel_cache


@router_fuels.get(
    "",
    response_model=list[FuelModelInfo],
    summary="Lista dos modelos de combustível PT",
)
async def list_fuel_models(_: str = Depends(require_api_key)):
    return _load_fuel_models()


@router_fuels.get(
    "/{model_num}",
    response_model=FuelModelInfo,
    summary="Detalhe de um modelo de combustível",
)
async def get_fuel_model(model_num: int, _: str = Depends(require_api_key)):
    for m in _load_fuel_models():
        if m.num == model_num:
            return m
    raise HTTPException(status_code=404, detail=f"Modelo {model_num} não encontrado")


# ---------------------------------------------------------------------------
# Simulação ForeFire — apenas a estrutura. Runner virá em fase seguinte.
# ---------------------------------------------------------------------------


@router_sim.post(
    "",
    response_model=SimulationJob,
    summary="Cria job de simulação Huygens/Richards",
    status_code=202,
)
async def create_simulation(
    payload: SimulationRequest,
    pool: asyncpg.Pool = Depends(get_pool),
    config: APIConfig = Depends(get_config),
    _: str = Depends(require_api_key),
):
    async with pool.acquire() as conn:
        occ = await conn.fetchrow(
            """
            SELECT o.fire_id, o.latitude, o.longitude,
                   t.wind_midflame_ms, t.fuel_moisture_1h_pct, t.fuel_moisture_10h_pct,
                   t.fuel_moisture_100h_pct, t.fuel_moisture_live_h_pct,
                   t.fuel_moisture_live_w_pct,
                   w.wind_speed_ms, w.wind_direction_deg, w.temperature_c,
                   w.relative_humidity_pct
            FROM occurrences o
            LEFT JOIN triage_results t ON t.fire_id = o.fire_id AND t.is_latest = TRUE
            LEFT JOIN weather_snapshots w ON w.fire_id = o.fire_id
                AND w.id = (SELECT MAX(id) FROM weather_snapshots WHERE fire_id = o.fire_id)
            WHERE o.fire_id = $1
            """,
            payload.fire_id,
        )
        if occ is None:
            raise HTTPException(status_code=404, detail="Ocorrência não encontrada")

        if not Path(config.landscape_dir).exists():
            raise HTTPException(
                status_code=501,
                detail="Simulação requer rasters reais (DEV_MODE não suportado)",
            )

        wind_speed = payload.wind_speed_ms or occ["wind_speed_ms"] or 3.0
        wind_dir = payload.wind_direction_deg or occ["wind_direction_deg"] or 0.0

        historico = await conn.fetch(
            """SELECT snapshot_at, status_code
               FROM occurrence_history WHERE fire_id = $1 ORDER BY snapshot_at""",
            payload.fire_id,
        )
        duration_h, paragem = _paragem(payload, historico)

        # Ignição: a editada no mapa (F2) ou a coordenada atual da
        # ocorrência — a última que a fogos.pt deu, não a 1.ª.
        occ_lat, occ_lon = occ["latitude"], occ["longitude"]
        if payload.ignition_lat is not None:
            lat, lon = payload.ignition_lat, payload.ignition_lon
        else:
            lat, lon = occ_lat, occ_lon
        offset_m = _distancia_m(lat, lon, occ_lat, occ_lon)

        job_id = str(uuid.uuid4())
        await conn.execute(
            """
            INSERT INTO simulation_jobs (
                job_id, fire_id, duration_h, parameters_json, status,
                ignition_lat, ignition_lon, occurrence_lat, occurrence_lon
            )
            VALUES ($1, $2, $3, $4, 'pending', $5, $6, $7, $8)
            """,
            job_id, payload.fire_id, duration_h, payload.model_dump(),
            lat, lon, occ_lat, occ_lon,
        )
        now = datetime.now(timezone.utc)

    asyncio.create_task(_run_and_update(
        job_id=job_id,
        pool=pool,
        lat=lat,
        lon=lon,
        occurrence_point=(occ_lat, occ_lon),
        wind_speed_ms=wind_speed,
        wind_dir_deg=wind_dir,
        wind_midflame_ms=occ["wind_midflame_ms"] or wind_speed * 0.4,
        temperature_c=occ["temperature_c"] or 25.0,
        humidity_pct=occ["relative_humidity_pct"] or 30.0,
        fm_1h=occ["fuel_moisture_1h_pct"],
        fm_10h=occ["fuel_moisture_10h_pct"],
        fm_100h=occ["fuel_moisture_100h_pct"],
        fm_live_h=occ["fuel_moisture_live_h_pct"],
        fm_live_w=occ["fuel_moisture_live_w_pct"],
        duration_h=duration_h,
        bbox_km=payload.bbox_km or 15.0,
        landscape_dir=config.landscape_dir,
        landscape_file=config.landscape_file,
        use_gusts=payload.use_gusts,
        fuel_moisture_scenario=payload.fuel_moisture_scenario,
        weather_stream_text=payload.weather_stream_text,
        fuel_moisture_table_text=payload.fuel_moisture_table_text,
        start_time=payload.start_time,
        use_windninja=payload.use_windninja,
        paragem=paragem,
    ))

    return SimulationJob(
        job_id=job_id,
        fire_id=payload.fire_id,
        status="pending",
        requested_at=now,
        duration_h=duration_h,
        ignition_lat=lat,
        ignition_lon=lon,
        occurrence_lat=occ_lat,
        occurrence_lon=occ_lon,
        ignition_offset_m=offset_m,
    )


def _distancia_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Distância de grande círculo (m), para o desvio da ignição editada."""
    r = 6371008.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return round(2 * r * math.asin(min(1.0, math.sqrt(a))), 1)


def _paragem(payload: SimulationRequest, historico) -> tuple:
    """Duração efetiva e nota de paragem.

    A propagação para quando a ocorrência passa a "Em Resolução" (ou
    Conclusão/Vigilância) na fogos.pt, se isso acontecer dentro da janela
    pedida — simular para lá disso é simular o rescaldo (Fase 0 do
    SIMULATION_COMBATE_NOITE_PLAN.md). Com um Weather Stream, a linha do
    tempo é a do ficheiro e não a real, por isso não há paragem.
    """
    from fogos_triage.paragem import hora_dominado
    from fogos_triage.solar import lisboa_para_utc

    duration_h = payload.duration_h
    paragem = None
    if payload.weather_stream_text or not historico:
        return duration_h, paragem
    if payload.start_time is None:
        inicio = datetime.now(timezone.utc)
    elif payload.start_time.tzinfo is None:
        inicio = lisboa_para_utc(payload.start_time)
    else:
        inicio = payload.start_time.astimezone(timezone.utc)

    dominado = hora_dominado([(r["snapshot_at"], r["status_code"]) for r in historico], inicio)
    if dominado is not None:
        h = (dominado - inicio).total_seconds() / 3600.0
        if h < 0.25:
            raise HTTPException(
                status_code=409,
                detail=(
                    "A ocorrência já estava dominada (Em Resolução/Conclusão/"
                    "Vigilância) à hora de início pedida — escolha um início anterior"
                ),
            )
        if h < duration_h:
            paragem = {
                "reason": "em_resolucao",
                "at": dominado.isoformat(),
                "duration_requested_h": duration_h,
            }
            duration_h = round(h, 3)
    return duration_h, paragem


@router_jobs.get(
    "/{job_id}",
    response_model=SimulationJobDetail,
    summary="Estado e resultado de um job de simulação",
)
async def get_simulation_job(
    job_id: str,
    pool: asyncpg.Pool = Depends(get_pool),
    _: str = Depends(require_api_key),
):
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT * FROM simulation_jobs WHERE job_id = $1",
            job_id,
        )
        if row is None:
            raise HTTPException(status_code=404, detail="Job não encontrado")

    result = None
    if row["result_json"] and row["status"] == "done":
        try:
            result = SimulationResultDetail(**row["result_json"])
        except Exception as exc:
            log.warning("Erro ao desserializar result_json de %s: %s", job_id, exc)

    return SimulationJobDetail(
        job_id=str(row["job_id"]),
        fire_id=row["fire_id"],
        status=row["status"],
        requested_at=row["requested_at"],
        started_at=row["started_at"],
        completed_at=row["completed_at"],
        duration_h=row["duration_h"],
        error_message=row["error_message"],
        result=result,
        ignition_lat=row.get("ignition_lat"),
        ignition_lon=row.get("ignition_lon"),
        occurrence_lat=row.get("occurrence_lat"),
        occurrence_lon=row.get("occurrence_lon"),
        ignition_offset_m=(
            _distancia_m(row["ignition_lat"], row["ignition_lon"],
                         row["occurrence_lat"], row["occurrence_lon"])
            if row.get("ignition_lat") is not None and row.get("occurrence_lat") is not None
            else None
        ),
    )


async def _run_and_update(
    job_id: str,
    pool: asyncpg.Pool,
    lat: float,
    lon: float,
    wind_speed_ms: float,
    wind_dir_deg: float,
    wind_midflame_ms: float,
    temperature_c: float,
    humidity_pct: float,
    fm_1h: Optional[float],
    fm_10h: Optional[float],
    fm_100h: Optional[float],
    fm_live_h: Optional[float],
    fm_live_w: Optional[float],
    duration_h: float,
    bbox_km: float,
    landscape_dir: str,
    landscape_file: Optional[str] = None,
    use_gusts: bool = False,
    fuel_moisture_scenario: Optional[str] = None,
    weather_stream_text: Optional[str] = None,
    fuel_moisture_table_text: Optional[str] = None,
    start_time: Optional[datetime] = None,
    use_windninja: bool = False,
    paragem: Optional[dict] = None,
    occurrence_point: Optional[tuple[float, float]] = None,
):
    """Task em background: corre simulação e grava resultado no DB."""
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE simulation_jobs SET status='running', started_at=NOW() WHERE job_id=$1",
            job_id,
        )
    try:
        from fogos_triage.fuel_models import load_fuel_models_csv
        from fogos_triage.fuel_moisture_scenarios import apply_fuel_moisture_scenario
        from fogos_triage.fuel_moisture_table import parse_fuel_moisture_table
        from fogos_triage.landscape import LandscapeRasters, ensure_landscape
        from fogos_triage.schemas import WeatherConditions
        from fogos_triage.simulation import run_simulation_async
        from fogos_triage.triage import gust_weather
        from fogos_triage.lfmc_climatologia import lfmc_borda_chuva
        from fogos_triage.weather import (
            derive_fire_weather, fetch_precipitation_daily, fetch_weather_for_start_time,
        )
        from fogos_triage.weather_stream import parse_weather_stream

        import asyncio as _asyncio
        await _asyncio.get_event_loop().run_in_executor(
            None,
            lambda: ensure_landscape(
                landscape_dir=landscape_dir,
                r2_account_id=os.environ.get("R2_ACCOUNT_ID"),
                r2_access_key_id=os.environ.get("R2_ACCESS_KEY_ID"),
                r2_secret_access_key=os.environ.get("R2_SECRET_ACCESS_KEY"),
                r2_bucket=os.environ.get("R2_BUCKET", "fogos-landscape"),
                r2_prefix=os.environ.get("R2_PREFIX", "landscape/"),
                filename=landscape_file,
            ),
        )

        if landscape_file:
            rasters_kwargs = {"multiband_path": os.path.join(landscape_dir, landscape_file)}
        else:
            rasters_kwargs = {"rasters": LandscapeRasters.from_directory(landscape_dir)}

        # A ignição pode ter sido arrastada no mapa (F2): confirma-se que
        # cai dentro do landscape antes de gastar tempo com a meteo.
        from fogos_triage.landscape import LandscapeReader
        with LandscapeReader(**rasters_kwargs) as _reader:
            if not _reader.contains(lat, lon):
                raise ValueError(
                    f"Ignição em (lat {lat:.4f}, lon {lon:.4f}) fora da área coberta "
                    "pelo landscape — escolha um ponto em Portugal continental."
                )

        fuel_dict = load_fuel_models_csv(
            os.environ.get("FUEL_MODELS_CSV", "/data/fuel_models_pt.csv")
        )

        n_hours = int(math.ceil(duration_h)) + 1

        if weather_stream_text:
            if start_time:
                log.warning(
                    "Simulação %s: start_time ignorado — Weather Stream já "
                    "tem a sua própria linha do tempo", job_id,
                )
            # Weather Stream File (.WXS) FARSITE — substitui o Open-Meteo
            # por inteiro; hora 0 = primeira linha do ficheiro (é um
            # cenário/timeline próprio, não alinhado ao instante actual).
            # Erro de parsing propaga-se e falha o job com mensagem clara
            # (mesmo padrão de run_simulation_async abaixo).
            raw_hourly = parse_weather_stream(weather_stream_text)
            if len(raw_hourly) - 1 < duration_h:
                raise ValueError(
                    f"Weather Stream: só cobre {len(raw_hourly) - 1}h, "
                    f"mas a simulação pediu {duration_h}h"
                )
            weather_source = "weather_stream"
        else:
            # Previsão horária do Open-Meteo (ou arquivo histórico, se
            # start_time for antigo — ver fetch_weather_for_start_time)
            # para toda a duração da simulação. Fallback para meteo única
            # da triagem se a API falhar.
            try:
                raw_hourly = await fetch_weather_for_start_time(lat, lon, start_time, hours_ahead=n_hours)
            except Exception as exc:
                log.warning("Open-Meteo falhou para simulação %s: %s — usando meteo da triagem", job_id, exc)
                raw_hourly = []
            weather_source = "open_meteo" if raw_hourly else "triagem"

        # Humidade viva: climatologia sazonal + precipitação acumulada a
        # 180 dias, para a data da simulação (ver lfmc_climatologia e
        # LFMC_CLIMATOLOGIA_PLAN.md).
        #
        # `start_time` é respeitado de propósito. As humidades mortas já
        # eram derivadas hora a hora da meteo da data pedida; o
        # combustível vivo era o único que ficava preso ao presente,
        # porque herdava o valor da triagem da ocorrência. Com o P180 a
        # vir do arquivo ERA5 (1940 até hoje), uma simulação de um
        # incêndio antigo passa a correr com o combustível vivo desse ano
        # — coisa que o satélite não permitia (o VNP09GA só existe desde
        # 2012).
        #
        # Se falhar, o valor da triagem é o fallback; se nem esse existir,
        # o motor usa os seus defaults.
        # Variante borda_chuva (lfmc_borda_chuva): depois de 29/09 o
        # herbáceo só reverdece com 50 mm de chuva — a melhor variante da
        # validação PT-FireSprd.
        # Com Weather Stream, a data é a do próprio ficheiro (1.ª linha), que
        # é a linha do tempo da simulação; sem isto, um .WXS de um incêndio
        # de verão corria com o combustível vivo de hoje.
        if weather_stream_text and raw_hourly:
            data_lfmc = raw_hourly[0].timestamp
        else:
            data_lfmc = start_time if start_time else datetime.now()
        fmc_source = "triagem"
        serie_chuva = await fetch_precipitation_daily(lat, lon, data_lfmc)
        if serie_chuva is not None:
            fm_live_h, fm_live_w, p180_mm = lfmc_borda_chuva(data_lfmc.date(), serie_chuva)
            fmc_source = "climatologia"
            log.info(
                "Simulação %s: LFMC climatologia para %s — herbáceo=%.0f%% "
                "lenhoso=%.0f%% (P180=%.0fmm)",
                job_id, data_lfmc.date(), fm_live_h, fm_live_w, p180_mm,
            )
        else:
            log.warning(
                "Simulação %s: sem precipitação acumulada para %s — mantém o da triagem",
                job_id, data_lfmc.date(),
            )

        if raw_hourly:
            # derive_fire_weather aplica Simard 1968 (humidades mortas) + WAF
            # para cada hora
            weather_hourly = [
                derive_fire_weather(
                    wx,
                    live_h_pct=fm_live_h,
                    live_w_pct=fm_live_w,
                )
                for wx in raw_hourly[:n_hours]
            ]
            log.info("Simulação %s: %d snapshots horários Open-Meteo", job_id, len(weather_hourly))
        else:
            # Fallback: meteo estática da triagem para toda a duração
            weather_hourly = [WeatherConditions(
                timestamp=datetime.now(timezone.utc),
                temperature_c=temperature_c,
                relative_humidity_pct=humidity_pct,
                wind_speed_10m_ms=wind_speed_ms,
                wind_gust_10m_ms=wind_speed_ms,
                wind_direction_deg=wind_dir_deg,
                precipitation_mm_24h=0.0,
                cloud_cover_pct=0.0,
                wind_midflame_ms=wind_midflame_ms,
                fuel_moisture_1h_pct=fm_1h,
                fuel_moisture_10h_pct=fm_10h,
                fuel_moisture_100h_pct=fm_100h,
                fuel_moisture_live_h_pct=fm_live_h,
                fuel_moisture_live_w_pct=fm_live_w,
            )]

        if use_gusts and weather_stream_text:
            log.warning(
                "Simulação %s: use_gusts ignorado — Weather Stream não tem "
                "coluna de rajada", job_id,
            )
        elif use_gusts:
            # Vento de rajada (Open-Meteo) em vez de sustentado, em todas
            # as horas — ver fogos_triage.triage.gust_weather.
            weather_hourly = [gust_weather(wx) for wx in weather_hourly]

        if fuel_moisture_scenario:
            # Cenário-padrão BehavePlus/NWCG em vez das humidades
            # calculadas, em todas as horas — ver
            # fogos_triage.fuel_moisture_scenarios.apply_fuel_moisture_scenario.
            weather_hourly = [
                apply_fuel_moisture_scenario(wx, fuel_moisture_scenario)
                for wx in weather_hourly
            ]

        fuel_moisture_table = None
        fuel_moisture_source = "calculado"
        if fuel_moisture_table_text:
            # Initial Fuel Moistures File (.FMS) FARSITE — humidade por
            # modelo de combustível, aplicada por ponto/vértice dentro de
            # run_simulation_async (ver fogos_triage.fuel_moisture_table).
            fuel_moisture_table = parse_fuel_moisture_table(fuel_moisture_table_text)
            fuel_moisture_source = "table"
        elif fuel_moisture_scenario:
            fuel_moisture_source = "scenario"

        # Campo de vento ajustado ao relevo. AQUI e não antes: o
        # `weather_hourly` só está no estado final depois do gust_weather e
        # do cenário de humidades, e é o vento que a simulação vai mesmo
        # usar que tem de alimentar o WindNinja. Chamar antes daria os
        # campos para o vento sustentado quando o utilizador pediu rajadas.
        wind_fields = None
        if use_windninja:
            windninja_url = os.environ.get("WINDNINJA_URL")
            if not windninja_url:
                log.warning(
                    "Simulação %s: use_windninja pedido mas WINDNINJA_URL não "
                    "está definido — vento uniforme", job_id,
                )
            else:
                from fogos_triage.landscape import LandscapeReader
                from fogos_triage.weather import WAF_SEM_MODELO
                from fogos_triage.windfield import fetch_wind_fields
                from rasterio.warp import transform as _rio_transform
                try:
                    with LandscapeReader(**rasters_kwargs) as _r:
                        _xs, _ys = _rio_transform("EPSG:4326", _r.crs, [lon], [lat])
                        wind_fields = await fetch_wind_fields(
                            windninja_url, _r, _xs[0], _ys[0],
                            bbox_km * 500.0,  # meia-largura em metros
                            weather_hourly,
                            waf_simulacao=WAF_SEM_MODELO,
                        )
                except Exception as exc:
                    log.warning(
                        "Simulação %s: campo de vento falhou (%s) — vento uniforme",
                        job_id, exc,
                    )

        result = await run_simulation_async(
            lat, lon, weather_hourly, fuel_dict, duration_h,
            bbox_km=bbox_km, fuel_moisture_table=fuel_moisture_table,
            wind_fields=wind_fields, **rasters_kwargs,
        )
        # Paragem por o fogo ter passado a "Em Resolução" — o frontend deve
        # dizê-lo, senão o utilizador vê menos horas do que pediu sem saber
        # porquê. None = correu a duração pedida.
        result["meta"]["stopped"] = paragem
        result["meta"]["use_gusts"] = use_gusts and not weather_stream_text
        # Distinto de wind_field_source: diz se foi PEDIDO, para o frontend
        # poder avisar quando foi pedido e não foi cumprido.
        result["meta"]["use_windninja"] = use_windninja
        result["meta"]["fuel_moisture_scenario"] = fuel_moisture_scenario
        result["meta"]["weather_source"] = weather_source
        result["meta"]["fuel_moisture_source"] = fuel_moisture_source
        # Distinto de fuel_moisture_source (que é sobre as MORTAS): diz se
        # o combustível vivo veio da triagem da ocorrência ou foi
        # recalculado no VIIRS para a data pedida. Sem isto não se
        # distingue uma simulação histórica correcta de uma que correu com
        # o verdor de hoje porque o GEE falhou.
        result["meta"]["live_fuel_moisture_source"] = fmc_source
        result["meta"]["live_fuel_moisture_h_pct"] = fm_live_h
        result["meta"]["live_fuel_moisture_w_pct"] = fm_live_w
        result["meta"]["start_time"] = (
            start_time.isoformat() if start_time and not weather_stream_text else None
        )
        # Ignição editada (F2): de onde partiu a simulação face à ocorrência.
        if occurrence_point is not None:
            result["meta"]["occurrence_point"] = list(occurrence_point)
            result["meta"]["ignition_offset_m"] = _distancia_m(lat, lon, *occurrence_point)

        async with pool.acquire() as conn:
            await conn.execute(
                """UPDATE simulation_jobs
                   SET status='done', completed_at=NOW(), result_json=$1
                   WHERE job_id=$2""",
                result,
                job_id,
            )
    except Exception as e:
        log.error("Simulação %s falhou: %s", job_id, e, exc_info=True)
        async with pool.acquire() as conn:
            await conn.execute(
                """UPDATE simulation_jobs
                   SET status='failed', completed_at=NOW(), error_message=$1
                   WHERE job_id=$2""",
                str(e),
                job_id,
            )


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------


@router_health.get(
    "/health",
    response_model=HealthResponse,
    summary="Healthcheck",
    description="Estado do serviço — usado pelo Railway/Docker para healthcheck.",
)
async def health(
    pool: asyncpg.Pool = Depends(get_pool),
    config: APIConfig = Depends(get_config),
):
    db_ok = False
    last_seen = None
    try:
        async with pool.acquire() as conn:
            await conn.fetchval("SELECT 1")
            db_ok = True
            # last_seen do worker = max(last_seen_at)
            last_seen = await conn.fetchval(
                "SELECT MAX(last_seen_at) FROM occurrences"
            )
    except Exception:
        db_ok = False

    return HealthResponse(
        status="ok" if db_ok else "degraded",
        version=config.version,
        database_ok=db_ok,
        worker_last_seen_at=last_seen,
    )
