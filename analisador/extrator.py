"""
analisador/extrator.py

Extrai dados estruturados de planilhas orçamentárias de obras públicas em PDF.

Duas abordagens:
  1. extrair_planilha_texto() — pdfplumber, custo zero, para PDFs com texto
  2. extrair_planilha()       — API Claude (visão), para PDFs-imagem
  3. detectar_e_extrair()     — escolhe automaticamente a abordagem correta
"""

import anthropic
import base64
import json
import logging
import re
import fitz          # PyMuPDF
import pdfplumber
from pathlib import Path
from dotenv import dotenv_values

logger = logging.getLogger(__name__)

# Carrega .env da raiz do projeto independente de onde o script é executado
_ROOT = Path(__file__).resolve().parent.parent
_env = dotenv_values(_ROOT / ".env")
_API_KEY = _env.get("ANTHROPIC_API_KEY")

# ---------------------------------------------------------------------------
# Constantes — API
# ---------------------------------------------------------------------------
MODELO         = "claude-sonnet-4-5"
MAX_TOKENS_PAG = 2000

SYSTEM_PROMPT = (
    "Você é um extrator de dados de planilhas orçamentárias de obras públicas brasileiras. "
    "Extraia TODOS os dados da planilha em formato JSON estruturado. "
    "Retorne APENAS o JSON válido, sem texto adicional, sem markdown, sem blocos de código."
)

USER_PROMPT_PRIMEIRA = """Esta é a página {n} de {total} de uma planilha orçamentária.
Extraia os dados desta página em JSON com a estrutura:
{{
  "orgao": string,
  "obra": string,
  "bdi_pct": number,
  "desonerado": boolean,
  "referencia_sinapi": string,
  "itens": [
    {{
      "item": string,
      "fonte": string,
      "codigo": string | null,
      "descricao": string,
      "unidade": string,
      "quantidade": number | null,
      "preco_unitario": number | null,
      "preco_com_bdi": number | null,
      "total": number | null
    }}
  ]
}}
Regras:
- Extraia TODOS os itens numerados visíveis nesta página (1.1, 1.2, 2.1, etc.)
- Ignore linhas de cabeçalho de grupo sem número de item
- Valores monetários como float sem R$ ou pontos de milhar"""

USER_PROMPT_DEMAIS = """Esta é a página {n} de {total} de uma planilha orçamentária.
Extraia APENAS os itens desta página em JSON com a estrutura:
{{
  "itens": [
    {{
      "item": string,
      "fonte": string,
      "codigo": string | null,
      "descricao": string,
      "unidade": string,
      "quantidade": number | null,
      "preco_unitario": number | null,
      "preco_com_bdi": number | null,
      "total": number | null
    }}
  ]
}}
Regras:
- Extraia TODOS os itens numerados visíveis nesta página (1.1, 1.2, 2.1, etc.)
- Ignore linhas de cabeçalho de grupo sem número de item
- Valores monetários como float sem R$ ou pontos de milhar
- Se não houver itens numerados nesta página, retorne: {{"itens": []}}"""


# ---------------------------------------------------------------------------
# Helpers compartilhados
# ---------------------------------------------------------------------------
def _limpar_json(texto: str) -> str:
    texto = texto.strip()
    if texto.startswith("```"):
        linhas = texto.splitlines()
        texto = "\n".join(l for l in linhas if not l.startswith("```")).strip()
    return texto


def _float_br(s: str) -> float | None:
    """Converte string BR (1.234,56) para float."""
    try:
        return float(s.replace(".", "").replace(",", "."))
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Helpers — extração por texto (pdfplumber)
# ---------------------------------------------------------------------------
_RE_ITEM = re.compile(
    r'^(\d+\.\d+)\s+'                        # número do item  ex: 1.1
    r'(sinapi|cdhu|sicro3|siurb\s+infra|composição|sicro|siurb)\s+'  # banco
    r'(\S+)\s+'                              # código
    r'(.+?)\s+'                              # descrição (lazy)
    r'(m2|m3|m\b|un\b|kg\b|t\b|vb\b|txkm\b|l\b|h\b|chi\b|chp\b|cj\b|cx\b)\s+'  # unidade
    r'([\d.,]+)\s+'                          # quantidade
    r'([\d.,]+)\s+'                          # preço base
    r'([\d.,]+)\s+'                          # preço c/ BDI
    r'R\$\s*([\d.,]+)',                      # custo total
    re.IGNORECASE,
)

_RE_BDI      = re.compile(r'BDI\s+([\d,]+)%', re.IGNORECASE)
_RE_DESONERP = re.compile(r'(NÃO\s+DESONERADO|DESONERADO)', re.IGNORECASE)
_RE_BASE     = re.compile(r'Base\s+(.+)', re.IGNORECASE)
_RE_TOTAL    = re.compile(r'VALOR TOTAL\s+R\$\s*([\d.,]+)', re.IGNORECASE)
_RE_OBJETO   = re.compile(r'Objeto\s+(.+)', re.IGNORECASE)


def _extrair_cabecalho(texto_pag1: str) -> dict:
    """Extrai metadados da primeira página."""
    linhas = texto_pag1.splitlines()
    orgao = linhas[0].strip() if linhas else ""

    obra = ""
    m = _RE_OBJETO.search(texto_pag1)
    if m:
        obra = m.group(1).strip()

    bdi_pct = None
    m = _RE_BDI.search(texto_pag1)
    if m:
        bdi_pct = _float_br(m.group(1))

    desonerado = False
    m = _RE_DESONERP.search(texto_pag1)
    if m:
        desonerado = "NÃO" not in m.group(1).upper()

    referencia = ""
    m = _RE_BASE.search(texto_pag1)
    if m:
        referencia = m.group(1).strip()

    valor_total = None
    m = _RE_TOTAL.search(texto_pag1)
    if m:
        valor_total = _float_br(m.group(1))

    return {
        "orgao":             orgao,
        "obra":              obra,
        "bdi_pct":           bdi_pct,
        "desonerado":        desonerado,
        "referencia_sinapi": referencia,
        "valor_total":       valor_total,
    }


def _parsear_itens_pagina(texto: str) -> list[dict]:
    """Extrai itens numerados de uma página usando regex."""
    # Juntar linhas de continuação: se linha não começa com número, é continuação
    linhas_raw = texto.splitlines()
    linhas: list[str] = []
    for l in linhas_raw:
        l = l.strip()
        if not l:
            continue
        # Linha de continuação de item anterior (não começa com dígito)
        if linhas and not re.match(r'^\d', l):
            linhas[-1] = linhas[-1] + " " + l
        else:
            linhas.append(l)

    itens = []
    for linha in linhas:
        m = _RE_ITEM.match(linha)
        if not m:
            continue
        item_num, fonte, codigo, descricao, unidade, quant, p_base, p_bdi, total = m.groups()
        itens.append({
            "item":           item_num,
            "fonte":          fonte.strip().upper(),
            "codigo":         codigo.strip(),
            "descricao":      descricao.strip(),
            "unidade":        unidade.strip().upper(),
            "quantidade":     _float_br(quant),
            "preco_unitario": _float_br(p_base),
            "preco_com_bdi":  _float_br(p_bdi),
            "total":          _float_br(total),
        })
    return itens


# ---------------------------------------------------------------------------
# Abordagem 1 — Extração por texto (custo zero)
# ---------------------------------------------------------------------------
def extrair_planilha_texto(caminho_pdf: str) -> dict | None:
    """
    Extrai dados da planilha usando pdfplumber (sem API, custo zero).
    Use quando o PDF tiver texto extraível.
    """
    try:
        with pdfplumber.open(caminho_pdf) as pdf:
            paginas = pdf.pages
            total   = len(paginas)

            # Ignora última página se for audit trail
            textos = []
            for i, pag in enumerate(paginas):
                txt = pag.extract_text() or ""
                if i == total - 1 and any(
                    kw in txt for kw in ("Final Audit Report", "Adobe Acrobat Sign")
                ):
                    logger.debug("  [texto] Página %d ignorada (audit trail)", i + 1)
                    continue
                textos.append((i + 1, txt))

        if not textos:
            return None

        cabecalho = _extrair_cabecalho(textos[0][1])
        todos_itens: list[dict] = []

        for n_pag, txt in textos:
            itens = _parsear_itens_pagina(txt)
            logger.debug("  [texto] Página %d: %d itens", n_pag, len(itens))
            todos_itens.extend(itens)

        if not todos_itens:
            return None

        return {**cabecalho, "itens": todos_itens}

    except Exception as e:
        logger.debug("[extrator] Erro em extrair_planilha_texto: %s", e)
        return None


# ---------------------------------------------------------------------------
# Abordagem 2 — Extração via API Claude (visão)
# ---------------------------------------------------------------------------
def _pdf_pagina_para_base64(caminho_pdf: str, pagina: int) -> str:
    doc = fitz.open(caminho_pdf)
    pix = doc[pagina].get_pixmap(matrix=fitz.Matrix(2, 2))
    png_bytes = pix.tobytes("png")
    doc.close()
    return base64.standard_b64encode(png_bytes).decode("utf-8")


def extrair_planilha(caminho_pdf: str) -> dict | None:
    """
    Extrai dados via API Claude (visão), página por página como PNG.
    Use quando o PDF for imagem (sem texto extraível).
    """
    MODO_DESENVOLVIMENTO = True  # mude para False em produção

    try:
        doc = fitz.open(caminho_pdf)
        total_paginas = doc.page_count
        doc.close()
    except Exception as e:
        logger.debug("[extrator] Erro ao abrir PDF: %s", e)
        return None

    if MODO_DESENVOLVIMENTO:
        logger.debug("[DEV] Chamada à API Anthropic — confirme antes de continuar")
        logger.debug("[DEV] Custo estimado: ~$0.04 por página (%d páginas = ~$%.2f total)",
                     total_paginas, 0.04 * total_paginas)
        logger.debug("[DEV] Para prosseguir, pressione Enter. Ctrl+C para cancelar.")
        input()

    cliente = anthropic.Anthropic(api_key=_API_KEY, timeout=60.0)
    resultado_final: dict = {}
    todos_itens: list = []

    for i in range(total_paginas):
        n = i + 1
        logger.debug("  Processando página %d de %d...", n, total_paginas)

        try:
            img_b64 = _pdf_pagina_para_base64(caminho_pdf, i)
        except Exception as e:
            logger.debug("ERRO ao renderizar: %s", e)
            continue

        prompt = (USER_PROMPT_PRIMEIRA if i == 0 else USER_PROMPT_DEMAIS).format(
            n=n, total=total_paginas
        )

        try:
            resposta = cliente.messages.create(
                model=MODELO,
                max_tokens=MAX_TOKENS_PAG,
                system=SYSTEM_PROMPT,
                messages=[{
                    "role": "user",
                    "content": [
                        {"type": "image", "source": {
                            "type": "base64", "media_type": "image/png", "data": img_b64,
                        }},
                        {"type": "text", "text": prompt},
                    ],
                }],
            )
        except Exception as e:
            logger.debug("ERRO na API: %s", e)
            continue

        try:
            dados = json.loads(_limpar_json(resposta.content[0].text))
        except Exception as e:
            logger.debug("ERRO ao parsear JSON: %s", e)
            continue

        itens_pag = dados.get("itens", [])
        todos_itens.extend(itens_pag)
        if not resultado_final:
            resultado_final = {k: v for k, v in dados.items() if k != "itens"}

        truncado = "⚠ TRUNCADO" if resposta.stop_reason == "max_tokens" else "ok"
        logger.debug("%d itens [%s]", len(itens_pag), truncado)

    if not resultado_final and not todos_itens:
        logger.debug("[extrator] Nenhuma página extraída com sucesso.")
        return None

    resultado_final["itens"] = todos_itens
    return resultado_final


# ---------------------------------------------------------------------------
# Extração de cronograma físico financeiro
# ---------------------------------------------------------------------------
_RE_CRON_ITEM   = re.compile(r'^(\d+\.\d+)\s+')
_RE_CRON_TOTAL  = re.compile(r'R\$\s*([\d.]+,\d{2})')
_RE_CRON_PARCELA = re.compile(r'([\d.]+,\d{2})\s*-\s*(\d+)%')


def extrair_cronograma(caminho_pdf: str) -> dict:
    """
    Extrai itens e distribuição temporal do cronograma físico financeiro em PDF.

    Estrutura esperada por linha de item:
        "1.1  Descrição  1522,92 - 100%  R$ 1.522,92"
        "8.1  Descrição  14920,83 - 50%  14920,83 - 50%  R$ 29.841,66"

    Parâmetros:
        caminho_pdf — caminho para o arquivo PDF do cronograma.

    Retorno:
        dict com valor_total (soma dos totais) e lista de itens com parcelas
        na ordem em que aparecem na linha. Linhas malformadas são ignoradas.
    """
    itens: list[dict] = []

    try:
        with pdfplumber.open(caminho_pdf) as pdf:
            for pag in pdf.pages:
                txt = pag.extract_text() or ""
                if any(kw in txt for kw in ("Final Audit Report", "Adobe Acrobat Sign")):
                    continue

                # Juntar linhas de continuação antes de parsear
                linhas_raw = txt.splitlines()
                linhas: list[str] = []
                for l in linhas_raw:
                    l = l.strip()
                    if not l:
                        continue
                    if linhas and not re.match(r'^\d', l):
                        linhas[-1] = linhas[-1] + " " + l
                    else:
                        linhas.append(l)

                for linha in linhas:
                    try:
                        # Só processa linhas que começam com número de item (ex: "1.1")
                        if not _RE_CRON_ITEM.match(linha):
                            continue

                        item_num = _RE_CRON_ITEM.match(linha).group(1)

                        # Total: último "R$ X.XXX,XX" na linha
                        # (findall + [-1] porque rodapés como "cff 1/4" podem
                        #  ser concatenados após o total pelo pdfplumber)
                        totais = _RE_CRON_TOTAL.findall(linha)
                        if not totais:
                            continue
                        total = _float_br(totais[-1])
                        if total is None:
                            continue

                        # Parcelas: todos os "VALOR - XX%" antes do último R$
                        ultimo_total = _RE_CRON_TOTAL.search(
                            linha, pos=linha.rfind("R$")
                        )
                        linha_sem_total = linha[:ultimo_total.start()] if ultimo_total else linha
                        parcelas = [
                            {
                                "valor":       _float_br(m.group(1)),
                                "percentual":  float(m.group(2)),
                            }
                            for m in _RE_CRON_PARCELA.finditer(linha_sem_total)
                            if _float_br(m.group(1)) is not None
                        ]

                        itens.append({
                            "item":     item_num,
                            "total":    total,
                            "parcelas": parcelas,
                        })

                    except Exception:
                        continue

    except Exception as e:
        logger.debug("[extrator] Erro em extrair_cronograma: %s", e)

    valor_total = round(sum(i["total"] for i in itens), 2)
    return {"valor_total": valor_total, "itens": itens}


# ---------------------------------------------------------------------------
# Ponto de entrada unificado
# ---------------------------------------------------------------------------
def detectar_e_extrair(caminho_pdf: str) -> dict | None:
    """
    Detecta automaticamente se o PDF tem texto extraível e escolhe a abordagem:
      - Texto disponível (> 100 chars na pág 1) → extrair_planilha_texto() — custo zero
      - PDF-imagem → extrair_planilha() via API Claude — avisa o custo antes
    """
    try:
        with pdfplumber.open(caminho_pdf) as pdf:
            texto_pag1 = pdf.pages[0].extract_text() or ""
    except Exception as e:
        logger.debug("[extrator] Erro ao verificar PDF: %s", e)
        return None

    if len(texto_pag1) > 100:
        logger.debug("[extrator] PDF com texto detectado (%d chars na pág 1) — usando extração por texto (custo zero)", len(texto_pag1))
        return extrair_planilha_texto(caminho_pdf)
    else:
        logger.debug("[extrator] PDF-imagem detectado — usando API Claude (custo por chamada)")
        return extrair_planilha(caminho_pdf)


# ---------------------------------------------------------------------------
# Bloco de teste
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8")

    caminho = sys.argv[1] if len(sys.argv) > 1 else "PanilhaOrcamentaria.pdf"

    print(f"Extraindo {caminho}...")
    print("=" * 60)

    resultado = detectar_e_extrair(caminho)

    print()
    if resultado:
        print(f"Órgão:                    {resultado.get('orgao', 'N/A')}")
        print(f"Obra:                     {resultado.get('obra', 'N/A')}")
        print(f"BDI:                      {resultado.get('bdi_pct')}% "
              f"({'com' if resultado.get('desonerado') else 'sem'} desoneração)")
        print(f"Referência:               {resultado.get('referencia_sinapi', 'N/A')}")
        valor = resultado.get('valor_total')
        if valor:
            print(f"Valor total:              R$ {valor:,.2f}".replace(",","X").replace(".",",").replace("X","."))
        print(f"Total de itens extraídos: {len(resultado.get('itens', []))}")
        print(f"\nPrimeiros 5 itens:")
        for item in resultado.get("itens", [])[:5]:
            print(f"  {item.get('item','?'):>5} | {str(item.get('fonte','?')):<12} | "
                  f"{str(item.get('codigo','')):<12} | {str(item.get('unidade','?')):>4} | "
                  f"{str(item.get('descricao',''))[:50]}")
    else:
        print("Falha na extração.")
