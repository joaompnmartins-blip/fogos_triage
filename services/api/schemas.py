"""
Schemas Pydantic para os endpoints da API.

Camada de serialização: traduz entre as dataclasses do domínio e o que
sai/entra na API HTTP. Separar isto do domínio mantém o motor de fogo
desacoplado da framework web.

Convenções:
- Coordenadas em WGS84 (EPSG:4326)
- Distâncias em metros
- Tempos em ISO 8601 com timezone UTC
- Outputs em SI/PT (m/min, kW/m, °C, etc.) — NÃO em English Units
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from fogos_triage.fuel_moisture_scenarios import FUEL_MOISTURE_SCENARIOS


# ---------------------------------------------------------------------------
# Resposta genérica
# ---------------------------------------------------------------------------


class HealthResponse(BaseModel):
    status: str
    service: str = "fogos-triage-api"
    version: str
    database_ok: bool
    worker_last_seen_at: Optional[datetime] = None


# ---------------------------------------------------------------------------
# Fogos / ocorrências
# ---------------------------------------------------------------------------


class WeatherSummary(BaseModel):
    """Meteo resumida para inline em ocorrência."""
    temperature_c: Optional[float] = None
    relative_humidity_pct: Optional[float] = None
    wind_speed_ms: Optional[float] = None
    wind_speed_kmh: Optional[float] = None
    wind_direction_deg: Optional[float] = None
    wind_direction_text: Optional[str] = None
    precipitation_mm_24h: Optional[float] = None
    fire_weather_index: Optional[float] = None
    source: str  # "ipma_fogos" / "open_meteo"
    station_location: Optional[str] = None
    station_distance_km: Optional[float] = None
    observation_at: Optional[datetime] = None


class FireBehaviorSummary(BaseModel):
    """Predição de comportamento (cenário central simplificado)."""
    scenario: str  # "central"/"gusts"
    ros_m_per_min: float
    ros_km_per_h: float
    fireline_intensity_kw_m: float
    flame_length_m: float
    fire_type: str  # "surface"/"torching"/"crowning"/"no_burn"
    direction_max_spread_deg: float
    severity_category: int  # 1-7 (Tedim et al. 2018) — 7 = mais grave
    control_description: str  # Tedim et al. 2018, Tabela 3 — capacidade de controlo
    # Capacidade de extinção pela FLI (Alexander, 5 classes — ver
    # fogos_triage.extincao e LIMIARES_EXTINCAO.md)
    extinction_class: Optional[int] = None
    extinction_label: Optional[str] = None
    extinction_text: Optional[str] = None


class TriageSummary(BaseModel):
    """Triagem resumida para a lista de fogos."""
    priority_class: str  # categoria 1-7 (Tedim et al. 2018) — 7 = mais grave
    priority_score: float  # FLI (kW/m) do cenário central
    fuel_model_code: str
    computed_at: datetime
    central: FireBehaviorSummary
    notes: list[str] = Field(default_factory=list)
    # Triagem na 1.ª coordenada da fogos.pt, ainda não corrigida (muitas
    # vezes o centro da localidade) — ver migração 007. None em triagens
    # anteriores à migração.
    coord_provisional: Optional[bool] = None


class FireListItem(BaseModel):
    """Item da lista priorizada (endpoint /fires)."""
    fire_id: str
    latitude: float
    longitude: float
    location: str
    district: str
    municipality: str
    parish: str
    locality: Optional[str] = None
    natureza_code: int
    natureza_name: str
    status_code: int
    status_name: str
    is_important: bool
    operatives: int
    vehicles: int
    aerial: int
    started_at: datetime
    updated_at: datetime
    # Triagem (opcional — pode não estar feita ainda ou ser natureza não relevante)
    triage: Optional[TriageSummary] = None


class FireListResponse(BaseModel):
    """Resposta paginada de fogos."""
    items: list[FireListItem]
    total: int
    next_cursor: Optional[str] = None


class TerrainDetail(BaseModel):
    """Terreno no ponto da ocorrência."""
    elevation_m: float
    slope_degrees: float
    aspect_degrees: float
    fuel_model_num: int
    fuel_model_code: str
    stand_height_m: Optional[float] = None
    canopy_cover_pct: Optional[float] = None
    canopy_base_height_m: Optional[float] = None


class FireBehaviorDetail(BaseModel):
    """Predição completa de um cenário."""
    scenario: str
    ros_m_per_min: float
    ros_km_per_h: float
    fireline_intensity_kw_m: float
    flame_length_m: float
    heat_per_unit_area_kj_m2: float
    reaction_intensity_kw_m2: float
    direction_max_spread_deg: float
    effective_wind_ms: float
    fire_type: str
    severity_category: int  # 1-7 (Tedim et al. 2018) — 7 = mais grave
    control_description: str  # Tedim et al. 2018, Tabela 3 — capacidade de controlo
    # Fogo de copas (Van Wagner 1977 + Cruz et al. 2005) — None em triagens antigas
    crown_ros_m_per_min: Optional[float] = None
    crown_fraction_burned: Optional[float] = None
    crown_critical_intensity_kw_m: Optional[float] = None
    surface_ros_m_per_min: Optional[float] = None
    surface_fireline_intensity_kw_m: Optional[float] = None
    # Distância máxima de projeção (Albini, terreno plano)
    spotting_distance_m: Optional[float] = None
    spotting_source: Optional[str] = None
    # Capacidade de extinção pela FLI (Alexander, 5 classes — ver
    # fogos_triage.extincao e LIMIARES_EXTINCAO.md)
    extinction_class: Optional[int] = None
    extinction_label: Optional[str] = None
    extinction_text: Optional[str] = None


class TriageDetail(BaseModel):
    """Triagem completa com todos os cenários e diagnóstico."""
    computed_at: datetime
    priority_class: str  # categoria 1-7 (Tedim et al. 2018) — 7 = mais grave
    priority_score: float  # FLI (kW/m) do cenário central
    fuel_model_code: str
    fuel_model_num: int
    terrain: TerrainDetail
    weather: WeatherSummary
    wind_midflame_ms: Optional[float]
    wind_adjustment_factor: Optional[float]
    fuel_moisture_1h_pct: Optional[float]
    fuel_moisture_10h_pct: Optional[float]
    fuel_moisture_100h_pct: Optional[float]
    fuel_moisture_live_h_pct: Optional[float]
    fuel_moisture_live_w_pct: Optional[float]
    scenarios: list[FireBehaviorDetail]
    notes: list[str] = Field(default_factory=list)
    # Triagem na 1.ª coordenada da fogos.pt, ainda não corrigida (muitas
    # vezes o centro da localidade) — ver migração 007. None em triagens
    # anteriores à migração.
    coord_provisional: Optional[bool] = None
    triage_trigger: Optional[str] = None  # "inicial" | "localizacao"


class FireDetailResponse(BaseModel):
    """Detalhe completo (endpoint /fires/{fire_id})."""
    fire_id: str
    sado_id: Optional[str]
    sharepoint_id: Optional[int]
    latitude: float
    longitude: float
    location: str
    district: str
    municipality: str
    parish: str
    locality: Optional[str]
    region: Optional[str]
    subregion: Optional[str]
    dico: Optional[str]
    natureza_code: int
    natureza_name: str
    status_code: int
    status_name: str
    is_active: bool
    is_important: bool
    is_terminated: bool
    operatives: int
    vehicles: int
    aerial: int
    heli_fight: int
    heli_coord: int
    plane_fight: int
    water_means: int
    started_at: datetime
    api_updated_at: datetime
    first_seen_at: datetime
    last_seen_at: datetime
    triage: Optional[TriageDetail] = None


class FireHistoryItem(BaseModel):
    snapshot_at: datetime
    change_type: str  # "created"/"status"/"resources"/"both"
    status_code: int
    status_name: str
    previous_status_code: Optional[int]
    operatives: int
    vehicles: int
    aerial: int
    heli_fight: int
    plane_fight: int


# ---------------------------------------------------------------------------
# GeoJSON para endpoints espaciais
# ---------------------------------------------------------------------------


class GeoJSONPoint(BaseModel):
    type: str = "Point"
    coordinates: list[float]  # [lng, lat]


class GeoJSONFeature(BaseModel):
    type: str = "Feature"
    geometry: GeoJSONPoint
    properties: dict
    id: str


class GeoJSONFeatureCollection(BaseModel):
    type: str = "FeatureCollection"
    features: list[GeoJSONFeature]


# ---------------------------------------------------------------------------
# Fuel models
# ---------------------------------------------------------------------------


class FuelModelInfo(BaseModel):
    """Informação sumária de um modelo de combustível para o frontend."""
    num: int
    code: str
    name: str
    load_dead_t_ha: float
    load_live_t_ha: float
    depth_cm: float
    moist_ext_dead_pct: float
    is_dynamic: bool


# ---------------------------------------------------------------------------
# Simulação ForeFire
# ---------------------------------------------------------------------------


def _check_fuel_moisture_scenario(v: Optional[str]) -> Optional[str]:
    if v is not None and v not in FUEL_MOISTURE_SCENARIOS:
        raise ValueError(
            f"Cenário de humidade desconhecido: {v!r} "
            f"(válidos: {sorted(FUEL_MOISTURE_SCENARIOS)})"
        )
    return v


def _check_no_fuel_moisture_override_conflict(self):
    """fuel_moisture_scenario (cenário BehavePlus fixo) e
    fuel_moisture_table_text (tabela FARSITE .FMS por modelo de
    combustível) são dois overrides de humidade mutuamente exclusivos
    — só um pode estar activo por simulação."""
    if self.fuel_moisture_scenario is not None and self.fuel_moisture_table_text is not None:
        raise ValueError(
            "fuel_moisture_scenario e fuel_moisture_table_text são "
            "mutuamente exclusivos — escolher um dos dois overrides de humidade"
        )
    return self


class SimulationRequest(BaseModel):
    """Pedido de simulação ForeFire."""
    fire_id: str
    # Até 72 h (simulation.DURACAO_MAX_H); acima de 24 h a resolução por
    # omissão passa a 30 m (simulation.RESOLUCAO_LONGA_M).
    duration_h: float = Field(default=3.0, ge=0.5, le=72.0)
    # Override de meteo (se ausente, usa-se a meteo da ocorrência)
    wind_speed_ms: Optional[float] = None
    wind_direction_deg: Optional[float] = None
    # Usa a velocidade de rajada (Open-Meteo) em vez do vento sustentado
    # em todas as horas da simulação — ver fogos_triage.triage.gust_weather
    use_gusts: bool = True
    # Substitui as humidades de combustível calculadas por um cenário
    # BehavePlus/NWCG fixo (chave de fogos_triage.fuel_moisture_scenarios,
    # ex. "D3L2") — ver apply_fuel_moisture_scenario
    fuel_moisture_scenario: Optional[str] = None
    # Override de bbox (se ausente, usa-se janela default 20×20 km)
    bbox_km: Optional[float] = Field(default=None, ge=2.0, le=50.0)
    # Texto bruto de um Weather Stream File (.WXS) FARSITE — substitui o
    # Open-Meteo por inteiro (ver fogos_triage.weather_stream). Lido pelo
    # frontend localmente (FileReader), sem endpoint de upload.
    weather_stream_text: Optional[str] = None
    # Texto bruto de um Initial Fuel Moistures File (.FMS) FARSITE —
    # humidade por modelo de combustível, mutuamente exclusivo com
    # fuel_moisture_scenario (ver fogos_triage.fuel_moisture_table).
    fuel_moisture_table_text: Optional[str] = None
    # Início da simulação (default None = agora). Ignorado (com aviso)
    # se weather_stream_text também for dado — o ficheiro já tem a sua
    # própria linha do tempo. Ver fogos_triage.weather.fetch_weather_for_start_time.
    start_time: Optional[datetime] = None
    # Vento ajustado ao relevo (sidecar WindNinja) em vez de vento
    # espacialmente uniforme. Opt-in não pelo custo — medido em ~6.5 s por
    # hora simulada, 2.2x numa simulação de 3h — mas por depender de um
    # serviço externo cujo campo ainda não foi validado contra fogos
    # reais. Falha aberta: se o sidecar não responder, a simulação corre
    # com vento uniforme e diz-o em meta.wind_field_source.
    use_windninja: bool = False
    # Ponto de ignição editado no mapa (F2). Sem eles, a coordenada atual
    # da ocorrência (a última que a fogos.pt deu). Os dois ou nenhum.
    # Tem de cair dentro do landscape — verificado no job, que é onde o
    # landscape já está garantido (o job falha com a mensagem).
    ignition_lat: Optional[float] = Field(default=None, ge=-90, le=90)
    ignition_lon: Optional[float] = Field(default=None, ge=-180, le=180)

    _validate_fuel_moisture_scenario = field_validator("fuel_moisture_scenario")(
        _check_fuel_moisture_scenario
    )
    _validate_no_fuel_moisture_conflict = model_validator(mode="after")(
        _check_no_fuel_moisture_override_conflict
    )

    @model_validator(mode="after")
    def _check_ignition_pair(self):
        if (self.ignition_lat is None) != (self.ignition_lon is None):
            raise ValueError("ignition_lat e ignition_lon vão juntos (os dois ou nenhum)")
        return self


class SimulationJob(BaseModel):
    job_id: str
    fire_id: str
    status: str  # "pending"/"running"/"done"/"failed"
    requested_at: datetime
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    duration_h: float
    error_message: Optional[str] = None
    # Ponto de ignição usado e o da ocorrência nesse momento (F2).
    # Opcionais: jobs anteriores à migração 008 não os têm.
    ignition_lat: Optional[float] = None
    ignition_lon: Optional[float] = None
    occurrence_lat: Optional[float] = None
    occurrence_lon: Optional[float] = None
    ignition_offset_m: Optional[float] = None


class PerimeterSnapshot(BaseModel):
    t_h: float
    area_ha: float
    geojson: dict
    ros_max_m_min: float
    fli_max_kw_m: float
    flame_max_m: float


class WeatherHourlyPoint(BaseModel):
    t_h: int
    timestamp: Optional[datetime] = None
    temperature_c: float
    relative_humidity_pct: float
    wind_speed_ms: float
    wind_gust_ms: Optional[float] = None
    wind_direction_deg: float


class SimulationResultDetail(BaseModel):
    perimeters: list[PerimeterSnapshot]
    # Grelha à hora de chegada (células ardidas com t_h, ROS/FLI/chama
    # locais, classes de extinção e aviso de copas). Resultados anteriores
    # a 2026-12 têm a grelha da hora 0, sem t_h.
    pixel_grid: dict
    # Resumo por intervalo entre perímetros (grelha_chegada.resumo_periodos)
    # e limiares/textos das classes de extinção — vazios em resultados antigos.
    periodos: list[dict] = []
    extincao: dict = {}
    spread_arrows: dict = {}
    weather_hourly: list[WeatherHourlyPoint] = []
    meta: dict


class SimulationJobDetail(SimulationJob):
    """Detalhe completo — inclui resultado quando status=done."""
    result: Optional[SimulationResultDetail] = None


# ---------------------------------------------------------------------------
# Simulação livre — ignição definida à mão (ponto ou linha), independente
# de qualquer ocorrência real do fogos.pt. Mesmo motor (run_simulation_*),
# fluxo/persistência próprios (ver services/api/routes_freesim.py).
# ---------------------------------------------------------------------------


class FreeSimulationRequest(BaseModel):
    """Pedido de simulação livre — ignição definida pelo utilizador."""
    # Lista de (lat, lon); 1 ponto = ignição pontual, 2+ = linha de ignição
    ignition_points: list[tuple[float, float]] = Field(min_length=1, max_length=50)
    # Até 72 h (simulation.DURACAO_MAX_H); acima de 24 h a resolução por
    # omissão passa a 30 m (simulation.RESOLUCAO_LONGA_M).
    duration_h: float = Field(default=3.0, ge=0.5, le=72.0)
    # Usa a velocidade de rajada (Open-Meteo) em vez do vento sustentado
    # em todas as horas da simulação — ver fogos_triage.triage.gust_weather
    use_gusts: bool = True
    # Substitui as humidades de combustível calculadas por um cenário
    # BehavePlus/NWCG fixo (chave de fogos_triage.fuel_moisture_scenarios,
    # ex. "D3L2") — ver apply_fuel_moisture_scenario
    fuel_moisture_scenario: Optional[str] = None
    bbox_km: Optional[float] = Field(default=None, ge=2.0, le=50.0)
    # Texto bruto de um Weather Stream File (.WXS) FARSITE — substitui o
    # Open-Meteo por inteiro (ver fogos_triage.weather_stream). Lido pelo
    # frontend localmente (FileReader), sem endpoint de upload.
    weather_stream_text: Optional[str] = None
    # Texto bruto de um Initial Fuel Moistures File (.FMS) FARSITE —
    # humidade por modelo de combustível, mutuamente exclusivo com
    # fuel_moisture_scenario (ver fogos_triage.fuel_moisture_table).
    fuel_moisture_table_text: Optional[str] = None
    # Início da simulação (default None = agora). Ignorado (com aviso)
    # se weather_stream_text também for dado — o ficheiro já tem a sua
    # própria linha do tempo. Ver fogos_triage.weather.fetch_weather_for_start_time.
    start_time: Optional[datetime] = None
    # Vento ajustado ao relevo (sidecar WindNinja) em vez de vento
    # espacialmente uniforme. Opt-in não pelo custo — medido em ~6.5 s por
    # hora simulada, 2.2x numa simulação de 3h — mas por depender de um
    # serviço externo cujo campo ainda não foi validado contra fogos
    # reais. Falha aberta: se o sidecar não responder, a simulação corre
    # com vento uniforme e diz-o em meta.wind_field_source.
    use_windninja: bool = False

    _validate_fuel_moisture_scenario = field_validator("fuel_moisture_scenario")(
        _check_fuel_moisture_scenario
    )
    _validate_no_fuel_moisture_conflict = model_validator(mode="after")(
        _check_no_fuel_moisture_override_conflict
    )


class FreeSimulationJob(BaseModel):
    job_id: str
    ignition_points: list[tuple[float, float]]
    status: str  # "pending"/"running"/"done"/"failed"
    requested_at: datetime
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    duration_h: float
    error_message: Optional[str] = None


class FreeSimulationJobDetail(FreeSimulationJob):
    """Detalhe completo — inclui resultado quando status=done."""
    result: Optional[SimulationResultDetail] = None
