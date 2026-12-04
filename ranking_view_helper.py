from typing import List, Literal, Tuple
from ranking_models import ResultadoRankingPosto


def aplicar_regra_plano_ranking(
    ranking_completo: List[ResultadoRankingPosto],
    plano: Literal["free", "pro"] = "free",
) -> Tuple[List[ResultadoRankingPosto], int]:
    """Retorna os postos visíveis para o plano e quantos postos extras ficam bloqueados no free."""
    if plano == "pro":
        return ranking_completo[:10], 0

    visiveis_free = ranking_completo[:3]
    bloqueados = max(len(ranking_completo[:10]) - len(visiveis_free), 0)
    return visiveis_free, bloqueados