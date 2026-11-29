import flet as ft
import time
import random
import asyncio
from bleak import BleakScanner, BleakClient
from ia_meta import MetaAIAuditor

# Importação dos nossos módulos
from kalman import FiltroKalman1D
from database import salvar_auditoria, ler_historico, exportar_para_csv

# ==========================================
# 0. Configurações Bluetooth (UART / ELM327)
# ==========================================
UART_RX_CHAR_UUID = "0000ffe1-0000-1000-8000-00805f9b34fb"
UART_TX_CHAR_UUID = "0000ffe1-0000-1000-8000-00805f9b34fb"

buffer_resposta = ""

def manipulador_notificacao(sender, data):
    global buffer_resposta
    buffer_resposta += data.decode("utf-8", errors="ignore")

async def enviar_comando(client, comando):
    global buffer_resposta
    buffer_resposta = ""
    comando_b = (comando + "\r").encode("utf-8")
    await client.write_gatt_char(UART_TX_CHAR_UUID, comando_b)
    
    tempo_inicio = time.time()
    while ">" not in buffer_resposta:
        await asyncio.sleep(0.05)
        if time.time() - tempo_inicio > 3:
            return "TIMEOUT"
    return buffer_resposta.replace(">", "").strip()

def calcular_nivel_combustivel(resposta_hex):
    bytes_hex = resposta_hex.replace(" ", "")
    if len(bytes_hex) >= 6 and bytes_hex.startswith("412F"):
        A = int(bytes_hex[4:6], 16)
        return (A * 100) / 255
    return None

# ==========================================
# 3. Interface Visual do Dashboard (Async)
# ==========================================
async def main(page: ft.Page):
    page.title = "Fuel Scanner - Telemetria Inteligente"
    page.vertical_alignment = ft.MainAxisAlignment.CENTER
    page.horizontal_alignment = ft.CrossAxisAlignment.CENTER
    page.padding = 20
    page.theme_mode = ft.ThemeMode.DARK

    # Títulos e Cabeçalho
    titulo = ft.Text("Fuel Scanner | Dashboard de Auditoria", size=22, weight=ft.FontWeight.BOLD)
    subtitulo = ft.Text("Hyundai Tucson 2012 • Filtro de Kalman Ativo", color="green")
    
    status_db_txt = ft.Text("Modo Local (Módulos Separados + Fórmula UX)", size=12, color="blue")
    status_bt_txt = ft.Text("Bluetooth: Desconectado (A aguardar hardware)", size=12, color="orange")
    
    # Elementos Visuais do Dashboard
    leitura_bruta_txt = ft.Text("Sensor Bruto: A aguardar dados...", size=13, color="grey")
    status_nivel = ft.Text("Variação Calculada: -- Litros", size=18, weight=ft.FontWeight.BOLD)
    
    # Barra de Progresso Visual do Tanque
    barra_tanque = ft.ProgressBar(width=350, value=0.15, color="green", bgcolor="#333333")
    
    # Memória estendida para guardar: [nivel_inicial, nivel_final, variacao]
    dados_telemetria = {"inicial": 15.0, "final": 15.0, "variacao": 0.0}

    # --- LÓGICA DE CONEXÃO BLUETOOTH ---
    async def conectar_bluetooth(e):
        status_bt_txt.value = "A escandear dispositivos BLE (Vgate)..."
        status_bt_txt.color = "blue"
        page.update()
        
        try:
            dispositivos = await BleakScanner.discover(timeout=5.0)
            endereco_vgate = None
            for d in dispositivos:
                if d.name and ("vgate" in d.name.lower() or "vlink" in d.name.lower()):
                    endereco_vgate = d.address
                    break
            
            if not endereco_vgate:
                status_bt_txt.value = "Vgate não encontrado. Utilize o modo simulação."
                status_bt_txt.color = "red"
                page.update()
                return

            status_bt_txt.value = f"A ligar a {endereco_vgate}..."
            page.update()

            async with BleakClient(endereco_vgate) as client:
                await client.start_notify(UART_RX_CHAR_UUID, manipulador_notificacao)
                await enviar_comando(client, "ATZ")
                await asyncio.sleep(1)
                await enviar_comando(client, "ATE0")
                await enviar_comando(client, "ATSP0")
                
                status_bt_txt.value = "Conectado ao Vgate! A ler ECU..."
                status_bt_txt.color = "green"
                page.update()
                
                resp_nivel = await enviar_comando(client, "012F")
                nivel_pct = calcular_nivel_combustivel(resp_nivel)
                
                if nivel_pct is not None:
                    litros_iniciais = (nivel_pct * 50.0) / 100.0 # Assumindo 50L tanque Tucson
                    dados_telemetria["inicial"] = round(litros_iniciais, 2)
                    status_nivel.value = f"Nível Real OBD2: {nivel_pct:.2f}% ({dados_telemetria['inicial']}L)"
                    barra_tanque.value = nivel_pct / 100.0
                else:
                    status_nivel.value = "Erro: ECU não respondeu ao PID"
                
                page.update()

        except Exception as ex:
            status_bt_txt.value = "Erro Bluetooth: Dispositivo indisponível."
            status_bt_txt.color = "red"
            page.update()

    # --- LÓGICA DE SIMULAÇÃO VISUAL ---
    def rodar_simulacao(e):
        botao_simular.disabled = True
        botao_auditar.disabled = True
        resultado.value = ""
        page.update()

        nivel_inicial = 15.0
        nivel_final = 24.0 
        
        filtro = FiltroKalman1D(variancia_processo=0.05, variancia_medicao=4.0, estimativa_inicial=nivel_inicial)
        leitura_bruta_txt.color = "orange"
        status_nivel.color = "blue"
        
        for i in range(40):
            if i < 10:
                verdadeiro = nivel_inicial
                ruido = random.gauss(0, 2.0)
            elif i < 30:
                progresso = (i - 10) / 20.0
                verdadeiro = nivel_inicial + (nivel_final - nivel_inicial) * progresso
                ruido = random.gauss(0, 1.0)
            else:
                verdadeiro = nivel_final
                ruido = random.gauss(0, 1.5)
                
            medicao_com_ruido = verdadeiro + ruido
            estimativa_filtrada = filtro.atualizar(medicao_com_ruido)
            
            leitura_bruta_txt.value = f"Sensor Bruto (com balanço): {medicao_com_ruido:.2f}L"
            variacao_atual = estimativa_filtrada - nivel_inicial
            if variacao_atual < 0: variacao_atual = 0.0
            
            status_nivel.value = f"Variação Calculada: {variacao_atual:.2f} Litros"
            barra_tanque.value = min(estimativa_filtrada / 50.0, 1.0)
            page.update()
            time.sleep(0.05)
        
        dados_telemetria["inicial"] = nivel_inicial
        dados_telemetria["final"] = round(estimativa_filtrada, 2)
        dados_telemetria["variacao"] = round(estimativa_filtrada - nivel_inicial, 2)

        status_nivel.value = f"Variação Calculada: {dados_telemetria['variacao']} Litros"
        status_nivel.color = "green"
        leitura_bruta_txt.value = "Telemetria concluída com sucesso."
        leitura_bruta_txt.color = "grey"
        
        botao_simular.disabled = False
        botao_auditar.disabled = False
        page.update()

    # Campos de Entrada de Dados
    input_posto = ft.TextField(label="Nome do Posto / Bandeira", width=350, height=45)
    input_litros = ft.TextField(label="Litros pagos na bomba (Nota Fiscal)?", keyboard_type=ft.KeyboardType.NUMBER, width=350, height=45)
    
    resultado = ft.Text("", size=13, weight=ft.FontWeight.BOLD)

    # Componentes de Ação
    botao_simular = ft.Button("▶ Iniciar Simulação", on_click=rodar_simulacao)
    botao_bt = ft.Button("Ligar Vgate OBD2", on_click=conectar_bluetooth)

  # --- LÓGICA DE AUDITORIA UNIFICADA (VOLUME + QUALIDADE + MODO SEGURO) ---
    def auditar_clicado(e):
        if dados_telemetria["variacao"] == 0.0:
            resultado.value = "Por favor, execute a telemetria antes de auditar!"
            resultado.color = "orange"
            page.update()
            return

        try:
            nome_posto = input_posto.value.strip() if input_posto.value else "Posto Desconhecido"
            litros_pagos = float(input_litros.value)

            ni = dados_telemetria["inicial"]
            nf = dados_telemetria["final"]
            litros_reais = dados_telemetria["variacao"]
            diferenca = round(litros_pagos - litros_reais, 2)

            # Leitura de qualidade química (usa 0.0 se ainda não houver coleta de LTFT na pista)
            ltft_base = float(dados_telemetria.get("ltft_baseline", 1.5))
            ltft_pos = float(dados_telemetria.get("ltft_pos", 1.5))
            delta_ltft = round(ltft_pos - ltft_base, 2)

            alerta_volume = diferenca > 0.5
            alerta_qualidade = delta_ltft > 10.0

            if alerta_volume and alerta_qualidade:
                veredicto_txt = "ALERTA DUPLO (Volume + Adulteração Química)"
                cor_texto = "red"
            elif alerta_volume:
                veredicto_txt = "ALERTA DE DIVERGÊNCIA VOLUMÉTRICA"
                cor_texto = "red"
            elif alerta_qualidade:
                veredicto_txt = "ALERTA DE ADULTERAÇÃO QUÍMICA (Excesso de Etanol)"
                cor_texto = "red"
            else:
                veredicto_txt = "Abastecimento Seguro e Confiável"
                cor_texto = "green"

            dados_auditoria = {
                "veiculo": "Hyundai Tucson 2012",
                "posto": nome_posto,
                "combustivel_pago": "gasolina",
                "litros_reais": litros_reais,
                "litros_pagos": litros_pagos,
                "nivel_inicial": ni,
                "nivel_final": nf,
                "diferenca": diferenca,
                "ltft_baseline": ltft_base,
                "ltft_pos": ltft_pos,
                "delta_ltft": delta_ltft,
                "alerta_qualidade": alerta_qualidade,
                "veredicto": veredicto_txt,
            }

            auditor = MetaAIAuditor()
            parecer_ia = auditor.analisar_telemetria_fraude(dados_auditoria)

            formula_visual = (
                f"⛽ Partida: {ni}L  |  ➕ Abastecido (Sensor): +{litros_reais}L  |  🟰 Total Final: {nf}L\n"
                f"🧪 Injeção (LTFT): Baseline {ltft_base:+.2f}% -> Pós {ltft_pos:+.2f}% (Delta: {delta_ltft:+.2f}%)\n"
                f"────────────────────────────────────────\n"
                f"Veredicto: {veredicto_txt}\n"
                f"🤖 Parecer da IA: {parecer_ia}\n"
                f"Posto: {nome_posto} | Nota Fiscal: {litros_pagos}L vs Real: {litros_reais}L"
            )

            salvar_auditoria({
                **dados_auditoria,
                "analise_ia_meta": parecer_ia,
            })

            resultado.value = formula_visual
            resultado.color = cor_texto

        except ValueError:
            resultado.value = "Por favor, insira um valor numérico válido para os litros."
            resultado.color = "red"
        except Exception as exc:
            resultado.value = f"Erro inesperado na auditoria: {exc}"
            resultado.color = "red"

        page.update()

        
    botao_auditar = ft.Button("Executar Auditoria de Fraude", on_click=auditar_clicado)

    # --- POP-UP DE HISTÓRICO ---
    lista_historico = ft.ListView(spacing=10, padding=10, height=260, width=420)
    aviso_exportacao = ft.Text("", size=12)

    def acao_exportar(e):
        sucesso, resposta = exportar_para_csv()
        if sucesso:
            aviso_exportacao.value = f"Exportado com sucesso para: {resposta}"
            aviso_exportacao.color = "green"
        else:
            aviso_exportacao.value = f"Erro: {resposta}"
            aviso_exportacao.color = "red"
        page.update()

    botao_exportar_csv = ft.Button("Exportar Relatório (CSV)", on_click=acao_exportar)

    def fechar_dialogo(e=None):
        dialogo_historico.open = False
        aviso_exportacao.value = ""
        page.update()

    dialogo_historico = ft.AlertDialog(
        title=ft.Text("Histórico e Relatórios", weight=ft.FontWeight.BOLD),
        content=ft.Column([
            lista_historico,
            aviso_exportacao,
            botao_exportar_csv
        ], tight=True, spacing=10),
        actions=[ft.TextButton("Fechar", on_click=fechar_dialogo)],
    )
    page.overlay.append(dialogo_historico)

    def abrir_historico(e):
        lista_historico.controls.clear()
        aviso_exportacao.value = ""
        dados = ler_historico()
        
        if not dados:
            lista_historico.controls.append(ft.Text("Nenhum abastecimento registado.", color="grey"))
        else:
            for item in reversed(dados): 
                veredicto = item.get("veredicto", "Sem veredicto")
                posto = item.get("posto", "Posto não identificado")
                p_l = item.get("litros_pagos", "--")
                r_l = item.get("litros_reais", "--")
                cor = "red" if "FRAUDE" in veredicto else "green"
                lista_historico.controls.append(
                    ft.Container(
                        content=ft.Column([
                            ft.Text(f"📍 {posto}", weight="bold", color="cyan"),
                            ft.Text(f"Pagou: {p_l}L | Sensor: {r_l}L"),
                            ft.Text(veredicto, color=cor, size=12)
                        ]),
                        bgcolor="#2A2A2A",
                        padding=10,
                        border_radius=5
                    )
                )
            
        dialogo_historico.open = True
        page.update()

    botao_historico = ft.TextButton("Ver Histórico e Exportar Relatórios", on_click=abrir_historico)

    # --- PAINEL DE TELEMETRIA ---
    painel_telemetria = ft.Container(
        content=ft.Column([
            status_nivel,
            barra_tanque,
            leitura_bruta_txt,
        ], alignment=ft.MainAxisAlignment.CENTER, horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=10),
        bgcolor="#1E1E1E",
        padding=20,
        border_radius=10
    )

    page.add(
        titulo,
        subtitulo,
        status_db_txt,
        status_bt_txt,
        ft.Divider(),
        ft.Row([botao_bt, botao_simular], alignment=ft.MainAxisAlignment.CENTER),
        ft.Divider(),
        painel_telemetria,
        ft.Divider(),
        input_posto,
        input_litros,
        botao_auditar,
        resultado,
        botao_historico
    )

if __name__ == "__main__":
    ft.run(main)