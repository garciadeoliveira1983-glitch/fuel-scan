import logging
from typing import List
from pydantic import ValidationError
from ranking_models import MetricasAgregadasPosto, ResultadoRankingPosto

logger = logging.getLogger(__name__)

MINIMO_AUDITORIAS_RANKING = 3
CONSTANTE_SUAVIZACAO_K = 5.0
MEDIA_PREVIA_CONSERVADORA = 70.0


def calcular_score_posto(metricas: MetricasAgregadasPosto) -> float:
    """Calcula o score de confiança (0 a 100) com suavização para amostras pequenas."""
    n = metricas.total_auditorias_reais
    if n == 0:
        return 0.0

    pct_volume_ok = metricas.auditorias_sem_alerta_volume / n
    pct_quimico_ok = metricas.auditorias_sem_alerta_quimico / n

    taxa_bruta = ((0.60 * pct_volume_ok) + (0.40 * pct_quimico_ok)) * 100.0
    score_ajustado = ((n * taxa_bruta) + (CONSTANTE_SUAVIZACAO_K * MEDIA_PREVIA_CONSERVADORA)) / (
        n + CONSTANTE_SUAVIZACAO_K
    )
    return round(min(max(score_ajustado, 0.0), 100.0), 2)


def _definir_selo(total_auditorias: int, score: float) -> str:
    if total_auditorias < MINIMO_AUDITORIAS_RANKING:
        return "Em Coleta de Dados"
    if total_auditorias >= 10 and score >= 90.0:
        return "Alta Confiança"
    return "Confiável"


def gerar_top10_cidade_sp(
    postos_cidade: List[MetricasAgregadasPosto],
    cidade_alvo: str,
) -> List[ResultadoRankingPosto]:
    """Filtra elegíveis na cidade de SP, ordena por score e desempate, e retorna até 10 postos."""
    elegiveis = []

    for item in postos_cidade:
        if item.uf != "SP" or item.cidade.strip().lower() != cidade_alvo.strip().lower():
            continue
        if item.total_auditorias_reais < MINIMO_AUDITORIAS_RANKING:
            continue

        score = calcular_score_posto(item)
        taxa_conformidade = round(
            (min(item.auditorias_sem_alerta_volume, item.auditorias_sem_alerta_quimico) / item.total_auditorias_reais)
            * 100.0,
            1,
        )
        elegiveis.append((item, score, taxa_conformidade))

    elegiveis.sort(
        key=lambda x: (x[1], x[0].auditorias_recentes_90d, x[0].total_auditorias_reais),
        reverse=True,
    )

    ranking_final: List[ResultadoRankingPosto] = []
    for idx, (posto, score, taxa_conf) in enumerate(elegiveis[:10], start=1):
        try:
            ranking_final.append(
                ResultadoRankingPosto(
                    posicao=idx,
                    posto_id=posto.posto_id,
                    nome=posto.nome,
                    cidade=posto.cidade,
                    endereco=posto.endereco,
                    score_confianca=score,
                    selo_confianca=_definir_selo(posto.total_auditorias_reais, score),
                    total_auditorias_reais=posto.total_auditorias_reais,
                    taxa_conformidade_pct=taxa_conf,
                    url_google_maps=posto.url_google_maps,
                    url_waze=posto.url_waze,
                )
            )
        except ValidationError as exc:
            logger.error(f"Erro ao validar posto {posto.posto_id} no ranking: {exc}")

    return ranking_final