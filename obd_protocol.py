import logging
import re
from typing import Protocol, Tuple
from pydantic import BaseModel, Field

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger("fuel_scan.obd")

PADRAO_HEX_PID = re.compile(r"41\s*([0-9A-F]{2})\s*([0-9A-F]{2})")


class OBDProtocolError(Exception):
    """Erro de comunicação ou leitura no protocolo OBD2."""


class TransporteELM327(Protocol):
    async def enviar_comando(self, comando: str, timeout: float = 3.0) -> str:
        ...


class LeituraBrutaECU(BaseModel):
    nivel_tanque_pct: float = Field(..., ge=0.0, le=100.0)
    nivel_tanque_litros: float = Field(..., ge=0.0)
    stft_pct: float = Field(..., ge=-100.0, le=99.22)
    ltft_pct: float = Field(..., ge=-100.0, le=99.22)


class ELM327Parser:
    @staticmethod
    def limpar_frame(resposta_bruta: str) -> str:
        if not resposta_bruta or not isinstance(resposta_bruta, str):
            raise OBDProtocolError("Frame vazio ou inválido recebido da ECU.")
        limpo = resposta_bruta.upper().replace("\r", " ").replace("\n", " ").replace(">", "").strip()
        if "NO DATA" in limpo or "UNABLE TO CONNECT" in limpo or "ERROR" in limpo:
            raise OBDProtocolError(f"ECU retornou falha de barramento: {limpo}")
        return limpo

    @classmethod
    def extrair_byte_unico(cls, resposta_bruta: str, pid_esperado: str) -> int:
        limpo = cls.limpar_frame(resposta_bruta)
        pid_norm = pid_esperado.upper().strip()
        for match in PADRAO_HEX_PID.finditer(limpo):
            pid_recebido, byte_hex = match.group(1), match.group(2)
            if pid_recebido == pid_norm:
                return int(byte_hex, 16)
        raise OBDProtocolError(f"PID {pid_norm} não encontrado no frame: '{limpo}'")

    @classmethod
    def decodificar_nivel_tanque(cls, resposta_bruta: str, capacidade_tanque_litros: float = 58.0) -> Tuple[float, float]:
        byte_a = cls.extrair_byte_unico(resposta_bruta, "2F")
        pct = round((byte_a * 100.0) / 255.0, 2)
        litros = round((pct / 100.0) * capacidade_tanque_litros, 2)
        return pct, litros

    @classmethod
    def decodificar_fuel_trim(cls, resposta_bruta: str, pid_esperado: str) -> float:
        byte_a = cls.extrair_byte_unico(resposta_bruta, pid_esperado)
        return round(((byte_a - 128) * 100.0) / 128.0, 2)


class ClienteOBD2:
    def __init__(self, transporte: TransporteELM327, capacidade_tanque_litros: float = 58.0):
        self.transporte = transporte
        self.capacidade_tanque_litros = capacidade_tanque_litros

    async def inicializar_elm327(self) -> bool:
        for cmd in ["ATZ", "ATE0", "ATL0", "ATS1", "ATSP0"]:
            resp = await self.transporte.enviar_comando(cmd)
            logger.info(f"[INIT] {cmd} -> {resp.strip()}")
            if "ERROR" in resp.upper():
                raise OBDProtocolError(f"Falha na inicialização ELM327 no comando {cmd}")
        return True

    async def coletar_telemetria(self) -> LeituraBrutaECU:
        resp_2f = await self.transporte.enviar_comando("012F")
        resp_06 = await self.transporte.enviar_comando("0106")
        resp_07 = await self.transporte.enviar_comando("0107")

        pct, litros = ELM327Parser.decodificar_nivel_tanque(resp_2f, self.capacidade_tanque_litros)
        stft = ELM327Parser.decodificar_fuel_trim(resp_06, "06")
        ltft = ELM327Parser.decodificar_fuel_trim(resp_07, "07")

        return LeituraBrutaECU(
            nivel_tanque_pct=pct,
            nivel_tanque_litros=litros,
            stft_pct=stft,
            ltft_pct=ltft,
        )