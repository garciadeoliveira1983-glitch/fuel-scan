from enum import Enum
from typing import Optional
from pydantic import BaseModel, Field


class TipoCombustivel(str, Enum):
    GASOLINA = "gasolina"
    ETANOL = "etanol"


class AuditoriaPayload(BaseModel):
    veiculo: str = Field(..., min_length=2, max_length=80, description="Modelo e ano do veículo")
    posto: str = Field(..., min_length=2, max_length=120, description="Nome ou bandeira do posto")
    combustivel_pago: TipoCombustivel = Field(default=TipoCombustivel.GASOLINA, description="Combustível pago na bomba")

    # Fase 1 — Auditoria de Volume (PID 2F + Kalman)
    litros_reais: float = Field(..., ge=0.0, description="Volume real calculado pelo Filtro de Kalman")
    litros_pagos: float = Field(..., gt=0.0, description="Volume pago na nota fiscal")
    nivel_inicial: float = Field(..., ge=0.0, description="Nível inicial do tanque em litros")
    nivel_final: float = Field(..., ge=0.0, description="Nível final do tanque em litros")
    diferenca: float = Field(..., description="Diferença entre volume pago e real")

    # Fase 2 — Auditoria Química (PID 06/07 — STFT/LTFT)
    ltft_baseline: float = Field(default=0.0, ge=-100.0, le=99.22, description="LTFT médio antes do abastecimento (%)")
    ltft_pos: float = Field(default=0.0, ge=-100.0, le=99.22, description="LTFT médio após rodar 3-10 km (%)")
    delta_ltft: float = Field(default=0.0, description="Variação de LTFT pós-abastecimento (%)")
    alerta_qualidade: bool = Field(default=False, description="Indício de adulteração química (excesso de etanol/solvente)")

    veredicto: str = Field(..., min_length=2, max_length=120)
    analise_ia_meta: Optional[str] = Field(default=None, description="Parecer gerado pelo agente de IA em Modo Seguro")