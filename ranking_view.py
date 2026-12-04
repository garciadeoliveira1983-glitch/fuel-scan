import logging
from typing import Callable, List, Literal, Optional
from urllib.parse import urlparse
import flet as ft

from ranking_models import ResultadoRankingPosto

logger = logging.getLogger(__name__)


def _url_segura(url: str) -> bool:
    if not url or not isinstance(url, str):
        return False
    parsed = urlparse(url.strip())
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _cor_selo(selo: str) -> str:
    if selo == "Alta Confiança":
        return "green"
    if selo == "Confiável":
        return "amber"
    return "bluegrey"


def _calcular_limite_free(total_disponivel: int) -> int:
    """
    Define quantos postos aparecem no plano gratuito proporcionalmente
    ao total elegível no plano Pro (máximo 10):
      - 0 postos   -> 0 no Free
      - 1 a 6      -> 1 no Free
      - 7 a 9      -> 2 no Free
      - 10 ou mais -> 3 no Free
    """
    if total_disponivel <= 0:
        return 0
    if total_disponivel >= 10:
        return 3
    if total_disponivel >= 7:
        return 2
    return 1


class RankingSPView(ft.Column):
    def __init__(
        self,
        page: ft.Page,
        cidades_sp: List[str],
        obter_ranking_cidade: Callable[[str], List[ResultadoRankingPosto]],
        plano_inicial: Literal["free", "pro"] = "free",
        on_solicitar_upgrade: Optional[Callable[[], None]] = None,
    ) -> None:
        super().__init__(spacing=12, scroll=ft.ScrollMode.AUTO)
        self._page = page
        self._obter_ranking_cidade = obter_ranking_cidade
        self._plano_atual: Literal["free", "pro"] = plano_inicial
        self._on_solicitar_upgrade = on_solicitar_upgrade

        cidades_limpas = [c.strip() for c in cidades_sp if c and c.strip()]
        if not cidades_limpas:
            cidades_limpas = ["Itu", "Sorocaba", "Campinas", "São Paulo"]

        self._cidade_selecionada: str = cidades_limpas[0]

        self._seletor_cidade = ft.Dropdown(
            label="Cidade em São Paulo (SP)",
            value=self._cidade_selecionada,
            width=260,
            options=[ft.dropdown.Option(cidade) for cidade in cidades_limpas],
        )

        if hasattr(self._seletor_cidade, "on_change"):
            self._seletor_cidade.on_change = self._ao_trocar_cidade
        if hasattr(self._seletor_cidade, "on_select"):
            self._seletor_cidade.on_select = self._ao_trocar_cidade

        self._badge_plano = ft.Container(
            padding=ft.Padding(left=10, top=6, right=10, bottom=6),
            border_radius=8,
            bgcolor="amber900" if self._plano_atual == "pro" else "bluegrey800",
            content=ft.Text(
                "PLANO PRO • TOP 10 COMPLETO" if self._plano_atual == "pro" else "PLANO GRATUITO",
                size=12,
                weight=ft.FontWeight.BOLD,
                color="white",
            ),
        )

        texto_botao_plano = (
            "Voltar para Plano Free" if self._plano_atual == "pro" else "Simular Plano Pro"
        )
        self._btn_alternar_plano_teste = ft.OutlinedButton(
            texto_botao_plano,
            on_click=self._alternar_plano_demo,
        )

        self._lista_cards = ft.Column(spacing=10)

        self.controls = [
            ft.Text(
                "Melhores Postos por Cidade — Estado de São Paulo",
                size=20,
                weight=ft.FontWeight.BOLD,
            ),
            ft.Text(
                "Ranking baseado exclusivamente em auditorias reais verificadas (volume e estabilidade da injeção).",
                size=13,
                color="grey400",
            ),
            ft.Row(
                controls=[self._seletor_cidade, self._badge_plano, self._btn_alternar_plano_teste],
                wrap=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=10,
            ),
            ft.Divider(height=1, color="grey800"),
            self._lista_cards,
        ]

        self.atualizar_ranking()

    @property
    def plano_atual(self) -> Literal["free", "pro"]:
        return self._plano_atual

    def _atualizar_badge_plano(self, qtd_visiveis_free: int) -> None:
        if self._plano_atual == "pro":
            self._badge_plano.bgcolor = "amber900"
            texto_badge = "PLANO PRO • TOP 10 + ALTA CONFIANÇA"
        else:
            self._badge_plano.bgcolor = "bluegrey800"
            if qtd_visiveis_free > 0:
                rotulo = "CONFIÁVEL" if qtd_visiveis_free == 1 else "CONFIÁVEIS"
                texto_badge = f"PLANO GRATUITO • {qtd_visiveis_free} {rotulo}"
            else:
                texto_badge = "PLANO GRATUITO"

        self._badge_plano.content = ft.Text(
            texto_badge,
            size=12,
            weight=ft.FontWeight.BOLD,
            color="white",
        )

    def definir_plano(self, novo_plano: Literal["free", "pro"]) -> None:
        self._plano_atual = novo_plano
        novo_texto = (
            "Voltar para Plano Free" if novo_plano == "pro" else "Simular Plano Pro"
        )
        if hasattr(self._btn_alternar_plano_teste, "text"):
            self._btn_alternar_plano_teste.text = novo_texto
        else:
            self._btn_alternar_plano_teste.content = ft.Text(novo_texto)
        self.atualizar_ranking()

    def _alternar_plano_demo(self, e: ft.ControlEvent) -> None:
        proximo: Literal["free", "pro"] = "pro" if self._plano_atual == "free" else "free"
        self.definir_plano(proximo)

    def _ao_trocar_cidade(self, e: ft.ControlEvent) -> None:
        valor_selecionado = None
        if getattr(e, "control", None) is not None and getattr(e.control, "value", None):
            valor_selecionado = e.control.value
        elif getattr(e, "data", None):
            valor_selecionado = e.data
        elif self._seletor_cidade.value:
            valor_selecionado = self._seletor_cidade.value

        if valor_selecionado:
            self._cidade_selecionada = str(valor_selecionado)
            self._seletor_cidade.value = self._cidade_selecionada
            self.atualizar_ranking()

    async def _abrir_url_externa(self, url: str, app_nome: str) -> None:
        if not _url_segura(url):
            logger.warning(f"URL inválida bloqueada para {app_nome}: {url}")
            self._page.snack_bar = ft.SnackBar(
                content=ft.Text(f"Link indisponível para abrir no {app_nome}."),
                bgcolor="red",
            )
            self._page.snack_bar.open = True
            self._page.update()
            return

        try:
            await self._page.launch_url_async(url.strip())
        except AttributeError:
            self._page.launch_url(url.strip())
        except Exception as exc:
            logger.error(f"Falha ao abrir {app_nome} ({url}): {exc}")
            self._page.snack_bar = ft.SnackBar(
                content=ft.Text(f"Não foi possível abrir o {app_nome}."),
                bgcolor="red",
            )
            self._page.snack_bar.open = True
            self._page.update()

    def _construir_card_posto(self, item: ResultadoRankingPosto) -> ft.Card:
        detalhes_pro: List[ft.Control] = []
        if self._plano_atual == "pro":
            detalhes_pro.append(
                ft.Text(
                    f"Conformidade: {item.taxa_conformidade_pct:.1f}%  |  Auditorias reais: {item.total_auditorias_reais}",
                    size=12,
                    color="cyan200",
                )
            )

        botoes_rota = ft.Row(
            spacing=8,
            wrap=True,
            controls=[
                ft.Button(
                    "Abrir no Waze",
                    icon=ft.Icons.NAVIGATION,
                    on_click=lambda e, link=item.url_waze: self._page.run_task(
                        self._abrir_url_externa, link, "Waze"
                    ),
                ),
                ft.OutlinedButton(
                    "Abrir no Google Maps",
                    icon=ft.Icons.MAP,
                    on_click=lambda e, link=item.url_google_maps: self._page.run_task(
                        self._abrir_url_externa, link, "Google Maps"
                    ),
                ),
            ],
        )

        return ft.Card(
            content=ft.Container(
                padding=14,
                content=ft.Column(
                    spacing=6,
                    controls=[
                        ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            controls=[
                                ft.Text(
                                    f"#{item.posicao} • {item.nome}",
                                    size=16,
                                    weight=ft.FontWeight.BOLD,
                                ),
                                ft.Container(
                                    padding=ft.Padding(left=8, top=4, right=8, bottom=4),
                                    border_radius=6,
                                    bgcolor=_cor_selo(item.selo_confianca),
                                    content=ft.Text(
                                        f"{item.score_confianca:.1f}/100 • {item.selo_confianca}",
                                        size=11,
                                        weight=ft.FontWeight.BOLD,
                                        color="black" if item.selo_confianca == "Confiável" else "white",
                                    ),
                                ),
                            ],
                        ),
                        ft.Text(f"{item.endereco} — {item.cidade}/SP", size=12, color="grey400"),
                        *detalhes_pro,
                        botoes_rota,
                    ],
                ),
            )
        )

    def _construir_card_upgrade(self, qtd_bloqueados: int, qtd_alta_confianca: int) -> ft.Card:
        rotulo_posto = "posto adicional" if qtd_bloqueados == 1 else "postos adicionais"
        destaque_alta = ""
        if qtd_alta_confianca > 0:
            rotulo_alta = (
                "1 com selo Alta Confiança"
                if qtd_alta_confianca == 1
                else f"{qtd_alta_confianca} com selo Alta Confiança"
            )
            destaque_alta = f" (incluindo {rotulo_alta})"

        return ft.Card(
            content=ft.Container(
                bgcolor="#1E1E1E",
                border_radius=12,
                padding=14,
                content=ft.Column(
                    spacing=8,
                    controls=[
                        ft.Text(
                            f"+{qtd_bloqueados} {rotulo_posto} no ranking de {self._cidade_selecionada}/SP{destaque_alta} disponíveis no Plano Pro",
                            size=14,
                            weight=ft.FontWeight.BOLD,
                            color="amber300",
                        ),
                        ft.Text(
                            "Desbloqueie os postos de Alta Confiança (melhores notas), o Top 10 completo da cidade, taxa de conformidade detalhada e histórico ampliado.",
                            size=12,
                            color="grey300",
                        ),
                        ft.Button(
                            "Conhecer Plano Pro",
                            bgcolor="amber700",
                            color="white",
                            on_click=lambda e: self._on_solicitar_upgrade() if self._on_solicitar_upgrade else None,
                        ),
                    ],
                ),
            )
        )

    def atualizar_ranking(self) -> None:
        ranking_completo = self._obter_ranking_cidade(self._cidade_selecionada)[:10]
        limite_free = _calcular_limite_free(len(ranking_completo))

        self._lista_cards.controls.clear()

        if not ranking_completo:
            self._atualizar_badge_plano(0)
            self._lista_cards.controls.append(
                ft.Card(
                    content=ft.Container(
                        padding=16,
                        content=ft.Text(
                            f"Ainda não há postos com o mínimo de auditorias reais verificadas em {self._cidade_selecionada}/SP. "
                            "Continue auditando abastecimentos reais para alimentar o ranking da cidade.",
                            size=13,
                            color="grey300",
                        ),
                    )
                )
            )
        elif self._plano_atual == "pro":
            self._atualizar_badge_plano(len(ranking_completo))
            for item in ranking_completo:
                self._lista_cards.controls.append(self._construir_card_posto(item))
        else:
            # No plano gratuito, exibe apenas postos com selo "Confiável"
            # (postos "Alta Confiança" ficam exclusivos para o Plano Pro).
            candidatos_free = [
                item for item in ranking_completo if item.selo_confianca == "Confiável"
            ]
            visiveis_free = candidatos_free[:limite_free]
            self._atualizar_badge_plano(len(visiveis_free))

            for item in visiveis_free:
                self._lista_cards.controls.append(self._construir_card_posto(item))

            bloqueados = len(ranking_completo) - len(visiveis_free)
            qtd_alta_confianca = sum(
                1 for item in ranking_completo if item.selo_confianca == "Alta Confiança"
            )
            if bloqueados > 0:
                self._lista_cards.controls.append(
                    self._construir_card_upgrade(bloqueados, qtd_alta_confianca)
                )

        if self._page:
            self._page.update()