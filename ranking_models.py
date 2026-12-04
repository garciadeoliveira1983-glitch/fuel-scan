from typing import Literal, Optional
from pydantic import BaseModel, Field


class PostoRankingSP(BaseModel):
    posto_id: str = Field(..., min_length=1, description="Hash/ID único do posto (CNPJ ou Place ID)")
    nome: str = Field(..., min_length=1, description="Nome ou bandeira exibida ao cliente")
    cidade: str = Field(..., min_length=1, description="Município no Estado de São Paulo")
    uf: Literal["SP"] = "SP"
    endereco: str = Field(..., min_length=1, description="Endereço resumido para o cliente")
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    score_confianca: float = Field(..., ge=0.0, le=100.0)
    total_auditorias_reais: int = Field(..., ge=0)
    taxa_conformidade_pct: float = Field(..., ge=0.0, le=100.0)
    preco_referencia_anp: Optional[float] = Field(None, ge=0.0)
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