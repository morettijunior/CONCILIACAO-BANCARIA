from datetime import datetime
from decimal import Decimal
import itertools
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext
import uuid
import customtkinter as ctk
from service.bd import (
    consultar_extrato,
    excluir_regra,
    inserir_regra,
    listar_regras,
    saldo_sistema,
)
from service.conciliacao import (
    carregar_config_cartoes,
    carregar_estado_conciliacao,
    chave_item,
    comparar_listas,
    inserir_itens,
    montar_visao_grade,
    normalizar_data_str,
    salvar_config_cartoes,
    salvar_estado_conciliacao,
)
from service.config import carregar_config, salvar_config
from service.ofx import ler_ofx, saldo_final
from service.relatorio_pendentes import (
    abrir_pdf_temporario,
    gerar_pdf_pendentes_temp,
)

ctk.set_appearance_mode("System")
ctk.set_default_color_theme("blue")


def calcular_sugestoes_exatas(pendentes_ofx, pendentes_bd, max_itens=8):
    """
    Gera sugestões de conciliação exata (sem tolerância), mesma data e mesmo sinal:
      - N OFX -> 1 BD (2 a max_itens)
      - 1 OFX -> N BD (2 a max_itens)
    Regra de corte: se em uma mesma data/sinal houver mais de 8 pendentes em um só lado,
    não calcula combinações para aquele grupo e emite aviso.
    Retorna: (lista_sugestoes, lista_avisos)
    """
    sugestoes = []
    avisos = []

    grupos_ofx = {}
    for idx, it in enumerate(pendentes_ofx):
        val = Decimal(str(it.get("valor", 0)))
        if val == 0:
            continue
        dt = normalizar_data_str(it.get("data"))
        sinal = 1 if val > 0 else -1
        grupos_ofx.setdefault((dt, sinal), []).append((idx, it, val))

    grupos_bd = {}
    for idx, it in enumerate(pendentes_bd):
        val = Decimal(str(it.get("valor", 0)))
        if val == 0:
            continue
        dt = normalizar_data_str(it.get("data"))
        sinal = 1 if val > 0 else -1
        grupos_bd.setdefault((dt, sinal), []).append((idx, it, val))

    chaves_comuns = sorted(set(grupos_ofx.keys()) & set(grupos_bd.keys()))

    for dt, sinal in chaves_comuns:
        itens_o = grupos_ofx[(dt, sinal)]
        itens_b = grupos_bd[(dt, sinal)]
        sinal_txt = "Crédito (+)" if sinal > 0 else "Débito (-)"
        dt_br = dt
        partes_dt = dt.split("-")
        if len(partes_dt) == 3:
            dt_br = f"{partes_dt[2]}/{partes_dt[1]}/{partes_dt[0]}"

        if len(itens_o) > max_itens or len(itens_b) > max_itens:
            avisos.append(
                f"Data {dt_br} ({sinal_txt}): devido ao grande número de itens não conciliados "
                f"(OFX: {len(itens_o)} | TGA: {len(itens_b)} — limite de {max_itens} por lado), "
                f"não foi possível gerar sugestões."
            )
            continue

        # 1) N OFX -> 1 BD
        if len(itens_o) >= 2:
            for r in range(2, min(max_itens, len(itens_o)) + 1):
                for combo in itertools.combinations(itens_o, r):
                    soma_combo = sum((c[2] for c in combo), Decimal("0"))
                    for b_item in itens_b:
                        if soma_combo == b_item[2]:
                            sugestoes.append(
                                {
                                    "data": dt,
                                    "data_br": dt_br,
                                    "direcao": "N_OFX_1_BD",
                                    "valor_total": b_item[2],
                                    "ofx_indices": [c[0] for c in combo],
                                    "bd_indices": [b_item[0]],
                                    "ofx_itens": [c[1] for c in combo],
                                    "bd_itens": [b_item[1]],
                                }
                            )

        # 2) 1 OFX -> N BD
        if len(itens_b) >= 2:
            for r in range(2, min(max_itens, len(itens_b)) + 1):
                for combo in itertools.combinations(itens_b, r):
                    soma_combo = sum((c[2] for c in combo), Decimal("0"))
                    for o_item in itens_o:
                        if soma_combo == o_item[2]:
                            sugestoes.append(
                                {
                                    "data": dt,
                                    "data_br": dt_br,
                                    "direcao": "1_OFX_N_BD",
                                    "valor_total": o_item[2],
                                    "ofx_indices": [o_item[0]],
                                    "bd_indices": [c[0] for c in combo],
                                    "ofx_itens": [o_item[1]],
                                    "bd_itens": [c[1] for c in combo],
                                }
                            )

    return sugestoes, avisos


class JanelaSugestoes(ctk.CTkToplevel):
    """Janela ampla para exibir todas as opções de conciliação sugestiva (OPCAO 1, OPCAO 2, ...)"""

    def __init__(self, parent, sugestoes, avisos):
        super().__init__(parent)
        self.app = parent
        self.sugestoes = list(sugestoes or [])
        self.avisos = list(avisos or [])
        self.title("Sugestões de Conciliação Exata")
        self.geometry("1040x680")
        self.minsize(880, 520)
        self.transient(parent)

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        topo = ctk.CTkFrame(self)
        topo.grid(row=0, column=0, sticky="ew", padx=16, pady=(12, 6))

        ctk.CTkLabel(
            topo,
            text=f"💡 SUGESTÕES DE CONCILIAÇÃO EXATA ({len(self.sugestoes)} encontrada(s))",
            font=("Arial", 14, "bold"),
            text_color="#f39c12",
        ).pack(side="left", padx=12, pady=8)

        ctk.CTkLabel(
            topo,
            text="Mesma data • Mesmo sinal • Diferença R$ 0,00 (não concilia automático)",
            font=("Arial", 11),
            text_color="#888888",
        ).pack(side="right", padx=12, pady=8)

        if self.avisos:
            frame_avisos = ctk.CTkFrame(self, fg_color="#4a2c2a")
            frame_avisos.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 6))
            texto_avisos = "\n".join(f"⚠ {a}" for a in self.avisos)
            ctk.CTkLabel(
                frame_avisos,
                text=texto_avisos,
                font=("Consolas", 11, "bold"),
                text_color="#ffb3b3",
                justify="left",
                anchor="w",
            ).pack(fill="x", padx=12, pady=8)

        self.scroll = ctk.CTkScrollableFrame(
            self,
            label_text="Opções encontradas (selecione para marcar na grade e conferir)",
            label_font=("Arial", 12, "bold"),
        )
        self.scroll.grid(row=2, column=0, sticky="nsew", padx=16, pady=(0, 8))

        if not self.sugestoes:
            ctk.CTkLabel(
                self.scroll,
                text="Nenhuma sugestão exata encontrada para os pendentes atuais.",
                font=("Arial", 13),
                text_color="#b0b0b0",
            ).pack(pady=24)
        else:
            for num, sug in enumerate(self.sugestoes, start=1):
                self._criar_card_opcao(num, sug)

        rodape = ctk.CTkFrame(self, fg_color="transparent")
        rodape.grid(row=3, column=0, sticky="ew", padx=16, pady=(0, 12))

        ctk.CTkButton(
            rodape,
            text="Copiar Relatório em Texto",
            command=self._copiar_texto,
            font=("Arial", 12, "bold"),
            fg_color="#1f6feb",
            hover_color="#1a56c4",
            height=32,
            width=210,
        ).pack(side="left")

        ctk.CTkButton(
            rodape,
            text="Fechar",
            command=self.destroy,
            font=("Arial", 12),
            fg_color="#6c757d",
            hover_color="#5a6268",
            height=32,
            width=110,
        ).pack(side="right")

    def _criar_card_opcao(self, num, sug):
        dir_txt = (
            "Vários OFX ➔ 1 TGA"
            if sug["direcao"] == "N_OFX_1_BD"
            else "1 OFX ➔ Vários TGA"
        )
        tot_fmt = self.app._formatar_moeda(sug["valor_total"])

        card = ctk.CTkFrame(
            self.scroll,
            fg_color="#23272e",
            border_width=1,
            border_color="#3b4252",
        )
        card.pack(fill="x", padx=6, pady=6)
        card.grid_columnconfigure(0, weight=1)
        card.grid_columnconfigure(1, weight=1)

        header = ctk.CTkFrame(card, fg_color="#2c3e50")
        header.grid(row=0, column=0, columnspan=2, sticky="ew", padx=6, pady=(6, 4))

        ctk.CTkLabel(
            header,
            text=f"OPCAO {num}  |  {sug['data_br']}  |  {dir_txt}  |  Total: R$ {tot_fmt}  |  Dif.: R$ 0,00",
            font=("Consolas", 12, "bold"),
            text_color="#f1c40f",
        ).pack(side="left", padx=10, pady=6)

        ctk.CTkButton(
            header,
            text="Marcar na Grade",
            width=140,
            height=26,
            font=("Arial", 11, "bold"),
            fg_color="#28a745",
            hover_color="#218838",
            command=lambda s=sug: self._aplicar_opcao(s),
        ).pack(side="right", padx=8, pady=5)

        linhas_ofx = "\n".join(
            f"• {self.app._formatar_data(it.get('data'))} | R$ {self.app._formatar_moeda(it.get('valor'))} | {str(it.get('historico', ''))}"
            for it in sug["ofx_itens"]
        )
        linhas_bd = "\n".join(
            f"• {self.app._formatar_data(it.get('data'))} | R$ {self.app._formatar_moeda(it.get('valor'))} | {str(it.get('historico', ''))}"
            for it in sug["bd_itens"]
        )

        bloco_ofx = ctk.CTkFrame(card, fg_color="#1b1f24")
        bloco_ofx.grid(row=1, column=0, sticky="nsew", padx=(6, 3), pady=(0, 6))
        ctk.CTkLabel(
            bloco_ofx,
            text=f"BANCO (OFX) — {len(sug['ofx_itens'])} item(ns)",
            font=("Arial", 11, "bold"),
            text_color="#74b9ff",
            anchor="w",
        ).pack(fill="x", padx=8, pady=(6, 2))
        ctk.CTkLabel(
            bloco_ofx,
            text=linhas_ofx,
            font=("Consolas", 11),
            text_color="#ffffff",
            justify="left",
            anchor="w",
        ).pack(fill="x", padx=8, pady=(0, 6))

        bloco_bd = ctk.CTkFrame(card, fg_color="#1b1f24")
        bloco_bd.grid(row=1, column=1, sticky="nsew", padx=(3, 6), pady=(0, 6))
        ctk.CTkLabel(
            bloco_bd,
            text=f"TGA (BD) — {len(sug['bd_itens'])} item(ns)",
            font=("Arial", 11, "bold"),
            text_color="#74b9ff",
            anchor="w",
        ).pack(fill="x", padx=8, pady=(6, 2))
        ctk.CTkLabel(
            bloco_bd,
            text=linhas_bd,
            font=("Consolas", 11),
            text_color="#ffffff",
            justify="left",
            anchor="w",
        ).pack(fill="x", padx=8, pady=(0, 6))

    def _aplicar_opcao(self, sug):
        self.app.aplicar_sugestao_na_selecao(sug)
        self.destroy()

    def _copiar_texto(self):
        partes = []
        if self.avisos:
            partes.append("=== AVISOS ===")
            partes.extend(f"- {a}" for a in self.avisos)
            partes.append("")

        for num, sug in enumerate(self.sugestoes, start=1):
            dir_txt = (
                "Vários OFX -> 1 TGA"
                if sug["direcao"] == "N_OFX_1_BD"
                else "1 OFX -> Vários TGA"
            )
            partes.append(
                f"OPCAO {num} | {sug['data_br']} | {dir_txt} | Total: R$ {self.app._formatar_moeda(sug['valor_total'])}"
            )
            partes.append("  OFX:")
            for it in sug["ofx_itens"]:
                partes.append(
                    f"    - {self.app._formatar_data(it.get('data'))} | R$ {self.app._formatar_moeda(it.get('valor'))} | {it.get('historico', '')}"
                )
            partes.append("  TGA (BD):")
            for it in sug["bd_itens"]:
                partes.append(
                    f"    - {self.app._formatar_data(it.get('data'))} | R$ {self.app._formatar_moeda(it.get('valor'))} | {it.get('historico', '')}"
                )
            partes.append("")

        conteudo = "\n".join(partes).strip() or "Nenhuma sugestão disponível."
        self.clipboard_clear()
        self.clipboard_append(conteudo)
        messagebox.showinfo("Copiado", "Relatório de sugestões copiado para a área de transferência!")


class JanelaTaxasCartoes(ctk.CTkToplevel):
    """Janela secundária para configurar o percentual máximo de taxa dos 3 grupos de cartão"""

    def __init__(self, parent):
        super().__init__(parent)
        self.app = parent
        self.title("Configuração de Taxas de Cartão (%)")
        self.geometry("460x320")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        cfg = carregar_config_cartoes()
        taxas = cfg.get("taxas_percentuais", {})

        ctk.CTkLabel(
            self,
            text="Percentual Máximo de Taxa por Grupo (%)",
            font=("Arial", 15, "bold"),
        ).pack(pady=(16, 4))

        ctk.CTkLabel(
            self,
            text="Salvo automaticamente em Documentos/ConciliacaoBancaria",
            font=("Arial", 11),
            text_color="#888888",
        ).pack(pady=(0, 12))

        form = ctk.CTkFrame(self)
        form.pack(padx=24, pady=4, fill="x")
        form.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            form, text="1 - Débito (%):", font=("Arial", 13, "bold")
        ).grid(row=0, column=0, padx=14, pady=10, sticky="w")
        self.entry_debito = ctk.CTkEntry(form, width=110, font=("Consolas", 13))
        self.entry_debito.insert(0, str(taxas.get("debito", "1.00")).replace(".", ","))
        self.entry_debito.grid(row=0, column=1, padx=14, pady=10, sticky="e")

        ctk.CTkLabel(
            form, text="2 - Crédito à Vista (%):", font=("Arial", 13, "bold")
        ).grid(row=1, column=0, padx=14, pady=10, sticky="w")
        self.entry_credito_vista = ctk.CTkEntry(form, width=110, font=("Consolas", 13))
        self.entry_credito_vista.insert(
            0, str(taxas.get("credito_vista", "3.00")).replace(".", ",")
        )
        self.entry_credito_vista.grid(row=1, column=1, padx=14, pady=10, sticky="e")

        ctk.CTkLabel(
            form, text="3 - Crédito Parcelado (%):", font=("Arial", 13, "bold")
        ).grid(row=2, column=0, padx=14, pady=10, sticky="w")
        self.entry_credito_parcelado = ctk.CTkEntry(form, width=110, font=("Consolas", 13))
        self.entry_credito_parcelado.insert(
            0, str(taxas.get("credito_parcelado", "15.00")).replace(".", ",")
        )
        self.entry_credito_parcelado.grid(row=2, column=1, padx=14, pady=10, sticky="e")

        botoes = ctk.CTkFrame(self, fg_color="transparent")
        botoes.pack(pady=16)

        ctk.CTkButton(
            botoes,
            text="Salvar Taxas",
            command=self._salvar,
            font=("Arial", 13, "bold"),
            fg_color="#28a745",
            hover_color="#218838",
            width=140,
            height=34,
        ).pack(side="left", padx=8)

        ctk.CTkButton(
            botoes,
            text="Cancelar",
            command=self.destroy,
            font=("Arial", 12),
            fg_color="#6c757d",
            hover_color="#5a6268",
            width=100,
            height=34,
        ).pack(side="left", padx=8)

    def _ler_percentual(self, entry, nome_campo):
        bruto = entry.get().strip().replace("%", "").replace(",", ".")
        try:
            valor = Decimal(bruto)
        except Exception:
            raise ValueError(f"Valor inválido para '{nome_campo}'.")
        if valor < Decimal("0") or valor > Decimal("100"):
            raise ValueError(f"O percentual de '{nome_campo}' deve estar entre 0% e 100%.")
        return valor

    def _salvar(self):
        try:
            deb = self._ler_percentual(self.entry_debito, "1 - Débito")
            cred_v = self._ler_percentual(
                self.entry_credito_vista, "2 - Crédito à Vista"
            )
            cred_p = self._ler_percentual(
                self.entry_credito_parcelado, "3 - Crédito Parcelado"
            )
        except ValueError as e:
            messagebox.showwarning("Valor Inválido", str(e))
            return

        ok = salvar_config_cartoes(
            {
                "debito": deb,
                "credito_vista": cred_v,
                "credito_parcelado": cred_p,
            }
        )
        if ok:
            self.app.log(
                f"[CARTÕES] Taxas atualizadas: Débito {deb:.2f}% | Crédito à Vista {cred_v:.2f}% | Crédito Parcelado {cred_p:.2f}%."
            )
            messagebox.showinfo("Sucesso", "Percentuais de cartão salvos com sucesso!")
            self.destroy()
        else:
            messagebox.showerror(
                "Erro", "Não foi possível salvar o arquivo config_cartoes.json."
            )


class JanelaConciliados(ctk.CTkToplevel):
    """Janela secundária para visualizar os grupos já conciliados em ordem de índice e desfazer se necessário"""

    def __init__(self, parent):
        super().__init__(parent)
        self.app = parent
        self.title("Lançamentos Conciliados (Ordem de Índice)")
        self.geometry("1040x620")
        self.minsize(880, 500)
        self.transient(parent)

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        topo = ctk.CTkFrame(self)
        topo.grid(row=0, column=0, sticky="ew", padx=16, pady=(12, 6))

        ctk.CTkLabel(
            topo,
            text="▲ CONCILIADOS (ORDEM DE ÍNDICE)",
            font=("Arial", 14, "bold"),
            text_color="#1f6feb",
        ).pack(side="left", padx=12, pady=8)

        ctk.CTkLabel(
            topo,
            text="[A] Automático  |  [M] Manual",
            font=("Consolas", 12, "bold"),
            text_color="#000000",
        ).pack(side="right", padx=12, pady=8)

        grade = ctk.CTkFrame(self, fg_color="transparent")
        grade.grid(row=1, column=0, sticky="nsew", padx=16, pady=(0, 12))
        grade.grid_columnconfigure(0, weight=1)
        grade.grid_columnconfigure(1, weight=1)
        grade.grid_rowconfigure(0, weight=1)

        self.scroll_ofx = ctk.CTkScrollableFrame(
            grade, label_text="BANCO (OFX)", label_font=("Arial", 12, "bold")
        )
        self.scroll_ofx.grid(row=0, column=0, sticky="nsew", padx=(0, 6))

        self.scroll_bd = ctk.CTkScrollableFrame(
            grade, label_text="TGA (BD)", label_font=("Arial", 12, "bold")
        )
        self.scroll_bd.grid(row=0, column=1, sticky="nsew", padx=(6, 0))

        self.atualizar_lista()

    def _limpar(self, container):
        for w in container.winfo_children():
            w.destroy()

    def _acao_desfazer(self, grupo):
        self.app.desfazer_grupo(grupo)
        self.atualizar_lista()

    def atualizar_lista(self):
        self._limpar(self.scroll_ofx)
        self._limpar(self.scroll_bd)

        grupos = self.app.grupos_conciliados
        if not grupos:
            ctk.CTkLabel(
                self.scroll_ofx,
                text="Nenhum item conciliado.",
                font=("Arial", 12),
                text_color="#b0b0b0",
            ).pack(pady=14)
            ctk.CTkLabel(
                self.scroll_bd,
                text="Nenhum item conciliado.",
                font=("Arial", 12),
                text_color="#b0b0b0",
            ).pack(pady=14)
            return

        for grupo in grupos:
            idx_num = grupo["indice"]
            tag_origem = "M" if grupo.get("origem_grupo") == "MANUAL" else "A"

            card_ofx = ctk.CTkFrame(
                self.scroll_ofx,
                fg_color="#23272e",
                border_width=1,
                border_color="#3b4252",
            )
            card_ofx.pack(fill="x", pady=4, padx=4)
            card_ofx.grid_columnconfigure(1, weight=1)

            ctk.CTkLabel(
                card_ofx,
                text=f"({idx_num}) [{tag_origem}]",
                font=("Consolas", 12, "bold"),
                text_color="#74b9ff",
                width=78,
            ).grid(row=0, column=0, padx=(8, 4), pady=6, sticky="nw")

            resumo_ofx = "\n".join(
                f"{self.app._formatar_data(it.get('data'))} | R$ {self.app._formatar_moeda(it.get('valor'))} | {str(it.get('historico', ''))}"
                for it in grupo.get("ofx_itens", [])
            )
            ctk.CTkLabel(
                card_ofx,
                text=resumo_ofx,
                font=("Consolas", 12),
                text_color="#ffffff",
                justify="left",
                anchor="w",
            ).grid(row=0, column=1, padx=4, pady=6, sticky="ew")

            ctk.CTkButton(
                card_ofx,
                text="Desfazer",
                width=78,
                height=28,
                font=("Arial", 11, "bold"),
                text_color="#ffffff",
                fg_color="#c0392b",
                hover_color="#a93226",
                command=lambda g=grupo: self._acao_desfazer(g),
            ).grid(row=0, column=2, padx=(4, 8), pady=6)

            card_bd = ctk.CTkFrame(
                self.scroll_bd,
                fg_color="#23272e",
                border_width=1,
                border_color="#3b4252",
            )
            card_bd.pack(fill="x", pady=4, padx=4)
            card_bd.grid_columnconfigure(1, weight=1)

            ctk.CTkLabel(
                card_bd,
                text=f"({idx_num}) [{tag_origem}]",
                font=("Consolas", 12, "bold"),
                text_color="#74b9ff",
                width=78,
            ).grid(row=0, column=0, padx=(8, 4), pady=6, sticky="nw")

            resumo_bd = "\n".join(
                f"{self.app._formatar_data(it.get('data'))} | R$ {self.app._formatar_moeda(it.get('valor'))} | {str(it.get('historico', ''))}"
                for it in grupo.get("bd_itens", [])
            )
            ctk.CTkLabel(
                card_bd,
                text=resumo_bd,
                font=("Consolas", 12),
                text_color="#ffffff",
                justify="left",
                anchor="w",
            ).grid(row=0, column=1, padx=4, pady=6, sticky="ew")

            ctk.CTkButton(
                card_bd,
                text="Desfazer",
                width=78,
                height=28,
                font=("Arial", 11, "bold"),
                text_color="#ffffff",
                fg_color="#c0392b",
                hover_color="#a93226",
                command=lambda g=grupo: self._acao_desfazer(g),
            ).grid(row=0, column=2, padx=(4, 8), pady=6)


class JanelaVersao(ctk.CTkToplevel):
    """Janela secundária para exibir o histórico de versionamento do sistema"""

    def __init__(self, parent):
        super().__init__(parent)
        self.title("Versionamento do Sistema")
        self.geometry("560x480")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        lbl = ctk.CTkLabel(
            self, text="Histórico de Versões", font=("Arial", 16, "bold")
        )
        lbl.pack(pady=(15, 10))

        txt_versao = scrolledtext.ScrolledText(
            self, wrap=tk.WORD, font=("Consolas", 11), width=62, height=20
        )
        txt_versao.pack(padx=20, pady=5, fill="both", expand=True)

        historico_texto = (
            "========================================\n"
            " Versão 1.2.0 (22/12/2026)\n"
            "========================================\n"
            "• Impressão da tela de pendentes em PDF\n"
            "  temporário (%TEMP%), com escolha entre\n"
            "  Retrato e Paisagem e pré-visualização\n"
            "  no visualizador do Windows.\n"
            "• Conciliação Sugestiva (sem vínculo\n"
            "  automático): combinações exatas (R$ 0,00),\n"
            "  mesma data e mesmo sinal (N OFX -> 1 TGA\n"
            "  e 1 OFX -> N TGA, de 2 até 8 itens).\n"
            "• Aviso automático caso haja mais de 8\n"
            "  pendentes em um só lado na mesma data/sinal.\n"
            "• Janela ampla de Sugestões (OPCAO 1, 2...)\n"
            "  com cópia em texto e botão para marcar\n"
            "  a opção diretamente na grade.\n"
            "• Ocultação de boletos já baixados do BD\n"
            "  quando não há boletos pendentes no OFX.\n\n"
            "========================================\n"
            " Versão 1.1.0 (03/12/2026)\n"
            "========================================\n"
            "• Reativação e redesenho da baixa automática\n"
            "  de cartões Sicredi (Crédito à Vista,\n"
            "  Débito e Crédito Parcelado/Antecipação).\n"
            "• Gravação automática do vínculo entre OFX\n"
            "  e lançamentos gerados no BD (entrada +\n"
            "  tarifa) em conciliacoes_manuais.json.\n"
            "• Botão 'Taxas Cartões' na interface para\n"
            "  ajustar os percentuais máximos sem alterar\n"
            "  o código (salvo em config_cartoes.json).\n"
            "• Filtros por CODFORMA (04/18 Débito, 05/17\n"
            "  Crédito à Vista, 06 Parcelado/Antecipação)\n"
            "  e DATAVENCIMENTO <= data do OFX.\n"
            "• Detecção mensal do aluguel da maquininha +\n"
            "  PINPAD (R$ 108,01) a partir do dia 01 até\n"
            "  ocorrer no mês, retornando só no próximo.\n"
            "• Baixa agrupada no FEXTRATO (saídas por\n"
            "  título no Caixa 03, entrada consolidada e\n"
            "  tarifa no Caixa 02).\n\n"
            "========================================\n"
            " Versão 1.0.1 (04/11/2026)\n"
            "========================================\n"
            "• Tela principal focada nas pendências com\n"
            "  fonte ampliada e janela de Conciliados.\n"
            "• Resumo consolidado de Boletos Recebidos\n"
            "  (API x ERP) quando os valores batem.\n"
            "• Vínculo manual multi-itens por clique com\n"
            "  validação automática de soma e gravação\n"
            "  automática ao vincular ou desfazer.\n"
            "• Exibição de Diferença de Saldo.\n\n"
            "========================================\n"
            " Versão 1.0.0 (Outubro/2026)\n"
            "========================================\n"
            "• Estruturação inicial do sistema de conciliação\n"
            "  bancária (Sicredi e Sicoob).\n"
            "• Integração com banco Firebird e regras OFX.\n"
        )

        txt_versao.insert(tk.END, historico_texto)
        txt_versao.configure(state="disabled")


class JanelaDebug(ctk.CTkToplevel):
    """Janela secundária e discreta apenas para visualização do log técnico de programação"""

    def __init__(self, parent, log_texto):
        super().__init__(parent)
        self.title("Painel de Diagnóstico (DEBUG Técnico)")
        self.geometry("700x450")
        self.resizable(True, True)
        self.transient(parent)

        lbl = ctk.CTkLabel(
            self, text="Log Técnico da Última Execução", font=("Arial", 14, "bold")
        )
        lbl.pack(anchor="w", padx=15, pady=(15, 5))

        self.txt_log = scrolledtext.ScrolledText(
            self, wrap=tk.WORD, font=("Consolas", 11)
        )
        self.txt_log.pack(padx=15, pady=5, fill="both", expand=True)
        self.txt_log.insert(tk.END, log_texto)
        self.txt_log.configure(state="disabled")


class JanelaGerenciarRegras(ctk.CTkToplevel):
    """Janela secundária para gerenciar as regras de OFX"""

    def __init__(self, parent):
        super().__init__(parent)
        self.title("Gerenciamento de Regras OFX")
        self.geometry("780x640")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        lbl = ctk.CTkLabel(
            self, text="Cadastro e Manutenção de Regras", font=("Arial", 18, "bold")
        )
        lbl.pack(pady=15)

        form_frame = ctk.CTkFrame(self)
        form_frame.pack(pady=5, padx=20, fill="x")

        ctk.CTkLabel(form_frame, text="Cód. CFO:").grid(
            row=0, column=0, padx=5, pady=5, sticky="w"
        )
        self.entry_cfo = ctk.CTkEntry(form_frame, width=120)
        self.entry_cfo.grid(row=0, column=1, padx=5, pady=5, sticky="w")

        ctk.CTkLabel(form_frame, text="C. Custo:").grid(
            row=0, column=2, padx=5, pady=5, sticky="w"
        )
        self.entry_ccusto = ctk.CTkEntry(form_frame, width=120)
        self.entry_ccusto.grid(row=0, column=3, padx=5, pady=5, sticky="w")

        ctk.CTkLabel(form_frame, text="Cx. Origem (Transf.):").grid(
            row=1, column=0, padx=5, pady=5, sticky="w"
        )
        self.entry_cx_origem = ctk.CTkEntry(form_frame, width=120)
        self.entry_cx_origem.grid(row=1, column=1, padx=5, pady=5, sticky="w")

        ctk.CTkLabel(form_frame, text="Cx. Destino (Transf.):").grid(
            row=1, column=2, padx=5, pady=5, sticky="w"
        )
        self.entry_cx_destino = ctk.CTkEntry(form_frame, width=120)
        self.entry_cx_destino.grid(row=1, column=3, padx=5, pady=5, sticky="w")

        ctk.CTkLabel(form_frame, text="Histórico Padrão:").grid(
            row=2, column=0, padx=5, pady=5, sticky="w"
        )
        self.entry_hist = ctk.CTkEntry(form_frame, width=380)
        self.entry_hist.grid(row=2, column=1, columnspan=3, padx=5, pady=5, sticky="w")

        ctk.CTkLabel(form_frame, text="Texto de Busca (OFX):").grid(
            row=3, column=0, padx=5, pady=5, sticky="w"
        )
        self.entry_busca = ctk.CTkEntry(form_frame, width=380)
        self.entry_busca.grid(row=3, column=1, columnspan=3, padx=5, pady=5, sticky="w")

        btn_salvar = ctk.CTkButton(
            form_frame,
            text="Inserir Nova Regra",
            command=self.salvar_regra,
            fg_color="#28a745",
            hover_color="#218838",
        )
        btn_salvar.grid(row=4, column=1, columnspan=2, pady=10)

        ctk.CTkLabel(
            self, text="Regras Ativas (com ID de Exclusão):", font=("Arial", 14, "bold")
        ).pack(anchor="w", padx=20, pady=(15, 5))

        self.lista_texto = ctk.CTkTextbox(
            self, font=("Consolas", 12), width=730, height=170
        )
        self.lista_texto.pack(padx=20, pady=5)

        del_frame = ctk.CTkFrame(self)
        del_frame.pack(pady=10, padx=20, fill="x")

        ctk.CTkLabel(del_frame, text="Digite o ID/Número da regra para excluir:").pack(
            side="left", padx=5
        )
        self.entry_del_id = ctk.CTkEntry(del_frame, width=80)
        self.entry_del_id.pack(side="left", padx=5)

        btn_excluir = ctk.CTkButton(
            del_frame,
            text="Excluir por ID",
            command=self.remover_regra,
            fg_color="#dc3545",
            hover_color="#c82333",
        )
        btn_excluir.pack(side="left", padx=10)

        self.regras_cache = []
        self.atualizar_lista()

    def atualizar_lista(self):
        self.lista_texto.delete("0.0", "end")
        caminho_atual = (
            self.master.entry_bd.get().strip()
            if hasattr(self.master, "entry_bd")
            else None
        )
        self.regras_cache = listar_regras(caminho_atual)

        if not self.regras_cache:
            self.lista_texto.insert("0.0", "Nenhuma regra cadastrada.\n")
            return

        for idx, r in enumerate(self.regras_cache, start=1):
            cfo, cc, hist, busca, cx_orig, cx_dest = r
            info_transf = (
                f" | Transf: [{cx_orig} ➔ {cx_dest}]"
                if (cx_orig and cx_dest)
                else ""
            )
            linha = (
                f"[{idx}] CFO: {cfo} | CC: {cc}{info_transf} | Busca: {busca} -> Hist: {hist}\n"
            )
            self.lista_texto.insert("end", linha)

    def salvar_regra(self):
        cfo = self.entry_cfo.get().strip()
        cc = self.entry_ccusto.get().strip()
        hist = self.entry_hist.get().strip()
        busca = self.entry_busca.get().strip()
        cx_origem = self.entry_cx_origem.get().strip()
        cx_destino = self.entry_cx_destino.get().strip()

        if (cx_origem and not cx_destino) or (cx_destino and not cx_origem):
            messagebox.showwarning(
                "Atenção",
                "Para regras de transferência, informe tanto o Caixa de Origem quanto o de Destino!",
            )
            return

        if not cx_origem and not (cfo and cc):
            messagebox.showwarning(
                "Atenção",
                "Preencha Cód. CFO e C. Custo (ou os Caixas de Transferência)!",
            )
            return

        if not hist or not busca:
            messagebox.showwarning(
                "Atenção",
                "Os campos Histórico Padrão e Texto de Busca são obrigatórios!",
            )
            return

        caminho_atual = (
            self.master.entry_bd.get().strip()
            if hasattr(self.master, "entry_bd")
            else None
        )

        sucesso = inserir_regra(
            cfo if cfo else None,
            cc if cc else None,
            hist,
            busca,
            cx_origem if cx_origem else None,
            cx_destino if cx_destino else None,
            caminho_atual,
        )

        if sucesso:
            messagebox.showinfo("Sucesso", "Regra inserida com sucesso!")
            self.entry_cfo.delete(0, "end")
            self.entry_ccusto.delete(0, "end")
            self.entry_hist.delete(0, "end")
            self.entry_busca.delete(0, "end")
            self.entry_cx_origem.delete(0, "end")
            self.entry_cx_destino.delete(0, "end")
            self.atualizar_lista()
        else:
            messagebox.showerror("Erro", "Falha ao inserir regra. Verifique o console.")

    def remover_regra(self):
        digitado = self.entry_del_id.get().strip()
        if not digitado.isdigit():
            messagebox.showwarning(
                "Atenção", "Digite um número de ID válido listado na tela."
            )
            return

        indice = int(digitado) - 1

        if indice < 0 or indice >= len(self.regras_cache):
            messagebox.showerror("Erro", "ID informado não existe na listagem.")
            return

        regra_selecionada = self.regras_cache[indice]
        busca_alvo = regra_selecionada[3]
        caminho_atual = (
            self.master.entry_bd.get().strip()
            if hasattr(self.master, "entry_bd")
            else None
        )

        if messagebox.askyesno(
            "Confirmar Exclusão",
            f"Deseja realmente excluir a regra ID [{digitado}] (Busca: {busca_alvo})?",
        ):
            sucesso = excluir_regra(busca_alvo, caminho_atual)
            if sucesso:
                messagebox.showinfo("Sucesso", "Regra excluída com sucesso!")
                self.entry_del_id.delete(0, "end")
                self.atualizar_lista()
            else:
                messagebox.showerror("Erro", "Falha ao excluir regra no banco de dados.")


class AppConciliacao(ctk.CTk):

    def __init__(self):
        super().__init__()

        self.title("Sistema de Conciliação Bancária - Versão 1.2.0")
        self.geometry("1040x780")
        self.minsize(900, 680)

        self.log_acumulado = ""
        self.config = carregar_config()
        self.estado_json = carregar_estado_conciliacao()
        self.grupos_manuais = list(self.estado_json.get("grupos_manuais", []))
        self.desfeitos_auto = list(self.estado_json.get("desfeitos_auto", []))
        self.janela_conciliados_ref = None

        self.val_saldo_ofx = Decimal("0.00")
        self.val_saldo_sis = Decimal("0.00")
        self.grupos_conciliados = []
        self.pendentes_ofx = []
        self.pendentes_bd = []
        self.selecionados_ofx = set()
        self.selecionados_bd = set()
        self.sugestoes_atuais = []
        self.avisos_sugestoes = []
        self.status_texto_atual = ""

        self.label_titulo = ctk.CTkLabel(
            self,
            text="Conciliação Bancária TGA (Versão 1.2.0)",
            font=("Arial", 19, "bold"),
        )
        self.label_titulo.pack(pady=(8, 4))

        self.frame_paths = ctk.CTkFrame(self)
        self.frame_paths.pack(pady=4, padx=16, fill="x")
        self.frame_paths.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            self.frame_paths, text="Arquivo OFX:", font=("Arial", 12, "bold")
        ).grid(row=0, column=0, padx=8, pady=4, sticky="w")
        self.entry_ofx = ctk.CTkEntry(self.frame_paths, font=("Consolas", 12))
        self.entry_ofx.insert(0, self.config["caminho_ofx"])
        self.entry_ofx.grid(row=0, column=1, padx=4, pady=4, sticky="ew")
        ctk.CTkButton(
            self.frame_paths, text="Procurar", width=85, command=self.procurar_ofx
        ).grid(row=0, column=2, padx=(4, 8), pady=4)

        ctk.CTkLabel(
            self.frame_paths, text="Banco Firebird:", font=("Arial", 12, "bold")
        ).grid(row=1, column=0, padx=8, pady=4, sticky="w")
        self.entry_bd = ctk.CTkEntry(self.frame_paths, font=("Consolas", 12))
        self.entry_bd.insert(0, self.config["caminho_bd"])
        self.entry_bd.grid(row=1, column=1, padx=4, pady=4, sticky="ew")
        ctk.CTkButton(
            self.frame_paths, text="Procurar", width=85, command=self.procurar_bd
        ).grid(row=1, column=2, padx=(4, 8), pady=4)

        self.frame_banco = ctk.CTkFrame(self)
        self.frame_banco.pack(pady=4, padx=16, fill="x")

        ctk.CTkLabel(
            self.frame_banco, text="Banco:", font=("Arial", 13, "bold")
        ).pack(side="left", padx=(12, 6), pady=8)

        self.banco_var = ctk.IntVar(value=748)
        ctk.CTkRadioButton(
            self.frame_banco,
            text="Sicredi (748)",
            variable=self.banco_var,
            value=748,
            font=("Arial", 12),
        ).pack(side="left", padx=8)
        ctk.CTkRadioButton(
            self.frame_banco,
            text="Sicoob (756)",
            variable=self.banco_var,
            value=756,
            font=("Arial", 12),
        ).pack(side="left", padx=8)

        self.btn_regras = ctk.CTkButton(
            self.frame_banco,
            text="⚙ Regras OFX",
            command=self.abrir_tela_regras,
            font=("Arial", 12, "bold"),
            fg_color="#6c757d",
            hover_color="#5a6268",
            height=34,
            width=125,
        )
        self.btn_regras.pack(side="right", padx=(4, 12), pady=8)

        self.btn_taxas_cartoes = ctk.CTkButton(
            self.frame_banco,
            text="💳 Taxas Cartões",
            command=self.abrir_tela_taxas_cartoes,
            font=("Arial", 12, "bold"),
            fg_color="#8e44ad",
            hover_color="#732d91",
            height=34,
            width=140,
        )
        self.btn_taxas_cartoes.pack(side="right", padx=4, pady=8)

        self.btn_sugestoes = ctk.CTkButton(
            self.frame_banco,
            text="💡 Sugestões (0)",
            command=self.abrir_janela_sugestoes,
            font=("Arial", 12, "bold"),
            fg_color="#d35400",
            hover_color="#ba4a00",
            height=34,
            width=150,
        )
        self.btn_sugestoes.pack(side="right", padx=4, pady=8)

        self.btn_ver_conciliados = ctk.CTkButton(
            self.frame_banco,
            text="📋 Conciliados (0)",
            command=self.abrir_janela_conciliados,
            font=("Arial", 12, "bold"),
            fg_color="#1f6feb",
            hover_color="#1a56c4",
            height=34,
            width=155,
        )
        self.btn_ver_conciliados.pack(side="right", padx=4, pady=8)

        self.btn_executar = ctk.CTkButton(
            self,
            text="Executar Conciliação",
            command=self.rodar_conciliacao,
            font=("Arial", 14, "bold"),
            fg_color="#28a745",
            hover_color="#218838",
            height=38,
        )
        self.btn_executar.pack(pady=(4, 6), padx=16, fill="x")

        self.frame_resumo = ctk.CTkFrame(self)
        self.frame_resumo.pack(pady=(0, 6), padx=16, fill="x")

        self.lbl_status_conc = ctk.CTkLabel(
            self.frame_resumo,
            text="Aguardando execução...",
            font=("Arial", 13, "bold"),
        )
        self.lbl_status_conc.pack(side="left", padx=12, pady=6)

        self.lbl_saldos = ctk.CTkLabel(
            self.frame_resumo,
            text="OFX: R$ 0,00  |  TGA: R$ 0,00",
            font=("Consolas", 12, "bold"),
        )
        self.lbl_saldos.pack(side="right", padx=12, pady=6)

        self.frame_grade = ctk.CTkFrame(self, fg_color="transparent")
        self.frame_grade.pack(fill="both", expand=True, padx=16, pady=2)
        self.frame_grade.grid_rowconfigure(1, weight=1)
        self.frame_grade.grid_columnconfigure(0, weight=1)

        self.frame_acao_manual = ctk.CTkFrame(self.frame_grade)
        self.frame_acao_manual.grid(row=0, column=0, sticky="ew", pady=(0, 6))

        self.lbl_soma_ofx = ctk.CTkLabel(
            self.frame_acao_manual,
            text="OFX Sel.: R$ 0,00",
            font=("Consolas", 12, "bold"),
        )
        self.lbl_soma_ofx.pack(side="left", padx=(12, 10), pady=6)

        self.lbl_soma_bd = ctk.CTkLabel(
            self.frame_acao_manual,
            text="TGA Sel.: R$ 0,00",
            font=("Consolas", 12, "bold"),
        )
        self.lbl_soma_bd.pack(side="left", padx=10, pady=6)

        self.lbl_dif_sel = ctk.CTkLabel(
            self.frame_acao_manual,
            text="Dif.: R$ 0,00",
            font=("Consolas", 12, "bold"),
        )
        self.lbl_dif_sel.pack(side="left", padx=10, pady=6)

        self.btn_vincular = ctk.CTkButton(
            self.frame_acao_manual,
            text="Vincular Selecionados ➔",
            command=self.vincular_selecionados,
            font=("Arial", 12, "bold"),
            fg_color="#555555",
            hover_color="#218838",
            state="disabled",
            height=32,
            width=190,
        )
        self.btn_vincular.pack(side="right", padx=(4, 12), pady=6)

        self.btn_limpar_sel = ctk.CTkButton(
            self.frame_acao_manual,
            text="Limpar Seleção",
            command=self.limpar_selecao,
            font=("Arial", 12),
            fg_color="#444444",
            hover_color="#555555",
            height=32,
            width=115,
        )
        self.btn_limpar_sel.pack(side="right", padx=4, pady=6)

        self.btn_imprimir_pendentes = ctk.CTkButton(
            self.frame_acao_manual,
            text="🖨 Imprimir Pendentes",
            command=self.acao_imprimir_pendentes,
            font=("Arial", 12, "bold"),
            fg_color="#34495e",
            hover_color="#2c3e50",
            height=32,
            width=165,
        )
        self.btn_imprimir_pendentes.pack(side="right", padx=4, pady=6)

        self.frame_inferior = ctk.CTkFrame(self.frame_grade)
        self.frame_inferior.grid(row=1, column=0, sticky="nsew")
        self.frame_inferior.grid_columnconfigure(0, weight=1)
        self.frame_inferior.grid_columnconfigure(1, weight=1)
        self.frame_inferior.grid_rowconfigure(1, weight=1)

        ctk.CTkLabel(
            self.frame_inferior,
            text="▼ PENDENTES PARA CONCILIAR (Ordem OFX / BD — clique para selecionar)",
            font=("Arial", 13, "bold"),
            text_color="#e67e22",
        ).grid(row=0, column=0, columnspan=2, sticky="w", padx=12, pady=(8, 4))

        self.scroll_pend_ofx = ctk.CTkScrollableFrame(
            self.frame_inferior, label_text="BANCO (OFX)", label_font=("Arial", 12, "bold")
        )
        self.scroll_pend_ofx.grid(row=1, column=0, sticky="nsew", padx=(10, 5), pady=(0, 10))

        self.scroll_pend_bd = ctk.CTkScrollableFrame(
            self.frame_inferior, label_text="TGA (BD)", label_font=("Arial", 12, "bold")
        )
        self.scroll_pend_bd.grid(row=1, column=1, sticky="nsew", padx=(5, 10), pady=(0, 10))

        self.frame_botoes_inf = ctk.CTkFrame(self, fg_color="transparent")
        self.frame_botoes_inf.pack(side="bottom", fill="x", padx=16, pady=(4, 8))

        self.btn_versao = ctk.CTkButton(
            self.frame_botoes_inf,
            text="ℹ Versão 1.2.0",
            command=self.abrir_janela_versao,
            font=("Arial", 11, "bold"),
            fg_color="#17a2b8",
            hover_color="#138496",
            width=120,
            height=26,
        )
        self.btn_versao.pack(side="left")

        self.btn_debug = ctk.CTkButton(
            self.frame_botoes_inf,
            text="🔧 Logs / Debug Técnico",
            command=self.abrir_janela_debug,
            font=("Arial", 11),
            fg_color="transparent",
            text_color="#888888",
            hover_color="#333333",
            width=160,
            height=26,
        )
        self.btn_debug.pack(side="right")

    def procurar_ofx(self):
        arquivo = filedialog.askopenfilename(
            title="Selecione o arquivo OFX",
            filetypes=[("Arquivos OFX", "*.ofx"), ("Todos os arquivos", "*.*")],
        )
        if arquivo:
            self.entry_ofx.delete(0, "end")
            self.entry_ofx.insert(0, arquivo)
            self.salvar_alteracoes_config()

    def procurar_bd(self):
        arquivo = filedialog.askopenfilename(
            title="Selecione o Banco de Dados Firebird",
            filetypes=[
                ("Arquivos Firebird", "*.fdb"),
                ("Todos os arquivos", "*.*"),
            ],
        )
        if arquivo:
            self.entry_bd.delete(0, "end")
            self.entry_bd.insert(0, arquivo)
            self.salvar_alteracoes_config()

    def salvar_alteracoes_config(self):
        salvar_config(self.entry_ofx.get().strip(), self.entry_bd.get().strip())

    def abrir_tela_regras(self):
        JanelaGerenciarRegras(self)

    def abrir_tela_taxas_cartoes(self):
        JanelaTaxasCartoes(self)

    def abrir_janela_conciliados(self):
        if (
            self.janela_conciliados_ref is not None
            and self.janela_conciliados_ref.winfo_exists()
        ):
            self.janela_conciliados_ref.atualizar_lista()
            self.janela_conciliados_ref.focus()
            return
        self.janela_conciliados_ref = JanelaConciliados(self)

    def abrir_janela_sugestoes(self):
        JanelaSugestoes(self, self.sugestoes_atuais, self.avisos_sugestoes)

    def aplicar_sugestao_na_selecao(self, sug):
        self.selecionados_ofx = set(sug.get("ofx_indices", []))
        self.selecionados_bd = set(sug.get("bd_indices", []))
        self.renderizar_pendentes()
        self.atualizar_barra_selecao()

    def _atualizar_sugestoes(self):
        sugestoes, avisos = calcular_sugestoes_exatas(
            self.pendentes_ofx, self.pendentes_bd, max_itens=8
        )
        self.sugestoes_atuais = sugestoes
        self.avisos_sugestoes = avisos
        self.btn_sugestoes.configure(text=f"💡 Sugestões ({len(sugestoes)})")
        for a in avisos:
            self.log(f"[SUGESTÕES] {a}")
        if sugestoes:
            self.log(f"[SUGESTÕES] {len(sugestoes)} opção(ões) exata(s) encontrada(s).")

    def _escolher_orientacao_impressao(self):
        escolha = {"orientacao": None}

        dlg = ctk.CTkToplevel(self)
        dlg.title("Orientação de Impressão")
        dlg.geometry("360x140")
        dlg.resizable(False, False)
        dlg.transient(self)
        dlg.grab_set()

        ctk.CTkLabel(
            dlg,
            text="Escolha a orientação para pré-visualizar:",
            font=("Arial", 13, "bold"),
        ).pack(pady=(18, 12))

        frame_btns = ctk.CTkFrame(dlg, fg_color="transparent")
        frame_btns.pack()

        def _definir(valor):
            escolha["orientacao"] = valor
            dlg.destroy()

        ctk.CTkButton(
            frame_btns,
            text="Retrato",
            width=120,
            height=34,
            font=("Arial", 12, "bold"),
            command=lambda: _definir("retrato"),
        ).pack(side="left", padx=8)

        ctk.CTkButton(
            frame_btns,
            text="Paisagem",
            width=120,
            height=34,
            font=("Arial", 12, "bold"),
            command=lambda: _definir("paisagem"),
        ).pack(side="left", padx=8)

        self.wait_window(dlg)
        return escolha["orientacao"]

    def acao_imprimir_pendentes(self):
        if not self.pendentes_ofx and not self.pendentes_bd and not self.status_texto_atual:
            messagebox.showwarning(
                "Aviso", "Execute uma conciliação antes de imprimir os pendentes."
            )
            return

        orientacao = self._escolher_orientacao_impressao()
        if not orientacao:
            return

        banco_label = (
            "Sicredi (748)" if str(self.banco_var.get()) == "748" else "Sicoob (756)"
        )
        saldo_ofx_str = f"OFX: R$ {self._formatar_moeda(self.val_saldo_ofx)}"
        saldo_bd_str = f"TGA: R$ {self._formatar_moeda(self.val_saldo_sis)}"

        try:
            caminho_pdf = gerar_pdf_pendentes_temp(
                pendentes_ofx=self.pendentes_ofx,
                pendentes_bd=self.pendentes_bd,
                banco_label=banco_label,
                orientacao=orientacao,
                status_resumo=self.status_texto_atual,
                saldo_ofx_str=saldo_ofx_str,
                saldo_bd_str=saldo_bd_str,
            )
            abrir_pdf_temporario(caminho_pdf)
        except Exception as e:
            messagebox.showerror(
                "Erro ao Gerar PDF",
                f"Não foi possível gerar o PDF temporário:\n{e}",
            )

    def abrir_janela_debug(self):
        JanelaDebug(self, self.log_acumulado)

    def abrir_janela_versao(self):
        JanelaVersao(self)

    def log(self, mensagem):
        self.log_acumulado += mensagem + "\n"

    def _limpar_container(self, container):
        for widget in container.winfo_children():
            widget.destroy()

    def _formatar_data(self, dt):
        return dt.strftime("%d/%m/%Y") if hasattr(dt, "strftime") else str(dt)[:10]

    def _formatar_moeda(self, val):
        dec = Decimal(str(val or 0))
        sinal = "+" if dec > 0 else ""
        return f"{sinal}{dec:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

    def _atualizar_contador_conciliados(self):
        qtd = len(self.grupos_conciliados)
        self.btn_ver_conciliados.configure(text=f"📋 Conciliados ({qtd})")
        if (
            self.janela_conciliados_ref is not None
            and self.janela_conciliados_ref.winfo_exists()
        ):
            self.janela_conciliados_ref.atualizar_lista()

    def limpar_selecao(self):
        self.selecionados_ofx.clear()
        self.selecionados_bd.clear()
        self.renderizar_pendentes()
        self.atualizar_barra_selecao()

    def alternar_selecao_ofx(self, idx):
        if idx in self.selecionados_ofx:
            self.selecionados_ofx.remove(idx)
        else:
            self.selecionados_ofx.add(idx)
        self.renderizar_pendentes()
        self.atualizar_barra_selecao()

    def alternar_selecao_bd(self, idx):
        if idx in self.selecionados_bd:
            self.selecionados_bd.remove(idx)
        else:
            self.selecionados_bd.add(idx)
        self.renderizar_pendentes()
        self.atualizar_barra_selecao()

    def atualizar_barra_selecao(self):
        soma_ofx = sum(
            Decimal(str(self.pendentes_ofx[i].get("valor", 0)))
            for i in self.selecionados_ofx
            if 0 <= i < len(self.pendentes_ofx)
        )
        soma_bd = sum(
            Decimal(str(self.pendentes_bd[i].get("valor", 0)))
            for i in self.selecionados_bd
            if 0 <= i < len(self.pendentes_bd)
        )
        dif = soma_ofx - soma_bd

        self.lbl_soma_ofx.configure(text=f"OFX Sel.: R$ {self._formatar_moeda(soma_ofx)}")
        self.lbl_soma_bd.configure(text=f"TGA Sel.: R$ {self._formatar_moeda(soma_bd)}")
        self.lbl_dif_sel.configure(text=f"Dif.: R$ {self._formatar_moeda(dif)}")

        valores_batem = (
            len(self.selecionados_ofx) > 0
            and len(self.selecionados_bd) > 0
            and dif == Decimal("0")
        )

        if valores_batem:
            self.btn_vincular.configure(state="normal", fg_color="#28a745")
        else:
            self.btn_vincular.configure(state="disabled", fg_color="#555555")

    def _persistir_estado_automaticamente(self, origem_acao):
        ok = salvar_estado_conciliacao(self.grupos_manuais, self.desfeitos_auto)
        if ok:
            self.log(
                f"[JSON] Alteração ({origem_acao}) salva automaticamente em Documentos/ConciliacaoBancaria/conciliacoes_manuais.json."
            )
        else:
            messagebox.showerror(
                "Erro ao Salvar",
                "Não foi possível gravar automaticamente o arquivo JSON. Verifique o log técnico.",
            )

    def vincular_selecionados(self):
        soma_ofx = sum(
            Decimal(str(self.pendentes_ofx[i].get("valor", 0)))
            for i in self.selecionados_ofx
        )
        soma_bd = sum(
            Decimal(str(self.pendentes_bd[i].get("valor", 0)))
            for i in self.selecionados_bd
        )
        if (
            not self.selecionados_ofx
            or not self.selecionados_bd
            or soma_ofx != soma_bd
        ):
            return

        itens_ofx_sel = [self.pendentes_ofx[i] for i in sorted(self.selecionados_ofx)]
        itens_bd_sel = [self.pendentes_bd[i] for i in sorted(self.selecionados_bd)]

        ofx_chaves = [chave_item("OFX", it) for it in itens_ofx_sel]
        bd_chaves = [chave_item("BD", it) for it in itens_bd_sel]

        self.desfeitos_auto = [
            d
            for d in self.desfeitos_auto
            if d.get("ofx_chave") not in ofx_chaves and d.get("bd_chave") not in bd_chaves
        ]

        data_ref = normalizar_data_str(itens_ofx_sel[0].get("data"))
        novo_grupo = {
            "id_grupo": str(uuid.uuid4()),
            "data_ref": data_ref,
            "ofx_chaves": ofx_chaves,
            "bd_chaves": bd_chaves,
        }
        self.grupos_manuais.append(novo_grupo)

        self.selecionados_ofx.clear()
        self.selecionados_bd.clear()
        self.recalcular_grade_em_memoria()
        self._persistir_estado_automaticamente("Vincular")

    def desfazer_grupo(self, grupo):
        origem_grupo = grupo.get("origem_grupo")
        if origem_grupo == "MANUAL":
            id_alvo = grupo.get("id_grupo")
            self.grupos_manuais = [
                g for g in self.grupos_manuais if g.get("id_grupo") != id_alvo
            ]
        elif grupo.get("tipo_resumo") == "BOLETOS_API_ERP":
            registro = {
                "tipo_resumo": "BOLETOS_API_ERP",
                "ofx_chaves": list(grupo.get("ofx_chaves", [])),
                "bd_chaves": list(grupo.get("bd_chaves", [])),
            }
            if registro not in self.desfeitos_auto:
                self.desfeitos_auto.append(registro)
        else:
            for k_ofx in grupo.get("ofx_chaves", []):
                for k_bd in grupo.get("bd_chaves", []):
                    registro = {"ofx_chave": k_ofx, "bd_chave": k_bd}
                    if registro not in self.desfeitos_auto:
                        self.desfeitos_auto.append(registro)

        self.selecionados_ofx.clear()
        self.selecionados_bd.clear()
        self.recalcular_grade_em_memoria()
        self._persistir_estado_automaticamente("Desfazer")

    def recalcular_grade_em_memoria(self):
        banco_esperado = self.banco_var.get()
        todos_ofx = list(self.pendentes_ofx)
        todos_bd = list(self.pendentes_bd)
        for g in self.grupos_conciliados:
            if g.get("tipo_resumo") == "BOLETOS_API_ERP":
                todos_ofx.extend(g.get("ofx_itens_originais", []))
                todos_bd.extend(g.get("bd_itens_originais", []))
            else:
                todos_ofx.extend(g.get("ofx_itens", []))
                todos_bd.extend(g.get("bd_itens", []))

        (
            cartoes_conc,
            cartoes_nao_conc,
            boletos_conc,
            boletos_nao_conc,
            outros_conc,
            outros_nao_conc,
        ) = comparar_listas(todos_ofx, todos_bd, banco_esperado=banco_esperado)

        estado_atual = {
            "grupos_manuais": self.grupos_manuais,
            "desfeitos_auto": self.desfeitos_auto,
        }
        (
            grupos_conc,
            pend_ofx,
            pend_bd,
            grupos_manuais_ativos,
        ) = montar_visao_grade(
            todos_ofx,
            todos_bd,
            boletos_conc,
            outros_conc,
            boletos_nao_conc,
            outros_nao_conc,
            estado_atual,
            cartoes_conc=cartoes_conc,
            cartoes_nao_conc=cartoes_nao_conc,
        )

        self.grupos_conciliados = grupos_conc
        self.pendentes_ofx = pend_ofx
        self.pendentes_bd = pend_bd
        self.grupos_manuais = grupos_manuais_ativos

        self.atualizar_cabecalho_status()
        self._atualizar_contador_conciliados()
        self.renderizar_pendentes()
        self.atualizar_barra_selecao()
        self._atualizar_sugestoes()

    def atualizar_cabecalho_status(self):
        saldos_batem = abs(self.val_saldo_ofx - self.val_saldo_sis) < Decimal("0.01")
        sem_pendentes = len(self.pendentes_ofx) == 0 and len(self.pendentes_bd) == 0
        dif_saldo = self.val_saldo_ofx - self.val_saldo_sis

        if sem_pendentes and saldos_batem:
            self.status_texto_atual = "BANCO CONCILIADO"
            self.lbl_status_conc.configure(
                text="★ BANCO CONCILIADO",
                font=("Arial", 13, "bold"),
                text_color="#145a32",
            )
        elif saldos_batem:
            self.status_texto_atual = "CONCILIADO POR SALDO (COM PENDÊNCIAS)"
            self.lbl_status_conc.configure(
                text="⚡ CONCILIADO POR SALDO (COM PENDÊNCIAS)",
                font=("Arial", 13, "bold"),
                text_color="#e67e22",
            )
        else:
            self.status_texto_atual = (
                f"NÃO CONCILIADO | DIFERENÇA DE SALDO: R$ {self._formatar_moeda(dif_saldo)}"
            )
            self.lbl_status_conc.configure(
                text=f"✖ NÃO CONCILIADO  |  DIFERENÇA DE SALDO: R$ {self._formatar_moeda(dif_saldo)}",
                font=("Arial", 13, "bold"),
                text_color="#e74c3c",
            )

        self.lbl_saldos.configure(
            text=f"OFX: R$ {self._formatar_moeda(self.val_saldo_ofx)}  |  TGA: R$ {self._formatar_moeda(self.val_saldo_sis)}"
        )

    def renderizar_pendentes(self):
        self._limpar_container(self.scroll_pend_ofx)
        self._limpar_container(self.scroll_pend_bd)

        if not self.pendentes_ofx:
            ctk.CTkLabel(
                self.scroll_pend_ofx,
                text="Sem lançamentos pendentes no OFX.",
                font=("Arial", 12),
                text_color="#b0b0b0",
            ).pack(pady=14)
        else:
            for idx, reg in enumerate(self.pendentes_ofx):
                marcado = idx in self.selecionados_ofx
                cor_fundo = "#2c4d75" if marcado else "#2b2b2b"
                borda_cor = "#5dade2" if marcado else "#3d3d3d"
                texto_linha = (
                    f"{'[X]' if marcado else '[ ]'} {self._formatar_data(reg.get('data'))} | "
                    f"R$ {self._formatar_moeda(reg.get('valor'))} | {str(reg.get('historico', ''))}"
                )
                btn = ctk.CTkButton(
                    self.scroll_pend_ofx,
                    text=texto_linha,
                    anchor="w",
                    font=("Consolas", 12, "bold" if marcado else "normal"),
                    text_color="#ffffff",
                    fg_color=cor_fundo,
                    hover_color="#383838",
                    border_width=1,
                    border_color=borda_cor,
                    height=34,
                    command=lambda i=idx: self.alternar_selecao_ofx(i),
                )
                btn.pack(fill="x", pady=3, padx=3)

        if not self.pendentes_bd:
            ctk.CTkLabel(
                self.scroll_pend_bd,
                text="Sem lançamentos pendentes no TGA.",
                font=("Arial", 12),
                text_color="#b0b0b0",
            ).pack(pady=14)
        else:
            for idx, reg in enumerate(self.pendentes_bd):
                marcado = idx in self.selecionados_bd
                cor_fundo = "#2c4d75" if marcado else "#2b2b2b"
                borda_cor = "#5dade2" if marcado else "#3d3d3d"
                texto_linha = (
                    f"{'[X]' if marcado else '[ ]'} {self._formatar_data(reg.get('data'))} | "
                    f"R$ {self._formatar_moeda(reg.get('valor'))} | {str(reg.get('historico', ''))}"
                )
                btn = ctk.CTkButton(
                    self.scroll_pend_bd,
                    text=texto_linha,
                    anchor="w",
                    font=("Consolas", 12, "bold" if marcado else "normal"),
                    text_color="#ffffff",
                    fg_color=cor_fundo,
                    hover_color="#383838",
                    border_width=1,
                    border_color=borda_cor,
                    height=34,
                    command=lambda i=idx: self.alternar_selecao_bd(i),
                )
                btn.pack(fill="x", pady=3, padx=3)

    def rodar_conciliacao(self):
        self.salvar_alteracoes_config()
        self.log_acumulado = ""
        self.selecionados_ofx.clear()
        self.selecionados_bd.clear()

        banco_esperado = self.banco_var.get()
        nome_banco = "Sicredi" if banco_esperado == 748 else "Sicoob"
        caminho_extrato = self.entry_ofx.get().strip()
        caminho_banco = self.entry_bd.get().strip()

        self.log(
            f"Processando conciliação para o {nome_banco} (Banco: {banco_esperado})...\n"
        )
        self.update()

        try:
            lista_ofx = ler_ofx(banco_esperado, caminho_extrato)
            if not lista_ofx:
                self.lbl_status_conc.configure(
                    text="[AVISO] Nenhum lançamento encontrado no OFX ou falha na leitura.",
                    text_color="#e67e22",
                )
                return

            lista_bd = consultar_extrato(banco_esperado, caminho_extrato, caminho_banco)
            saldo_banco = saldo_final(banco_esperado, caminho_extrato)

            (
                cartoes_conc,
                cartoes_nao_conc,
                boletos_conc,
                boletos_nao_conc,
                outros_conc,
                outros_nao_conc,
            ) = comparar_listas(lista_ofx, lista_bd, banco_esperado=banco_esperado)

            total_nao_conciliados = (
                len(cartoes_nao_conc) + len(boletos_nao_conc) + len(outros_nao_conc)
            )
            self.log(f"-> Total de registros no OFX: {len(lista_ofx)}")
            self.log(f"-> Total de registros no BD: {len(lista_bd)}")
            self.log(f"-> Não conciliados (antes das regras): {total_nao_conciliados}")

            cartoes_baixados_info = []

            if total_nao_conciliados > 0:
                self.log("\nAplicando regras automáticas e baixa de cartões...")

                class RedirecionadorPrint:
                    def __init__(self, callback_log):
                        self.callback_log = callback_log

                    def write(self, texto):
                        if texto.strip():
                            self.callback_log(texto.strip())

                    def flush(self):
                        pass

                sys.stdout = RedirecionadorPrint(self.log)
                inserir_itens(
                    banco_esperado,
                    caminho_banco,
                    cartoes_nao_conc,
                    boletos_nao_conc,
                    outros_nao_conc,
                    cartoes_conc,
                    boletos_conc,
                    outros_conc,
                    cartoes_baixados_info=cartoes_baixados_info,
                )
                sys.stdout = sys.__stdout__

                lista_bd = consultar_extrato(banco_esperado, caminho_extrato, caminho_banco)
                (
                    cartoes_conc,
                    _,
                    boletos_conc,
                    boletos_nao_conc,
                    outros_conc,
                    outros_nao_conc,
                ) = comparar_listas(
                    lista_ofx,
                    lista_bd,
                    banco_esperado=banco_esperado,
                    cartoes_baixados_info=cartoes_baixados_info,
                )

            estado_disco = carregar_estado_conciliacao()
            self.grupos_manuais = list(estado_disco.get("grupos_manuais", []))
            self.desfeitos_auto = list(estado_disco.get("desfeitos_auto", []))

            if cartoes_baixados_info:
                gravou_novo_link = False
                for par_c in cartoes_baixados_info:
                    bd_lista_c = par_c.get("bd_itens") or [par_c["bd"]]
                    ofx_k = chave_item("OFX", par_c["ofx"])
                    bd_ks = [chave_item("BD", b) for b in bd_lista_c]
                    ja_existe = any(
                        g.get("ofx_chaves") == [ofx_k] and g.get("bd_chaves") == bd_ks
                        for g in self.grupos_manuais
                    )
                    if not ja_existe:
                        self.grupos_manuais.append(
                            {
                                "id_grupo": str(uuid.uuid4()),
                                "data_ref": normalizar_data_str(par_c["ofx"].get("data")),
                                "ofx_chaves": [ofx_k],
                                "bd_chaves": bd_ks,
                            }
                        )
                        gravou_novo_link = True

                if gravou_novo_link:
                    salvar_estado_conciliacao(self.grupos_manuais, self.desfeitos_auto)
                    estado_disco = {
                        "grupos_manuais": list(self.grupos_manuais),
                        "desfeitos_auto": list(self.desfeitos_auto),
                    }
                    self.log(
                        "[JSON] Vínculo automático de cartão (OFX x BD) gravado em conciliacoes_manuais.json."
                    )

            data_limite_ofx = lista_ofx[-1]["data"] if lista_ofx else None
            total_sistema = saldo_sistema(banco_esperado, caminho_banco, data_limite_ofx)

            self.val_saldo_ofx = saldo_banco if saldo_banco is not None else Decimal("0.00")
            self.val_saldo_sis = total_sistema if total_sistema is not None else Decimal("0.00")

            (
                grupos_conc,
                pend_ofx,
                pend_bd,
                grupos_manuais_ativos,
            ) = montar_visao_grade(
                lista_ofx,
                lista_bd,
                boletos_conc,
                outros_conc,
                boletos_nao_conc,
                outros_nao_conc,
                estado_disco,
                cartoes_conc=cartoes_conc,
                cartoes_nao_conc=cartoes_nao_conc,
            )

            self.grupos_conciliados = grupos_conc
            self.pendentes_ofx = pend_ofx
            self.pendentes_bd = pend_bd
            self.grupos_manuais = grupos_manuais_ativos

            self.atualizar_cabecalho_status()
            self._atualizar_contador_conciliados()
            self.renderizar_pendentes()
            self.atualizar_barra_selecao()
            self._atualizar_sugestoes()
            self.log("\nProcesso concluído com sucesso!")

        except Exception as e:
            sys.stdout = sys.__stdout__
            erro_msg = f"\n[ERRO CRÍTICO] Ocorreu um erro durante a execução: {e}"
            self.log(erro_msg)
            self.lbl_status_conc.configure(text=f"[ERRO] {e}", text_color="#e74c3c")


if __name__ == "__main__":
    app = AppConciliacao()
    app.mainloop()