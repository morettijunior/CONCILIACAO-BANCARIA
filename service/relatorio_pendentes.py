from datetime import datetime
from decimal import Decimal
import os
import tempfile

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape, portrait
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def _formatar_data_br(dt_val):
    if hasattr(dt_val, "strftime"):
        return dt_val.strftime("%d/%m/%Y")
    s = str(dt_val or "")[:10]
    partes = s.split("-")
    if len(partes) == 3:
        return f"{partes[2]}/{partes[1]}/{partes[0]}"
    return s


def _formatar_valor_sinal(val):
    dec = Decimal(str(val or 0))
    sinal = "+" if dec > 0 else ("-" if dec < 0 else "")
    formatado = f"{abs(dec):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{sinal}R$ {formatado}"


def _montar_tabela_coluna(titulo, itens, largura_total, style_cell, style_hdr, style_empty):
    linhas = [[Paragraph(f"<b>{titulo} ({len(itens)})</b>", style_hdr)]]

    if not itens:
        linhas.append([Paragraph("Sem lançamentos pendentes.", style_empty)])
    else:
        total = Decimal("0")
        for it in itens:
            val_dec = Decimal(str(it.get("valor", 0)))
            total += val_dec
            dt_str = _formatar_data_br(it.get("data"))
            val_str = _formatar_valor_sinal(val_dec)
            hist = " ".join(str(it.get("historico", "")).split())
            texto = f"[ ]  <b>{dt_str}</b> | <b>{val_str}</b> | {hist}"
            linhas.append([Paragraph(texto, style_cell)])

        tot_str = _formatar_valor_sinal(total)
        linhas.append([Paragraph(f"<b>TOTAL: {tot_str}</b>", style_hdr)])

    tabela = Table(linhas, colWidths=[largura_total], repeatRows=1)
    estilo = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F2937")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#F3F4F6")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]
    if len(itens) > 0:
        for i in range(1, len(linhas) - 1):
            if i % 2 == 0:
                estilo.append(("BACKGROUND", (0, i), (-1, i), colors.HexColor("#F8FAFC")))
    tabela.setStyle(TableStyle(estilo))
    return tabela


def gerar_pdf_pendentes_temp(
    pendentes_ofx,
    pendentes_bd,
    banco_label="Sicoob (756)",
    orientacao="paisagem",
    status_resumo="",
    saldo_ofx_str="",
    saldo_bd_str="",
):
    orientacao_norm = (orientacao or "paisagem").strip().lower()
    eh_paisagem = orientacao_norm in ("paisagem", "landscape", "l")
    pagesize = landscape(A4) if eh_paisagem else portrait(A4)

    nome_banco = "".join(c if c.isalnum() else "_" for c in str(banco_label)).strip("_").lower()
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    sufixo = "paisagem" if eh_paisagem else "retrato"
    caminho_pdf = os.path.join(
        tempfile.gettempdir(),
        f"pendentes_conciliacao_{nome_banco}_{sufixo}_{timestamp}.pdf",
    )

    margem_x = 10 * mm
    margem_y = 10 * mm
    doc = SimpleDocTemplate(
        caminho_pdf,
        pagesize=pagesize,
        leftMargin=margem_x,
        rightMargin=margem_x,
        topMargin=margem_y,
        bottomMargin=margem_y,
        title="Pendentes para Conciliação",
    )

    styles = getSampleStyleSheet()
    style_title = ParagraphStyle(
        "TituloRel",
        parent=styles["Heading2"],
        fontSize=12,
        leading=15,
        textColor=colors.HexColor("#111827"),
        spaceAfter=2,
    )
    style_sub = ParagraphStyle(
        "SubRel",
        parent=styles["Normal"],
        fontSize=8,
        leading=11,
        textColor=colors.HexColor("#4B5563"),
        spaceAfter=6,
    )
    style_hdr = ParagraphStyle(
        "HdrCol",
        parent=styles["Normal"],
        fontSize=8.5,
        leading=11,
    )
    style_cell = ParagraphStyle(
        "CellCol",
        parent=styles["Normal"],
        fontSize=7.5 if eh_paisagem else 7.0,
        leading=9.5 if eh_paisagem else 9.0,
        textColor=colors.HexColor("#111827"),
    )
    style_empty = ParagraphStyle(
        "EmptyCol",
        parent=styles["Normal"],
        fontSize=8,
        leading=11,
        textColor=colors.HexColor("#6B7280"),
    )

    agora_str = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
    info_saldos = ""
    if saldo_ofx_str or saldo_bd_str:
        info_saldos = f"  |  {saldo_ofx_str}  |  {saldo_bd_str}"
    status_txt = f"  |  Status: {status_resumo}" if status_resumo else ""

    elementos = [
        Paragraph(f"Pendentes para Conciliação — {banco_label} ({sufixo.capitalize()})", style_title),
        Paragraph(f"Gerado em: {agora_str}{status_txt}{info_saldos}", style_sub),
    ]

    largura_util = pagesize[0] - (2 * margem_x)
    gap = 6 * mm
    largura_col = (largura_util - gap) / 2.0

    tabela_ofx = _montar_tabela_coluna(
        "BANCO (OFX)",
        list(pendentes_ofx or []),
        largura_col,
        style_cell,
        style_hdr,
        style_empty,
    )
    tabela_bd = _montar_tabela_coluna(
        "TGA (BD)",
        list(pendentes_bd or []),
        largura_col,
        style_cell,
        style_hdr,
        style_empty,
    )

    grade = Table([[tabela_ofx, Spacer(gap, 1), tabela_bd]], colWidths=[largura_col, gap, largura_col])
    grade.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )

    elementos.append(grade)
    doc.build(elementos)
    return caminho_pdf


def abrir_pdf_temporario(caminho_pdf):
    if os.path.exists(caminho_pdf):
        os.startfile(caminho_pdf)