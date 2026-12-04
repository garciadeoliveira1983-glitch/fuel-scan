import asyncio
import logging
import re
import uuid
from datetime import datetime, timezone

import bcrypt
from fastapi import APIRouter, Depends, HTTPException, status
from motor.motor_asyncio import AsyncIOMotorDatabase
from pydantic import BaseModel, Field, field_validator

from auth_entitlements import (
    PlanoUsuario,
    criar_jwt_usuario,
    obter_db,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/auth", tags=["Autenticação"])

EMAIL_REGEX = re.compile(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$")


# --- Contratos Pydantic ---
class RegistrarRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=120)
    senha: str = Field(..., min_length=8, max_length=72)

    @field_validator("email")
    @classmethod
    def validar_email(cls, v: str) -> str:
        normalizado = v.strip().lower()
        if not EMAIL_REGEX.match(normalizado):
            raise ValueError("Formato de e-mail inválido.")
        return normalizado


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=120)
    senha: str = Field(..., min_length=1, max_length=72)

    @field_validator("email")
    @classmethod
    def normalizar_email(cls, v: str) -> str:
        return v.strip().lower()


class AuthTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_id: str
    plano: PlanoUsuario


# --- Funções Auxiliares de Hash (Thread-Safe para Asyncio) ---
def _gerar_hash_sync(senha: str) -> str:
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(senha.encode("utf-8"), salt).decode("utf-8")


def _verificar_hash_sync(senha: str, senha_hash: str) -> bool:
    try:
        return bcrypt.checkpw(senha.encode("utf-8"), senha_hash.encode("utf-8"))
    except ValueError:
        return False


# --- Endpoints ---
@router.post(
    "/registrar",
    response_model=AuthTokenResponse,
    status_code=status.HTTP_201_CREATED,
)
async def registrar_usuario(
    payload: RegistrarRequest,
    db: AsyncIOMotorDatabase = Depends(obter_db),
) -> AuthTokenResponse:
    existente = await db.usuarios.find_one({"email": payload.email}, {"_id": 1})
    if existente:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Já existe uma conta registada com este e-mail.",
        )

    senha_hash = await asyncio.to_thread(_gerar_hash_sync, payload.senha)
    user_id = str(uuid.uuid4())
    agora = datetime.now(timezone.utc)

    novo_usuario = {
        "_id": user_id,
        "email": payload.email,
        "senha_hash": senha_hash,
        "plano": PlanoUsuario.FREE.value,
        "pro_expira_em": None,
        "uso_mensal": {
            "mes_referencia": agora.strftime("%Y-%m"),
            "auditorias_realizadas": 0,
        },
        "criado_em": agora,
    }

    try:
        await db.usuarios.insert_one(novo_usuario)
    except Exception as exc:
        logger.error(f"Erro ao criar utilizador no MongoDB: {exc}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Falha ao registar utilizador.",
        )

    token = criar_jwt_usuario(user_id=user_id)
    logger.info(f"Novo utilizador registado: {user_id} ({payload.email})")
    return AuthTokenResponse(
        access_token=token,
        user_id=user_id,
        plano=PlanoUsuario.FREE,
    )


@router.post("/login", response_model=AuthTokenResponse)
async def login_usuario(
    payload: LoginRequest,
    db: AsyncIOMotorDatabase = Depends(obter_db),
) -> AuthTokenResponse:
    doc = await db.usuarios.find_one({"email": payload.email})
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Credenciais inválidas.",
        )

    senha_valida = await asyncio.to_thread(
        _verificar_hash_sync,
        payload.senha,
        str(doc.get("senha_hash", "")),
    )
    if not senha_valida:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Credenciais inválidas.",
        )

    agora = datetime.now(timezone.utc)
    pro_expira_em = doc.get("pro_expira_em")
    if pro_expira_em and pro_expira_em.tzinfo is None:
        pro_expira_em = pro_expira_em.replace(tzinfo=timezone.utc)

    plano_efetivo = (
        PlanoUsuario.PRO
        if doc.get("plano") == PlanoUsuario.PRO.value and pro_expira_em and pro_expira_em > agora
        else PlanoUsuario.FREE
    )

    user_id = str(doc["_id"])
    token = criar_jwt_usuario(user_id=user_id)
    return AuthTokenResponse(
        access_token=token,
        user_id=user_id,
        plano=plano_efetivo,
    )