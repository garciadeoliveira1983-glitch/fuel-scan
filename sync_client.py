from __future__ import annotations

import hashlib
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from dotenv import load_dotenv
from pydantic import BaseModel, Field, field_validator

load_dotenv()

logger = logging.getLogger("fuel_scan.sync_client")

DEFAULT_API_BASE_URL = "https://fuel-scan-api.onrender.com"
DEFAULT_API_KEY = "dev-fuel-scan-key-trocar-em-producao"
FILA_OFFLINE_PATH = Path("fila_sync_pendente.json")


class AuditoriaRemotaPayload(BaseModel):
    veiculo_hash: str = Field(..., min_length=64, max_length=64)
    cnpj_posto: str = Field(..., min_length=14, max_length=14)
    latitude: float = Field(default=-23.2642, ge=-90.0, le=90.0)
    longitude: float = Field(default=-47.2992, ge=-180.0, le=180.0)
    combustivel_pago: str = Field(default="gasolina", min_length=2, max_length=32)
    litros_pagos: float = Field(..., gt=0.0)
    litros_reais_kalman: float = Field(..., ge=0.0)
    diferenca_volume_litros: float
    ltft_baseline_pct: float = Field(default=0.0, ge=-100.0, le=100.0)
    ltft_pos_pct: float = Field(default=0.0, ge=-100.0, le=100.0)
    delta_ltft_pct: float = Field(default=0.0, ge=-200.0, le=200.0)
    alerta_volume: bool
    alerta_qualidade: bool = Field(default=False)
    timestamp_utc: str

    @field_validator("cnpj_posto", mode="before")
    @classmethod
    def validar_cnpj_digitos(cls, valor: Any) -> str:
        texto = "" if valor is None else str(valor)
        somente_digitos = "".join(ch for ch in texto if ch.isdigit())
        if len(somente_digitos) != 14:
            return "00000000000000"
        return somente_digitos

    @field_validator("combustivel_pago", mode="before")
    @classmethod
    def normalizar_combustivel(cls, valor: Any) -> str:
        if not isinstance(valor, str):
            return "gasolina"
        limpo = valor.strip().lower()
        return limpo if limpo else "gasolina"


class SyncResultado(BaseModel):
    status: str
    detalhe: str
    hash_integridade: Optional[str] = None


def gerar_veiculo_hash(identificador_veiculo: str, salt: Optional[str] = None) -> str:
    """Gera hash SHA-256 anonimizado (Zero PII) para identificar o veículo."""
    segredo_sal = salt if salt is not None else os.getenv("FUEL_SCAN_VEHICLE_SALT", "fuel-scan-local-salt")
    base = f"{identificador_veiculo.strip().lower()}|{segredo_sal}".encode("utf-8")
    return hashlib.sha256(base).hexdigest()


def montar_payload_auditoria(
    dados_auditoria: Dict[str, Any],
    cnpj_informado: str = "",
    combustivel_pago: str = "gasolina",
    ltft_baseline_pct: float = 0.0,
    ltft_pos_pct: float = 0.0,
) -> AuditoriaRemotaPayload:
    """Constrói e valida o payload compatível com POST /api/v1/auditorias."""
    litros_pagos = float(dados_auditoria["litros_pagos"])
    litros_reais = float(dados_auditoria["litros_reais"])
    diferenca = round(litros_pagos - litros_reais, 3)
    delta_ltft = round(float(ltft_pos_pct) - float(ltft_baseline_pct), 2)

    veiculo_str = str(dados_auditoria.get("veiculo", "Hyundai Tucson 2012"))
    veiculo_hash = gerar_veiculo_hash(veiculo_str)

    alerta_volume = bool(dados_auditoria.get("alerta_volume", abs(diferenca) > 0.5))
    alerta_qualidade = bool(dados_auditoria.get("alerta_qualidade", abs(delta_ltft) > 10.0))

    return AuditoriaRemotaPayload(
        veiculo_hash=veiculo_hash,
        cnpj_posto=cnpj_informado,
        latitude=float(dados_auditoria.get("latitude", -23.2642)),
        longitude=float(dados_auditoria.get("longitude", -47.2992)),
        combustivel_pago=combustivel_pago,
        litros_pagos=litros_pagos,
        litros_reais_kalman=litros_reais,
        diferenca_volume_litros=diferenca,
        ltft_baseline_pct=float(ltft_baseline_pct),
        ltft_pos_pct=float(ltft_pos_pct),
        delta_ltft_pct=delta_ltft,
        alerta_volume=alerta_volume,
        alerta_qualidade=alerta_qualidade,
        timestamp_utc=datetime.now(timezone.utc).isoformat(),
    )


class FuelScanSyncClient:
    """Cliente HTTP assíncrono para sincronização com a Fuel Scan Intelligence API."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        timeout_segundos: float = 15.0,
        fila_path: Path = FILA_OFFLINE_PATH,
    ) -> None:
        raw_url = (base_url or os.getenv("FUEL_SCAN_API_URL") or DEFAULT_API_BASE_URL).strip().rstrip("/")
        self.base_url = raw_url
        self.api_key = (api_key or os.getenv("FUEL_SCAN_API_KEY") or DEFAULT_API_KEY).strip()
        self.timeout_segundos = timeout_segundos
        self.fila_path = fila_path

    def _carregar_fila(self) -> List[Dict[str, Any]]:
        if not self.fila_path.exists():
            return []
        try:
            conteudo = json.loads(self.fila_path.read_text(encoding="utf-8"))
            return conteudo if isinstance(conteudo, list) else []
        except Exception as exc:
            logger.warning("Falha ao ler fila offline (%s): %s", self.fila_path, exc)
            return []

    def _salvar_fila(self, itens: List[Dict[str, Any]]) -> None:
        try:
            self.fila_path.write_text(json.dumps(itens, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as exc:
            logger.error("Falha ao gravar fila offline (%s): %s", self.fila_path, exc)

    def _enfileirar_offline(self, payload_dict: Dict[str, Any]) -> None:
        fila = self._carregar_fila()
        fila.append(payload_dict)
        self._salvar_fila(fila)

    async def _post_auditoria(self, client: httpx.AsyncClient, payload_dict: Dict[str, Any]) -> SyncResultado:
        url = f"{self.base_url}/api/v1/auditorias"
        headers = {
            "X-API-Key": self.api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        response = await client.post(url, json=payload_dict, headers=headers)

        if response.status_code in (200, 201):
            dados = response.json() if response.content else {}
            return SyncResultado(
                status="sincronizado",
                detalhe="Auditoria registrada na nuvem com integridade SHA-256.",
                hash_integridade=dados.get("hash_integridade"),
            )

        if response.status_code == 409:
            return SyncResultado(
                status="duplicado_ignorado",
                detalhe="Auditoria já registrada anteriormente na nuvem (anti-replay).",
            )

        if response.status_code == 401:
            return SyncResultado(
                status="erro",
                detalhe="Falha de autenticação (X-API-Key inválida ou ausente no servidor).",
            )

        return SyncResultado(
            status="erro",
            detalhe=f"Servidor retornou HTTP {response.status_code}.",
        )

    async def enviar_auditoria(self, payload: AuditoriaRemotaPayload) -> SyncResultado:
        """Envia uma auditoria validada e faz fallback para fila local se houver falha de rede."""
        payload_dict = payload.model_dump()
        try:
            async with httpx.AsyncClient(timeout=self.timeout_segundos) as client:
                resultado = await self._post_auditoria(client, payload_dict)
                if resultado.status == "sincronizado":
                    await self.drenar_fila_pendente(client_existente=client)
                return resultado
        except httpx.HTTPError as exc:
            logger.warning("Sem conexão com a API (%s). Enfileirando auditoria localmente.", exc)
            self._enfileirar_offline(payload_dict)
            return SyncResultado(
                status="enfileirado_offline",
                detalhe="Sem conexão com a nuvem no momento; salvo na fila para reenvio automático.",
            )
        except Exception as exc:
            logger.exception("Erro inesperado ao sincronizar auditoria: %s", exc)
            self._enfileirar_offline(payload_dict)
            return SyncResultado(
                status="enfileirado_offline",
                detalhe="Falha transitória; auditoria guardada na fila local.",
            )

    async def drenar_fila_pendente(self, client_existente: Optional[httpx.AsyncClient] = None) -> int:
        """Reenvia auditorias acumuladas na fila offline. Retorna a quantidade processada."""
        fila = self._carregar_fila()
        if not fila:
            return 0

        restantes: List[Dict[str, Any]] = []
        enviados = 0

        async def _processar(cliente: httpx.AsyncClient) -> None:
            nonlocal enviados
            for item in fila:
                try:
                    res = await self._post_auditoria(cliente, item)
                    if res.status in ("sincronizado", "duplicado_ignorado"):
                        enviados += 1
                    else:
                        restantes.append(item)
                except httpx.HTTPError:
                    restantes.append(item)

        if client_existente is not None:
            await _processar(client_existente)
        else:
            try:
                async with httpx.AsyncClient(timeout=self.timeout_segundos) as novo_cliente:
                    await _processar(novo_cliente)
            except Exception as exc:
                logger.warning("Não foi possível drenar fila offline: %s", exc)
                return 0

        self._salvar_fila(restantes)
        return enviados