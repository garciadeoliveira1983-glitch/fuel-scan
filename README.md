# Fuel Scan — Intelligent Vehicle Telemetry & AI Fuel Auditing

Fuel Scan is an automotive IoT and telemetry auditing application designed to protect drivers and fleets against **volumetric fraud (pump skimming)** and **chemical fuel adulteration (excess ethanol/solvents)**. The system combines a wire-level SAE J1979 (ELM327) hexadecimal parser, a 1D Kalman Filter, and an AI reasoning agent operating in **Safe Mode**.

## Core Architecture

1. **Wire-Level OBD2 / ELM327 Protocol (`obd_protocol.py`):** Async initialization (`ATZ`, `ATE0`, `ATL0`, `ATS1`, `ATSP0`) and strict hexadecimal parsing for SAE J1979 PIDs:
   * `PID 2F` — Fuel Tank Level Input (Volumetric audit)
   * `PID 06` / `PID 07` — Short-Term and Long-Term Fuel Trim (`STFT` / `LTFT` chemical anomaly detection)
2. **Stochastic Filtering (`kalman.py`):** Embedded 1D Kalman Filter ($Q=0.05$, $R=4.0$) that removes mechanical sloshing and sensor noise to calculate true refueled volume.
3. **Strict Data Contract (`models.py`):** Runtime Pydantic validation (`AuditoriaPayload`) enforcing physical bounds for both volumetric deltas and post-refuel `LTFT` shifts.
4. **Safe Mode AI Auditor (`ia_meta.py`):** Evaluates volumetric and chemical discrepancies and emits neutral, technical alerts — explicitly advising drivers **never to confront station staff**, recommending NFC-e retention and anonymous reporting to regulatory bodies (ANP / IPEM).
5. **Local Persistence & Export (`database.py`):** Structured JSON logging and one-click CSV export (`relatorio_auditorias.csv`) for consumer defense and regulatory evidence.

## Project Structure

```text
teste-scanner-tucson/
├── app_movel.py              # Main Flet UI and async event lifecycle
├── obd_protocol.py           # SAE J1979 / ELM327 hex parser and async driver
├── teste_elm327.py           # Wire-level ELM327 emulator (Volume + E57 ethanol test)
├── ia_meta.py                # AI auditing engine (Volume + Chemical + Safe Mode)
├── models.py                 # Pydantic data contracts and runtime validation
├── kalman.py                 # 1D Kalman Filter implementation
├── database.py               # JSON persistence and CSV report exporter
├── simulador_tanque.py       # Stochastic tank refill simulator
├── requirements.txt          # Production dependencies
└── .gitignore                # Excludes cache and environment secrets