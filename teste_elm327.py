import asyncio
import random
from obd_protocol import ClienteOBD2, ELM327Parser, OBDProtocolError
from kalman import FiltroKalman1D


class EmuladorELM327WireLevel:
    def __init__(self, capacidade_tanque: float = 58.0):
        self.capacidade_tanque = capacidade_tanque
        self.litros_atuais = 15.0
        self.stft_real = 0.8
        self.ltft_real = 1.5
        self.injetar_falha_unica = True

    def _litros_para_hex_2f(self, litros: float) -> str:
        pct = max(0.0, min(100.0, (litros / self.capacidade_tanque) * 100.0))
        byte_a = int(round((pct * 255.0) / 100.0))
        return f"41 2F {byte_a:02X}\r\n>"

    def _trim_para_hex(self, pid: str, trim_pct: float) -> str:
        byte_a = int(round(((trim_pct * 128.0) / 100.0) + 128))
        byte_a = max(0, min(255, byte_a))
        return f"41 {pid} {byte_a:02X}\r\n>"

    async def enviar_comando(self, comando: str, timeout: float = 3.0) -> str:
        await asyncio.sleep(0.05)
        cmd = comando.strip().upper()

        if cmd == "ATZ":
            return "ELM327 v2.3 (Vgate iCar Pro Emulado)\r\n>"
        if cmd.startswith("AT"):
            return "OK\r\n>"

        if cmd == "012F" and self.injetar_falha_unica:
            self.injetar_falha_unica = False
            litros_com_ruido = self.litros_atuais + random.gauss(0, 1.2)
            return f"SEARCHING...\r\n{self._litros_para_hex_2f(litros_com_ruido)}"

        if cmd == "012F":
            litros_com_ruido = self.litros_atuais + random.gauss(0, 1.2)
            return self._litros_para_hex_2f(litros_com_ruido)
        if cmd == "0106":
            return self._trim_para_hex("06", self.stft_real + random.gauss(0, 0.5))
        if cmd == "0107":
            return self._trim_para_hex("07", self.ltft_real + random.gauss(0, 0.3))

        return "NO DATA\r\n>"


async def executar_teste_integrado():
    emulador = EmuladorELM327WireLevel(capacidade_tanque=58.0)
    cliente = ClienteOBD2(transporte=emulador, capacidade_tanque_litros=58.0)
    kalman = FiltroKalman1D(variancia_processo=0.05, variancia_medicao=4.0, estimativa_inicial=15.0)

    print("=== 1. INICIALIZANDO PROTOCOLO ELM327 ===")
    await cliente.inicializar_elm327()

    baseline = await cliente.coletar_telemetria()
    ltft_baseline = baseline.ltft_pct
    nivel_inicial = baseline.nivel_tanque_litros
    print(f"[BASELINE] Tanque: {nivel_inicial:.2f}L | LTFT: {ltft_baseline:+.2f}%")

    print("\n=== 2. FASE 1 — NA BOMBA (AUDITORIA DE VOLUME VIA PID 2F) ===")
    litros_pagos = 20.0
    emulador.litros_atuais = 15.0 + 17.5

    nivel_filtrado = nivel_inicial
    for _ in range(30):
        leitura = await cliente.coletar_telemetria()
        nivel_filtrado = kalman.atualizar(leitura.nivel_tanque_litros)

    litros_reais = round(nivel_filtrado - nivel_inicial, 2)
    diferenca_vol = round(litros_pagos - litros_reais, 2)
    alerta_volume = diferenca_vol > 0.5
    print(f"[VOLUME] Pago: {litros_pagos:.2f}L | Kalman (PID 2F): {litros_reais:.2f}L | Dif: {diferenca_vol:.2f}L | Fraude: {alerta_volume}")

    print("\n=== 3. FASE 2 — EM MOVIMENTO (AUDITORIA QUÍMICA VIA PID 06/07) ===")
    emulador.stft_real = 18.5
    emulador.ltft_real = 21.8

    pos_abast = await cliente.coletar_telemetria()
    delta_ltft = round(pos_abast.ltft_pct - ltft_baseline, 2)
    alerta_qualidade = delta_ltft > 10.0
    print(f"[QUALIDADE] LTFT Pós: {pos_abast.ltft_pct:+.2f}% | Delta LTFT: {delta_ltft:+.2f}% | Adulteração: {alerta_qualidade}")

    print("\n=== 4. TESTE DE RESILIÊNCIA (NO DATA) ===")
    try:
        ELM327Parser.limpar_frame("NO DATA\r\n>")
    except OBDProtocolError as exc:
        print(f"[OK] Falha de barramento capturada sem travar o app: {exc}")

    print("\n=== VEREDITO UNIFICADO (MODO SEGURO) ===")
    if alerta_volume or alerta_qualidade:
        print(
            "⚠️  DIVERGÊNCIA DETECTADA — NÃO CONFRONTE NO POSTO.\n"
            "   Guarde a NFC-e com CPF, saia em segurança e exporte o dossiê técnico."
        )


if __name__ == "__main__":
    asyncio.run(executar_teste_integrado())