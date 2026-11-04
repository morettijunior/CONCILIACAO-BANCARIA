from datetime import datetime
from decimal import Decimal
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext
import customtkinter as ctk
from service.bd import (
    consultar_extrato,
    excluir_regra,
    inserir_regra,
    listar_regras,
    saldo_sistema,
)
from service.conciliacao import comparar_listas, inserir_itens
from service.config import carregar_config, salvar_config
from service.ofx import ler_ofx, saldo_final

ctk.set_appearance_mode("System")
ctk.set_default_color_theme("blue")


class JanelaVersao(ctk.CTkToplevel):
    """Janela secundária para exibir o histórico de versionamento do sistema"""
    def __init__(self, parent):
        super().__init__(parent)
        self.title("Versionamento do Sistema")
        self.geometry("550x380")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        lbl = ctk.CTkLabel(self, text="Histórico de Versões", font=("Arial", 16, "bold"))
        lbl.pack(pady=(15, 10))

        txt_versao = scrolledtext.ScrolledText(
            self, wrap=tk.WORD, font=("Consolas", 11), width=60, height=15
        )
        txt_versao.pack(padx=20, pady=5, fill="both", expand=True)
        
        historico_texto = (
            "========================================\n"
            " Versão 1.0.1 (04/11/2026)\n"
            "========================================\n"
            "• Inserção do cálculo e exibição automática da\n"
            "  Diferença de Saldo quando o banco não for\n"
            "  conciliado.\n"
            "• Adição do painel de versionamento do sistema.\n\n"
            "========================================\n"
            " Versão 1.0.0 (Outubro/2026)\n"
            "========================================\n"
            "• Estruturação inicial do sistema de conciliação\n"
            "  bancária (Sicredi e Sicoob).\n"
            "• Integração com banco Firebird e regras OFX.\n"
            "• Automação de baixa de cartões e boletos.\n"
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

        lbl = ctk.CTkLabel(self, text="Log Técnico da Última Execução", font=("Arial", 14, "bold"))
        lbl.pack(anchor="w", padx=15, pady=(15, 5))

        self.txt_log = scrolledtext.ScrolledText(
            self, wrap=tk.WORD, font=("Consolas", 10)
        )
        self.txt_log.pack(padx=15, pady=5, fill="both", expand=True)
        self.txt_log.insert(tk.END, log_texto)
        self.txt_log.configure(state="disabled")  # Somente leitura para evitar edições acidentais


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

        # Linha 0: CFO e C. Custo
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

        # Linha 1: Caixa Origem e Caixa Destino (Opcional para Transferências)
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

        # Linha 2: Histórico Padrão
        ctk.CTkLabel(form_frame, text="Histórico Padrão:").grid(
            row=2, column=0, padx=5, pady=5, sticky="w"
        )
        self.entry_hist = ctk.CTkEntry(form_frame, width=380)
        self.entry_hist.grid(row=2, column=1, columnspan=3, padx=5, pady=5, sticky="w")

        # Linha 3: Texto de Busca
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
            self, font=("Consolas", 11), width=730, height=170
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
        caminho_atual = self.master.entry_bd.get().strip() if hasattr(self.master, "entry_bd") else None
        self.regras_cache = listar_regras(caminho_atual)

        if not self.regras_cache:
            self.lista_texto.insert("0.0", "Nenhuma regra cadastrada.\n")
            return

        for idx, r in enumerate(self.regras_cache, start=1):
            cfo, cc, hist, busca, cx_orig, cx_dest = r
            info_transf = f" | Transf: [{cx_orig} ➔ {cx_dest}]" if (cx_orig and cx_dest) else ""
            linha = f"[{idx}] CFO: {cfo} | CC: {cc}{info_transf} | Busca: {busca} -> Hist: {hist}\n"
            self.lista_texto.insert("end", linha)

    def salvar_regra(self):
        cfo = self.entry_cfo.get().strip()
        cc = self.entry_ccusto.get().strip()
        hist = self.entry_hist.get().strip()
        busca = self.entry_busca.get().strip()
        cx_origem = self.entry_cx_origem.get().strip()
        cx_destino = self.entry_cx_destino.get().strip()

        if (cx_origem and not cx_destino) or (cx_destino and not cx_origem):
            messagebox.showwarning("Atenção", "Para regras de transferência, informe tanto o Caixa de Origem quanto o de Destino!")
            return

        if not cx_origem and not (cfo and cc):
            messagebox.showwarning("Atenção", "Preencha Cód. CFO e C. Custo (ou os Caixas de Transferência)!")
            return

        if not hist or not busca:
            messagebox.showwarning("Atenção", "Os campos Histórico Padrão e Texto de Busca são obrigatórios!")
            return

        caminho_atual = self.master.entry_bd.get().strip() if hasattr(self.master, "entry_bd") else None

        sucesso = inserir_regra(
            cfo if cfo else None, 
            cc if cc else None, 
            hist, 
            busca, 
            cx_origem if cx_origem else None, 
            cx_destino if cx_destino else None,
            caminho_atual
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
        caminho_atual = self.master.entry_bd.get().strip() if hasattr(self.master, "entry_bd") else None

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

        self.title("Sistema de Conciliação Bancária - Versão 1.0.1")
        self.geometry("750x730")
        self.resizable(False, False)

        # Armazena o log completo da última execução para o painel de debug
        self.log_acumulado = ""

        # Carrega as configurações salvas (ou padrões)
        self.config = carregar_config()

        self.label_titulo = ctk.CTkLabel(
            self, text="Conciliação Bancária TGA (Versão 1.0.1)", font=("Arial", 20, "bold")
        )
        self.label_titulo.pack(pady=8)

        self.btn_regras = ctk.CTkButton(
            self,
            text="⚙ Gerenciar Regras OFX",
            command=self.abrir_tela_regras,
            font=("Arial", 13, "bold"),
            fg_color="#6c757d",
            hover_color="#5a6268",
            height=30,
            width=200,
        )
        self.btn_regras.pack(pady=2)

        # --- FRAME DE CONFIGURAÇÃO DE CAMINHOS ---
        self.frame_paths = ctk.CTkFrame(self)
        self.frame_paths.pack(pady=8, padx=20, fill="x")

        # Arquivo OFX
        ctk.CTkLabel(
            self.frame_paths, text="Arquivo OFX:", font=("Arial", 11, "bold")
        ).grid(row=0, column=0, padx=5, pady=5, sticky="w")
        self.entry_ofx = ctk.CTkEntry(self.frame_paths, width=480)
        self.entry_ofx.insert(0, self.config["caminho_ofx"])
        self.entry_ofx.grid(row=0, column=1, padx=5, pady=5)
        btn_procurar_ofx = ctk.CTkButton(
            self.frame_paths,
            text="Procurar",
            width=80,
            command=self.procurar_ofx,
        )
        btn_procurar_ofx.grid(row=0, column=2, padx=5, pady=5)

        # Arquivo Banco de Dados (.fdb)
        ctk.CTkLabel(
            self.frame_paths, text="Banco Firebird:", font=("Arial", 11, "bold")
        ).grid(row=1, column=0, padx=5, pady=5, sticky="w")
        self.entry_bd = ctk.CTkEntry(self.frame_paths, width=480)
        self.entry_bd.insert(0, self.config["caminho_bd"])
        self.entry_bd.grid(row=1, column=1, padx=5, pady=5)
        btn_procurar_bd = ctk.CTkButton(
            self.frame_paths, text="Procurar", width=80, command=self.procurar_bd
        )
        btn_procurar_bd.grid(row=1, column=2, padx=5, pady=5)

        # --- FRAME DE SELEÇÃO DE BANCO ---
        self.frame_banco = ctk.CTkFrame(self)
        self.frame_banco.pack(pady=8, padx=20, fill="x")

        self.label_escolha = ctk.CTkLabel(
            self.frame_banco, text="Selecione o Banco:", font=("Arial", 14)
        )
        self.label_escolha.pack(side="left", padx=15, pady=12)

        self.banco_var = ctk.IntVar(value=748)

        self.radio_sicredi = ctk.CTkRadioButton(
            self.frame_banco,
            text="Sicredi (748)",
            variable=self.banco_var,
            value=748,
            font=("Arial", 13),
        )
        self.radio_sicredi.pack(side="left", padx=10)

        self.radio_sicoob = ctk.CTkRadioButton(
            self.frame_banco,
            text="Sicoob (756)",
            variable=self.banco_var,
            value=756,
            font=("Arial", 13),
        )
        self.radio_sicoob.pack(side="left", padx=10)

        self.btn_executar = ctk.CTkButton(
            self,
            text="Executar Conciliação",
            command=self.rodar_conciliacao,
            font=("Arial", 15, "bold"),
            fg_color="#28a745",
            hover_color="#218838",
            height=40,
        )
        self.btn_executar.pack(pady=10, padx=20, fill="x")

        # --- ÁREA DE EXIBIÇÃO AMIGÁVEL PARA O USUÁRIO COMUM ---
        self.frame_resultado = ctk.CTkFrame(self, fg_color="transparent")
        self.frame_resultado.pack(pady=5, padx=20, fill="both", expand=True)

        self.caixa_texto = ctk.CTkTextbox(
            self.frame_resultado, font=("Arial", 12), width=700, height=270, fg_color="#2b2b2b", text_color="#ffffff"
        )
        self.caixa_texto.pack(fill="both", expand=True)
        self.caixa_texto.insert(
            "0.0",
            "Sistema pronto. Verifique os caminhos acima e clique em 'Executar Conciliação'.\n",
        )

        # --- FRAME DE BOTÕES INFERIORES (Versão e Debug) ---
        self.frame_botoes_inf = ctk.CTkFrame(self, fg_color="transparent")
        self.frame_botoes_inf.pack(side="bottom", fill="x", padx=20, pady=5)

        self.btn_versao = ctk.CTkButton(
            self.frame_botoes_inf,
            text="ℹ Versão 1.0.1",
            command=self.abrir_janela_versao,
            font=("Arial", 11, "bold"),
            fg_color="#17a2b8",
            hover_color="#138496",
            width=120,
            height=25
        )
        self.btn_versao.pack(side="left", anchor="sw")

        self.btn_debug = ctk.CTkButton(
            self.frame_botoes_inf,
            text="🔧 Logs / Debug Técnico",
            command=self.abrir_janela_debug,
            font=("Arial", 10),
            fg_color="transparent",
            text_color="#888888",
            hover_color="#333333",
            width=150,
            height=25
        )
        self.btn_debug.pack(side="right", anchor="se")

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
        caminho_ofx = self.entry_ofx.get().strip()
        caminho_bd = self.entry_bd.get().strip()
        salvar_config(caminho_ofx, caminho_bd)

    def abrir_tela_regras(self):
        JanelaGerenciarRegras(self)

    def abrir_janela_debug(self):
        """Abre a janela secundária contendo todo o log técnico acumulado"""
        JanelaDebug(self, self.log_acumulado)

    def abrir_janela_versao(self):
        """Abre a janela com o histórico de versionamento"""
        JanelaVersao(self)

    def log(self, mensagem):
        """Acumula o log técnico para a janela de debug"""
        self.log_acumulado += mensagem + "\n"

    def rodar_conciliacao(self):
        self.salvar_alteracoes_config()
        self.log_acumulado = ""  # Limpa o log da execução anterior

        banco_esperado = self.banco_var.get()
        nome_banco = "Sicredi" if banco_esperado == 748 else "Sicoob"
        caminho_extrato = self.entry_ofx.get().strip()
        caminho_banco = self.entry_bd.get().strip()

        self.caixa_texto.delete("0.0", "end")
        self.log(f"Processando conciliação para o {nome_banco} (Banco: {banco_esperado})...\n")
        self.update()

        try:
            lista_ofx = ler_ofx(banco_esperado, caminho_extrato)
            if not lista_ofx:
                self.caixa_texto.insert("end", "[AVISO] Nenhum lançamento encontrado no OFX ou falha na leitura.")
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
            ) = comparar_listas(lista_ofx, lista_bd)

            total_conciliados = (
                len(cartoes_conc) + len(boletos_conc) + len(outros_conc)
            )
            total_nao_conciliados = (
                len(cartoes_nao_conc) + len(boletos_nao_conc) + len(outros_nao_conc)
            )

            self.log(f"-> Total de registros no OFX: {len(lista_ofx)}")
            self.log(f"-> Total de registros no BD: {len(lista_bd)}")
            self.log(f"-> Já conciliados (Total): {total_conciliados}")
            self.log(f"-> Não conciliados (antes das regras): {total_nao_conciliados}")

            if total_nao_conciliados > 0:
                self.log("\nAplicando regras automáticas aos itens não conciliados por bloco...")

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
                )

                pendentes_ofx_cartoes_para_baixa = [
                    x for x in cartoes_nao_conc if x["origem"] == "OFX"
                ]
                if pendentes_ofx_cartoes_para_baixa:
                    from service.conciliacao import processar_baixa_cartoes

                    data_ofx_base = (
                        lista_ofx[0]["data"] if lista_ofx else datetime.now().date()
                    )
                    processar_baixa_cartoes(
                        banco_esperado,
                        caminho_banco,
                        pendentes_ofx_cartoes_para_baixa,
                        data_ofx_base,
                    )

                    lista_bd = consultar_extrato(banco_esperado, caminho_extrato, caminho_banco)
                    (
                        cartoes_conc,
                        cartoes_nao_conc,
                        boletos_conc,
                        boletos_nao_conc,
                        outros_conc,
                        outros_nao_conc,
                    ) = comparar_listas(lista_ofx, lista_bd)

                sys.stdout = sys.__stdout__

            data_limite_ofx = None
            if lista_ofx:
                data_limite_ofx = lista_ofx[-1]["data"]

            total_sistema = saldo_sistema(
                banco_esperado, caminho_banco, data_limite_ofx
            )

            total_conciliados_final = (
                len(cartoes_conc) + len(boletos_conc) + len(outros_conc)
            )

            pendentes_ofx_cartoes = [
                x for x in cartoes_nao_conc if x["origem"] == "OFX"
            ]
            pendentes_ofx_boletos = [
                x for x in boletos_nao_conc if x["origem"] == "OFX"
            ]
            pendentes_ofx_outros = [x for x in outros_nao_conc if x["origem"] == "OFX"]

            total_pendentes_ofx = (
                len(pendentes_ofx_cartoes)
                + len(pendentes_ofx_boletos)
                + len(pendentes_ofx_outros)
            )

            self.log(f"\nResultado Final Calculado - Conciliados: {total_conciliados_final} | Pendentes: {total_pendentes_ofx}")

            val_saldo_ofx = saldo_banco if saldo_banco is not None else Decimal("0.00")
            val_saldo_sis = (
                total_sistema if total_sistema is not None else Decimal("0.00")
            )
            saldos_batem = abs(val_saldo_ofx - val_saldo_sis) < Decimal("0.01")

            # --- MONTANDO A TELA AMIGÁVEL PARA O USUÁRIO FINAL ---
            texto_tela = ""

            if total_pendentes_ofx == 0 and saldos_batem:
                texto_tela += "★" * 40 + "\n"
                texto_tela += "          BANCO CONCILIADO          \n"
                texto_tela += "★" * 40 + "\n\n"
                texto_tela += f"Todos os lançamentos do extrato foram conciliados com sucesso.\n\n"
            elif total_pendentes_ofx > 0 and saldos_batem:
                texto_tela += "⚡" * 20 + "\n"
                texto_tela += "    BANCO CONCILIADO POR SALDO    \n"
                texto_tela += "   (Com ressalva de lançamentos)    \n"
                texto_tela += "⚡" * 20 + "\n\n"
                texto_tela += "Os saldos batem, mas existem lançamentos pendentes/agrupados no sistema.\n\n"

                todas_pendencias_ofx = [
                    ("CARTÕES", pendentes_ofx_cartoes),
                    ("BOLETOS", pendentes_ofx_boletos),
                    ("OUTROS", pendentes_ofx_outros),
                ]

                for nome_bloco, lista_bloco in todas_pendencias_ofx:
                    if lista_bloco:
                        texto_tela += f"📌 GRUPO DE {nome_bloco}:\n"
                        if nome_bloco == "CARTÕES":
                            texto_tela += "➜ AÇÃO NECESSÁRIA / ACOMPANHAR: BAIXAR CARTÕES DE FORMA MANUAL\n"
                        elif nome_bloco == "BOLETOS":
                            texto_tela += "➜ AÇÃO NECESSÁRIA / ACOMPANHAR: VERIFICAR LIQUIDAÇÃO DE BOLETOS\n"
                        else:
                            texto_tela += "➜ AÇÃO NECESSÁRIA / ACOMPANHAR: TRATAR LANÇAMENTOS DIVERSOS\n"

                        texto_tela += "-" * 45 + "\n"
                        for item in lista_bloco:
                            reg = item["item"]
                            data_formatada = (
                                reg["data"].strftime("%d/%m/%Y")
                                if hasattr(reg["data"], "strftime")
                                else reg["data"]
                            )
                            texto_tela += f"📅 DATA: {data_formatada}   |   💰 VALOR: R$ {reg['valor']:,.2f}\n"
                            texto_tela += f"   Histórico: {reg['historico']}\n"
                            texto_tela += "-" * 45 + "\n"
                        texto_tela += "\n"
            else:
                texto_tela += "✖" * 40 + "\n"
                texto_tela += "        BANCO NÃO CONCILIADO        \n"
                texto_tela += "✖" * 40 + "\n\n"
                texto_tela += "MOTIVO: Os saldos do Banco e do Sistema não conferem.\n\n"

                # Cálculo em destaque da diferença de saldos para facilitar para o usuário
                diferenca_saldo = val_saldo_ofx - val_saldo_sis
                texto_tela += f"🚨 DIFERENÇA DE SALDO: R$ {diferenca_saldo:,.2f} 🚨\n\n"

                todas_pendencias_ofx = [
                    ("CARTÕES", pendentes_ofx_cartoes),
                    ("BOLETOS", pendentes_ofx_boletos),
                    ("OUTROS", pendentes_ofx_outros),
                ]

                for nome_bloco, lista_bloco in todas_pendencias_ofx:
                    if lista_bloco:
                        texto_tela += f"📌 GRUPO DE {nome_bloco}:\n"
                        texto_tela += "-" * 45 + "\n"
                        for item in lista_bloco:
                            reg = item["item"]
                            data_formatada = (
                                reg["data"].strftime("%d/%m/%Y")
                                if hasattr(reg["data"], "strftime")
                                else reg["data"]
                            )
                            texto_tela += f"📅 DATA: {data_formatada}   |   💰 VALOR: R$ {reg['valor']:,.2f}\n"
                            texto_tela += f"   Histórico: {reg['historico']}\n"
                            texto_tela += "-" * 45 + "\n"
                        texto_tela += "\n"

            # --- SALDOS EXIBIDOS OBRIGATORIAMENTE EM QUALQUER CENÁRIO ---
            texto_tela += "=" * 40 + "\n"
            texto_tela += f"📊 SALDO BANCO (OFX): R$ {val_saldo_ofx:,.2f}\n"
            texto_tela += f"📊 SALDO SISTEMA (FEXTRATO): R$ {val_saldo_sis:,.2f}\n"
            texto_tela += "=" * 40 + "\n"

            self.caixa_texto.insert("0.0", texto_tela)
            self.log("\nProcesso concluído com sucesso!")

        except Exception as e:
            sys.stdout = sys.__stdout__
            erro_msg = f"\n[ERRO CRÍTICO] Ocorreu um erro durante a execução: {e}"
            self.log(erro_msg)
            self.caixa_texto.insert("0.0", erro_msg)


if __name__ == "__main__":
    app = AppConciliacao()
    app.mainloop()