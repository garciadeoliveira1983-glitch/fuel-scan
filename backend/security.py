import os
import secrets
import time
from collections import defaultdict, deque
from typing import Deque, Dict
from dotenv import load_dotenv
from fastapi import Header, HTTPException, Request, status

load_dotenv()

API_KEY_ESPERADA = os.getenv("FUEL_SCAN_API_KEY", "dev-fuel-scan-key-trocar-em-producao")
RATE_LIMIT_MAX_REQS = int(os.getenv("RATE_LIMIT_MAX_REQS", "60"))
RATE_LIMIT_JANELA_SEG = int(os.getenv("RATE_LIMIT_JANELA_SEG", "60"))

# Janela deslizante em memória por IP
_requisicoes_por_ip: Dict[str, Deque[float]] = defaultdict(deque)


async def verificar_api_key(x_api_key: str = Header(..., alias="X-API-Key")) -> str:
    """Valida a chave de API em tempo constante para mitigar timing attacks."""
    if not x_api_key or not secrets.compare_digest(x_api_key, API_KEY_ESPERADA):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Credencial de acesso inválida ou ausente.",
        )
    return x_api_key


async def aplicar_rate_limit(request: Request) -> None:
    """Bloqueia abuso de requisições por IP acima do limite configurado."""
    ip_cliente = request.client.host if request.client else "unknown"
    agora = time.monotonic()
    fila = _requisicoes_por_ip[ip_cliente]

    while fila and (agora - fila[0]) > RATE_LIMIT_JANELA_SEG:
        fila.popleft()

    if len(fila) >= RATE_LIMIT_MAX_REQS:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Limite de requisições excedido. Tente novamente em instantes.",
        )

    fila.append(agora)