from enum import Enum
from typing import Literal, Optional
from pydantic import BaseModel, Field


class TipoCombustivel(str, Enum):
    GASOLINA = "gasolina"
    ETANOL = "etanol"


class AuditoriaPayload(BaseModel):
    veiculo: str = Field(..., min_length=2, max_length=80, description="Modelo e ano do veículo")
    posto: str = Field(..., min_length=2, max_length=120, description="Nome ou bandeira do posto")
    combustivel_pago: TipoCombustivel = Field(
        default=TipoCombustivel.GASOLINA,
        description="Combustível pago na bomba",
    )

    # Fase 1 — Auditoria de Volume (PID 2F + Kalman)
    litros_reais: float = Field(..., ge=0.0, description="Volume real calculado pelo Filtro de Kalman")
    litros_pagos: float = Field(..., gt=0.0, description="Volume pago na nota fiscal")
    nivel_inicial: float = Field(..., ge=0.0, description="Nível inicial do tanque em litros")
    nivel_final: float = Field(..., ge=0.0, description="Nível final do tanque em litros")
    diferenca: float = Field(..., description="Diferença entre volume pago e real")

    # Fase 2 — Auditoria Química (PID 06/07 — STFT/LTFT)
    ltft_baseline: float = Field(
        default=0.0,
        ge=-100.0,
        le=99.22,
        description="LTFT médio antes do abastecimento (%)",
    )
    ltft_pos: float = Field(
        default=0.0,
        ge=-100.0,
        le=99.22,
        description="LTFT médio após rodar 3-10 km (%)",
    )
    delta_ltft: float = Field(default=0.0, description="Variação de LTFT pós-abastecimento (%)")
    alerta_qualidade: bool = Field(
        default=False,
        description="Indício de adulteração química (excesso de etanol/solvente)",
    )

    veredicto: str = Field(..., min_length=2, max_length=120)
    analise_ia_meta: Optional[str] = Field(
        default=None,
        description="Parecer gerado pelo agente de IA em Modo Seguro",
    )


class PostoRankingSP(BaseModel):
    posto_id: str = Field(..., min_length=1, description="Identificador interno ou hash do posto")
    nome: str = Field(..., min_length=1, description="Nome ou bandeira exibida ao cliente")
    cidade: str = Field(..., min_length=1, description="Município no Estado de São Paulo")
    uf: Literal["SP"] = "SP"
    endereco: str = Field(..., min_length=1, description="Endereço resumido para o cliente")
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    score_confianca: float = Field(
        ...,
        ge=0.0,
        le=100.0,
        description="Índice de 0 a 100 baseado em auditorias reais",
    )
    total_auditorias_reais: int = Field(
        ...,
        ge=0,
        description="Apenas auditorias reais (exclui simulações)",
    )
    taxa_conformidade_pct: float = Field(..., ge=0.0, le=100.0)
    preco_referencia_anp: Optional[float] = Field(
        None,
        ge=0.0,
        description="Referência pública quando disponível",
    )
    url_google_maps: str = Field(..., min_length=1)
    url_waze: str = Field(..., min_length=1)


class MetricasAgregadasPosto(BaseModel):
    posto_id: str = Field(..., min_length=1, description="Hash/ID único do posto (CNPJ ou Place ID)")
    nome: str = Field(..., min_length=1)
    cidade: str = Field(..., min_length=1)
    uf: Literal["SP"] = "SP"
    endereco: str = Field(..., min_length=1)
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    total_auditorias_reais: int = Field(..., ge=0)
    auditorias_sem_alerta_volume: int = Field(..., ge=0)
    auditorias_sem_alerta_quimico: int = Field(..., ge=0)
    auditorias_recentes_90d: int = Field(..., ge=0)
    url_google_maps: str = Field(..., min_length=1)
    url_waze: str = Field(..., min_length=1)


class ResultadoRankingPosto(BaseModel):
    posicao: int = Field(..., ge=1, le=10)
    posto_id: str = Field(..., min_length=1)
    nome: str = Field(..., min_length=1)
    cidade: str = Field(..., min_length=1)
    endereco: str = Field(..., min_length=1)
    score_confianca: float = Field(..., ge=0.0, le=100.0)
    selo_confianca: Literal["Alta Confiança", "Confiável", "Em Coleta de Dados"]
    total_auditorias_reais: int = Field(..., ge=0)
    taxa_conformidade_pct: float = Field(..., ge=0.0, le=100.0)
    url_google_maps: str = Field(..., min_length=1)
    url_waze: str = Field(..., min_length=1)