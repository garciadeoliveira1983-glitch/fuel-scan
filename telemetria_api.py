import logging
import os
import secrets
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Optional

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from kalman import FiltroKalman1D

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent
INDEX_HTML_PATH = BASE_DIR / "index.html"
WEB_BT_JS_PATH = BASE_DIR / "web_bluetooth_vgate.js"

# Token de API carregado via variável de ambiente no Render (nunca hardcoded em produção)
API_BEARER_TOKEN = os.getenv("FUELSCAN_API_TOKEN", "dev-token-trocar-em-producao")
SESSAO_TTL_SEGUNDOS = 1800  # 30 minutos
TOLERANCIA_FRAUDE_LITROS = 0.5


# --- Contratos Pydantic ---
class IniciarSessaoRequest(BaseModel):
    veiculo: str = Field(..., min_length=2, max_length=80)
    capacidade_tanque_litros: float = Field(default=58.0, gt=10.0, le=200.0)
    posto_nome: str = Field(..., min_length=2, max_length=120)
    cidade: str = Field(default="Itu", min_length=2, max_length=80)


class IniciarSessaoResponse(BaseModel):
    sessao_id: str
    criado_em: float


class LeituraBrutaRequest(BaseModel):
    nivel_bruto_pct: float = Field(..., ge=0.0, le=100.0)
    ltft_pct: Optional[float] = Field(default=None, ge=-50.0, le=50.0)
    timestamp_ms: int = Field(..., gt=0)


class LeituraFiltradaResponse(BaseModel):
    sessao_id: str
    nivel_bruto_litros: float
    nivel_filtrado_litros: float
    nivel_inicial_litros: float
    variacao_litros: float
    amostras_processadas: int


class FinalizarAuditoriaRequest(BaseModel):
    litros_pagos: float = Field(..., gt=0.0, le=200.0)


class FinalizarAuditoriaResponse(BaseModel):
    sessao_id: str
    posto_nome: str
    litros_pagos: float
    litros_reais: float
    diferenca_litros: float
    veredicto: str


# --- Estado da Sessão no Servidor ---
@dataclass
class EstadoSessaoTelemetria:
    sessao_id: str
    veiculo: str
    capacidade_tanque_litros: float
    posto_nome: str
    cidade: str
    criado_em: float = field(default_factory=time.time)
    ultima_atividade: float = field(default_factory=time.time)
    filtro: Optional[FiltroKalman1D] = None
    nivel_inicial_litros: Optional[float] = None
    nivel_atual_litros: float = 0.0
    amostras: int = 0


SESSOES_ATIVAS: Dict[str, EstadoSessaoTelemetria] = {}


def limpar_sessoes_expiradas() -> None:
    agora = time.time()
    expiradas = [
        sid for sid, st in SESSOES_ATIVAS.items()
        if (agora - st.ultima_atividade) > SESSAO_TTL_SEGUNDOS
    ]
    for sid in expiradas:
        SESSOES_ATIVAS.pop(sid, None)


# --- Segurança (Autenticação Bearer compatível com Swagger UI) ---
security = HTTPBearer()


def verificar_token(
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> str:
    if not secrets.compare_digest(credentials.credentials, API_BEARER_TOKEN):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Token de acesso inválido.",
        )
    return credentials.credentials


# --- Aplicação FastAPI ---
app = FastAPI(title="Fuel Scan Telemetry API", version="1.0.0")

origens_permitidas = [
    origem.strip()
    for origem in os.getenv(
        "FRONTEND_ORIGIN",
        "https://fuelscan.onrender.com,http://127.0.0.1:8000,http://localhost:8000",
    ).split(",")
    if origem.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origens_permitidas,
    allow_credentials=True,
    allow_methods=["POST", "GET"],
    allow_headers=["Authorization", "Content-Type"],
)


# --- Rotas Web (Frontend seguro sem expor a pasta raiz) ---
@app.get("/", include_in_schema=False)
async def servir_frontend() -> FileResponse:
    if not INDEX_HTML_PATH.is_file():
        raise HTTPException(status_code=404, detail="Interface web não encontrada.")
    return FileResponse(INDEX_HTML_PATH, media_type="text/html")


@app.get("/web_bluetooth_vgate.js", include_in_schema=False)
async def servir_ponte_ble() -> FileResponse:
    if not WEB_BT_JS_PATH.is_file():
        raise HTTPException(status_code=404, detail="Script Web Bluetooth não encontrado.")
    return FileResponse(WEB_BT_JS_PATH, media_type="application/javascript")


@app.get("/health", tags=["Infraestrutura"])
async def health_check() -> Dict[str, str]:
    return {"status": "ok"}


# --- Rotas de Telemetria ---
@app.post(
    "/api/v1/telemetria/sessoes",
    response_model=IniciarSessaoResponse,
    status_code=status.HTTP_201_CREATED,
)
async def iniciar_sessao(
    payload: IniciarSessaoRequest,
    _: str = Depends(verificar_token),
) -> IniciarSessaoResponse:
    limpar_sessoes_expiradas()
    sessao_id = str(uuid.uuid4())
    estado = EstadoSessaoTelemetria(
        sessao_id=sessao_id,
        veiculo=payload.veiculo.strip(),
        capacidade_tanque_litros=payload.capacidade_tanque_litros,
        posto_nome=payload.posto_nome.strip(),
        cidade=payload.cidade.strip(),
    )
    SESSOES_ATIVAS[sessao_id] = estado
    logger.info(f"Sessão de telemetria iniciada: {sessao_id} ({estado.veiculo})")
    return IniciarSessaoResponse(sessao_id=sessao_id, criado_em=estado.criado_em)


@app.post(
    "/api/v1/telemetria/sessoes/{sessao_id}/leituras",
    response_model=LeituraFiltradaResponse,
)
async def processar_leitura(
    sessao_id: str,
    payload: LeituraBrutaRequest,
    _: str = Depends(verificar_token),
) -> LeituraFiltradaResponse:
    estado = SESSOES_ATIVAS.get(sessao_id)
    if not estado:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Sessão de telemetria não encontrada ou expirada.",
        )

    nivel_bruto_litros = round((payload.nivel_bruto_pct / 100.0) * estado.capacidade_tanque_litros, 3)

    if estado.filtro is None:
        estado.filtro = FiltroKalman1D(
            variancia_processo=0.05,
            variancia_medicao=4.0,
            estimativa_inicial=nivel_bruto_litros,
        )
        estado.nivel_inicial_litros = nivel_bruto_litros
        nivel_filtrado = nivel_bruto_litros
    else:
        nivel_filtrado = float(estado.filtro.atualizar(nivel_bruto_litros))

    estado.nivel_atual_litros = round(nivel_filtrado, 2)
    estado.amostras += 1
    estado.ultima_atividade = time.time()

    variacao = round(max(0.0, estado.nivel_atual_litros - (estado.nivel_inicial_litros or 0.0)), 2)

    return LeituraFiltradaResponse(
        sessao_id=sessao_id,
        nivel_bruto_litros=round(nivel_bruto_litros, 2),
        nivel_filtrado_litros=estado.nivel_atual_litros,
        nivel_inicial_litros=round(estado.nivel_inicial_litros or 0.0, 2),
        variacao_litros=variacao,
        amostras_processadas=estado.amostras,
    )


@app.post(
    "/api/v1/telemetria/sessoes/{sessao_id}/finalizar",
    response_model=FinalizarAuditoriaResponse,
)
async def finalizar_auditoria(
    sessao_id: str,
    payload: FinalizarAuditoriaRequest,
    _: str = Depends(verificar_token),
) -> FinalizarAuditoriaResponse:
    estado = SESSOES_ATIVAS.pop(sessao_id, None)
    if not estado or estado.amostras < 3:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Sessão inválida ou amostras insuficientes (mínimo 3 leituras).",
        )

    litros_reais = round(max(0.0, estado.nivel_atual_litros - (estado.nivel_inicial_litros or 0.0)), 2)
    diferenca = round(payload.litros_pagos - litros_reais, 2)
    veredicto = (
        "ALERTA DE FRAUDE (Bomba Baixa)"
        if diferenca > TOLERANCIA_FRAUDE_LITROS
        else "Abastecimento Seguro e Confiável"
    )

    logger.info(
        f"Auditoria finalizada [{sessao_id}] Posto={estado.posto_nome} "
        f"Pago={payload.litros_pagos}L Real={litros_reais}L Veredicto={veredicto}"
    )

    return FinalizarAuditoriaResponse(
        sessao_id=sessao_id,
        posto_nome=estado.posto_nome,
        litros_pagos=payload.litros_pagos,
        litros_reais=litros_reais,
        diferenca_litros=diferenca,
        veredicto=veredicto,
    )