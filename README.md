# Fuel Scan — Intelligent Vehicle Telemetry & Meta AI Auditing

Fuel Scan is an automotive telemetry and fraud-auditing application designed to help drivers identify volumetric discrepancies (short delivery / "bomba baixa") and fuel quality anomalies (such as elevated fuel trim / chemical adulteration indicators) using 1D Kalman Filtering, structured visual reports, and AI reasoning.

## Key Features

1. **1D Kalman Filter (`kalman.py`):** Smooths noisy fuel level readings and tank sloshing to estimate real fuel variation (`litros_reais`).
2. **Unified Auditing & Alerts (`app_movel.py`):** Evaluates volume differences (`diferenca > 0.5 L`) and long-term fuel trim shifts (`delta_ltft > 10.0%`), supporting four verdicts:
   - *Abastecimento Seguro e Confiável*
   - *ALERTA DE DIVERGÊNCIA VOLUMÉTRICA*
   - *ALERTA DE ADULTERAÇÃO QUÍMICA*
   - *ALERTA DUPLO (Volume + Adulteração Química)*
3. **Clear Visual Layout & Simple Summary:** Separates data into **Antes do Abastecimento** and **Dados do Abastecimento** tables alongside a plain-language summary card and chemical alert simulation controls.
4. **Local Persistence, CSV Export & Async Cloud Sync (`database.py`, `sync_client.py`):** Saves audit history locally, exports CSV reports, and sends validated payloads asynchronously to the cloud API with SHA-256 vehicle hashing (zero PII) and local offline queue fallback.

## Project Structure

```text
fuel-scan/
├── app_movel.py              # Main Flet UI, simulation, alerts, history & async sync trigger
├── ia_meta.py                # Audit analysis and natural-language/technical verdicts
├── sync_client.py            # Pydantic payload validation, SHA-256 hashing, API client & offline queue
├── kalman.py                 # 1D Kalman Filter implementation
├── database.py               # Local JSON persistence and CSV export
├── relatorio_auditorias.csv  # Exported audit report
└── requirements.txt          # Project dependencies