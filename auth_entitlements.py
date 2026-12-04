import hashlib
import hmac
import logging
import os
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any, Callable, Dict, Optional

import jwt
from fastapi import Depends, HTTPException, Header, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

# Configurações carregadas exclusivamente via variáveis de ambiente no Render
JWT_SECRET = os.getenv("JWT_SECRET", "")
JWT_ALGORITHM = "HS256"
MONGODB_URI = os.getenv("MONGODB_URI", "")
MONGODB_DB_NAME = os.getenv("MONGODB_DB_NAME", "fuelscan")
WEBHOOK_SECRET = os.getenv("PAYMENT_WEBHOOK_SECRET", "")

LIMITE_AUDITORIAS_FREE_MES = 3

security = HTTPBearer()


class PlanoUsuario(str, Enum):
    FREE = "FREE"
    PRO = "PRO"


class UsuarioAutenticado(BaseModel):
    user_id: str
    email: str
    plano_efetivo: PlanoUsuario
    auditorias_mes: int = 0
    pro_expira_em: Optional[datetime] = None


class WebhookPagamentoPayload(BaseModel):
    event_id: str = Field(..., min_length=5, max_length=120)
    user_id: str = Field(..., min_length=5, max_length=64)
    status: str = Field(..., pattern="^(approved|refunded|canceled)$")
    dias_validade: int = Field(default=30, ge=1, le=365)


# --- Conexão Singleton com MongoDB (Assíncrona) ---
_mongo_client: Optional[AsyncIOMotorClient] = None


def obter_db() -> AsyncIOMotorDatabase:
    global _mongo_client
    if not MONGODB_URI:
        raise RuntimeError("Variável de ambiente MONGODB_URI não configurada.")
    if _mongo_client is None:
        _mongo_client = AsyncIOMotorClient(MONGODB_URI, serverSelectionTimeoutMS=5000)
    return _mongo_client[MONGODB_DB_NAME]


def _mes_atual_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


def criar_jwt_usuario(user_id: str, horas_validade: int = 24) -> str:
    if not JWT_SECRET:
        raise RuntimeError("Variável de ambiente JWT_SECRET não configurada.")
    agora = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "iat": int(agora.timestamp()),
        "exp": int((agora + timedelta(hours=horas_validade)).timestamp()),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


async def obter_usuario_atual(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: AsyncIOMotorDatabase = Depends(obter_db),
) -> UsuarioAutenticado:
    """
    Valida o JWT e resolve o plano efetivo diretamente no MongoDB,
    evitando uso de permissões expiradas (stale claims).
    """
    if not JWT_SECRET:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Configuração de autenticação indisponível.",
        )

    try:
        payload = jwt.decode(
            credentials.credentials,
            JWT_SECRET,
            algorithms=[JWT_ALGORITHM],
            options={"require": ["sub", "exp"]},
        )
        user_id: str = str(payload["sub"])
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sessão expirada. Faça login novamente.",
        )
    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token de acesso inválido.",
        )

    doc = await db.usuarios.find_one({"_id": user_id})
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Usuário não encontrado.",
        )

    agora = datetime.now(timezone.utc)
    pro_expira_em: Optional[datetime] = doc.get("pro_expira_em")
    if pro_expira_em and pro_expira_em.tzinfo is None:
        pro_expira_em = pro_expira_em.replace(tzinfo=timezone.utc)

    # Rebaixa automaticamente para FREE se a assinatura PRO tiver vencido
    plano_efetivo = (
        PlanoUsuario.PRO
        if doc.get("plano") == PlanoUsuario.PRO.value and pro_expira_em and pro_expira_em > agora
        else PlanoUsuario.FREE
    )

    uso = doc.get("uso_mensal", {})
    mes_corrente = _mes_atual_utc()
    auditorias_mes = (
        int(uso.get("auditorias_realizadas", 0))
        if uso.get("mes_referencia") == mes_corrente
        else 0
    )

    return UsuarioAutenticado(
        user_id=user_id,
        email=doc["email"],
        plano_efetivo=plano_efetivo,
        auditorias_mes=auditorias_mes,
        pro_expira_em=pro_expira_em,
    )


def exigir_plano_pro(
    usuario: UsuarioAutenticado = Depends(obter_usuario_atual),
) -> UsuarioAutenticado:
    """Dependência para bloquear endpoints exclusivos do plano PRO."""
    if usuario.plano_efetivo != PlanoUsuario.PRO:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Recurso exclusivo do Plano Pro. Faça upgrade para liberar.",
        )
    return usuario


async def consumir_quota_auditoria(
    usuario: UsuarioAutenticado = Depends(obter_usuario_atual),
    db: AsyncIOMotorDatabase = Depends(obter_db),
) -> UsuarioAutenticado:
    """
    Controla a quota mensal do plano FREE de forma atômica no MongoDB
    para impedir bypass por requisições concorrentes (race condition).
    """
    if usuario.plano_efetivo == PlanoUsuario.PRO:
        return usuario

    mes_corrente = _mes_atual_utc()

    # Se virou o mês, reseta o contador atomicamente para 1
    res_reset = await db.usuarios.find_one_and_update(
        {
            "_id": usuario.user_id,
            "uso_mensal.mes_referencia": {"$ne": mes_corrente},
        },
        {
            "$set": {
                "uso_mensal": {
                    "mes_referencia": mes_corrente,
                    "auditorias_realizadas": 1,
                }
            }
        },
    )
    if res_reset is not None:
        return usuario

    # Mesmo mês: só incrementa se estiver abaixo do limite do plano FREE
    res_inc = await db.usuarios.find_one_and_update(
        {
            "_id": usuario.user_id,
            "uso_mensal.mes_referencia": mes_corrente,
            "uso_mensal.auditorias_realizadas": {"$lt": LIMITE_AUDITORIAS_FREE_MES},
        },
        {"$inc": {"uso_mensal.auditorias_realizadas": 1}},
    )

    if res_inc is None:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail=(
                f"Limite gratuito atingido ({LIMITE_AUDITORIAS_FREE_MES} auditorias/mês). "
                "Assine o Plano Pro para auditorias ilimitadas."
            ),
        )

    return usuario


def verificar_assinatura_webhook(corpo_bruto: bytes, assinatura_recebida: str) -> bool:
    """Valida HMAC-SHA256 do gateway de pagamento contra falsificação."""
    if not WEBHOOK_SECRET or not assinatura_recebida:
        return False
    esperada = hmac.new(
        WEBHOOK_SECRET.encode("utf-8"),
        corpo_bruto,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(esperada, assinatura_recebida.strip())