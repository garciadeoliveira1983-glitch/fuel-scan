import flet as ft
import time
import random
import asyncio
from typing import List
from bleak import BleakScanner, BleakClient
from ia_meta import MetaAIAuditor
from sync_client import FuelScanSyncClient, montar_payload_auditoria

# Importação dos nossos módulos
from kalman import FiltroKalman1D
from database import salvar_auditoria, ler_historico, exportar_para_csv
from ranking_models import MetricasAgregadasPosto, ResultadoRankingPosto
from ranking_engine import gerar_top10_cidade_sp
from ranking_view import RankingSPView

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
    page.vertical_alignment = ft.MainAxisAlignment.START
    page.horizontal_alignment = ft.CrossAxisAlignment.CENTER
    page.padding = 20
    page.scroll = None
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
                    litros_iniciais = (nivel_pct * 50.0) / 100.0  # Assumindo 50L tanque Tucson
                    dados_telemetria["inicial"] = round(litros_iniciais, 2)
                    status_nivel.value = f"Nível Real OBD2: {nivel_pct:.2f}% ({dados_telemetria['inicial']}L)"
                    barra_tanque.value = nivel_pct / 100.0
                else:
                    status_nivel.value = "Erro: ECU não respondeu ao PID"

                page.update()

        except Exception:
            status_bt_txt.value = "Erro Bluetooth: Dispositivo indisponível."
            status_bt_txt.color = "red"
            page.update()

    # --- LÓGICA DE SIMULAÇÃO VISUAL ---
    def rodar_simulacao(e):
        botao_simular.disabled = True
        botao_auditar.disabled = True
        painel_resultado.controls.clear()
        painel_resultado.visible = False
        page.update()

        nivel_inicial = 15.0
        nivel_final = 24.0

        filtro = FiltroKalman1D(variancia_processo=0.05, variancia_medicao=4.0, estimativa_inicial=nivel_inicial)
        leitura_bruta_txt.color = "orange"
        status_nivel.color = "blue"

        estimativa_filtrada = nivel_inicial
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
            if variacao_atual < 0:
                variacao_atual = 0.0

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

    def simular_alerta_quimico(e):
        dados_telemetria["ltft_baseline"] = 1.5
        dados_telemetria["ltft_pos"] = 15.0
        leitura_bruta_txt.value = "Simulação química ativa: LTFT +1.50% -> +15.00% (Delta +13.50%)"
        leitura_bruta_txt.color = "orange"
        page.update()

    botao_alerta_quimico = ft.Button("Testar Alerta Químico", on_click=simular_alerta_quimico)

    # Campos de Entrada de Dados
    input_posto = ft.TextField(label="Nome do Posto / Bandeira", width=350, height=45)
    input_litros = ft.TextField(
        label="Litros pagos na bomba (Nota Fiscal)?",
        keyboard_type=ft.KeyboardType.NUMBER,
        width=350,
        height=45,
    )

    painel_resultado = ft.Column(visible=False, spacing=12, horizontal_alignment=ft.CrossAxisAlignment.CENTER)

    def _exibir_aviso_simples(mensagem: str, cor: str) -> None:
        painel_resultado.controls = [
            ft.Container(
                content=ft.Text(mensagem, size=13, weight=ft.FontWeight.BOLD, color=cor),
                bgcolor="#252525",
                padding=12,
                border_radius=8,
                border=ft.Border.all(1, cor),
                width=520,
            )
        ]
        painel_resultado.visible = True

    # Componentes de Ação
    botao_simular = ft.Button("▶ Iniciar Simulação", on_click=rodar_simulacao)
    botao_bt = ft.Button("Ligar Vgate OBD2", on_click=conectar_bluetooth)

    # --- LÓGICA DE AUDITORIA UNIFICADA (VOLUME + QUALIDADE + MODO SEGURO) ---
    def auditar_clicado(e):
        if dados_telemetria["variacao"] == 0.0:
            _exibir_aviso_simples("Por favor, execute a telemetria antes de auditar!", "orange")
            page.update()
            return

        try:
            nome_posto = input_posto.value.strip() if input_posto.value else "Posto Desconhecido"
            litros_pagos = float(input_litros.value)

            ni = dados_telemetria["inicial"]
            nf = dados_telemetria["final"]
            litros_reais = dados_telemetria["variacao"]
            diferenca = round(litros_pagos - litros_reais, 2)

            ltft_base = float(dados_telemetria.get("ltft_baseline", 1.5))
            ltft_pos = float(dados_telemetria.get("ltft_pos", 1.5))
            delta_ltft = round(ltft_pos - ltft_base, 2)

            alerta_volume = diferenca > 0.5
            alerta_qualidade = delta_ltft > 10.0

            if alerta_volume and alerta_qualidade:
                veredicto_txt = "ALERTA DUPLO (Volume + Adulteração Química)"
                cor_texto = "red"
                resumo_simples = (
                    f"Atenção: Você pagou por {litros_pagos}L no posto '{nome_posto}', mas entraram "
                    f"{litros_reais}L (diferença de {diferenca:+.2f}L) e a variação da injeção (LTFT "
                    f"{delta_ltft:+.2f}%) indicou alteração suspeita no combustível. Guarde a nota fiscal."
                )
            elif alerta_volume:
                veredicto_txt = "ALERTA DE DIVERGÊNCIA VOLUMÉTRICA"
                cor_texto = "red"
                resumo_simples = (
                    f"Atenção: Você pagou por {litros_pagos}L no posto '{nome_posto}', mas entraram "
                    f"{litros_reais}L no tanque (diferença de {diferenca:+.2f}L). Guarde a nota fiscal como comprovante."
                )
            elif alerta_qualidade:
                veredicto_txt = "ALERTA DE ADULTERAÇÃO QUÍMICA"
                cor_texto = "red"
                resumo_simples = (
                    f"Atenção: O volume no posto '{nome_posto}' ficou próximo do esperado ({litros_pagos}L pagos vs "
                    f"{litros_reais}L no tanque), mas a injeção (LTFT) registou variação de {delta_ltft:+.2f}%, "
                    f"sinalizando possível adulteração do combustível."
                )
            else:
                veredicto_txt = "Abastecimento Seguro e Confiável"
                cor_texto = "green"
                resumo_simples = (
                    f"Tudo certo! Você pagou por {litros_pagos}L no posto '{nome_posto}' e entraram "
                    f"{litros_reais}L no tanque. Quantidade e combustível dentro do esperado."
                )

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

            salvar_auditoria({
                **dados_auditoria,
                "analise_ia_meta": parecer_ia,
            })

            tabela_antes = ft.DataTable(
                border=ft.Border.all(1, "#444444"),
                border_radius=8,
                heading_row_height=36,
                data_row_min_height=36,
                columns=[
                    ft.DataColumn(ft.Text("Antes do Abastecimento", weight=ft.FontWeight.BOLD, color="cyan")),
                    ft.DataColumn(ft.Text("Valor", weight=ft.FontWeight.BOLD, color="cyan")),
                ],
                rows=[
                    ft.DataRow(cells=[
                        ft.DataCell(ft.Text("No tanque antes")),
                        ft.DataCell(ft.Text(f"{ni} L")),
                    ]),
                    ft.DataRow(cells=[
                        ft.DataCell(ft.Text("Injeção antes")),
                        ft.DataCell(ft.Text(f"Normal ({ltft_base:+.2f}%)")),
                    ]),
                ],
            )

            tabela_abastecimento = ft.DataTable(
                border=ft.Border.all(1, "#444444"),
                border_radius=8,
                heading_row_height=36,
                data_row_min_height=36,
                columns=[
                    ft.DataColumn(ft.Text("Dados do Abastecimento", weight=ft.FontWeight.BOLD, color="amber")),
                    ft.DataColumn(ft.Text("Resultado", weight=ft.FontWeight.BOLD, color="amber")),
                ],
                rows=[
                    ft.DataRow(cells=[
                        ft.DataCell(ft.Text("Posto")),
                        ft.DataCell(ft.Text(nome_posto)),
                    ]),
                    ft.DataRow(cells=[
                        ft.DataCell(ft.Text("Pago na bomba")),
                        ft.DataCell(ft.Text(f"{litros_pagos} L")),
                    ]),
                    ft.DataRow(cells=[
                        ft.DataCell(ft.Text("Entrou no tanque")),
                        ft.DataCell(ft.Text(f"{litros_reais} L", weight=ft.FontWeight.BOLD)),
                    ]),
                    ft.DataRow(cells=[
                        ft.DataCell(ft.Text("Diferença")),
                        ft.DataCell(ft.Text(f"{diferenca:+.2f} L", color=cor_texto, weight=ft.FontWeight.BOLD)),
                    ]),
                    ft.DataRow(cells=[
                        ft.DataCell(ft.Text("Total no tanque agora")),
                        ft.DataCell(ft.Text(f"{nf} L")),
                    ]),
                ],
            )

            status_nuvem_txt = ft.Text("☁️ Salvando comprovante na nuvem...", size=12, color="grey")

            cartao_resumo = ft.Container(
                content=ft.Column([
                    ft.Text(veredicto_txt, size=16, weight=ft.FontWeight.BOLD, color=cor_texto),
                    ft.Text(resumo_simples, size=14, color="white"),
                    status_nuvem_txt,
                ], spacing=6),
                bgcolor="#252525",
                padding=15,
                border_radius=8,
                border=ft.Border.all(1, cor_texto),
                width=540,
            )

            painel_resultado.controls = [
                cartao_resumo,
                ft.Row([tabela_antes, tabela_abastecimento], alignment=ft.MainAxisAlignment.CENTER, wrap=True),
            ]
            painel_resultado.visible = True

            async def _sincronizar_nuvem() -> None:
                try:
                    cliente_sync = FuelScanSyncClient()
                    payload_remoto = montar_payload_auditoria(
                        dados_auditoria=dados_auditoria,
                        cnpj_informado="",
                        combustivel_pago="gasolina",
                        ltft_baseline_pct=ltft_base,
                        ltft_pos_pct=ltft_pos,
                    )
                    res_sync = await cliente_sync.enviar_auditoria(payload_remoto)
                    linha_nuvem = f"☁️ Nuvem [{res_sync.status}]: {res_sync.detalhe}"
                    print(linha_nuvem)
                    status_nuvem_txt.value = "☁️ Comprovante salvo com segurança na nuvem."
                    status_nuvem_txt.color = "green"
                except Exception as exc_sync:
                    linha_nuvem = f"☁️ Nuvem [erro]: {exc_sync}"
                    print(linha_nuvem)
                    status_nuvem_txt.value = "☁️ Salvo no aparelho (será enviado quando houver internet)."
                    status_nuvem_txt.color = "orange"
                page.update()

            page.run_task(_sincronizar_nuvem)

        except ValueError:
            _exibir_aviso_simples("Por favor, insira um valor numérico válido para os litros.", "red")
        except Exception as exc:
            _exibir_aviso_simples(f"Erro inesperado na auditoria: {exc}", "red")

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
            botao_exportar_csv,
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
                cor = "red" if "ALERTA" in veredicto or "FRAUDE" in veredicto else "green"
                lista_historico.controls.append(
                    ft.Container(
                        content=ft.Column([
                            ft.Text(f"📍 {posto}", weight="bold", color="cyan"),
                            ft.Text(f"Pagou: {p_l}L | Sensor: {r_l}L"),
                            ft.Text(veredicto, color=cor, size=12),
                        ]),
                        bgcolor="#2A2A2A",
                        padding=10,
                        border_radius=5,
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
        border_radius=10,
    )

    # --- RANKING DE POSTOS POR CIDADE (SP) • FREEMIUM VS. PAGO ---
    def obter_ranking_sp_demo(cidade: str) -> List[ResultadoRankingPosto]:
        base_exemplo = [
            MetricasAgregadasPosto(
                posto_id="sp-itu-01",
                nome="Posto Bandeira Sul",
                cidade="Itu",
                endereco="Av. Dr. Otaviano Pereira Mendes, 450",
                latitude=-23.2642,
                longitude=-47.2991,
                total_auditorias_reais=14,
                auditorias_sem_alerta_volume=14,
                auditorias_sem_alerta_quimico=13,
                auditorias_recentes_90d=9,
                url_google_maps="https://www.google.com/maps/search/?api=1&query=-23.2642,-47.2991",
                url_waze="https://waze.com/ul?ll=-23.2642,-47.2991&navigate=yes",
            ),
            MetricasAgregadasPosto(
                posto_id="sp-itu-02",
                nome="Auto Posto Estância",
                cidade="Itu",
                endereco="Rod. Waldomiro Corrêa de Camargo, 1200",
                latitude=-23.2710,
                longitude=-47.3105,
                total_auditorias_reais=8,
                auditorias_sem_alerta_volume=8,
                auditorias_sem_alerta_quimico=7,
                auditorias_recentes_90d=5,
                url_google_maps="https://www.google.com/maps/search/?api=1&query=-23.2710,-47.3105",
                url_waze="https://waze.com/ul?ll=-23.2710,-47.3105&navigate=yes",
            ),
            MetricasAgregadasPosto(
                posto_id="sp-itu-03",
                nome="Posto Nova Itu",
                cidade="Itu",
                endereco="Rua Paula Souza, 810",
                latitude=-23.2601,
                longitude=-47.2920,
                total_auditorias_reais=6,
                auditorias_sem_alerta_volume=5,
                auditorias_sem_alerta_quimico=6,
                auditorias_recentes_90d=4,
                url_google_maps="https://www.google.com/maps/search/?api=1&query=-23.2601,-47.2920",
                url_waze="https://waze.com/ul?ll=-23.2601,-47.2920&navigate=yes",
            ),
            MetricasAgregadasPosto(
                posto_id="sp-itu-04",
                nome="Posto Centro Histórico",
                cidade="Itu",
                endereco="Praça Padre Miguel, 120",
                latitude=-23.2635,
                longitude=-47.2980,
                total_auditorias_reais=5,
                auditorias_sem_alerta_volume=5,
                auditorias_sem_alerta_quimico=4,
                auditorias_recentes_90d=3,
                url_google_maps="https://www.google.com/maps/search/?api=1&query=-23.2635,-47.2980",
                url_waze="https://waze.com/ul?ll=-23.2635,-47.2980&navigate=yes",
            ),
        ]
        return gerar_top10_cidade_sp(base_exemplo, cidade)

    view_ranking_sp = RankingSPView(
        page=page,
        cidades_sp=["Itu", "Sorocaba", "Campinas", "São Paulo"],
        obter_ranking_cidade=obter_ranking_sp_demo,
        plano_inicial="free",
    )

    conteudo_auditoria = ft.Column(
        controls=[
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
            painel_resultado,
            botao_historico,
            botao_alerta_quimico,
        ],
        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=10,
        scroll=ft.ScrollMode.AUTO,
        expand=True,
    )

    conteudo_auditoria.visible = True
    view_ranking_sp.visible = False

    def abrir_aba_auditoria(e):
        conteudo_auditoria.visible = True
        view_ranking_sp.visible = False
        page.update()

    def abrir_aba_ranking(e):
        conteudo_auditoria.visible = False
        view_ranking_sp.visible = True
        view_ranking_sp.atualizar_ranking()
        page.update()

    barra_abas = ft.Row(
        controls=[
            ft.Button("Auditoria", on_click=abrir_aba_auditoria),
            ft.OutlinedButton("Ranking SP", on_click=abrir_aba_ranking),
        ],
        alignment=ft.MainAxisAlignment.CENTER,
        spacing=12,
    )

    page.add(
        barra_abas,
        ft.Divider(),
        conteudo_auditoria,
        view_ranking_sp,
    )


if __name__ == "__main__":
    ft.run(main)