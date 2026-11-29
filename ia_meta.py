import os
import logging
from typing import Dict, Any, Optional
from pydantic import ValidationError
from models import AuditoriaPayload

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)


class MetaAIAuditor:
    """
    Agente de auditoria de telemetria (Volume + Qualidade Química) operando em Modo Seguro.
    Emite parecer técnico objetivo sem incentivar confronto na pista do posto.
    """

    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or os.getenv("META_AI_API_KEY", "mock_key_for_simulation")

    def analisar_telemetria_fraude(self, dados_auditoria: Dict[str, Any]) -> str:
        try:
            payload = AuditoriaPayload(**dados_auditoria)
            logger.info(f"Auditando telemetria do veículo {payload.veiculo} no posto {payload.posto}...")
            return self._executar_inferencia_meta(payload)
        except ValidationError as ve:
            logger.error(f"Erro de validação no payload de auditoria: {ve}")
            return "Erro: Dados de telemetria inválidos para análise."
        except Exception as e:
            logger.exception(f"Erro crítico na inferência da IA: {e}")
            return f"Erro interno ao processar auditoria: {str(e)}"

    def _executar_inferencia_meta(self, payload: AuditoriaPayload) -> str:
        alerta_volume = payload.diferenca > 0.5
        alerta_quimica = payload.alerta_qualidade or (
            payload.combustivel_pago.value == "gasolina" and payload.delta_ltft > 10.0
        )

        orientacao_segura = (
            "MODO SEGURO: Não confronte funcionários no posto. "
            "Exija a NFC-e com CPF, saia do local em segurança e exporte o relatório CSV para denúncia anônima à ANP/IPEM."
        )

        if alerta_volume and alerta_quimica:
            return (
                f"[Fuel Scan AI | ALERTA DUPLO]: Divergência volumétrica ({payload.litros_pagos}L pagos vs "
                f"{payload.litros_reais}L medidos, dif. {payload.diferenca}L) E alteração anômala de injeção "
                f"(Delta LTFT {payload.delta_ltft:+.2f}%, compatível com excesso de etanol/adulteração) "
                f"no posto '{payload.posto}'. {orientacao_segura}"
            )

        if alerta_volume:
            return (
                f"[Fuel Scan AI | ALERTA VOLUME]: Divergência volumétrica detectada no posto '{payload.posto}'. "
                f"Foram informados {payload.litros_pagos}L, mas o Filtro de Kalman registrou {payload.litros_reais}L "
                f"(diferença de {payload.diferenca}L acima da tolerância de 0.5L). {orientacao_segura}"
            )

        if alerta_quimica:
            return (
                f"[Fuel Scan AI | ALERTA QUALIDADE]: Volume conforme, porém houve salto anômalo nos parâmetros "
                f"de injeção após abastecer no posto '{payload.posto}' (LTFT de {payload.ltft_baseline:+.2f}% para "
                f"{payload.ltft_pos:+.2f}%, Delta {payload.delta_ltft:+.2f}%). Padrão compatível com excesso de etanol "
                f"na gasolina. {orientacao_segura}"
            )

        return (
            f"[Fuel Scan AI | CONFORME]: Abastecimento regular no posto '{payload.posto}'. "
            f"Volume pago ({payload.litros_pagos}L) compatível com a variação medida ({payload.litros_reais}L) "
            f"e parâmetros de injeção estáveis (Delta LTFT: {payload.delta_ltft:+.2f}%)."
        )