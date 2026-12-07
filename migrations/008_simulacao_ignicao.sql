-- =====================================================================
-- 008: ponto de ignição das simulações ligadas a ocorrências (F2)
--
-- A ignição da simulação passou a ser editável no mapa: o utilizador pode
-- arrastá-la para o sítio onde o fogo está de facto (a coordenada da
-- fogos.pt é muitas vezes o centro da localidade). Guarda-se o ponto
-- usado e o da ocorrência nesse momento, para se saber depois se a
-- simulação partiu da coordenada oficial ou de um local corrigido.
-- =====================================================================

ALTER TABLE simulation_jobs
    ADD COLUMN IF NOT EXISTS ignition_lat   DOUBLE PRECISION,
    ADD COLUMN IF NOT EXISTS ignition_lon   DOUBLE PRECISION,
    ADD COLUMN IF NOT EXISTS occurrence_lat DOUBLE PRECISION,
    ADD COLUMN IF NOT EXISTS occurrence_lon DOUBLE PRECISION;

COMMENT ON COLUMN simulation_jobs.ignition_lat IS
    'Ponto de ignição usado na simulação (editado ou o da ocorrência)';
COMMENT ON COLUMN simulation_jobs.occurrence_lat IS
    'Coordenada da ocorrência no momento do pedido (ver 008)';
