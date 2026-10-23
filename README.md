
# Fuel Scan — Intelligent Vehicle Telemetry & Meta AI Auditing

Fuel Scan is an automotive IoT and telemetry auditing application designed to protect consumers against fuel pump sub-delivery scams and volumetric fraud. The system pairs real-time 1D Kalman Filtering on OBD2 signals with Meta's open-weights AI reasoning agents to provide an immutable, verifiable audit trail at the pump.

## Core Architecture

1. **Stochastic Ingestion Layer (1D Kalman Filter):** Fuel tank sensors suffer from severe mechanical sloshing and noise. The embedded 1D Kalman filter converges high-variance raw telemetry into a stable volumetric calculation.
2. **Strict Data Contract (Pydantic):** Runtime payload validation via `AuditoriaPayload` ensures type safety and data integrity before downstream inference.
3. **Meta AI Reasoning Engine (`MetaAIAuditor`):** Translates physical telemetry metrics into actionable, natural-language legal and consumer alerts using Meta's open-weights models.
4. **Local Persistence & Export:** Deterministic session logging into JSON and automated CSV compilation for consumer defense records.

## Project Structure

```text
teste-scanner-tucson/
├── app_movel.py              # Main Flet UI and async event lifecycle
├── ia_meta.py                # Meta AI agent integration and inference engine
├── models.py                 # Pydantic data contract and schema validation
├── kalman.py                 # 1D Kalman Filter stochastic implementation
├── database.py               # JSON persistence and CSV report exporter
├── simulador_tanque.py       # Deterministic OBD2 test dataset generator
├── relatorio_auditorias.csv  # Exported audit log
└── requirements.txt          # Production dependencies
```
