-- =====================================================================
-- 007: triagem provisória e histórico de localização
--
-- Validação contra o SGIF 2026 (VALIDACAO_TRIAGEM_SGIF_2026.md):
-- - A 1.ª coordenada da fogos.pt está a 625 m (mediana) do ponto real,
--   muitas vezes o centro da localidade. A triagem nesse ponto é
--   PROVISÓRIA até a localização ser corrigida.
-- - Na produção (alto_minho), a correção chega quase sempre perto do
--   fecho da ocorrência (mediana de 18 min entre a última triagem e a
--   Conclusão). O worker ignorava as terminadas, por isso 1216 de 6808
--   ocorrências nunca foram triadas no ponto final.
--
-- O histórico passa a guardar a coordenada, para se saber quando a
-- fogos.pt a corrige.
-- =====================================================================

ALTER TABLE triage_results
    ADD COLUMN IF NOT EXISTS coord_provisional      BOOLEAN,
    ADD COLUMN IF NOT EXISTS triage_trigger         VARCHAR(16),
    ADD COLUMN IF NOT EXISTS occurrence_status_code INTEGER,
    ADD COLUMN IF NOT EXISTS fogos_coords_flag      BOOLEAN;

COMMENT ON COLUMN triage_results.coord_provisional IS
    'TRUE na triagem da 1.ª coordenada da fogos.pt (por confirmar); FALSE depois de uma correção de localização';
COMMENT ON COLUMN triage_results.triage_trigger IS
    '''inicial'' (1.ª triagem) ou ''localizacao'' (a fogos.pt corrigiu a coordenada)';
COMMENT ON COLUMN triage_results.occurrence_status_code IS
    'Estado da ocorrência na fogos.pt no momento da triagem (8/9 = já terminada)';
COMMENT ON COLUMN triage_results.fogos_coords_flag IS
    'Campo "coords" da fogos.pt no momento da triagem (significado por confirmar)';

ALTER TABLE occurrence_history
    ADD COLUMN IF NOT EXISTS latitude  DOUBLE PRECISION,
    ADD COLUMN IF NOT EXISTS longitude DOUBLE PRECISION;

COMMENT ON COLUMN occurrence_history.latitude IS
    'Coordenada da ocorrência neste registo; change_type = ''location'' quando só ela mudou';
