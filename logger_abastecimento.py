import asyncio
import csv
import time
from bleak import BleakScanner, BleakClient

# UUIDs padrão para comunicação Serial (UART) na maioria dos clones ELM327 BLE e Vgate
UART_SERVICE_UUID = "0000ffe0-0000-1000-8000-00805f9b34fb"
UART_RX_CHAR_UUID = "0000ffe1-0000-1000-8000-00805f9b34fb"
UART_TX_CHAR_UUID = "0000ffe1-0000-1000-8000-00805f9b34fb"

# Variável global para armazenar a resposta bruta do buffer do ELM327
buffer_resposta = ""

def manipulador_notificacao(sender, data):
    """Callback acionado sempre que o Vgate envia dados via Bluetooth."""
    global buffer_resposta
    buffer_resposta += data.decode("utf-8", errors="ignore")

async def enviar_comando(client, comando, aguardar_prompt=True):
    """Envia um comando AT ou PID e aguarda o caractere '>' do ELM327."""
    global buffer_resposta
    buffer_resposta = ""
    comando_b = (comando + "\r").encode("utf-8")
    await client.write_gatt_char(UART_TX_CHAR_UUID, comando_b)
    
    if aguardar_prompt:
        tempo_inicio = time.time()
        while ">" not in buffer_resposta:
            await asyncio.sleep(0.05)
            # Timeout de 3 segundos
            if time.time() - tempo_inicio > 3:
                return "TIMEOUT"
        
        # Limpa espaços e quebras de linha da resposta
        resposta_limpa = buffer_resposta.replace(">", "").strip()
        return resposta_limpa
    return ""

def calcular_rpm(resposta_hex):
    # Resposta esperada: "41 0C XX YY"
    bytes_hex = resposta_hex.replace(" ", "")
    if len(bytes_hex) >= 8 and bytes_hex.startswith("410C"):
        A = int(bytes_hex[4:6], 16)
        B = int(bytes_hex[6:8], 16)
        return ((A * 256) + B) / 4
    return 0

def calcular_nivel_combustivel(resposta_hex):
    # Resposta esperada: "41 2F XX"
    bytes_hex = resposta_hex.replace(" ", "")
    if len(bytes_hex) >= 6 and bytes_hex.startswith("412F"):
        A = int(bytes_hex[4:6], 16)
        return (A * 100) / 255 # Retorna porcentagem 0-100%
    return None

async def main():
    print("Escaneando dispositivos Bluetooth BLE (Vgate)...")
    dispositivos = await BleakScanner.discover()
    endereco_vgate = None
    
    for d in dispositivos:
        if d.name and ("vgate" in d.name.lower() or "vlink" in d.name.lower()):
            endereco_vgate = d.address
            print(f"Vgate encontrado: {d.name} [{d.address}]")
            break
            
    if not endereco_vgate:
        print("Vgate não encontrado. Verifique se está plugado no OBD2.")
        return

    print("Conectando...")
    async with BleakClient(endereco_vgate) as client:
        print("Conectado! Habilitando notificações seriais...")
        await client.start_notify(UART_RX_CHAR_UUID, manipulador_notificacao)
        
        # Rotina de Handshake ELM327
        await enviar_comando(client, "ATZ") # Reseta o chip
        await asyncio.sleep(1)
        await enviar_comando(client, "ATE0") # Desliga Echo para limpar a resposta
        await enviar_comando(client, "ATL0") # Desliga Linefeeds
        await enviar_comando(client, "ATSP0") # Configura para Protocolo Auto (Procura o da Tucson)
        
        print("Iniciando varredura de PIDs (Ctrl+C para parar)...")
        
        with open("log_abastecimento.csv", mode="w", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(["Timestamp", "RPM", "Combustivel_%"])
            
            try:
                while True:
                    resp_rpm = await enviar_comando(client, "010C")
                    rpm = calcular_rpm(resp_rpm)
                    
                    resp_nivel = await enviar_comando(client, "012F")
                    nivel_pct = calcular_nivel_combustivel(resp_nivel)
                    
                    # Se retornar None, a Tucson pode não expor o PID 012F
                    if nivel_pct is None:
                        # Se retornar "NO DATA", significa que a ECU não suporta o pedido padrão
                        nivel_str = "NO DATA / NAO SUPORTADO"
                    else:
                        nivel_str = f"{nivel_pct:.2f}"
                        
                    agora = time.strftime("%H:%M:%S")
                    print(f"[{agora}] RPM: {rpm} | Tanque: {nivel_str}%")
                    writer.writerow([agora, rpm, nivel_str])
                    
                    await asyncio.sleep(1) # Intervalo entre leituras
                    
            except KeyboardInterrupt:
                print("\nGravação finalizada. Arquivo salvo como log_abastecimento.csv")

if __name__ == "__main__":
    asyncio.run(main())