from pydantic import BaseModel, Field
from typing import Optional

class AuditoriaPayload(BaseModel):
    veiculo: str = Field(..., description="Modelo e ano do veículo (ex: Hyundai Tucson 2012)")
    posto: str = Field(..., description="Nome ou bandeira do posto de combustíveis")
    litros_reais: float = Field(..., ge=0.0, description="Volume real calculado pelo Filtro de Kalman")
    litros_pagos: float = Field(..., gt=0.0, description="Volume pago na nota fiscal")
    nivel_inicial: float = Field(..., description="Nível inicial do tanque em litros")
    nivel_final: float = Field(..., description="Nível final do tanque em litros")
    diferenca: float = Field(..., description="Diferença absoluta entre pago e real")
    veredicto: str = Field(..., description="Classificação do evento (Seguro vs Alerta de Fraude)")
    analise_ia_meta: Optional[str] = Field(None, description="Parecer gerado pelo agente de IA da Meta em linguagem natural")