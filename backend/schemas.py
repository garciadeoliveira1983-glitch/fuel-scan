import hashlib
import json
import re
from datetime import datetime, timezone
from enum import Enum
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator


class TipoCombustivel(str, Enum):
    GASOLINA = "gasolina"
    ETANOL = "etanol"
    DIESEL = "diesel"


class AuditoriaIngestaoRequest(BaseModel):
    """Payload anonimizado enviado pelo app Fuel Scan (Zero PII - LGPD)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    veiculo_hash: str = Field(..., min_length=16, max_length=64, description="Hash anônimo do veículo")
    cnpj_posto: str = Field(..., description="CNPJ do posto (apenas 14 dígitos)")
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    combustivel_pago: TipoCombustivel

    # Métricas volumétricas (PID 2F + Kalman)
    litros_pagos: float = Field(..., gt=0.0, le=1000.0)
    litros_reais_kalman: float = Field(..., ge=0.0, le=1000.0)
    diferenca_volume_litros: float = Field(..., ge=-100.0, le=1000.0)

    # Métricas químicas (PID 06/07 - Fuel Trim)
    ltft_baseline_pct: float = Field(..., ge=-100.0, le=99.22)
    ltft_pos_pct: float = Field(..., ge=-100.0, le=99.22)
    delta_ltft_pct: float = Field(..., ge=-200.0, le=200.0)

    alerta_volume: bool
    alerta_qualidade: bool
    timestamp_utc: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    hash_integridade: Optional[str] = Field(
        default=None,
        min_length=64,
        max_length=64,
        description="SHA-256 opcional calculado na borda para validação de integridade",
    )

    @field_validator("cnpj_posto")
    @classmethod
    def validar_cnpj(cls, valor: str) -> str:
        apenas_digitos = re.sub(r"\D", "", valor)
        if len(apenas_digitos) != 14:
            raise ValueError("CNPJ deve conter exatamente 14 dígitos numéricos.")
        return apenas_digitos

    def calcular_sha256(self) -> str:
        """Gera hash SHA-256 determinístico dos campos críticos da auditoria."""
        base = {
            "veiculo_hash": self.veiculo_hash,
            "cnpj_posto": self.cnpj_posto,
            "combustivel_pago": self.combustivel_pago.value,
            "litros_pagos": round(self.litros_pagos, 2),
            "litros_reais_kalman": round(self.litros_reais_kalman, 2),
            "delta_ltft_pct": round(self.delta_ltft_pct, 2),
            "timestamp_utc": self.timestamp_utc.replace(microsecond=0).isoformat(),
        }
        serializado = json.dumps(base, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(serializado).hexdigest()


class AuditoriaIngestaoResponse(BaseModel):
    status: str
    hash_integridade: str
    cnpj_posto: str
    registrado_em: datetime


class DossieRiscoCNPJResponse(BaseModel):
    cnpj_posto: str
    total_auditorias: int
    veiculos_distintos: int
    amostra_estatistica_valida: bool
    taxa_alerta_volume_pct: float
    taxa_alerta_qualidade_pct: float
    desvio_medio_volume_litros: float
    delta_medio_ltft_pct: float
    classificacao_tecnica: str
    ultima_auditoria_utc: Optional[datetime] = None