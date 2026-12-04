import csv
import io
import logging
import math
import os
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from motor.motor_asyncio import AsyncIOMotorDatabase
from pydantic import BaseModel, Field

from auth_entitlements import (
    PlanoUsuario,
    UsuarioAutenticado,
    WebhookPagamentoPayload,
    consumir_quota_auditoria,
    exigir_plano_pro,
    obter_db,
    obter_usuario_atual,
    verificar_assinatura_webhook,
)
from auth_routes import router as auth_router
from kalman import FiltroKalman1D

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent
INDEX_HTML_PATH = BASE_DIR / "index.html"
WEB_BT_JS_PATH = BASE_DIR / "web_bluetooth_vgate.js"

SESSAO_TTL_SEGUNDOS = 1800  # 30 minutos
TOLERANCIA_FRAUDE_LITROS = 0.5
MIN_AUDITORIAS_ALTA_CONFIANCA = 5


# --- Contratos Pydantic ---
class IniciarSessaoRequest(BaseModel):
    veiculo: str = Field(..., min_length=2, max_length=80)
    capacidade_tanque_litros: float = Field(default=58.0, gt=10.0, le=200.0)
    posto_nome: str = Field(..., min_length=2, max_length=120)
    cidade: str = Field(default="Itu", min_length=2, max_length=80)


class IniciarSessaoResponse(BaseModel):
    sessao_id: str
    criado_em: float
    plano_ativo: PlanoUsuario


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
    detalhe_tecnico: Optional[str] = None


class PostoRankingItem(BaseModel):
    posto_nome: str
    cidade: str
    total_auditorias: int
    taxa_conformidade_pct: float
    alta_confianca: bool


class RankingResponse(BaseModel):
    cidade: str
    plano_ativo: PlanoUsuario
    total_postos_disponiveis: int
    postos_exibidos: List[PostoRankingItem]


# --- Estado da Sessão no Servidor ---
@dataclass
class EstadoSessaoTelemetria:
    sessao_id: str
    owner_user_id: str
    plano_usuario: PlanoUsuario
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


# --- Aplicação FastAPI ---
app = FastAPI(title="Fuel Scan Telemetry API", version="2.0.0")
app.include_router(auth_router)

origens_permitidas = [
    origem.strip()
    for origem in os.getenv(
        "FRONTEND_ORIGIN",
        "https://fuelscan-telemetria.onrender.com,http://127.0.0.1:8000,http://localhost:8000",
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


# --- Rotas de Telemetria (Com Quota FREE/PRO e Anti-IDOR) ---
@app.post(
    "/api/v1/telemetria/sessoes",
    response_model=IniciarSessaoResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Telemetria"],
)
async def iniciar_sessao(
    payload: IniciarSessaoRequest,
    usuario: UsuarioAutenticado = Depends(consumir_quota_auditoria),
) -> IniciarSessaoResponse:
    limpar_sessoes_expiradas()
    sessao_id = str(uuid.uuid4())
    estado = EstadoSessaoTelemetria(
        sessao_id=sessao_id,
        owner_user_id=usuario.user_id,
        plano_usuario=usuario.plano_efetivo,
        veiculo=payload.veiculo.strip(),
        capacidade_tanque_litros=payload.capacidade_tanque_litros,
        posto_nome=payload.posto_nome.strip(),
        cidade=payload.cidade.strip(),
    )
    SESSOES_ATIVAS[sessao_id] = estado
    logger.info(
        f"Sessão iniciada: {sessao_id} | user={usuario.user_id} | plano={usuario.plano_efetivo.value}"
    )
    return IniciarSessaoResponse(
        sessao_id=sessao_id,
        criado_em=estado.criado_em,
        plano_ativo=usuario.plano_efetivo,
    )


@app.post(
    "/api/v1/telemetria/sessoes/{sessao_id}/leituras",
    response_model=LeituraFiltradaResponse,
    tags=["Telemetria"],
)
async def processar_leitura(
    sessao_id: str,
    payload: LeituraBrutaRequest,
    usuario: UsuarioAutenticado = Depends(obter_usuario_atual),
) -> LeituraFiltradaResponse:
    estado = SESSOES_ATIVAS.get(sessao_id)
    if not estado:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Sessão de telemetria não encontrada ou expirada.",
        )
    if estado.owner_user_id != usuario.user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acesso negado a esta sessão de telemetria.",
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
    tags=["Telemetria"],
)
async def finalizar_auditoria(
    sessao_id: str,
    payload: FinalizarAuditoriaRequest,
    usuario: UsuarioAutenticado = Depends(obter_usuario_atual),
    db: AsyncIOMotorDatabase = Depends(obter_db),
) -> FinalizarAuditoriaResponse:
    estado = SESSOES_ATIVAS.get(sessao_id)
    if not estado:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Sessão de telemetria não encontrada ou expirada.",
        )
    if estado.owner_user_id != usuario.user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acesso negado a esta sessão de telemetria.",
        )
    if estado.amostras < 3:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Amostras insuficientes para auditoria (mínimo 3 leituras).",
        )

    SESSOES_ATIVAS.pop(sessao_id, None)

    litros_reais = round(max(0.0, estado.nivel_atual_litros - (estado.nivel_inicial_litros or 0.0)), 2)
    diferenca = round(payload.litros_pagos - litros_reais, 2)
    eh_fraude = diferenca > TOLERANCIA_FRAUDE_LITROS
    veredicto = (
        "ALERTA DE FRAUDE (Bomba Baixa)"
        if eh_fraude
        else "Abastecimento Seguro e Confiável"
    )

    # Detalhe técnico aprofundado liberado exclusivamente para o Plano PRO
    detalhe_tecnico = None
    if usuario.plano_efetivo == PlanoUsuario.PRO:
        detalhe_tecnico = (
            f"Kalman 1D convergiu com {estado.amostras} amostras "
            f"(Inicial={round(estado.nivel_inicial_litros or 0.0, 2)}L, "
            f"Final={estado.nivel_atual_litros}L, Tolerância={TOLERANCIA_FRAUDE_LITROS}L)."
        )

    registro = {
        "sessao_id": sessao_id,
        "user_id": usuario.user_id,
        "veiculo": estado.veiculo,
        "posto_nome": estado.posto_nome,
        "cidade": estado.cidade,
        "litros_pagos": payload.litros_pagos,
        "litros_reais": litros_reais,
        "diferenca_litros": diferenca,
        "conforme": not eh_fraude,
        "veredicto": veredicto,
        "amostras": estado.amostras,
        "criado_em": datetime.now(timezone.utc),
    }
    await db.auditorias.insert_one(registro)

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
        detalhe_tecnico=detalhe_tecnico,
    )


# --- Ranking SP (FREE: limite dinâmico e sem Alta Confiança | PRO: completo) ---
@app.get("/api/v1/ranking", response_model=RankingResponse, tags=["Ranking SP"])
async def consultar_ranking_sp(
    cidade: str = "Itu",
    usuario: UsuarioAutenticado = Depends(obter_usuario_atual),
    db: AsyncIOMotorDatabase = Depends(obter_db),
) -> RankingResponse:
    pipeline: List[Dict[str, Any]] = [
        {"$match": {"cidade": cidade.strip()}},
        {
            "$group": {
                "_id": "$posto_nome",
                "total_auditorias": {"$sum": 1},
                "total_conformes": {"$sum": {"$cond": ["$conforme", 1, 0]}},
            }
        },
    ]

    postos: List[PostoRankingItem] = []
    async for doc in db.auditorias.aggregate(pipeline):
        total = int(doc["total_auditorias"])
        taxa = round((int(doc["total_conformes"]) / total) * 100.0, 1) if total > 0 else 0.0
        postos.append(
            PostoRankingItem(
                posto_nome=str(doc["_id"]),
                cidade=cidade.strip(),
                total_auditorias=total,
                taxa_conformidade_pct=taxa,
                alta_confianca=total >= MIN_AUDITORIAS_ALTA_CONFIANCA,
            )
        )

    postos.sort(key=lambda p: (p.taxa_conformidade_pct, p.total_auditorias), reverse=True)
    total_disponiveis = len(postos)

    if usuario.plano_efetivo == PlanoUsuario.FREE:
        # Remove postos de Alta Confiança (exclusivos PRO) e aplica limite dinâmico proporcional (50%)
        postos_filtrados = [p for p in postos if not p.alta_confianca]
        limite_free = max(1, math.ceil(len(postos_filtrados) * 0.5)) if postos_filtrados else 0
        postos_exibidos = postos_filtrados[:limite_free]
    else:
        postos_exibidos = postos

    return RankingResponse(
        cidade=cidade.strip(),
        plano_ativo=usuario.plano_efetivo,
        total_postos_disponiveis=total_disponiveis,
        postos_exibidos=postos_exibidos,
    )


# --- Exportação de Relatório CSV (Exclusivo PRO) ---
@app.get("/api/v1/auditorias/exportar", tags=["Relatórios"])
async def exportar_relatorio_csv(
    usuario: UsuarioAutenticado = Depends(exigir_plano_pro),
    db: AsyncIOMotorDatabase = Depends(obter_db),
) -> StreamingResponse:
    cursor = db.auditorias.find({"user_id": usuario.user_id}).sort("criado_em", -1)
    linhas = await cursor.to_list(length=1000)

    buffer = io.StringIO()
    campos = [
        "sessao_id",
        "criado_em",
        "veiculo",
        "posto_nome",
        "cidade",
        "litros_pagos",
        "litros_reais",
        "diferenca_litros",
        "veredicto",
    ]
    writer = csv.DictWriter(buffer, fieldnames=campos, extrasaction="ignore")
    writer.writeheader()
    for item in linhas:
        item_copy = dict(item)
        if isinstance(item_copy.get("criado_em"), datetime):
            item_copy["criado_em"] = item_copy["criado_em"].isoformat()
        writer.writerow(item_copy)

    buffer.seek(0)
    return StreamingResponse(
        iter([buffer.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=relatorio_auditorias_fuelscan.csv"},
    )


# --- Webhook de Pagamento (Ativação/Cancelamento Automático do Plano PRO) ---
@app.post("/api/v1/webhooks/pagamento", status_code=status.HTTP_200_OK, tags=["Pagamentos"])
async def webhook_pagamento(
    request: Request,
    x_webhook_signature: str = Header(default=""),
    db: AsyncIOMotorDatabase = Depends(obter_db),
) -> Dict[str, str]:
    corpo_bruto = await request.body()
    if not verificar_assinatura_webhook(corpo_bruto, x_webhook_signature):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Assinatura de webhook inválida.",
        )

    try:
        evento = WebhookPagamentoPayload.model_validate_json(corpo_bruto)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Payload de webhook inválido: {exc}",
        )

    # Idempotência: evita reprocessar o mesmo evento de pagamento
    ja_processado = await db.webhook_eventos.find_one({"_id": evento.event_id})
    if ja_processado:
        return {"status": "ja_processado"}

    await db.webhook_eventos.insert_one(
        {"_id": evento.event_id, "processado_em": datetime.now(timezone.utc)}
    )

    if evento.status == "approved":
        expira_em = datetime.now(timezone.utc) + timedelta(days=evento.dias_validade)
        await db.usuarios.update_one(
            {"_id": evento.user_id},
            {"$set": {"plano": PlanoUsuario.PRO.value, "pro_expira_em": expira_em}},
        )
    else:
        await db.usuarios.update_one(
            {"_id": evento.user_id},
            {"$set": {"plano": PlanoUsuario.FREE.value, "pro_expira_em": None}},
        )

    return {"status": "ok"}