"""
analisador/simulador.py

Simula BDI mínimo necessário e cenários de desconto a partir dos dados
da planilha orçamentária e dos parâmetros tributários/financeiros da empresa.
"""

# ---------------------------------------------------------------------------
# Alíquotas hardcodadas — podem mudar no futuro
# ---------------------------------------------------------------------------
_ISS = 5.0  # fixo por enquanto — varia por município

_PIS_COFINS: dict[str, float] = {
    "simples":          3.65,
    "lucro_presumido":  3.65,
    "lucro_real":       9.25,
}

_CSLL_IRPJ: dict[str, float] = {
    "simples":          0.0,   # embutido no Simples Nacional
    "lucro_presumido":  4.80,
    "lucro_real":       4.80,
}

_REGIMES_VALIDOS = frozenset(_PIS_COFINS.keys())
_CENARIOS_DESCONTO = [0.0, 2.0, 5.0, 8.0, 10.0, 15.0]


# ---------------------------------------------------------------------------
# Função principal
# ---------------------------------------------------------------------------
def simular(
    dados_planilha: dict,
    regime: str,
    adm_central_pct: float,
    lucro_desejado_pct: float,
) -> dict:
    """
    Calcula o BDI mínimo necessário e simula cenários de desconto para
    uma proposta em licitação pública.

    Parâmetros:
        dados_planilha      — dict retornado por detectar_e_extrair(), com chaves
                              "valor_total" e "bdi_pct".
        regime              — regime tributário da empresa:
                              "simples" | "lucro_presumido" | "lucro_real"
        adm_central_pct     — % de administração central sobre o custo direto
                              (ex: 4.0 para 4%)
        lucro_desejado_pct  — % de lucro desejado sobre o custo direto
                              (ex: 8.0 para 8%)

    Retorna:
        dict com inputs, decomposição de custos, desconto máximo (ponto de
        equilíbrio) e lista de cenários de desconto simulados.

    Raises:
        ValueError: se regime não for um dos valores aceitos.
    """
    regime = regime.lower().strip()
    if regime not in _REGIMES_VALIDOS:
        raise ValueError(
            f"Regime inválido: '{regime}'. "
            f"Use um de: {sorted(_REGIMES_VALIDOS)}"
        )

    # ------------------------------------------------------------------
    # 1. Extrair dados da planilha
    # ------------------------------------------------------------------
    valor_total   = float(dados_planilha.get("valor_total") or 0.0)
    bdi_declarado = float(dados_planilha.get("bdi_pct")    or 0.0)

    custo_direto = valor_total / (1 + bdi_declarado / 100) if bdi_declarado else valor_total

    # ------------------------------------------------------------------
    # 2. Calcular impostos pelo regime
    # ------------------------------------------------------------------
    total_impostos_pct = _ISS + _PIS_COFINS[regime] + _CSLL_IRPJ[regime]

    # ------------------------------------------------------------------
    # 3. BDI mínimo e margem disponível
    # ------------------------------------------------------------------
    bdi_minimo_pct       = adm_central_pct + total_impostos_pct + lucro_desejado_pct
    margem_disponivel_pct = bdi_declarado - bdi_minimo_pct

    # ------------------------------------------------------------------
    # 4. Desconto máximo (ponto de equilíbrio — lucro == 0)
    # ------------------------------------------------------------------
    # No ponto de equilíbrio, lucro_desejado é zerado:
    #   bdi_equilibrio = adm_central + impostos (sem lucro)
    #   desconto_max = 1 - (1 + bdi_equilibrio/100) / (1 + bdi_declarado/100)
    bdi_equilibrio    = adm_central_pct + total_impostos_pct
    desconto_max_pct  = round(
        (1 - (1 + bdi_equilibrio / 100) / (1 + bdi_declarado / 100)) * 100,
        2,
    )

    # ------------------------------------------------------------------
    # 5. Cenários de desconto
    # ------------------------------------------------------------------
    cenarios = []
    for desconto_pct in _CENARIOS_DESCONTO:
        valor_proposta  = valor_total * (1 - desconto_pct / 100)
        bdi_efetivo_pct = (valor_proposta / custo_direto - 1) * 100 if custo_direto else 0.0
        lucro_pct       = bdi_efetivo_pct - adm_central_pct - total_impostos_pct
        lucro_valor     = custo_direto * lucro_pct / 100
        cenarios.append({
            "desconto_pct":    round(desconto_pct, 2),
            "valor_proposta":  round(valor_proposta, 2),
            "bdi_efetivo_pct": round(bdi_efetivo_pct, 2),
            "lucro_pct":       round(lucro_pct, 2),
            "lucro_valor":     round(lucro_valor, 2),
            "viavel":          lucro_pct >= 0,
        })

    return {
        "inputs": {
            "regime":             regime,
            "adm_central_pct":    adm_central_pct,
            "lucro_desejado_pct": lucro_desejado_pct,
            "iss_pct":            _ISS,
            "nota_iss":           "ISS fixo em 5% — verificar alíquota do município do edital",
        },
        "custos": {
            "valor_total_edital":   round(valor_total, 2),
            "custo_direto":         round(custo_direto, 2),
            "bdi_declarado_pct":    round(bdi_declarado, 2),
            "total_impostos_pct":   round(total_impostos_pct, 2),
            "adm_central_pct":      round(adm_central_pct, 2),
            "lucro_desejado_pct":   round(lucro_desejado_pct, 2),
            "bdi_minimo_pct":       round(bdi_minimo_pct, 2),
            "margem_disponivel_pct": round(margem_disponivel_pct, 2),
        },
        "desconto_maximo_pct": desconto_max_pct,
        "cenarios":            cenarios,
    }
