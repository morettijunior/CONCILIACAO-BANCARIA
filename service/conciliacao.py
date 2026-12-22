from datetime import datetime
from decimal import Decimal
import json
import os
import fdb
from .bd import obter_proximo_id


def obter_pasta_documentos_conciliacao():
    """Retorna e garante o caminho base na pasta Documentos do usuário: Documentos/ConciliacaoBancaria"""
    home_dir = os.path.expanduser("~")
    documentos_path = os.path.join(home_dir, "Documents")
    if not os.path.exists(documentos_path):
        documentos_path = os.path.join(home_dir, "Documentos")

    pasta_base = os.path.join(documentos_path, "ConciliacaoBancaria")
    if not os.path.exists(pasta_base):
        os.makedirs(pasta_base, exist_ok=True)
    return pasta_base


PASTA_BASE_JSON = obter_pasta_documentos_conciliacao()
ARQUIVO_ESTADO_JSON = os.path.join(PASTA_BASE_JSON, "conciliacoes_manuais.json")
ARQUIVO_CONFIG_CARTOES_JSON = os.path.join(PASTA_BASE_JSON, "config_cartoes.json")

TAXAS_CARTOES_PADRAO = {
    "debito": "1.00",
    "credito_vista": "3.00",
    "credito_parcelado": "15.00",
}


def carregar_config_cartoes():
    """Carrega os limites percentuais dos 3 grupos e os meses em que R$ 108,01 já foi cobrado."""
    dados = {
        "taxas_percentuais": dict(TAXAS_CARTOES_PADRAO),
        "meses_taxa_maquininha_aplicada": [],
    }
    if os.path.exists(ARQUIVO_CONFIG_CARTOES_JSON):
        try:
            with open(ARQUIVO_CONFIG_CARTOES_JSON, "r", encoding="utf-8") as f:
                lido = json.load(f)
                if isinstance(lido, dict):
                    taxas = lido.get("taxas_percentuais", {})
                    for k in TAXAS_CARTOES_PADRAO:
                        if k in taxas and taxas[k] is not None:
                            dados["taxas_percentuais"][k] = str(taxas[k])
                    meses = lido.get("meses_taxa_maquininha_aplicada", [])
                    if isinstance(meses, list):
                        dados["meses_taxa_maquininha_aplicada"] = [str(m) for m in meses]
        except Exception as e:
            print(f"[ERRO JSON] Falha ao carregar config_cartoes.json: {e}")
    return dados


def salvar_config_cartoes(taxas_percentuais, meses_taxa_aplicada=None):
    """Salva os limites percentuais dos cartões e o controle mensal da tarifa fixa em JSON."""
    atual = carregar_config_cartoes()
    if meses_taxa_aplicada is None:
        meses_taxa_aplicada = atual.get("meses_taxa_maquininha_aplicada", [])

    taxas_normalizadas = {}
    for k, padrao in TAXAS_CARTOES_PADRAO.items():
        val_dec = Decimal(str(taxas_percentuais.get(k, padrao)).replace(",", "."))
        taxas_normalizadas[k] = f"{val_dec:.2f}"

    payload = {
        "atualizado_em": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "taxas_percentuais": taxas_normalizadas,
        "meses_taxa_maquininha_aplicada": sorted(set(str(m) for m in meses_taxa_aplicada)),
    }
    try:
        if not os.path.exists(PASTA_BASE_JSON):
            os.makedirs(PASTA_BASE_JSON, exist_ok=True)
        with open(ARQUIVO_CONFIG_CARTOES_JSON, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=4)
        return True
    except Exception as e:
        print(f"[ERRO JSON] Falha ao salvar config_cartoes.json: {e}")
        return False


def obter_limites_taxas_decimais():
    """Retorna os limites em fração decimal (ex.: 1.00% -> Decimal('0.01'))."""
    cfg = carregar_config_cartoes()
    taxas = cfg["taxas_percentuais"]
    return {
        "DEBITO_VISTA": Decimal(str(taxas["debito"])) / Decimal("100"),
        "CREDITO_VISTA": Decimal(str(taxas["credito_vista"])) / Decimal("100"),
        "CREDITO_ANTECIPACAO": Decimal(str(taxas["credito_parcelado"])) / Decimal("100"),
    }


def carregar_estado_conciliacao():
    if os.path.exists(ARQUIVO_ESTADO_JSON):
        try:
            with open(ARQUIVO_ESTADO_JSON, "r", encoding="utf-8") as f:
                dados = json.load(f)
                if isinstance(dados, dict):
                    return {
                        "grupos_manuais": list(dados.get("grupos_manuais", [])),
                        "desfeitos_auto": list(dados.get("desfeitos_auto", [])),
                    }
        except Exception as e:
            print(f"[ERRO JSON] Falha ao carregar estado de conciliação: {e}")
    return {"grupos_manuais": [], "desfeitos_auto": []}


def salvar_estado_conciliacao(grupos_manuais, desfeitos_auto):
    try:
        if not os.path.exists(PASTA_BASE_JSON):
            os.makedirs(PASTA_BASE_JSON, exist_ok=True)
        payload = {
            "atualizado_em": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "grupos_manuais": list(grupos_manuais),
            "desfeitos_auto": list(desfeitos_auto),
        }
        with open(ARQUIVO_ESTADO_JSON, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=4)
        return True
    except Exception as e:
        print(f"[ERRO JSON] Falha ao salvar conciliacoes_manuais.json: {e}")
        return False


def normalizar_data_str(dt):
    if hasattr(dt, "strftime"):
        return dt.strftime("%Y-%m-%d")
    return str(dt)[:10]


def _normalizar_historico(texto):
    mapa = str.maketrans(
        "ÁÀÂÃÄÉÈÊËÍÌÎÏÓÒÔÕÖÚÙÛÜÇ",
        "AAAAAEEEEIIIIOOOOOUUUUC",
    )
    return " ".join(str(texto or "").upper().translate(mapa).split())


# Mapeamento isolado por banco para facilitar futura troca/expansão de adquirente/banco
MAPA_HISTORICOS_CARTOES = {
    748: {
        "CREDITO_VISTA": {
            "codformas": ("05", "17"),
            "historicos": (
                "SICREDI CREDITO MASTER",
                "SICREDI CREDITO VISA",
                "SICREDI CREDITO ELO",
            ),
        },
        "DEBITO_VISTA": {
            "codformas": ("04", "18"),
            "historicos": (
                "SICREDI DEBITO VISA",
                "SICREDI DEBITO MASTER",
                "SICREDI DEBITO ELO",
            ),
        },
        "CREDITO_ANTECIPACAO": {
            "codformas": ("06", "05", "17"),
            "historicos": (
                "SICREDI ANTECIPACAO VISA",
                "SICREDI ANTECIPACAO MASTER",
                "SICREDI ANTECIPACAO ELO",
                "SICREDI ANTEC VISA",
                "SICREDI ANTEC MASTER",
                "SICREDI ANTEC ELO",
            ),
        },
    }
}


def identificar_grupo_cartao_ofx(historico, banco_esperado=748):
    """Identifica modalidade, limite de taxa configurado e nome do grupo de cartão no OFX."""
    hist_norm = _normalizar_historico(historico)
    mapa_banco = MAPA_HISTORICOS_CARTOES.get(int(banco_esperado), MAPA_HISTORICOS_CARTOES[748])
    limites = obter_limites_taxas_decimais()

    for modalidade, cfg in mapa_banco.items():
        for h_alvo in cfg["historicos"]:
            if h_alvo in hist_norm:
                return {
                    "modalidade": modalidade,
                    "grupo": h_alvo,
                    "limite_taxa": limites[modalidade],
                    "codformas": cfg["codformas"],
                }

    tem_natureza = any(
        k in hist_norm for k in ("DEBITO", "CREDITO", "ANTECIPACAO", "ANTEC")
    )
    tem_bandeira = any(
        k in hist_norm for k in ("VISA", "MASTER", "AMEX", "CIELO", "ELO", "HIPER", "CARTAO")
    )
    eh_convenio_ou_tarifa = any(
        k in hist_norm for k in ("CONVENIOS", "CONVENIO", "TARIFA")
    )

    if tem_natureza and tem_bandeira and not eh_convenio_ou_tarifa:
        if "DEBITO" in hist_norm:
            return {
                "modalidade": "DEBITO_VISTA",
                "grupo": hist_norm,
                "limite_taxa": limites["DEBITO_VISTA"],
                "codformas": ("04", "18"),
            }
        if "ANTECIPACAO" in hist_norm or "ANTEC" in hist_norm:
            return {
                "modalidade": "CREDITO_ANTECIPACAO",
                "grupo": hist_norm,
                "limite_taxa": limites["CREDITO_ANTECIPACAO"],
                "codformas": ("06", "05", "17"),
            }
        return {
            "modalidade": "CREDITO_VISTA",
            "grupo": hist_norm,
            "limite_taxa": limites["CREDITO_VISTA"],
            "codformas": ("05", "17"),
        }

    return None


def _converter_data_sql(dt_ref):
    if hasattr(dt_ref, "date"):
        return dt_ref.date()
    if hasattr(dt_ref, "year"):
        return dt_ref
    return datetime.strptime(str(dt_ref)[:10], "%Y-%m-%d").date()


def chave_item(origem, item):
    dt = normalizar_data_str(item.get("data"))
    val = f"{Decimal(str(item.get('valor', 0))):.2f}"
    hist = " ".join(str(item.get("historico", "")).strip().upper().split())
    return f"{origem}|{dt}|{val}|{hist}"


def _eh_boleto_bd(item):
    hist = _normalizar_historico(item.get("historico", ""))
    return "LIQUIDACAO DE COBRANCA" in hist


def comparar_listas(
    extrato_ofx, extrato_bd, banco_esperado=748, cartoes_baixados_info=None
):
    bd_pendentes = list(extrato_bd)
    cartoes_baixados_info = list(cartoes_baixados_info or [])

    cartoes_conciliado = []
    cartoes_nao_conciliado = []
    boletos_conciliado = []
    boletos_nao_conciliado = []
    outros_conciliado = []
    outros_nao_conciliado = []

    for item_ofx in extrato_ofx:
        info_cartao = identificar_grupo_cartao_ofx(
            item_ofx.get("historico"), banco_esperado=banco_esperado
        )
        hist = str(item_ofx["historico"]).upper()

        if info_cartao:
            item_ofx["bloco"] = "cartoes"
            item_ofx["info_cartao"] = info_cartao
        elif "CRÉD.LIQUIDAÇÃO COBRANÇA" in hist or "CRED.LIQUIDACAO COBRANCA" in hist:
            item_ofx["bloco"] = "boletos"
        else:
            item_ofx["bloco"] = "outros"

    # Vincula lançamentos de cartão já baixados (1 OFX -> N BD: entrada agrupada + tarifa)
    for info in cartoes_baixados_info:
        ofx_alvo = info.get("ofx")
        bd_alvo_lista = list(info.get("bd_itens", []))
        if not ofx_alvo or not bd_alvo_lista:
            continue

        k_ofx_alvo = chave_item("OFX", ofx_alvo)
        ofx_casado = None
        for cand_ofx in list(extrato_ofx):
            if cand_ofx.get("_consumido_cartao"):
                continue
            if chave_item("OFX", cand_ofx) == k_ofx_alvo:
                cand_ofx["_consumido_cartao"] = True
                ofx_casado = cand_ofx
                break

        bd_casados = []
        for b_alvo in bd_alvo_lista:
            k_b_alvo = chave_item("BD", b_alvo)
            for cand_bd in list(bd_pendentes):
                if chave_item("BD", cand_bd) == k_b_alvo:
                    bd_casados.append(cand_bd)
                    bd_pendentes.remove(cand_bd)
                    break

        if ofx_casado and bd_casados:
            cartoes_conciliado.append(
                {
                    "ofx": ofx_casado,
                    "bd_itens": bd_casados,
                    "bd": bd_casados[0],
                }
            )

    # Caso os lançamentos de cartão já existam no BD (ex.: rodada seguinte ou baixa prévia),
    # pareia pela data e pela soma dos lançamentos do BD com o líquido do OFX
    for item_ofx in list(extrato_ofx):
        if item_ofx.get("_consumido_cartao") or item_ofx.get("bloco") != "cartoes":
            continue

        val_ofx = Decimal(str(item_ofx.get("valor", 0)))
        dt_ofx = normalizar_data_str(item_ofx.get("data"))

        candidatos_mesma_data = [
            b for b in bd_pendentes if normalizar_data_str(b.get("data")) == dt_ofx
        ]

        par_bd_encontrado = None
        for i in range(len(candidatos_mesma_data)):
            for j in range(i + 1, len(candidatos_mesma_data)):
                b1 = candidatos_mesma_data[i]
                b2 = candidatos_mesma_data[j]
                soma_2 = Decimal(str(b1.get("valor", 0))) + Decimal(str(b2.get("valor", 0)))
                if abs(soma_2 - val_ofx) < Decimal("0.01"):
                    par_bd_encontrado = [b1, b2]
                    break
            if par_bd_encontrado:
                break

        if not par_bd_encontrado:
            for b1 in candidatos_mesma_data:
                if abs(Decimal(str(b1.get("valor", 0))) - val_ofx) < Decimal("0.01"):
                    par_bd_encontrado = [b1]
                    break

        if par_bd_encontrado:
            item_ofx["_consumido_cartao"] = True
            for b_usado in par_bd_encontrado:
                if b_usado in bd_pendentes:
                    bd_pendentes.remove(b_usado)
            cartoes_conciliado.append(
                {
                    "ofx": item_ofx,
                    "bd_itens": par_bd_encontrado,
                    "bd": par_bd_encontrado[0],
                }
            )

    for item_ofx in extrato_ofx:
        if item_ofx.get("_consumido_cartao"):
            continue

        if item_ofx["bloco"] == "cartoes":
            cartoes_nao_conciliado.append({"origem": "OFX", "item": item_ofx})
            continue

        encontrado = False
        for item_bd in bd_pendentes:
            if (
                item_ofx["data"] == item_bd["data"]
                and item_ofx["valor"] == item_bd["valor"]
            ):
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

    boletos_ofx_pendentes = [
        x for x in boletos_nao_conciliado if x["origem"] == "OFX"
    ]
    if boletos_ofx_pendentes:
        total_ofx_boletos = sum(
            Decimal(str(item["item"]["valor"])) for item in boletos_ofx_pendentes
        )

        liquidacoes_bd = [
            item_bd for item_bd in list(bd_pendentes) if _eh_boleto_bd(item_bd)
        ]

        if liquidacoes_bd:
            total_bd_liquidacao = sum(
                Decimal(str(b["valor"])) for b in liquidacoes_bd
            )

            if abs(total_ofx_boletos - total_bd_liquidacao) < Decimal("0.01"):
                for item_ofx_p in boletos_ofx_pendentes:
                    boletos_nao_conciliado.remove(item_ofx_p)
                    boletos_conciliado.append(
                        {
                            "ofx": item_ofx_p["item"],
                            "bd": liquidacoes_bd[0],
                        }
                    )

                for l_bd in liquidacoes_bd:
                    if l_bd in bd_pendentes:
                        bd_pendentes.remove(l_bd)

    for item_bd in bd_pendentes:
        if _eh_boleto_bd(item_bd) and not boletos_ofx_pendentes:
            continue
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
    estado_json,
    cartoes_conc=None,
    cartoes_nao_conc=None,
):
    grupos_manuais = list(estado_json.get("grupos_manuais", []))
    desfeitos_auto = list(estado_json.get("desfeitos_auto", []))
    cartoes_conc = list(cartoes_conc or [])
    cartoes_nao_conc = list(cartoes_nao_conc or [])

    consumidos_ofx = set()
    consumidos_bd = set()
    grupos_conciliados = []
    proximo_indice = 1

    def _desfeito_boleto_lote(ofx_chaves, bd_chaves):
        for d in desfeitos_auto:
            if d.get("tipo_resumo") == "BOLETOS_API_ERP":
                if set(d.get("ofx_chaves", [])) == set(ofx_chaves) and set(
                    d.get("bd_chaves", [])
                ) == set(bd_chaves):
                    return True
        return False

    def _par_auto_desfeito(k_ofx, k_bd):
        for d in desfeitos_auto:
            if d.get("tipo_resumo") == "BOLETOS_API_ERP":
                continue
            if d.get("ofx_chave") == k_ofx and d.get("bd_chave") == k_bd:
                return True
        return False

    # 1. Grupos manuais salvos pelo usuário (inclui vínculos gravados automaticamente)
    grupos_manuais_ativos = []
    for gm in grupos_manuais:
        ofx_chaves_alvo = list(gm.get("ofx_chaves", []))
        bd_chaves_alvo = list(gm.get("bd_chaves", []))

        itens_ofx_match = []
        for idx_o, it_o in enumerate(lista_ofx):
            if idx_o in consumidos_ofx:
                continue
            k = chave_item("OFX", it_o)
            if k in ofx_chaves_alvo:
                itens_ofx_match.append((idx_o, it_o))
                ofx_chaves_alvo.remove(k)

        itens_bd_match = []
        for idx_b, it_b in enumerate(lista_bd):
            if idx_b in consumidos_bd:
                continue
            k = chave_item("BD", it_b)
            if k in bd_chaves_alvo:
                itens_bd_match.append((idx_b, it_b))
                bd_chaves_alvo.remove(k)

        if itens_ofx_match and itens_bd_match and not ofx_chaves_alvo and not bd_chaves_alvo:
            for idx_o, _ in itens_ofx_match:
                consumidos_ofx.add(idx_o)
            for idx_b, _ in itens_bd_match:
                consumidos_bd.add(idx_b)

            grupos_conciliados.append(
                {
                    "indice": proximo_indice,
                    "origem_grupo": "MANUAL",
                    "id_grupo": gm.get("id_grupo"),
                    "ofx_itens": [x[1] for x in itens_ofx_match],
                    "bd_itens": [x[1] for x in itens_bd_match],
                    "ofx_chaves": [chave_item("OFX", x[1]) for x in itens_ofx_match],
                    "bd_chaves": [chave_item("BD", x[1]) for x in itens_bd_match],
                }
            )
            proximo_indice += 1
            grupos_manuais_ativos.append(gm)

    # 2. Boletos consolidados (API x ERP)
    if boletos_conc:
        ofx_bol_itens = []
        ofx_bol_chaves = []
        bd_bol_itens_orig = []
        bd_bol_chaves_orig = []

        for par in boletos_conc:
            it_o = par["ofx"]
            it_b = par["bd"]
            k_o = chave_item("OFX", it_o)
            k_b = chave_item("BD", it_b)

            for idx_o, cand_o in enumerate(lista_ofx):
                if idx_o not in consumidos_ofx and chave_item("OFX", cand_o) == k_o:
                    consumidos_ofx.add(idx_o)
                    ofx_bol_itens.append(cand_o)
                    ofx_bol_chaves.append(k_o)
                    break

            for idx_b, cand_b in enumerate(lista_bd):
                if idx_b not in consumidos_bd and chave_item("BD", cand_b) == k_b:
                    consumidos_bd.add(idx_b)
                    bd_bol_itens_orig.append(cand_b)
                    bd_bol_chaves_orig.append(k_b)
                    break

        if ofx_bol_itens and bd_bol_itens_orig:
            if _desfeito_boleto_lote(ofx_bol_chaves, bd_bol_chaves_orig):
                for idx_o, cand_o in enumerate(lista_ofx):
                    if chave_item("OFX", cand_o) in ofx_bol_chaves:
                        consumidos_ofx.discard(idx_o)
                for idx_b, cand_b in enumerate(lista_bd):
                    if chave_item("BD", cand_b) in bd_bol_chaves_orig:
                        consumidos_bd.discard(idx_b)
            else:
                total_bol = sum(Decimal(str(x.get("valor", 0))) for x in ofx_bol_itens)
                data_bol = ofx_bol_itens[0].get("data")
                resumo_bd = {
                    "data": data_bol,
                    "valor": total_bol,
                    "historico": f"BOLETOS RECEBIDOS ERP ({len(bd_bol_itens_orig)} itens)",
                }
                grupos_conciliados.append(
                    {
                        "indice": proximo_indice,
                        "origem_grupo": "AUTOMATICO",
                        "tipo_resumo": "BOLETOS_API_ERP",
                        "ofx_itens": [
                            {
                                "data": data_bol,
                                "valor": total_bol,
                                "historico": f"BOLETOS RECEBIDOS API ({len(ofx_bol_itens)} itens)",
                            }
                        ],
                        "bd_itens": [resumo_bd],
                        "ofx_itens_originais": ofx_bol_itens,
                        "bd_itens_originais": bd_bol_itens_orig,
                        "ofx_chaves": ofx_bol_chaves,
                        "bd_chaves": bd_bol_chaves_orig,
                    }
                )
                proximo_indice += 1

    # 3. Pares automáticos (Cartões baixados + Outros conciliados)
    for par in list(cartoes_conc) + list(outros_conc):
        it_o = par["ofx"]
        k_o = chave_item("OFX", it_o)
        bd_lista_par = list(par.get("bd_itens") or [par["bd"]])

        idx_o_match = None
        for idx_o, cand_o in enumerate(lista_ofx):
            if idx_o not in consumidos_ofx and chave_item("OFX", cand_o) == k_o:
                idx_o_match = idx_o
                break

        if idx_o_match is None:
            continue

        indices_b_match = []
        bd_chaves_match = []
        bloqueado_desfeito = False

        for b_item in bd_lista_par:
            k_b = chave_item("BD", b_item)
            if _par_auto_desfeito(k_o, k_b):
                bloqueado_desfeito = True
                break

            idx_b_encontrado = None
            for idx_b, cand_b in enumerate(lista_bd):
                if (
                    idx_b not in consumidos_bd
                    and idx_b not in indices_b_match
                    and chave_item("BD", cand_b) == k_b
                ):
                    idx_b_encontrado = idx_b
                    break

            if idx_b_encontrado is None:
                indices_b_match = []
                break

            indices_b_match.append(idx_b_encontrado)
            bd_chaves_match.append(k_b)

        if not bloqueado_desfeito and indices_b_match:
            consumidos_ofx.add(idx_o_match)
            for idx_b in indices_b_match:
                consumidos_bd.add(idx_b)

            grupos_conciliados.append(
                {
                    "indice": proximo_indice,
                    "origem_grupo": "AUTOMATICO",
                    "ofx_itens": [lista_ofx[idx_o_match]],
                    "bd_itens": [lista_bd[i] for i in indices_b_match],
                    "ofx_chaves": [k_o],
                    "bd_chaves": bd_chaves_match,
                }
            )
            proximo_indice += 1

    pendentes_ofx = [
        it_o for idx_o, it_o in enumerate(lista_ofx) if idx_o not in consumidos_ofx
    ]

    tem_boleto_ofx_pendente = any(
        it_o.get("bloco") == "boletos"
        or "LIQUIDACAO COBRANCA" in _normalizar_historico(it_o.get("historico", ""))
        for it_o in pendentes_ofx
    )

    pendentes_bd = [
        it_b
        for idx_b, it_b in enumerate(lista_bd)
        if idx_b not in consumidos_bd
        and not (_eh_boleto_bd(it_b) and not tem_boleto_ofx_pendente)
    ]

    return grupos_conciliados, pendentes_ofx, pendentes_bd, grupos_manuais_ativos


def inserir_transferencia_fextrato(
    cursor,
    codcaixa_origem,
    codcaixa_destino,
    valor,
    data_item,
    historico,
    cod_empresa=1,
):
    valor_dec = Decimal(str(valor))
    valor_negativo = -abs(valor_dec)
    valor_positivo = abs(valor_dec)
    agora = datetime.now()
    dt_sql = _converter_data_sql(data_item)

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
            dt_sql,
            dt_sql,
            agora,
            dt_sql,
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
            dt_sql,
            dt_sql,
            agora,
            dt_sql,
            str(codcaixa_origem),
            id_origem,
        ),
    )


def _buscar_candidatos_caixa03(cursor, data_ofx_sql, codformas):
    """Busca títulos em aberto no Caixa 03 (COMPENSADO = 'F') com DATAVENCIMENTO <= data_ofx."""
    placeholders = ", ".join(["?"] * len(codformas))
    sql = f"""
        SELECT IDEXTRATO, VALOR, NUMERODOCUMENTO, HISTORICO, CODFORMA, DATAVENCIMENTO, DATA
        FROM FEXTRATO
        WHERE CODCAIXA = '03'
          AND TIPO = 'D'
          AND COALESCE(COMPENSADO, 'F') = 'F'
          AND CODFORMA IN ({placeholders})
          AND DATAVENCIMENTO <= ?
        ORDER BY DATAVENCIMENTO ASC, DATA ASC, IDEXTRATO ASC
    """
    params = list(codformas) + [data_ofx_sql]
    cursor.execute(sql, params)
    rows = cursor.fetchall()
    candidatos = []
    for r in rows:
        val = Decimal(str(r[1] or 0))
        if val > 0:
            candidatos.append(
                {
                    "idextrato": r[0],
                    "valor": val,
                    "num_doc": r[2],
                    "historico": r[3],
                    "codforma": r[4],
                    "datavencimento": r[5],
                    "data": r[6],
                }
            )
    return candidatos


def _avaliar_taxa_e_ajuste(total_bruto, valor_ofx_liq, limite_taxa, dt_ofx_sql, meses_ja_cobrados):
    """Avalia a taxa e, a partir do dia 01 do mês, testa o desconto de R$ 108,01 até ocorrer no mês."""
    if total_bruto <= 0:
        return False, Decimal("0"), valor_ofx_liq, Decimal("0")

    ajuste_108 = Decimal("108.01")
    taxa_sem_ajuste = (total_bruto - valor_ofx_liq) / total_bruto
    if Decimal("0") <= taxa_sem_ajuste <= limite_taxa:
        return True, taxa_sem_ajuste, valor_ofx_liq, Decimal("0")

    mes_chave = dt_ofx_sql.strftime("%Y-%m")
    if dt_ofx_sql.day >= 1 and mes_chave not in meses_ja_cobrados:
        val_ajustado = valor_ofx_liq + ajuste_108
        taxa_com_ajuste = (total_bruto - val_ajustado) / total_bruto
        if Decimal("0") <= taxa_com_ajuste <= limite_taxa:
            return True, taxa_com_ajuste, val_ajustado, ajuste_108

    return False, taxa_sem_ajuste, valor_ofx_liq, Decimal("0")


def _selecionar_subconjunto_candidatos(
    candidatos, valor_ofx_liq, limite_taxa, dt_ofx_sql, meses_ja_cobrados
):
    """Seleciona o subconjunto de títulos em aberto que fecha com taxa válida e menor sobra."""
    if not candidatos:
        return None

    soma_todos = sum(c["valor"] for c in candidatos)
    aprovado, taxa, val_aj, desc_108 = _avaliar_taxa_e_ajuste(
        soma_todos, valor_ofx_liq, limite_taxa, dt_ofx_sql, meses_ja_cobrados
    )
    if aprovado:
        return {
            "titulos": candidatos,
            "total_bruto": soma_todos,
            "taxa": taxa,
            "valor_ofx_ajustado": val_aj,
            "desconto_108": desc_108,
        }

    n = len(candidatos)
    if n <= 18:
        melhor = None
        for mask in range(1, 1 << n):
            sub = [candidatos[i] for i in range(n) if (mask >> i) & 1]
            soma_sub = sum(c["valor"] for c in sub)
            if soma_sub < valor_ofx_liq:
                continue
            ok, tx, v_aj, d_108 = _avaliar_taxa_e_ajuste(
                soma_sub, valor_ofx_liq, limite_taxa, dt_ofx_sql, meses_ja_cobrados
            )
            if ok:
                diferenca_liquida = abs(soma_sub - valor_ofx_liq)
                if melhor is None or diferenca_liquida < melhor["diff_liq"]:
                    melhor = {
                        "diff_liq": diferenca_liquida,
                        "titulos": sub,
                        "total_bruto": soma_sub,
                        "taxa": tx,
                        "valor_ofx_ajustado": v_aj,
                        "desconto_108": d_108,
                    }
        if melhor is not None:
            return melhor

    return None


def processar_baixa_cartoes(
    banco_esperado,
    caminho_bd,
    cartoes_nao_conc,
    cartoes_conc,
    cartoes_baixados_info=None,
):
    """Executa a baixa automática de grupos de cartão (Sicredi) no FEXTRATO."""
    if int(banco_esperado) != 748:
        print(
            f"[INFO CARTÕES] Baixa automática configurada atualmente para Sicredi (748). Banco selecionado: {banco_esperado}."
        )
        return

    itens_ofx_cartoes = [
        x for x in list(cartoes_nao_conc) if x.get("origem") == "OFX"
    ]
    if not itens_ofx_cartoes:
        return

    itens_ofx_cartoes.sort(key=lambda w: _converter_data_sql(w["item"].get("data")))

    cfg_cartoes = carregar_config_cartoes()
    meses_ja_cobrados = set(cfg_cartoes.get("meses_taxa_maquininha_aplicada", []))

    codcaixa_banco = "02"
    conexao = fdb.connect(
        dsn=caminho_bd,
        user="SYSDBA",
        password="masterkey",
        charset="ISO8859_1",
    )
    cursor = conexao.cursor()

    try:
        ids_ja_baixados_na_rodada = set()

        for wrapper in itens_ofx_cartoes:
            item_ofx = wrapper["item"]
            valor_ofx = abs(Decimal(str(item_ofx.get("valor", 0))))
            dt_ofx_sql = _converter_data_sql(item_ofx.get("data"))
            info_cartao = identificar_grupo_cartao_ofx(
                item_ofx.get("historico"), banco_esperado=banco_esperado
            )

            if not info_cartao or valor_ofx <= 0:
                continue

            grupo_nome = info_cartao["grupo"]
            limite_taxa = info_cartao["limite_taxa"]
            codformas = info_cartao["codformas"]

            candidatos = [
                c
                for c in _buscar_candidatos_caixa03(cursor, dt_ofx_sql, codformas)
                if c["idextrato"] not in ids_ja_baixados_na_rodada
            ]

            escolha = _selecionar_subconjunto_candidatos(
                candidatos, valor_ofx, limite_taxa, dt_ofx_sql, meses_ja_cobrados
            )

            if not escolha:
                print(
                    f"[PENDENTE CARTÃO] {grupo_nome} ({dt_ofx_sql} | R$ {valor_ofx:,.2f}): sem fechamento válido de títulos/taxa no Caixa 03."
                )
                continue

            titulos = escolha["titulos"]
            total_bruto = escolha["total_bruto"]
            taxa_pct = escolha["taxa"] * Decimal("100")
            agora = datetime.now()
            num_doc_ref = titulos[0].get("num_doc") or "CARTAO"

            # 1. Atualiza títulos originais do Caixa 03 como compensados
            for t in titulos:
                cursor.execute(
                    """
                    UPDATE FEXTRATO
                       SET COMPENSADO = 'T',
                           DATACOMPENSACAO = ?,
                           USUARIOCOMP = 'AUTO_CONC'
                     WHERE IDEXTRATO = ?
                    """,
                    (dt_ofx_sql, t["idextrato"]),
                )
                ids_ja_baixados_na_rodada.add(t["idextrato"])

            # 2. Insere 1 entrada consolidada no Caixa 02 (para obter o ID do grupo)
            id_entrada_cx02 = obter_proximo_id(cursor, "FEXTRATO", "IDEXTRATO", 1)
            hist_agrupado = f"Compensação Agrupada de Cartões - {grupo_nome}"[:80]
            cursor.execute(
                """
                INSERT INTO FEXTRATO (
                    IDEXTRATO, CODEMPRESA, CODFILIAL, CODCAIXA, TIPO, VALOR,
                    COMPENSADO, HISTORICO, NUMERODOCUMENTO, DATA, DATACOMPENSACAO,
                    DATADIGITACAO, DATAVENCIMENTO, CCUSTO, CODFORMA,
                    HISTCOMPESACAO, USUARIOCOMP, IDEXTRATOCOMPGRUPO, CONCILIADO, INTEGRADONFE
                ) VALUES (
                    ?, 1, 1, ?, 'D', ?, 'T', ?, ?, ?, ?, ?, ?, '1.01.001', '01',
                    ?, 'AUTO_CONC', ?, 'F', 'F'
                )
                """,
                (
                    id_entrada_cx02,
                    codcaixa_banco,
                    total_bruto,
                    hist_agrupado,
                    num_doc_ref,
                    dt_ofx_sql,
                    dt_ofx_sql,
                    agora,
                    dt_ofx_sql,
                    hist_agrupado,
                    id_entrada_cx02,
                ),
            )

            # 3. Insere 1 saída (TIPO = 'S') no Caixa 03 por cada título baixado
            for t in titulos:
                id_saida_cx03 = obter_proximo_id(cursor, "FEXTRATO", "IDEXTRATO", 1)
                cursor.execute(
                    """
                    INSERT INTO FEXTRATO (
                        IDEXTRATO, CODEMPRESA, CODFILIAL, CODCAIXA, CODCAIXATRANSF,
                        TIPO, VALOR, COMPENSADO, HISTORICO, NUMERODOCUMENTO,
                        DATA, DATACOMPENSACAO, DATADIGITACAO, DATAVENCIMENTO,
                        CCUSTO, CODFORMA, IDEXTTRANSF, IDEXTRATOTRANSFDOC,
                        IDEXTRATOCOMPGRUPO, USUARIOCOMP, CONCILIADO, INTEGRADONFE
                    ) VALUES (
                        ?, 1, 1, '03', ?, 'S', ?, 'T', ?, ?,
                        ?, ?, ?, ?, '1.01.001', ?, ?, ?,
                        ?, 'AUTO_CONC', 'F', 'F'
                    )
                    """,
                    (
                        id_saida_cx03,
                        codcaixa_banco,
                        -abs(t["valor"]),
                        t["historico"],
                        t["num_doc"] or num_doc_ref,
                        dt_ofx_sql,
                        dt_ofx_sql,
                        agora,
                        t["datavencimento"] or dt_ofx_sql,
                        t["codforma"],
                        id_entrada_cx02,
                        t["idextrato"],
                        id_entrada_cx02,
                    ),
                )

            # 4. Insere 1 saída de tarifa no Caixa 02 (diferença entre bruto e líquido OFX)
            valor_taxa = total_bruto - valor_ofx
            bd_itens_gerados = [
                {
                    "data": item_ofx.get("data"),
                    "valor": total_bruto,
                    "historico": hist_agrupado,
                }
            ]
            if valor_taxa > Decimal("0"):
                id_taxa_cx02 = obter_proximo_id(cursor, "FEXTRATO", "IDEXTRATO", 1)
                hist_taxa = (
                    "Taxa Administrativa de Cartões (Aluguel Maquininha + PINPAD)"
                    if escolha["desconto_108"] > 0
                    else "Taxa Administrativa de Cartões"
                )[:80]
                cursor.execute(
                    """
                    INSERT INTO FEXTRATO (
                        IDEXTRATO, CODEMPRESA, CODFILIAL, CODCAIXA, TIPO, VALOR,
                        COMPENSADO, HISTORICO, NUMERODOCUMENTO, DATA, DATACOMPENSACAO,
                        DATADIGITACAO, DATAVENCIMENTO, CCUSTO, CODFORMA,
                        ETAXACARTAO, HISTCOMPESACAO, IDEXTTRANSF, IDEXTRATOCOMPGRUPO,
                        USUARIOCOMP, CONCILIADO, INTEGRADONFE
                    ) VALUES (
                        ?, 1, 1, ?, 'S', ?, 'T', ?, ?, ?, ?,
                        ?, ?, '3.12.007', '01', 'T', ?, ?, ?,
                        'AUTO_CONC', 'F', 'F'
                    )
                    """,
                    (
                        id_taxa_cx02,
                        codcaixa_banco,
                        -abs(valor_taxa),
                        hist_taxa,
                        num_doc_ref,
                        dt_ofx_sql,
                        dt_ofx_sql,
                        agora,
                        dt_ofx_sql,
                        hist_taxa,
                        id_entrada_cx02,
                        id_entrada_cx02,
                    ),
                )
                bd_itens_gerados.append(
                    {
                        "data": item_ofx.get("data"),
                        "valor": -abs(valor_taxa),
                        "historico": hist_taxa,
                    }
                )

            conexao.commit()

            if escolha["desconto_108"] > 0:
                mes_chave = dt_ofx_sql.strftime("%Y-%m")
                meses_ja_cobrados.add(mes_chave)
                salvar_config_cartoes(
                    cfg_cartoes["taxas_percentuais"],
                    meses_taxa_aplicada=meses_ja_cobrados,
                )
                print(
                    f"[TAXA FIXA MENSAL] Aluguel + PINPAD (R$ 108,01) identificado em {dt_ofx_sql.strftime('%d/%m/%Y')}. Mês {mes_chave} concluído (retorna apenas no dia 01 do próximo mês)."
                )

            print(
                f"[BAIXA CARTÃO OK] {grupo_nome} ({dt_ofx_sql}): {len(titulos)} título(s) | Bruto R$ {total_bruto:,.2f} -> OFX R$ {valor_ofx:,.2f} | Taxa {taxa_pct:.2f}% (R$ {valor_taxa:,.2f})"
            )

            cartoes_nao_conc.remove(wrapper)
            par_conc = {
                "ofx": item_ofx,
                "bd_itens": bd_itens_gerados,
                "bd": bd_itens_gerados[0],
            }
            cartoes_conc.append(par_conc)
            if cartoes_baixados_info is not None:
                cartoes_baixados_info.append(par_conc)

    except Exception as e:
        conexao.rollback()
        print(f"[ERRO CARTÕES] Falha na baixa automática de cartões: {e}")
    finally:
        cursor.close()
        conexao.close()


def inserir_itens(
    banco_esperado,
    caminho_bd,
    cartoes_nao_conc,
    boletos_nao_conc,
    outros_nao_conc,
    cartoes_conc,
    boletos_conc,
    outros_conc,
    cartoes_baixados_info=None,
):
    processar_baixa_cartoes(
        banco_esperado,
        caminho_bd,
        cartoes_nao_conc,
        cartoes_conc,
        cartoes_baixados_info=cartoes_baixados_info,
    )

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
                    historico_final = regra_encontrada["HISTORICO"] or dados_item["historico"]

                    if regra_encontrada.get("CODCAIXA_ORIGEM") and regra_encontrada.get("CODCAIXA_DESTINO"):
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
                        dt_sql = _converter_data_sql(data_item)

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
                                dt_sql,
                                dt_sql,
                                dt_sql,
                                dt_sql,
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
                                dt_sql,
                                dt_sql,
                                agora,
                                regra_encontrada["CCUSTO"],
                                "01",
                                dt_sql,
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