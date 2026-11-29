import logging
import os
from typing import Any, Dict, List, Optional
from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase
from pymongo import ASCENDING, DESCENDING
from pymongo.errors import DuplicateKeyError, PyMongoError
from dotenv import load_dotenv
load_dotenv()
logger = logging.getLogger("fuel_scan.db")

MONGO_URI = os.getenv("MONGODB_URI", "mongodb://localhost:27017")
MONGO_DB_NAME = os.getenv("MONGODB_DB_NAME", "fuel_scan_db")
COLECAO_AUDITORIAS = "auditorias_anonimizadas"
AMOSTRA_MINIMA_VEICULOS = 3


class MongoManager:
    def __init__(self) -> None:
        self.client: Optional[AsyncIOMotorClient] = None
        self.db: Optional[AsyncIOMotorDatabase] = None

    async def conectar(self) -> None:
        self.client = AsyncIOMotorClient(
            MONGO_URI,
            serverSelectionTimeoutMS=5000,
            maxPoolSize=50,
            minPoolSize=5,
        )
        self.db = self.client[MONGO_DB_NAME]
        await self.client.admin.command("ping")
        await self._criar_indices()
        logger.info("Conectado ao MongoDB (%s) e índices verificados.", MONGO_DB_NAME)

    async def desconectar(self) -> None:
        if self.client is not None:
            self.client.close()
            logger.info("Conexão com MongoDB encerrada.")

    async def _criar_indices(self) -> None:
        assert self.db is not None
        col = self.db[COLECAO_AUDITORIAS]
        await col.create_index([("hash_integridade", ASCENDING)], unique=True, name="idx_hash_unico")
        await col.create_index(
            [("cnpj_posto", ASCENDING), ("timestamp_utc", DESCENDING)],
            name="idx_cnpj_timestamp",
        )
        await col.create_index([("veiculo_hash", ASCENDING)], name="idx_veiculo_hash")

    async def inserir_auditoria(self, documento: Dict[str, Any]) -> None:
        assert self.db is not None
        try:
            await self.db[COLECAO_AUDITORIAS].insert_one(documento)
        except DuplicateKeyError as exc:
            raise ValueError("Auditoria duplicada (hash SHA-256 já registrado).") from exc
        except PyMongoError as exc:
            logger.exception("Falha ao persistir auditoria no MongoDB: %s", exc)
            raise

    async def agregar_risco_por_cnpj(self, cnpj: str) -> Optional[Dict[str, Any]]:
        assert self.db is not None
        pipeline = [
            {"$match": {"cnpj_posto": cnpj}},
            {
                "$group": {
                    "_id": "$cnpj_posto",
                    "total_auditorias": {"$sum": 1},
                    "veiculos_set": {"$addToSet": "$veiculo_hash"},
                    "total_alerta_volume": {"$sum": {"$cond": ["$alerta_volume", 1, 0]}},
                    "total_alerta_qualidade": {"$sum": {"$cond": ["$alerta_qualidade", 1, 0]}},
                    "desvio_medio_volume": {"$avg": "$diferenca_volume_litros"},
                    "delta_medio_ltft": {"$avg": "$delta_ltft_pct"},
                    "ultima_auditoria_utc": {"$max": "$timestamp_utc"},
                }
            },
            {
                "$project": {
                    "_id": 0,
                    "cnpj_posto": "$_id",
                    "total_auditorias": 1,
                    "veiculos_distintos": {"$size": "$veiculos_set"},
                    "taxa_alerta_volume_pct": {
                        "$round": [{"$multiply": [{"$divide": ["$total_alerta_volume", "$total_auditorias"]}, 100]}, 2]
                    },
                    "taxa_alerta_qualidade_pct": {
                        "$round": [{"$multiply": [{"$divide": ["$total_alerta_qualidade", "$total_auditorias"]}, 100]}, 2]
                    },
                    "desvio_medio_volume_litros": {"$round": ["$desvio_medio_volume", 2]},
                    "delta_medio_ltft_pct": {"$round": ["$delta_medio_ltft", 2]},
                    "ultima_auditoria_utc": 1,
                }
            },
        ]
        resultados = await self.db[COLECAO_AUDITORIAS].aggregate(pipeline).to_list(length=1)
        return resultados[0] if resultados else None

    async def listar_postos_confiaveis(self, limite: int = 20) -> List[Dict[str, Any]]:
        """Lista Branca: retorna apenas CNPJs com >= 3 veículos distintos e alta conformidade."""
        assert self.db is not None
        pipeline = [
            {
                "$group": {
                    "_id": "$cnpj_posto",
                    "total_auditorias": {"$sum": 1},
                    "veiculos_set": {"$addToSet": "$veiculo_hash"},
                    "alertas": {
                        "$sum": {"$cond": [{"$or": ["$alerta_volume", "$alerta_qualidade"]}, 1, 0]}
                    },
                    "ultima_auditoria_utc": {"$max": "$timestamp_utc"},
                }
            },
            {
                "$project": {
                    "_id": 0,
                    "cnpj_posto": "$_id",
                    "total_auditorias": 1,
                    "veiculos_distintos": {"$size": "$veiculos_set"},
                    "taxa_conformidade_pct": {
                        "$round": [
                            {"$multiply": [{"$subtract": [1, {"$divide": ["$alertas", "$total_auditorias"]}]}, 100]},
                            2,
                        ]
                    },
                    "ultima_auditoria_utc": 1,
                }
            },
            {
                "$match": {
                    "veiculos_distintos": {"$gte": AMOSTRA_MINIMA_VEICULOS},
                    "taxa_conformidade_pct": {"$gte": 90.0},
                }
            },
            {"$sort": {"taxa_conformidade_pct": -1, "total_auditorias": -1}},
            {"$limit": limite},
        ]
        return await self.db[COLECAO_AUDITORIAS].aggregate(pipeline).to_list(length=limite)


mongo_manager = MongoManager()