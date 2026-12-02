from datetime import datetime
from decimal import Decimal
import json
import os
import fdb
from .bd import obter_proximo_id


def obter_pasta_documentos_conciliacao():
    """Retorna e garante o caminho fixo na pasta Documentos do usuário: Documentos/ConciliacaoBancaria/controle_cartoes"""
    home_dir = os.path.expanduser("~")
    documentos_path = os.path.join(home_dir, "Documents")
    if not os.path.exists(documentos_path):
        documentos_path = os.path.join(home_dir, "Documentos")  # fallback para pt-br

    pasta_base = os.path.join(documentos_path, "ConciliacaoBancaria")
    pasta_cartoes = os.path.join(pasta_base, "controle_cartoes")

    if not os.path.exists(pasta_cartoes):
        os.makedirs(pasta_cartoes, exist_ok=True)

    return pasta_cartoes


PASTA_CONTROLE_JSON = obter_pasta_documentos_conciliacao()
PASTA_BASE_CONCILIACAO = os.path.dirname(PASTA_CONTROLE_JSON)
ARQUIVO_CONCILIACOES_JSON = os.path.join(
    PASTA_BASE_CONCILIACAO, "conciliacoes_manuais.json"
)


def garantir_pasta_json():
    if not os.path.exists(PASTA_CONTROLE_JSON):
        os.makedirs(PASTA_CONTROLE_JSON, exist_ok=True)
    if not os.path.exists(PASTA_BASE_CONCILIACAO):
        os.makedirs(PASTA_BASE_CONCILIACAO, exist_ok=True)


def normalizar_data_str(dt):
    if hasattr(dt, "strftime"):
        return dt.strftime("%Y-%m-%d")
    return str(dt)[:10]


def formatar_valor_chave(valor):
    return f"{Decimal(str(valor)):.2f}"


def chave_item(origem, item):
    """Identidade do lançamento baseada estritamente em origem + data + valor + histórico."""
    dt_str = normalizar_data_str(item.get("data"))
    val_str = formatar_valor_chave(item.get("valor", 0))
    hist_str = str(item.get("historico", "")).strip().upper()
    return f"{origem}|{dt_str}|{val_str}|{hist_str}"


def eh_liquidacao_cobranca_bd(item_bd):
    hist_bd = str(item_bd.get("historico", "")).upper()
    return (
        "LIQUIDAÇÃO DE COBRANÇA" in hist_bd
        or "LIQUIDACAO DE COBRANCA" in hist_bd
    )


def carregar_estado_conciliacao():
    """Carrega grupos manuais persistidos e vínculos automáticos desfeitos."""
    garantir_pasta_json()
    padrao = {"grupos_manuais": [], "desfeitos_auto": []}
    if not os.path.exists(ARQUIVO_CONCILIACOES_JSON):
        return padrao
    try:
        with open(ARQUIVO_CONCILIACOES_JSON, "r", encoding="utf-8") as f:
            dados = json.load(f)
        if not isinstance(dados, dict):
            return padrao
        return {
            "grupos_manuais": list(dados.get("grupos_manuais", [])),
            "desfeitos_auto": list(dados.get("desfeitos_auto", [])),
        }
    except Exception as e:
        print(f"[ERRO JSON] Falha ao carregar estado de conciliação: {e}")
        return padrao


def salvar_estado_conciliacao(grupos_manuais, desfeitos_auto):
    """Persiste grupos manuais e desfazimentos de vínculos automáticos em JSON."""
    garantir_pasta_json()
    payload = {
        "grupos_manuais": grupos_manuais,
        "desfeitos_auto": desfeitos_auto,
    }
    try:
        with open(ARQUIVO_CONCILIACOES_JSON, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=4)
        return True
    except Exception as e:
        print(f"[ERRO JSON] Falha ao salvar conciliação: {e}")
        return False


def carregar_json_conciliado(data_str, tipo):
    """Passo 3: Verifica se já existe JSON registrando a conciliação desse grupo/data."""
    garantir_pasta_json()
    caminho_arquivo = os.path.join(PASTA_CONTROLE_JSON, f"cartoes_{tipo}_{data_str}.json")
    if os.path.exists(caminho_arquivo):
        try:
            with open(caminho_arquivo, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None
    return None


def salvar_json_conciliado(data_str, tipo, dados):
    """Passo 5: Salva o grupo conciliado em arquivo JSON após sucesso no BD."""
    garantir_pasta_json()
    caminho_arquivo = os.path.join(PASTA_CONTROLE_JSON, f"cartoes_{tipo}_{data_str}.json")
    try:
        with open(caminho_arquivo, "w", encoding="utf-8") as f:
            json.dump(dados, f, ensure_ascii=False, indent=4)
    except Exception as e:
        print(f"[ERRO JSON] Falha ao salvar controle para {tipo} em {data_str}: {e}")


def comparar_listas(extrato_ofx, extrato_bd):
    bd_pendentes = list(extrato_bd)

    cartoes_conciliado = []
    cartoes_nao_conciliado = []
    boletos_conciliado = []
    boletos_nao_conciliado = []
    outros_conciliado = []
    outros_nao_conciliado = []

    # 1. Classificar cada item do OFX no seu respectivo bloco
    # ROTINA DE CARTÕES TEMPORARIAMENTE INATIVA: itens de cartão vão para 'outros'
    for item_ofx in extrato_ofx:
        hist = str(item_ofx["historico"]).upper()

        tem_natureza = any(
            k in hist
            for k in [
                "DEBITO",
                "DÉBITO",
                "CREDITO",
                "CRÉDITO",
                "ANTECIPACAO",
                "ANTECIPAÇÃO",
                "ANTEC",
            ]
        )
        tem_bandeira = any(
            k in hist
            for k in ["VISA", "MASTER", "AMEX", "CIELO", "ELO", "HIPER", "CARTAO", "CARTÃO"]
        )
        eh_convenio_ou_tarifa = (
            "CONVENIOS" in hist or "CONVÊNIO" in hist or "TARIFA" in hist
        )

        if tem_natureza and tem_bandeira and not eh_convenio_ou_tarifa:
            item_ofx["bloco"] = "outros"
        elif "CRÉD.LIQUIDAÇÃO COBRANÇA" in hist or "CRED.LIQUIDACAO COBRANCA" in hist:
            item_ofx["bloco"] = "boletos"
        else:
            item_ofx["bloco"] = "outros"

    # 2. Cruzamento 1 para 1 normal (Boletos e Outros)
    ofx_pendentes = list(extrato_ofx)

    for item_ofx in ofx_pendentes:
        encontrado = False
        for item_bd in bd_pendentes:
            if item_ofx["data"] == item_bd["data"] and item_ofx["valor"] == item_bd["valor"]:
                par = {"ofx": item_ofx, "bd": item_bd}
                if item_ofx["bloco"] == "boletos":
                    boletos_conciliado.append(par)
                else:
                    outros_conciliado.append(par)

                bd_pendentes.remove(item_bd)
                encontrado = True
                break

        if not encontrado:
            nao_conc_item = {"origem": "OFX", "item": item_ofx}
            if item_ofx["bloco"] == "boletos":
                boletos_nao_conciliado.append(nao_conc_item)
            else:
                outros_nao_conciliado.append(nao_conc_item)

    # 3. VALIDAÇÃO EM LOTE PARA BOLETOS (API x ERP)
    boletos_ofx_pendentes = [x for x in boletos_nao_conciliado if x["origem"] == "OFX"]

    if boletos_ofx_pendentes:
        total_ofx_boletos = sum(
            Decimal(str(item["item"]["valor"])) for item in boletos_ofx_pendentes
        )

        liquidacoes_bd = [
            item_bd for item_bd in list(bd_pendentes) if eh_liquidacao_cobranca_bd(item_bd)
        ]

        if liquidacoes_bd:
            total_bd_liquidacao = sum(
                Decimal(str(b["valor"])) for b in liquidacoes_bd
            )

            if abs(total_ofx_boletos - total_bd_liquidacao) < Decimal("0.01"):
                itens_ofx_lote = [item_ofx_p["item"] for item_ofx_p in boletos_ofx_pendentes]
                for item_ofx_p in boletos_ofx_pendentes:
                    boletos_nao_conciliado.remove(item_ofx_p)

                for l_bd in liquidacoes_bd:
                    if l_bd in bd_pendentes:
                        bd_pendentes.remove(l_bd)

                boletos_conciliado.append(
                    {
                        "tipo_resumo": "BOLETOS_API_ERP",
                        "ofx_itens": itens_ofx_lote,
                        "bd_itens": list(liquidacoes_bd),
                        "ofx": itens_ofx_lote[0],
                        "bd": liquidacoes_bd[0],
                    }
                )

    # Tudo o que sobrou no BD vai para "outros" não conciliados
    for item_bd in bd_pendentes:
        outros_nao_conciliado.append({"origem": "BD", "item": item_bd})

    return (
        cartoes_conciliado,
        cartoes_nao_conciliado,
        boletos_conciliado,
        boletos_nao_conciliado,
        outros_conciliado,
        outros_nao_conciliado,
    )


def montar_visao_grade(
    lista_ofx,
    lista_bd,
    boletos_conc,
    outros_conc,
    boletos_nao_conc,
    outros_nao_conc,
    estado_salvo,
):
    """Constrói os grupos conciliados (em ordem de índice) e os itens pendentes (na ordem OFX / BD)."""
    desfeitos_auto = list(estado_salvo.get("desfeitos_auto", []))
    grupos_manuais = list(estado_salvo.get("grupos_manuais", []))

    disponiveis_ofx = {}
    for idx, item in enumerate(lista_ofx):
        k = chave_item("OFX", item)
        disponiveis_ofx.setdefault(k, []).append(
            {"idx_orig": idx, "origem": "OFX", "item": item}
        )

    disponiveis_bd = {}
    for idx, item in enumerate(lista_bd):
        k = chave_item("BD", item)
        disponiveis_bd.setdefault(k, []).append(
            {"idx_orig": idx, "origem": "BD", "item": item}
        )

    def consumir_item(mapa, k):
        fila = mapa.get(k)
        if fila:
            return fila.pop(0)
        return None

    def tem_itens_disponiveis(mapa, chaves_lista):
        copia = {k: list(v) for k, v in mapa.items()}
        for k in chaves_lista:
            fila = copia.get(k)
            if not fila:
                return False
            fila.pop(0)
        return True

    grupos_conciliados = []

    # 1. Processa grupos automáticos (incluindo resumo BOLETOS_API_ERP)
    for par in list(boletos_conc) + list(outros_conc):
        if par.get("tipo_resumo") == "BOLETOS_API_ERP":
            ofx_lista_orig = par.get("ofx_itens", [])
            bd_lista_orig = par.get("bd_itens", [])
            ofx_chaves = [chave_item("OFX", it) for it in ofx_lista_orig]
            bd_chaves = [chave_item("BD", it) for it in bd_lista_orig]

            foi_desfeito = any(
                d.get("tipo_resumo") == "BOLETOS_API_ERP"
                and d.get("ofx_chaves") == ofx_chaves
                and d.get("bd_chaves") == bd_chaves
                for d in desfeitos_auto
            )
            if foi_desfeito:
                continue

            if tem_itens_disponiveis(disponiveis_ofx, ofx_chaves) and tem_itens_disponiveis(
                disponiveis_bd, bd_chaves
            ):
                consumidos_ofx = [consumir_item(disponiveis_ofx, k)["item"] for k in ofx_chaves]
                consumidos_bd = [consumir_item(disponiveis_bd, k)["item"] for k in bd_chaves]
                total_lote = sum(
                    Decimal(str(it.get("valor", 0))) for it in consumidos_ofx
                )
                data_ref = normalizar_data_str(consumidos_ofx[0].get("data"))

                grupos_conciliados.append(
                    {
                        "origem_grupo": "AUTO",
                        "tipo_resumo": "BOLETOS_API_ERP",
                        "id_grupo": f"boletos_lote|{data_ref}|{formatar_valor_chave(total_lote)}",
                        "data_ref": data_ref,
                        "ofx_itens": [
                            {
                                "data": consumidos_ofx[0].get("data"),
                                "valor": total_lote,
                                "historico": f"BOLETOS RECEBIDOS API ({len(consumidos_ofx)} item(ns))",
                            }
                        ],
                        "bd_itens": [
                            {
                                "data": consumidos_bd[0].get("data"),
                                "valor": total_lote,
                                "historico": f"BOLETOS RECEBIDOS ERP ({len(consumidos_bd)} item(ns))",
                            }
                        ],
                        "ofx_itens_originais": consumidos_ofx,
                        "bd_itens_originais": consumidos_bd,
                        "ofx_chaves": ofx_chaves,
                        "bd_chaves": bd_chaves,
                    }
                )
            continue

        ofx_item = par.get("ofx")
        bd_item = par.get("bd")
        if not isinstance(ofx_item, dict) or not isinstance(bd_item, dict):
            continue

        k_ofx = chave_item("OFX", ofx_item)
        k_bd = chave_item("BD", bd_item)

        foi_desfeito = any(
            d.get("ofx_chave") == k_ofx and d.get("bd_chave") == k_bd
            for d in desfeitos_auto
        )
        if foi_desfeito:
            continue

        reg_ofx = consumir_item(disponiveis_ofx, k_ofx)
        reg_bd = consumir_item(disponiveis_bd, k_bd)
        if reg_ofx and reg_bd:
            grupos_conciliados.append(
                {
                    "origem_grupo": "AUTO",
                    "id_grupo": f"auto|{k_ofx}=>{k_bd}",
                    "data_ref": normalizar_data_str(ofx_item.get("data")),
                    "ofx_itens": [reg_ofx["item"]],
                    "bd_itens": [reg_bd["item"]],
                    "ofx_chaves": [k_ofx],
                    "bd_chaves": [k_bd],
                }
            )

    # 2. Processa grupos manuais persistidos que casam com itens do período atual
    grupos_manuais_ativos = []
    for g in grupos_manuais:
        ofx_chaves = list(g.get("ofx_chaves", []))
        bd_chaves = list(g.get("bd_chaves", []))

        if tem_itens_disponiveis(disponiveis_ofx, ofx_chaves) and tem_itens_disponiveis(
            disponiveis_bd, bd_chaves
        ):
            itens_ofx_encontrados = [
                consumir_item(disponiveis_ofx, k)["item"] for k in ofx_chaves
            ]
            itens_bd_encontrados = [
                consumir_item(disponiveis_bd, k)["item"] for k in bd_chaves
            ]

            grupos_manuais_ativos.append(g)
            data_ref = g.get("data_ref") or normalizar_data_str(
                itens_ofx_encontrados[0].get("data")
            )
            grupos_conciliados.append(
                {
                    "origem_grupo": "MANUAL",
                    "id_grupo": g.get("id_grupo"),
                    "data_ref": data_ref,
                    "ofx_itens": itens_ofx_encontrados,
                    "bd_itens": itens_bd_encontrados,
                    "ofx_chaves": ofx_chaves,
                    "bd_chaves": bd_chaves,
                }
            )

    grupos_conciliados.sort(key=lambda x: x.get("data_ref", ""))
    for i, grp in enumerate(grupos_conciliados, start=1):
        grp["indice"] = i

    # 3. Coleta itens que sobraram na ordem original do OFX e do BD
    restantes_ofx = []
    for fila in disponiveis_ofx.values():
        restantes_ofx.extend(fila)
    restantes_ofx.sort(key=lambda x: x["idx_orig"])

    restantes_bd = []
    for fila in disponiveis_bd.values():
        restantes_bd.extend(fila)
    restantes_bd.sort(key=lambda x: x["idx_orig"])

    pendentes_ofx = [x["item"] for x in restantes_ofx]
    pendentes_bd = [x["item"] for x in restantes_bd]

    return grupos_conciliados, pendentes_ofx, pendentes_bd, grupos_manuais_ativos


def inserir_transferencia_fextrato(
    cursor, codcaixa_origem, codcaixa_destino, valor, data_item, historico, cod_empresa=1
):
    valor_dec = Decimal(str(valor))
    valor_negativo = -abs(valor_dec)
    valor_positivo = abs(valor_dec)
    agora = datetime.now()

    id_origem = obter_proximo_id(cursor, "FEXTRATO", "IDEXTRATO", cod_empresa)
    id_destino = obter_proximo_id(cursor, "FEXTRATO", "IDEXTRATO", cod_empresa)

    sql_fextrato = """
        INSERT INTO FEXTRATO (
            IDEXTRATO, CODEMPRESA, CODFILIAL, CODCAIXA, TIPO, VALOR, IDLAN, 
            COMPENSADO, HISTORICO, DATACOMPENSACAO, DATA, DATADIGITACAO, 
            DATAVENCIMENTO, CONCILIADO, INTEGRADONFE, CODCAIXATRANSF, IDEXTTRANSF
        ) VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, 'T', 'F', ?, ?)
    """

    cursor.execute(
        sql_fextrato,
        (
            id_origem,
            cod_empresa,
            1,
            str(codcaixa_origem),
            "S",
            valor_negativo,
            "T",
            historico,
            data_item,
            data_item,
            agora,
            data_item,
            str(codcaixa_destino),
            id_destino,
        ),
    )

    cursor.execute(
        sql_fextrato,
        (
            id_destino,
            cod_empresa,
            1,
            str(codcaixa_destino),
            "D",
            valor_positivo,
            "T",
            historico,
            data_item,
            data_item,
            agora,
            data_item,
            str(codcaixa_origem),
            id_origem,
        ),
    )


def inserir_itens(
    banco_esperado,
    caminho_bd,
    cartoes_nao_conc,
    boletos_nao_conc,
    outros_nao_conc,
    cartoes_conc,
    boletos_conc,
    outros_conc,
):
    conexao = fdb.connect(
        dsn=caminho_bd,
        user="SYSDBA",
        password="masterkey",
        charset="ISO8859_1",
    )
    cursor = conexao.cursor()

    try:
        cursor.execute(
            "SELECT CODCFO, CCUSTO, HISTORICO, HISTORICO_BUSCA, CODCAIXA_ORIGEM, CODCAIXA_DESTINO FROM TREGRAOFX"
        )
        regras = cursor.fetchall()

        todas_listas_nao_conc = [
            (cartoes_nao_conc, cartoes_conc, "cartoes"),
            (boletos_nao_conc, boletos_conc, "boletos"),
            (outros_nao_conc, outros_conc, "outros"),
        ]

        for lista_nao_conc, lista_conc, nome_bloco in todas_listas_nao_conc:
            itens_para_processar = list(lista_nao_conc)

            for item_nao_conc in itens_para_processar:
                if item_nao_conc["origem"] != "OFX":
                    continue

                dados_item = item_nao_conc["item"]
                historico_item = str(dados_item["historico"]).upper()

                regra_encontrada = None
                for regra in regras:
                    c_cfo, c_custo, hist_regra, hist_busca, cx_origem, cx_destino = regra
                    if hist_busca and hist_busca.upper() in historico_item:
                        regra_encontrada = {
                            "CODCFO": c_cfo,
                            "CCUSTO": c_custo,
                            "HISTORICO": hist_regra,
                            "CODCAIXA_ORIGEM": cx_origem,
                            "CODCAIXA_DESTINO": cx_destino,
                        }
                        break

                if regra_encontrada:
                    valor_item = dados_item["valor"]
                    data_item = dados_item["data"]
                    historico_final = (
                        regra_encontrada["HISTORICO"] or dados_item["historico"]
                    )

                    if regra_encontrada.get("CODCAIXA_ORIGEM") and regra_encontrada.get(
                        "CODCAIXA_DESTINO"
                    ):
                        inserir_transferencia_fextrato(
                            cursor,
                            regra_encontrada["CODCAIXA_ORIGEM"],
                            regra_encontrada["CODCAIXA_DESTINO"],
                            valor_item,
                            data_item,
                            historico_final,
                        )
                        conexao.commit()

                        lista_nao_conc.remove(item_nao_conc)
                        lista_conc.append(
                            {
                                "ofx": dados_item,
                                "bd": {
                                    "data": data_item,
                                    "valor": valor_item,
                                    "historico": historico_final,
                                },
                            }
                        )
                    else:
                        novo_idlan = obter_proximo_id(cursor, "FLAN", "IDLAN", 1)
                        novo_idextrato = obter_proximo_id(cursor, "FEXTRATO", "IDEXTRATO", 1)

                        pagrec = "P" if valor_item < 0 else "R"
                        codcaixa = "02" if str(banco_esperado) == "748" else "07"
                        valor_abs = abs(Decimal(str(valor_item)))
                        agora = datetime.now()

                        sql_flan = """
                            INSERT INTO FLAN (
                                IDLAN, CODEMPRESA, CODFILIAL, CODCFO, CODTDO, NUMERODOCUMENTO, 
                                PARCELA, PAGREC, CCUSTO, DATAVENCIMENTO, DATAEMISSAO, 
                                DATABAIXA, DATAPREVBAIXA, HISTORICO, CODMOEVALORORIGINAL, 
                                CODCAIXA, VALORORIGINAL, VALORBAIXADO, STATUSLAN, 
                                DATADIGITACAO, NPARCELA, CODFORMA, HISTORICOBAIXA, DATADIGITACAOBAIXA
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """
                        cursor.execute(
                            sql_flan,
                            (
                                novo_idlan,
                                1,
                                1,
                                regra_encontrada["CODCFO"],
                                "DP",
                                "AUTOS",
                                1,
                                pagrec,
                                regra_encontrada["CCUSTO"],
                                data_item,
                                data_item,
                                data_item,
                                data_item,
                                historico_final,
                                "R$",
                                codcaixa,
                                valor_abs,
                                valor_abs,
                                "B",
                                agora,
                                1,
                                "01",
                                historico_final,
                                agora,
                            ),
                        )

                        sql_fextrato = """
                            INSERT INTO FEXTRATO (
                                IDEXTRATO, CODEMPRESA, CODFILIAL, CODCAIXA, VALOR, IDLAN, 
                                COMPENSADO, HISTORICO, NUMERODOCUMENTO, DATACOMPENSACAO, 
                                DATA, DATADIGITACAO, CCUSTO, CODFORMA, DATAVENCIMENTO, 
                                CODCFO, CONCILIADO, INTEGRADONFE
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """
                        cursor.execute(
                            sql_fextrato,
                            (
                                novo_idextrato,
                                1,
                                1,
                                codcaixa,
                                valor_item,
                                novo_idlan,
                                "T",
                                historico_final,
                                "AUTOS",
                                data_item,
                                data_item,
                                agora,
                                regra_encontrada["CCUSTO"],
                                "01",
                                data_item,
                                regra_encontrada["CODCFO"],
                                "F",
                                "F",
                            ),
                        )

                        conexao.commit()

                        lista_nao_conc.remove(item_nao_conc)
                        lista_conc.append(
                            {
                                "ofx": dados_item,
                                "bd": {
                                    "data": data_item,
                                    "valor": valor_item,
                                    "historico": historico_final,
                                },
                            }
                        )

    except Exception as e:
        conexao.rollback()
        print(f"[ERRO] Falha ao processar regras nos blocos: {e}")
    finally:
        cursor.close()
        conexao.close()


def processar_baixa_cartoes(banco_esperado, caminho_bd, cartoes_ofx_pendentes, data_ofx):
    """Rotina mantida no módulo para reativação futura quando o layout de cartões do OFX for ajustado."""
    pass