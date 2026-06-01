"""
analisador/estrutural.py

Análises estruturais de planilhas orçamentárias:
  - curva_abc() — classificação ABC por valor acumulado
"""


def curva_abc(dados_extraidos: dict) -> dict:
    """
    Classifica os itens da planilha orçamentária em grupos A, B e C
    com base no valor acumulado (método de Pareto / curva ABC).

    Parâmetros:
        dados_extraidos — dict retornado por detectar_e_extrair(), com chave "itens".
            Cada item deve conter: "item", "codigo", "descricao", "fonte"/"banco", "total".

    Critérios de classificação:
        Grupo A — itens que acumulam até  80% do valor total (poucos itens, alto impacto)
        Grupo B — próximos 15% (80% a 95%)
        Grupo C — últimos 5% (restantes)

    Retorno:
        dict com:
          "valor_total"   — soma dos totais de todos os itens com valor
          "grupos"        — sumário A/B/C com contagem, valor e percentual
          "itens_ranked"  — lista completa ordenada por preco_total decrescente,
                            enriquecida com rank, percentual individual, acumulado e grupo
    """
    itens_raw = dados_extraidos.get("itens", [])

    # Normaliza e filtra itens com valor positivo
    itens_validos = []
    for raw in itens_raw:
        total = raw.get("total") or raw.get("preco_total") or 0.0
        try:
            total = float(total)
        except (TypeError, ValueError):
            total = 0.0
        if total <= 0:
            continue
        banco = (raw.get("fonte") or raw.get("banco") or "").strip().upper()
        itens_validos.append({
            "item":        str(raw.get("item") or ""),
            "codigo":      str(raw.get("codigo") or ""),
            "descricao":   str(raw.get("descricao") or ""),
            "banco":       banco,
            "preco_total": total,
        })

    valor_total = sum(i["preco_total"] for i in itens_validos)

    # Ordenar por valor decrescente
    itens_ordenados = sorted(itens_validos, key=lambda x: x["preco_total"], reverse=True)

    # Calcular percentuais e grupos
    grupos: dict[str, dict] = {
        "A": {"itens": 0, "valor": 0.0, "percentual": 0.0},
        "B": {"itens": 0, "valor": 0.0, "percentual": 0.0},
        "C": {"itens": 0, "valor": 0.0, "percentual": 0.0},
    }

    itens_ranked = []
    acumulado = 0.0

    for rank, item in enumerate(itens_ordenados, start=1):
        pct_individual = (item["preco_total"] / valor_total * 100) if valor_total else 0.0
        acumulado += item["preco_total"]
        pct_acumulado = (acumulado / valor_total * 100) if valor_total else 0.0

        # Grupo determinado pelo acumulado ANTES de adicionar este item,
        # exceto se for o primeiro — garante que itens que cruzam o limiar
        # ficam no grupo correto.
        pct_antes = ((acumulado - item["preco_total"]) / valor_total * 100) if valor_total else 0.0
        if pct_antes < 80:
            grupo = "A"
        elif pct_antes < 95:
            grupo = "B"
        else:
            grupo = "C"

        grupos[grupo]["itens"] += 1
        grupos[grupo]["valor"] += item["preco_total"]

        itens_ranked.append({
            "rank":                  rank,
            "item":                  item["item"],
            "codigo":                item["codigo"],
            "descricao":             item["descricao"],
            "banco":                 item["banco"],
            "preco_total":           round(item["preco_total"], 2),
            "percentual_individual": round(pct_individual, 2),
            "percentual_acumulado":  round(pct_acumulado, 2),
            "grupo":                 grupo,
        })

    # Calcular percentual de cada grupo sobre o total
    for g in grupos.values():
        g["percentual"] = round((g["valor"] / valor_total * 100) if valor_total else 0.0, 2)
        g["valor"]      = round(g["valor"], 2)

    return {
        "valor_total":  round(valor_total, 2),
        "grupos":       grupos,
        "itens_ranked": itens_ranked,
    }


def verificar_bdi(dados_extraidos: dict) -> dict:
    """
    Verifica se o BDI declarado na planilha está dentro da faixa TCU
    para obras de pavimentação urbana.

    Faixa de referência: 18% a 28% (Acórdão TCU 2622/2013).

    Parâmetros:
        dados_extraidos — dict retornado por detectar_e_extrair(), com chaves
                          "bdi_pct" (float) e "desonerado" (bool).

    Retorno:
        dict com bdi_declarado, desonerado, faixa TCU, status e alerta.
        Se bdi_pct ausente, retorna status "sem_dados".
    """
    FAIXA_MIN = 18.0
    FAIXA_MAX = 28.0

    bdi = dados_extraidos.get("bdi_pct")
    if bdi is None:
        return {
            "bdi_declarado":  None,
            "desonerado":     dados_extraidos.get("desonerado", False),
            "faixa_tcu_min":  FAIXA_MIN,
            "faixa_tcu_max":  FAIXA_MAX,
            "dentro_da_faixa": False,
            "status":         "sem_dados",
            "alerta":         "BDI não encontrado na planilha.",
        }

    try:
        bdi = float(bdi)
    except (TypeError, ValueError):
        return {
            "bdi_declarado":  None,
            "desonerado":     dados_extraidos.get("desonerado", False),
            "faixa_tcu_min":  FAIXA_MIN,
            "faixa_tcu_max":  FAIXA_MAX,
            "dentro_da_faixa": False,
            "status":         "sem_dados",
            "alerta":         "BDI inválido — não foi possível converter para número.",
        }

    desonerado     = bool(dados_extraidos.get("desonerado", False))
    dentro_da_faixa = FAIXA_MIN <= bdi <= FAIXA_MAX

    if bdi > FAIXA_MAX:
        status = "acima"
        alerta = (
            f"BDI de {bdi:.2f}% está acima do limite TCU ({FAIXA_MAX:.0f}%). "
            f"Risco de superfaturamento nos custos indiretos. "
            f"Referência: Acórdão TCU 2622/2013."
        )
    elif bdi < FAIXA_MIN:
        status = "abaixo"
        alerta = (
            f"BDI de {bdi:.2f}% está abaixo do mínimo TCU ({FAIXA_MIN:.0f}%). "
            f"Pode indicar subdeclaração de encargos ou erro na planilha. "
            f"Referência: Acórdão TCU 2622/2013."
        )
    else:
        status = "ok"
        alerta = None

    return {
        "bdi_declarado":   bdi,
        "desonerado":      desonerado,
        "faixa_tcu_min":   FAIXA_MIN,
        "faixa_tcu_max":   FAIXA_MAX,
        "dentro_da_faixa": dentro_da_faixa,
        "status":          status,
        "alerta":          alerta,
    }


def detectar_duplicatas(dados_extraidos: dict) -> dict:
    """
    Detecta itens com mesmo código (banco + codigo) mas preços unitários
    diferentes entre seções — sinal de irregularidade no orçamento.

    Repetições do mesmo código com preço unitário idêntico são ignoradas
    (padrão normal em obras divididas por trechos/ruas).

    Parâmetros:
        dados_extraidos — dict retornado por detectar_e_extrair(), com chave "itens".
                          Itens sem código (vazio ou None) são ignorados.

    Retorno:
        dict com chave "inconsistencias" — lista vazia se tudo ok (resultado normal).
    """
    itens = dados_extraidos.get("itens", [])

    # Agrupar por (banco, codigo)
    grupos: dict[tuple, list] = {}
    for item in itens:
        banco  = (item.get("fonte") or item.get("banco") or "").strip().upper()
        codigo = str(item.get("codigo") or "").strip()
        if not codigo:
            continue

        chave = (banco, codigo)
        if chave not in grupos:
            grupos[chave] = []

        item_num = str(item.get("item") or "")

        preco_unit = item.get("preco_unitario") or item.get("preco_com_bdi")
        try:
            preco_unit = round(float(preco_unit), 2) if preco_unit is not None else None
        except (TypeError, ValueError):
            preco_unit = None

        preco_total = item.get("total") or item.get("preco_total") or 0.0
        try:
            preco_total = round(float(preco_total), 2)
        except (TypeError, ValueError):
            preco_total = 0.0

        grupos[chave].append({
            "item":           item_num,
            "descricao":      str(item.get("descricao") or ""),
            "preco_unitario": preco_unit,
            "preco_total":    preco_total,
        })

    inconsistencias: list[dict] = []

    for (banco, codigo), ocorrencias in grupos.items():
        if len(ocorrencias) < 2:
            continue

        precos = [o["preco_unitario"] for o in ocorrencias if o["preco_unitario"] is not None]

        # Ignorar se todos os preços são idênticos
        if len(set(precos)) <= 1:
            continue

        inconsistencias.append({
            "banco":     banco,
            "codigo":    codigo,
            "descricao": ocorrencias[0]["descricao"],
            "ocorrencias": [
                {
                    "item":           o["item"],
                    "preco_unitario": o["preco_unitario"],
                    "preco_total":    o["preco_total"],
                }
                for o in ocorrencias
            ],
        })

    return {"inconsistencias": inconsistencias}


def verificar_coerencia_cronograma(dados_planilha: dict, caminho_cronograma: str) -> dict:
    """
    Compara o cronograma físico financeiro com a planilha orçamentária.

    Verifica se os valores totais batem (tolerância de 3% para truncamentos
    de PDF) e identifica itens presentes em um documento mas ausentes no outro.

    Parâmetros:
        dados_planilha    — dict retornado por detectar_e_extrair(), com chaves
                            "valor_total" e "itens".
        caminho_cronograma — caminho para o PDF do cronograma físico financeiro.

    Retorno:
        dict com comparação de valores, listas de divergências e alerta textual.
        Retorna {"erro": "cronograma_nao_extraido"} se a extração falhar.
    """
    from analisador.extrator import extrair_cronograma

    TOLERANCIA_PCT = 3.0

    cronograma = extrair_cronograma(caminho_cronograma)
    if not cronograma or not cronograma.get("itens"):
        return {"erro": "cronograma_nao_extraido"}

    valor_planilha   = float(dados_planilha.get("valor_total") or 0.0)
    valor_cronograma = float(cronograma.get("valor_total") or 0.0)
    diferenca_abs    = round(valor_planilha - valor_cronograma, 2)
    diferenca_pct    = round((diferenca_abs / valor_planilha * 100) if valor_planilha else 0.0, 2)
    coerente         = abs(diferenca_pct) <= TOLERANCIA_PCT

    # Índices por número de item
    idx_planilha   = {
        str(i.get("item", "")): i
        for i in dados_planilha.get("itens", [])
        if i.get("item")
    }
    idx_cronograma = {
        str(i.get("item", "")): i
        for i in cronograma.get("itens", [])
        if i.get("item")
    }

    itens_ausentes_cronograma = [
        {
            "item":      num,
            "descricao": str(idx_planilha[num].get("descricao", "")),
            "valor":     float(idx_planilha[num].get("total") or 0.0),
        }
        for num in sorted(set(idx_planilha) - set(idx_cronograma))
    ]

    itens_extras_cronograma = [
        {
            "item":  num,
            "valor": float(idx_cronograma[num].get("total") or 0.0),
        }
        for num in sorted(set(idx_cronograma) - set(idx_planilha))
    ]

    if not coerente:
        alerta = (
            f"Divergência de {diferenca_pct:+.2f}% entre planilha "
            f"(R$ {valor_planilha:,.2f}) e cronograma (R$ {valor_cronograma:,.2f}). "
            f"Tolerância máxima: {TOLERANCIA_PCT:.0f}%."
        )
    elif itens_ausentes_cronograma:
        alerta = (
            f"{len(itens_ausentes_cronograma)} item(ns) da planilha ausente(s) no cronograma: "
            + ", ".join(i["item"] for i in itens_ausentes_cronograma)
            + ". Pode ser truncamento de PDF ou item omitido intencionalmente."
        )
    else:
        alerta = None

    return {
        "valor_planilha":            round(valor_planilha, 2),
        "valor_cronograma":          round(valor_cronograma, 2),
        "diferenca_absoluta":        diferenca_abs,
        "diferenca_pct":             diferenca_pct,
        "coerente":                  coerente,
        "tolerancia_pct":            TOLERANCIA_PCT,
        "itens_ausentes_cronograma": itens_ausentes_cronograma,
        "itens_extras_cronograma":   itens_extras_cronograma,
        "alerta":                    alerta,
    }


def curva_s(caminho_cronograma: str) -> dict:
    """
    Analisa a distribuição temporal dos desembolsos do cronograma físico financeiro.
    Detecta concentração anormal de valores nos períodos finais da obra.

    Cada item do cronograma possui uma lista de parcelas ordenadas por posição
    temporal (posição 0 = período 1, posição 1 = período 2, etc.).

    Alerta de concentração: se os últimos 3 períodos concentram mais de 40%
    do valor total, pode indicar planejamento irreal ou manipulação de cronograma.

    Parâmetros:
        caminho_cronograma — caminho para o PDF do cronograma físico financeiro.

    Retorno:
        dict com distribuição por período, concentração final e alerta.
        Retorna {"erro": "cronograma_nao_extraido"} se a extração falhar.
    """
    from analisador.extrator import extrair_cronograma

    LIMIAR_CONCENTRACAO = 40.0

    cronograma = extrair_cronograma(caminho_cronograma)
    if not cronograma or not cronograma.get("itens"):
        return {"erro": "cronograma_nao_extraido"}

    # Acumular valores por posição de parcela (índice 0-based = período 1)
    desembolso_por_periodo: dict[int, float] = {}
    for item in cronograma["itens"]:
        for pos, parcela in enumerate(item.get("parcelas", [])):
            valor = parcela.get("valor") or 0.0
            desembolso_por_periodo[pos] = desembolso_por_periodo.get(pos, 0.0) + valor

    if not desembolso_por_periodo:
        return {"erro": "cronograma_nao_extraido"}

    valor_total   = sum(desembolso_por_periodo.values())
    total_periodos = max(desembolso_por_periodo.keys()) + 1  # 0-based → count

    # Montar lista de períodos em ordem, preenchendo lacunas com zero
    periodos = []
    acumulado = 0.0
    for pos in range(total_periodos):
        valor = round(desembolso_por_periodo.get(pos, 0.0), 2)
        acumulado += valor
        pct      = round((valor    / valor_total * 100) if valor_total else 0.0, 2)
        pct_acum = round((acumulado / valor_total * 100) if valor_total else 0.0, 2)
        periodos.append({
            "periodo":              pos + 1,
            "valor":                valor,
            "percentual":           pct,
            "percentual_acumulado": pct_acum,
        })

    # Concentração dos últimos 3 períodos
    ultimos_3 = sum(p["valor"] for p in periodos[-3:])
    concentracao_final = round((ultimos_3 / valor_total * 100) if valor_total else 0.0, 2)
    alerta_concentracao = concentracao_final > LIMIAR_CONCENTRACAO

    alerta = (
        f"Concentração anormal: {concentracao_final:.1f}% do valor total nos últimos "
        f"3 períodos (limite: {LIMIAR_CONCENTRACAO:.0f}%). "
        f"Pode indicar planejamento irreal ou manipulação do cronograma."
    ) if alerta_concentracao else None

    return {
        "total_periodos":       total_periodos,
        "valor_total":          round(valor_total, 2),
        "periodos":             periodos,
        "concentracao_final":   concentracao_final,
        "alerta_concentracao":  alerta_concentracao,
        "alerta":               alerta,
    }
