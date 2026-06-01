"""
analisador/referencia.py

Compara itens de uma planilha orçamentária extraída com os preços da
tabela SINAPI local, calcula desvios e classifica os itens.
"""

import logging
from analisador.sinapi import buscar_preco_sinapi

logger = logging.getLogger(__name__)


def analisar_referencias(dados_extraidos: dict, desonerado: bool = False) -> dict:
    """
    Compara os itens SINAPI de uma planilha orçamentária com a tabela SINAPI local.

    Parâmetros:
        dados_extraidos — dict retornado por detectar_e_extrair(), com chave "itens".
        desonerado      — se True, usa tabela CCD (com desoneração); padrão False (CSD).

    Retorno:
        dict com:
          "sumario" — totais, cobertura SINAPI, contagem por classificação, alertas grupo A
          "itens"   — lista completa de itens enriquecida com preco_sinapi, desvio_pct,
                      classificacao e grupo_abc
    """
    itens_raw = dados_extraidos.get("itens", [])
    valor_total_planilha = dados_extraidos.get("valor_total") or 0.0

    # Se valor_total não veio no cabeçalho, soma os totais dos itens
    if not valor_total_planilha:
        valor_total_planilha = sum(i.get("total") or 0 for i in itens_raw)

    # ------------------------------------------------------------------
    # Passo 1 — Buscar referência SINAPI por item
    # ------------------------------------------------------------------
    itens_enriquecidos = []

    for idx, item in enumerate(itens_raw, start=1):
        if idx % 20 == 0:
            logger.info("Processando item %d de %d...", idx, len(itens_raw))

        try:
            banco         = (item.get("fonte") or item.get("banco") or "").strip().upper()
            codigo        = str(item.get("codigo") or "").strip()
            descricao     = str(item.get("descricao") or "")
            unidade       = str(item.get("unidade") or "")
            preco_plan    = item.get("preco_unitario") or item.get("preco_com_bdi")
            preco_total   = item.get("total") or 0.0

            preco_sinapi  = None
            desvio_pct    = None
            classificacao = "sem_referencia"

            if banco == "SINAPI" and codigo:
                ref = buscar_preco_sinapi(codigo, desonerado=desonerado)
                if ref:
                    preco_sinapi = ref["preco_sp"]
                    if preco_plan and preco_sinapi:
                        desvio_pct = (preco_plan - preco_sinapi) / preco_sinapi * 100
                        if desvio_pct > 10:
                            classificacao = "superfaturado"
                        elif desvio_pct < -10:
                            classificacao = "abaixo"
                        else:
                            classificacao = "dentro_da_faixa"
                else:
                    logger.warning("Código SINAPI %s não encontrado na tabela.", codigo)

            itens_enriquecidos.append({
                "codigo":        codigo,
                "descricao":     descricao,
                "banco":         banco,
                "unidade":       unidade,
                "preco_planilha": preco_plan,
                "preco_sinapi":  preco_sinapi,
                "desvio_pct":    desvio_pct,
                "classificacao": classificacao,
                "preco_total":   preco_total,  # temporário para ABC — removido depois
                "grupo_abc":     "",           # preenchido no passo 2
            })

        except Exception as exc:
            logger.warning("Erro ao processar item %d (%s): %s", idx, item.get("descricao","?"), exc)
            continue

    # ------------------------------------------------------------------
    # Passo 2 — Curva ABC
    # ------------------------------------------------------------------
    total_acumulado = sum(i["preco_total"] for i in itens_enriquecidos)
    ordenados_por_valor = sorted(
        range(len(itens_enriquecidos)),
        key=lambda i: itens_enriquecidos[i]["preco_total"],
        reverse=True,
    )

    acum = 0.0
    limite_a = total_acumulado * 0.80
    limite_b = total_acumulado * 0.95   # 80% + 15%

    for pos in ordenados_por_valor:
        acum += itens_enriquecidos[pos]["preco_total"]
        if acum <= limite_a:
            itens_enriquecidos[pos]["grupo_abc"] = "A"
        elif acum <= limite_b:
            itens_enriquecidos[pos]["grupo_abc"] = "B"
        else:
            itens_enriquecidos[pos]["grupo_abc"] = "C"

    # ------------------------------------------------------------------
    # Passo 3 — Montar sumário
    # ------------------------------------------------------------------
    por_class: dict[str, dict] = {
        "superfaturado":   {"itens": 0, "valor": 0.0},
        "dentro_da_faixa": {"itens": 0, "valor": 0.0},
        "abaixo":          {"itens": 0, "valor": 0.0},
        "sem_referencia":  {"itens": 0, "valor": 0.0},
    }
    valor_coberto = 0.0
    alertas_grupo_a = []

    for item in itens_enriquecidos:
        cl = item["classificacao"]
        vt = item["preco_total"]
        if cl in por_class:
            por_class[cl]["itens"] += 1
            por_class[cl]["valor"] += vt
        if cl != "sem_referencia":
            valor_coberto += vt
        if item["grupo_abc"] == "A" and item["desvio_pct"] is not None and abs(item["desvio_pct"]) > 10:
            alertas_grupo_a.append({
                "descricao":      item["descricao"],
                "banco":          item["banco"],
                "preco_planilha": item["preco_planilha"],
                "preco_sinapi":   item["preco_sinapi"],
                "desvio_pct":     item["desvio_pct"],
            })

    cobertura_pct = (valor_coberto / valor_total_planilha * 100) if valor_total_planilha else 0.0

    # Remover campo auxiliar preco_total dos itens finais
    itens_finais = [
        {k: v for k, v in i.items() if k != "preco_total"}
        for i in itens_enriquecidos
    ]

    return {
        "sumario": {
            "total_itens":           len(itens_finais),
            "valor_total_planilha":  valor_total_planilha,
            "valor_coberto":         valor_coberto,
            "cobertura_pct":         cobertura_pct,
            "por_classificacao":     por_class,
            "alertas_grupo_a":       alertas_grupo_a,
        },
        "itens": itens_finais,
    }
