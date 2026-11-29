import logging
import os
import re
from contextlib import asynccontextmanager
from typing import Any, Dict, List
from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from pymongo.errors import PyMongoError

from database import AMOSTRA_MINIMA_VEICULOS, mongo_manager
from schemas import (
    AuditoriaIngestaoRequest,
    AuditoriaIngestaoResponse,
    DossieRiscoCNPJResponse,
)
from security import aplicar_rate_limit, verificar_api_key

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger("fuel_scan.api")


@asynccontextmanager
async def lifespan(_: FastAPI):
    await mongo_manager.conectar()
    yield
    await mongo_manager.desconectar()


app = FastAPI(
    title="Fuel Scan Intelligence API (B2B / B2G)",
    version="1.0.0",
    description="Backend anonimizado de auditoria volumétrica e química com integridade SHA-256.",
    lifespan=lifespan,
)

origens_permitidas = os.getenv("CORS_ORIGINS", "http://localhost:8550").split(",")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in origens_permitidas if o.strip()],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["X-API-Key", "Content-Type"],
)


def _classificar_risco(dados: Dict[str, Any]) -> str:
    if dados["veiculos_distintos"] < AMOSTRA_MINIMA_VEICULOS:
        return "AMOSTRAGEM_INSUFICIENTE"
    if dados["taxa_alerta_volume_pct"] >= 30.0 or dados["taxa_alerta_qualidade_pct"] >= 30.0:
        return "ALTA_RECORRENCIA_ANOMALIA"
    if dados["taxa_alerta_volume_pct"] >= 10.0 or dados["taxa_alerta_qualidade_pct"] >= 10.0:
        return "MONITORAMENTO_RECOMENDADO"
    return "CONFORMIDADE_ESTATISTICA"


@app.get("/health", tags=["Infraestrutura"])
async def health_check() -> Dict[str, str]:
    try:
        assert mongo_manager.client is not None
        await mongo_manager.client.admin.command("ping")
        return {"status": "ok", "database": "connected"}
    except Exception as exc:
        logger.error("Health check falhou: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Serviço de banco de dados indisponível.",
        ) from exc


@app.post(
    "/api/v1/auditorias",
    response_model=AuditoriaIngestaoResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(verificar_api_key), Depends(aplicar_rate_limit)],
    tags=["Ingestão"],
)
async def registrar_auditoria(payload: AuditoriaIngestaoRequest) -> AuditoriaIngestaoResponse:
    hash_calculado = payload.calcular_sha256()

    if payload.hash_integridade and payload.hash_integridade != hash_calculado:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Falha na verificação de integridade SHA-256 do payload.",
        )

    documento = payload.model_dump()
    documento["combustivel_pago"] = payload.combustivel_pago.value
    documento["hash_integridade"] = hash_calculado

    try:
        await mongo_manager.inserir_auditoria(documento)
    except ValueError as dup_err:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(dup_err)) from dup_err
    except PyMongoError as db_err:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Erro temporário ao persistir telemetria.",
        ) from db_err

    return AuditoriaIngestaoResponse(
        status="registrado",
        hash_integridade=hash_calculado,
        cnpj_posto=payload.cnpj_posto,
        registrado_em=payload.timestamp_utc,
    )


@app.get(
    "/api/v1/risco/cnpj/{cnpj}",
    response_model=DossieRiscoCNPJResponse,
    dependencies=[Depends(verificar_api_key), Depends(aplicar_rate_limit)],
    tags=["Inteligência B2B/B2G"],
)
async def consultar_dossie_cnpj(cnpj: str) -> DossieRiscoCNPJResponse:
    cnpj_limpo = re.sub(r"\D", "", cnpj)
    if len(cnpj_limpo) != 14:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="CNPJ inválido. Informe exatamente 14 dígitos.",
        )

    try:
        dados = await mongo_manager.agregar_risco_por_cnpj(cnpj_limpo)
    except PyMongoError as db_err:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Erro ao consultar agregação de risco.",
        ) from db_err

    if not dados:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Nenhuma auditoria registrada para o CNPJ informado.",
        )

    return DossieRiscoCNPJResponse(
        **dados,
        amostra_estatistica_valida=dados["veiculos_distintos"] >= AMOSTRA_MINIMA_VEICULOS,
        classificacao_tecnica=_classificar_risco(dados),
    )


@app.get(
    "/api/v1/postos-confiaveis",
    dependencies=[Depends(verificar_api_key), Depends(aplicar_rate_limit)],
    tags=["Lista Branca"],
)
async def obter_postos_confiaveis(
    limite: int = Query(default=20, ge=1, le=100),
) -> List[Dict[str, Any]]:
    try:
        return await mongo_manager.listar_postos_confiaveis(limite=limite)
    except PyMongoError as db_err:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Erro ao listar postos confiáveis.",
        ) from db_err