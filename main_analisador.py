"""
main_analisador.py

Entry point do Módulo Analisador — orquestra todas as análises e imprime
o relatório completo no terminal.
"""

import sys
sys.stdout.reconfigure(encoding="utf-8")

from analisador.extrator import detectar_e_extrair, extrair_cronograma
from analisador.referencia import analisar_referencias
from analisador.estrutural import (
    curva_abc,
    verificar_bdi,
    detectar_duplicatas,
    verificar_coerencia_cronograma,
)
from analisador.simulador import simular
from collectors.mercado import buscar_inteligencia_mercado

# ---------------------------------------------------------------------------
# Inputs (serão substituídos pelo frontend)
# ---------------------------------------------------------------------------
CAMINHO_PLANILHA   = "PanilhaOrcamentaria.pdf"
CAMINHO_CRONOGRAMA = "cronograma.pdf"
REGIME             = "lucro_presumido"   # simples | lucro_presumido | lucro_real
ADM_CENTRAL_PCT    = 4.0
LUCRO_DESEJADO_PCT = 8.0
DESONERADO         = False
CODIGO_IBGE        = "3508405"           # Cabreúva/SP

# ---------------------------------------------------------------------------
# Helpers de formatação
# ---------------------------------------------------------------------------
SEP_DUPLO  = "━" * 50
SEP_SIMPLES = "─" * 50


def fmt_pct(valor: float) -> str:
    return f"{valor:,.2f}%".replace(",", "X").replace(".", ",").replace("X", ".")


def _r(valor) -> str:
    """Formata valor monetário: R$ 1.234.567,89"""
    if valor is None:
        return "N/A"
    s = f"{abs(float(valor)):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {'-' if valor < 0 else ''}{s}"


def _p(valor) -> str:
    """Formata percentual BR: 23,37%"""
    if valor is None:
        return "N/A"
    return fmt_pct(float(valor))


def _t(texto, n=50) -> str:
    """Trunca string em n caracteres."""
    s = str(texto or "")
    return s[:n] + "…" if len(s) > n else s


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    # ── Extração ──────────────────────────────────────────────────────────
    print(SEP_DUPLO)
    print("LICITATECH — ANÁLISE DE PLANILHA ORÇAMENTÁRIA")
    print(SEP_DUPLO)

    dados = detectar_e_extrair(CAMINHO_PLANILHA)
    if not dados:
        print("ERRO: não foi possível extrair a planilha orçamentária.")
        sys.exit(1)

    print(f"Órgão : {_t(dados.get('orgao'), 60)}")
    print(f"Obra  : {_t(dados.get('obra'), 60)}")
    print(f"Valor : {_r(dados.get('valor_total'))}")
    desoneracao = "com desoneração" if dados.get("desonerado") else "sem desoneração"
    print(f"BDI   : {_p(dados.get('bdi_pct'))} ({desoneracao})")

    # ── Análises ──────────────────────────────────────────────────────────
    abc        = curva_abc(dados)
    bdi        = verificar_bdi(dados)
    dup        = detectar_duplicatas(dados)
    cron       = verificar_coerencia_cronograma(dados, CAMINHO_CRONOGRAMA)
    ref        = analisar_referencias(dados, desonerado=DESONERADO)
    sim        = simular(dados, REGIME, ADM_CENTRAL_PCT, LUCRO_DESEJADO_PCT)

    # ══════════════════════════════════════════════════════════════════════
    print()
    print(SEP_SIMPLES)
    print("SEÇÃO 1 — ESTRUTURA DA OBRA")
    print(SEP_SIMPLES)

    # [CURVA ABC] ----------------------------------------------------------
    print()
    print("[CURVA ABC]")
    for g, v in abc["grupos"].items():
        print(f"Grupo {g}: {v['itens']:>3} itens | {_r(v['valor'])} | {_p(v['percentual'])}")

    print(f"\nItens do Grupo A (respondem por ~80% do valor da obra):")
    grupo_a = [i for i in abc["itens_ranked"] if i["grupo"] == "A"]
    for i in grupo_a:
        banco  = str(i.get("banco") or "").strip() or "—"
        codigo = str(i.get("codigo") or "").strip() or "—"
        print(f"  rank {i['rank']:>2} | {fmt_pct(i['percentual_acumulado']):>9} acum | "
              f"{_r(i['preco_total'])} | {banco:<12} | {codigo:<12} | {_t(i['descricao'], 55)}")

    # [BDI] ----------------------------------------------------------------
    print()
    print("[BDI]")
    print(f"Declarado : {_p(bdi.get('bdi_declarado'))}")
    print(f"Faixa TCU : {_p(bdi.get('faixa_tcu_min'))} a {_p(bdi.get('faixa_tcu_max'))}")
    print(f"Status    : {bdi.get('status', 'N/A')}")
    print(f"Alerta    : {bdi.get('alerta') or '—'}")

    # [DUPLICATAS] ---------------------------------------------------------
    print()
    print("[DUPLICATAS]")
    incs = dup.get("inconsistencias", [])
    print(f"Inconsistências de preço: {len(incs)}")
    if incs:
        for inc in incs:
            print(f"  {inc['banco']} {inc['codigo']} — {_t(inc['descricao'])}")
            for oc in inc["ocorrencias"]:
                print(f"    item {oc['item']:>6} | {_r(oc['preco_unitario'])} unit | total {_r(oc['preco_total'])}")
    else:
        print("Nenhuma inconsistência encontrada.")

    # [CRONOGRAMA] ---------------------------------------------------------
    print()
    print("[CRONOGRAMA]")
    if "erro" in cron:
        print(f"Erro: {cron['erro']}")
    else:
        print(f"Valor planilha   : {_r(cron['valor_planilha'])}")
        print(f"Valor cronograma : {_r(cron['valor_cronograma'])}")
        dif = cron['diferenca_absoluta']
        print(f"Diferença        : {_r(dif)} ({_p(cron['diferenca_pct'])})")
        print(f"Coerente         : {'Sim' if cron['coerente'] else 'Não'}")
        print(f"Itens ausentes   : {len(cron['itens_ausentes_cronograma'])}")
        print(f"Alerta           : {cron.get('alerta') or '—'}")

    # ══════════════════════════════════════════════════════════════════════
    print()
    print(SEP_SIMPLES)
    print("SEÇÃO 2 — COMPARAÇÃO COM REFERÊNCIA")
    print(SEP_SIMPLES)

    s = ref["sumario"]
    pc = s["por_classificacao"]

    # [COBERTURA SINAPI] ---------------------------------------------------
    print()
    print("[COBERTURA SINAPI]")
    print(f"Total itens       : {s['total_itens']}")
    cobertos = s["total_itens"] - pc["sem_referencia"]["itens"]
    print(f"Cobertos (SINAPI) : {cobertos} itens | {_r(s['valor_coberto'])} | {_p(s['cobertura_pct'])}")
    print(f"Sem referência    : {pc['sem_referencia']['itens']} itens | {_r(pc['sem_referencia']['valor'])}")

    # [CLASSIFICAÇÃO] ------------------------------------------------------
    print()
    print("[CLASSIFICAÇÃO]")
    print(f"Superfaturados    : {pc['superfaturado']['itens']:>3} itens | {_r(pc['superfaturado']['valor'])}")
    print(f"Dentro da faixa   : {pc['dentro_da_faixa']['itens']:>3} itens | {_r(pc['dentro_da_faixa']['valor'])}")
    print(f"Abaixo            : {pc['abaixo']['itens']:>3} itens | {_r(pc['abaixo']['valor'])}")

    # [ALERTAS GRUPO A] ----------------------------------------------------
    print()
    print("[ALERTAS GRUPO A]")
    alertas_a = s["alertas_grupo_a"]
    if alertas_a:
        for a in alertas_a:
            sinal = "+" if a['desvio_pct'] >= 0 else ""
            print(f"  {sinal}{fmt_pct(a['desvio_pct'])}  {a['banco']}  {_t(a['descricao'])}")
            print(f"    Planilha: {_r(a['preco_planilha'])} | SINAPI: {_r(a['preco_sinapi'])}")
    else:
        print("Nenhum alerta no Grupo A.")

    # ══════════════════════════════════════════════════════════════════════
    print()
    print(SEP_SIMPLES)
    print("SEÇÃO 3 — SIMULADOR")
    print(SEP_SIMPLES)

    inp = sim["inputs"]
    cus = sim["custos"]

    # [COMPOSIÇÃO DO BDI] -------------------------------------------------
    from analisador.simulador import _PIS_COFINS, _CSLL_IRPJ, _ISS
    regime_key = inp["regime"]
    margem     = cus["margem_disponivel_pct"]

    csll_nota = "embutido no Simples" if regime_key == "simples" else "tributos sobre lucro"

    print()
    print("[COMPOSIÇÃO DO BDI]")
    print("Como o BDI mínimo é calculado:")
    print("  O BDI precisa cobrir todos os custos indiretos + impostos + lucro.")
    print("  Abaixo do BDI mínimo, a empresa opera no prejuízo.")
    print()
    print(f"  Impostos obrigatórios (regime: {regime_key}):")
    print(f"    ISS              : {_p(_ISS)}  — imposto municipal sobre serviço (fixo 5% — verificar município)")
    print(f"    PIS/COFINS       : {_p(_PIS_COFINS[regime_key])}  — contribuições federais sobre receita")
    print(f"    CSLL/IRPJ        : {_p(_CSLL_IRPJ[regime_key])}  — {csll_nota}")
    print(f"    Total impostos   : {_p(cus['total_impostos_pct'])}")
    print()
    print(f"  Custos indiretos informados:")
    print(f"    Adm. central     : {_p(cus['adm_central_pct'])}  — estrutura da empresa (escritório, equipe administrativa)")
    print(f"    Lucro desejado   : {_p(cus['lucro_desejado_pct'])}  — margem pretendida sobre o custo direto")
    print()
    print(f"  {'─' * 45}")
    print(f"  BDI mínimo necessário : {_p(cus['bdi_minimo_pct'])}  (impostos + adm. central + lucro)")
    print(f"  BDI declarado edital  : {_p(cus['bdi_declarado_pct'])}  (usado pelo projetista para compor os preços)")
    if margem >= 0:
        sinal_txt = "folga para competir"
    else:
        sinal_txt = "insuficiente para o lucro desejado"
    sinal_margem = "+" if margem >= 0 else ""
    print(f"  Margem disponível     : {sinal_margem}{fmt_pct(margem)}  ({sinal_txt})")
    print()
    print("  O que isso significa:")
    if margem >= 0:
        print(f"    O edital foi orçado com BDI acima do seu mínimo necessário.")
        print(f"    Você tem {_p(margem)} de folga — pode dar até {_p(sim['desconto_maximo_pct'])} de desconto")
        print(f"    e ainda atingir o lucro desejado.")
    else:
        print(f"    O edital foi orçado com BDI abaixo do seu mínimo necessário para {_p(cus['lucro_desejado_pct'])} de lucro.")
        print(f"    Para fechar a conta, você pode: reduzir o lucro desejado, reduzir adm. central,")
        print(f"    ou verificar se seu regime tributário é o mais adequado.")

    # [CENÁRIOS DE DESCONTO] ----------------------------------------------
    print()
    print("[CENÁRIOS DE DESCONTO]")
    print(f"  {'Desc%':>6}  {'Proposta':>16}  {'BDI efetivo':>12}  {'Lucro%':>7}  {'Lucro R$':>14}  Viável")
    print("  " + "─" * 70)
    for c in sim["cenarios"]:
        viavel = "✓" if c["viavel"] else "✗"
        print(f"  {fmt_pct(c['desconto_pct']):>8}  {_r(c['valor_proposta']):>16}  "
              f"{_p(c['bdi_efetivo_pct']):>12}  {_p(c['lucro_pct']):>7}  "
              f"{_r(c['lucro_valor']):>14}  {viavel}")
    print()
    print(f"Desconto máximo viável: {_p(sim['desconto_maximo_pct'])}")

    # ══════════════════════════════════════════════════════════════════════
    print()
    print(SEP_SIMPLES)
    print("SEÇÃO 4 — INTELIGÊNCIA DE MERCADO")
    print(SEP_SIMPLES)

    mercado = buscar_inteligencia_mercado(
        objeto_edital=dados.get("obra", ""),
        codigo_ibge=CODIGO_IBGE,
    )

    if not mercado:
        print("\nDados indisponíveis — rode scripts/ingerir_pncp.py para popular o banco local.")
    else:
        sp      = mercado["sp_completo"]
        meso    = mercado.get("mesorregiao")
        por_ano = mercado.get("por_ano", [])
        ranking = mercado.get("mesorregiao_ranking", [])

        # [SP — ESTADO COMPLETO] -------------------------------------------
        print()
        print("[SP — ESTADO COMPLETO]")
        print(f"Categoria         : {mercado['categoria']}")
        print(f"Contratos válidos : {sp['total_contratos']}")
        print(f"Desconto mediano  : {_p(sp['desconto_mediano_pct'])}")
        print(f"Faixa comum       : {_p(sp['desconto_p25_pct'])} a {_p(sp['desconto_p75_pct'])}  (P25 a P75)")
        print(f"Min / Max         : {_p(sp['menor_desconto_pct'])} / {_p(sp['maior_desconto_pct'])}")

        if por_ano:
            print()
            print("Evolução anual:")
            for entry in por_ano:
                print(f"  {entry['ano']}: {entry['total']:>3} contratos | mediana {_p(entry['desconto_mediano'])}")

        if ranking:
            print()
            print("Top mesorregiões:")
            for i, entry in enumerate(ranking, 1):
                print(f"  {i}. {entry['mesorregiao']:<35} — {entry['total']:>3} contratos | mediana {_p(entry['desconto_mediano'])}")

        # [MESORREGIÃO] ----------------------------------------------------
        print()
        if meso is None:
            print("[MESORREGIÃO]")
            print("Dados insuficientes para esta mesorregião.")
        else:
            print(f"[MESORREGIÃO — {meso['nome'].upper()}]")
            print(f"Contratos válidos : {meso['total_contratos']}")
            print(f"Desconto mediano  : {_p(meso['desconto_mediano_pct'])}")
            print(f"Faixa comum       : {_p(meso['desconto_p25_pct'])} a {_p(meso['desconto_p75_pct'])}  (P25 a P75)")
            print(f"Min / Max         : {_p(meso['menor_desconto_pct'])} / {_p(meso['maior_desconto_pct'])}")

    print()
    print(SEP_DUPLO)


if __name__ == "__main__":
    main()
