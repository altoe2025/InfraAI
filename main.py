import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.stdout.reconfigure(encoding="utf-8")

from collectors.pncp      import buscar_um_edital
from collectors.obrasgov  import buscar_obra_paralisada
from collectors.tcesp     import buscar_iegm
from collectors.contratos import buscar_aditivos, buscar_fornecedores_infra
from collectors.empresa   import analisar_fornecedores
from collectors.mercado   import buscar_inteligencia_mercado

# ---------------------------------------------------------------------------
# Parâmetros de entrada
# ---------------------------------------------------------------------------
CNPJ        = "51885242000140"   # Prefeitura Municipal de Campinas — SP
CODIGO_IBGE = "3509502"

SEP  = "=" * 60
SEP2 = "-" * 60


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _reais(valor) -> str:
    if valor is None:
        return "Não informado"
    return f"R$ {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _pct(valor) -> str:
    if valor is None:
        return "N/A"
    return f"{valor:.1f}%"


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    t_inicio = time.time()

    print(SEP)
    print(f"  ANÁLISE DO ÓRGÃO — CNPJ {CNPJ}")
    print(SEP)
    print()

    # --- Coleta paralela das 5 fontes ---
    tarefas = {
        "edital":       lambda: buscar_um_edital(CNPJ),
        "obra":         lambda: buscar_obra_paralisada(CNPJ),
        "iegm":         lambda: buscar_iegm(CODIGO_IBGE),
        "aditivos":     lambda: buscar_aditivos(CNPJ),
        "fornecedores": lambda: buscar_fornecedores_infra(CNPJ, anos=3),
    }

    resultados = {}
    with ThreadPoolExecutor(max_workers=6) as executor:
        futures = {executor.submit(fn): nome for nome, fn in tarefas.items()}
        for future in as_completed(futures):
            nome = futures[future]
            try:
                resultados[nome] = future.result()
            except Exception as e:
                print(f"  [ERRO] {nome}: {e}")
                resultados[nome] = None

    edital       = resultados.get("edital")
    obra         = resultados.get("obra")
    iegm         = resultados.get("iegm")
    aditivos     = resultados.get("aditivos")
    res_forn     = resultados.get("fornecedores")

    # --- Enriquecimento sequencial pós-paralelo ---
    fornecedores_enriquecidos = None
    if res_forn and res_forn.get("fornecedores"):
        fornecedores_enriquecidos = analisar_fornecedores(res_forn["fornecedores"])

    inteligencia = None
    if edital:
        objeto_edital = edital.get("objetoCompra", "")
        if objeto_edital:
            inteligencia = buscar_inteligencia_mercado(objeto_edital)

    # -----------------------------------------------------------------------
    # BLOCO 1 — Edital
    # -----------------------------------------------------------------------
    print("EDITAL ENCONTRADO — PNCP")
    if edital is None:
        print("  Nenhum edital de infraestrutura encontrado para este órgão.")
    else:
        print(f"  Número:  {edital.get('numeroControlePNCP', 'N/A')}")
        print(f"  Objeto:  {edital.get('objetoCompra', 'N/A')}")
        print(f"  Valor:   {_reais(edital.get('valorTotalEstimado'))}")
        print(f"  Data:    {edital.get('dataPublicacaoPncp', 'N/A')}")
    print()

    # -----------------------------------------------------------------------
    # BLOCO 2 — IEG-M
    # -----------------------------------------------------------------------
    print("IEG-M — EFETIVIDADE DA GESTÃO")
    if iegm is None:
        print("  IEG-M indisponível — servidor TCE-SP instável. Tente novamente mais tarde.")
    else:
        print(f"  Município:      {iegm.get('municipio', 'N/A')}")
        print(f"  Ano:            {iegm.get('ano', 'N/A')}")
        print(f"  Índice Geral:   {iegm.get('indice_geral', 'N/A')}")
        print(f"  Classificação:  {iegm.get('classificacao', 'N/A')}")
    print()

    # -----------------------------------------------------------------------
    # BLOCO 3 — Obras paralisadas
    # -----------------------------------------------------------------------
    print("OBRAS PARALISADAS")
    if obra is None:
        print("  Nenhuma obra paralisada encontrada para este órgão.")
    else:
        fontes = obra.get("fontesDeRecurso", [])
        valor  = sum(f.get("valorInvestimentoPrevisto") or 0 for f in fontes) or None
        pct    = obra.get("percentualExecucaoFisica")
        print(f"  Nome:      {obra.get('nome', 'N/A')}")
        print(f"  Município: {obra.get('municipio', 'N/A')} / {obra.get('uf', 'N/A')}")
        print(f"  Valor:     {_reais(valor)}")
        print(f"  Execução:  {f'{pct}%' if pct is not None else 'Não informado'}")
        print(f"  Situação:  {obra.get('situacao', 'N/A')}")
    print()

    # -----------------------------------------------------------------------
    # BLOCO 4 — Aditivos
    # -----------------------------------------------------------------------
    print("ADITIVOS — últimos 365 dias")
    if aditivos is None:
        print("  Não foi possível analisar aditivos.")
    else:
        print(f"  Total analisado: {aditivos.get('total_contratos', 0)} contratos")
        print(f"  Com aditivos:    {aditivos.get('com_aditivos', 0)} ({_pct(aditivos.get('percentual'))})")
    print()

    print(SEP2)
    print()

    # -----------------------------------------------------------------------
    # BLOCO 5 — Histórico de fornecedores + sanções
    # -----------------------------------------------------------------------
    anos_cob = res_forn.get("cobertura_real_anos", 0) if res_forn else 0
    print(f"HISTÓRICO DO ÓRGÃO — contratos de infra (últimos {anos_cob} ano(s) com dados)")
    if res_forn is None:
        print("  Não foi possível buscar histórico de fornecedores.")
    elif not res_forn.get("fornecedores"):
        print("  Nenhum fornecedor de infra encontrado.")
    else:
        anos_str = ", ".join(str(a) for a in res_forn.get("anos_com_dados", []))
        print(f"  Cobertura: {anos_str}")
        print(f"  Total contratos infra: {res_forn.get('total_contratos_infra', 0)}")
        print()
        lista = fornecedores_enriquecidos or res_forn["fornecedores"]
        for i, f in enumerate(lista, 1):
            sancoes_count = f.get("sancoes_count", 0)
            if f.get("tem_sancao"):
                sancao_txt = f"⚠  {sancoes_count} sanção(ões) encontrada(s)"
                mais_rec   = f.get("sancao_mais_recente") or {}
                if mais_rec:
                    sancao_txt += f" | mais recente: {mais_rec.get('tipo','N/A')} ({mais_rec.get('data_inicio','?')} a {mais_rec.get('data_fim','?')})"
            else:
                sancao_txt = "OK Nenhuma sanção no CEIS"
            print(f"  {i}. {f.get('nome', 'N/A')} ({f.get('cnpj', 'N/A')})")
            print(f"     Contratos: {f.get('total_contratos', 0)} | Valor: {_reais(f.get('valor_total'))}")
            print(f"     Sanções:   {sancao_txt}")
            print()
    print()

    print(SEP2)
    print()

    # -----------------------------------------------------------------------
    # BLOCO 6 — Inteligência de mercado
    # -----------------------------------------------------------------------
    print("INTELIGÊNCIA DE MERCADO")
    if inteligencia is None:
        print("  Dados de mercado indisponíveis — rode scripts/ingerir_pncp.py primeiro.")
    else:
        tipo = inteligencia.get("tipo_obra", "N/A")
        print(f"  Tipo de obra: {tipo} em SP")
        print(f"  Base: {inteligencia.get('nota_cobertura', '')}")
        print(f"  Desconto mediano:  {_pct(inteligencia.get('desconto_mediano_pct'))}")
        print(f"  Faixa:             {_pct(inteligencia.get('desconto_minimo_pct'))} a {_pct(inteligencia.get('desconto_maximo_pct'))}")
        print(f"  Acréscimos:        {inteligencia.get('acrescimos_count', 0)} contratos ({_pct(inteligencia.get('acrescimos_pct_total'))})")
        valor_edital = edital.get("valorTotalEstimado") if edital else None
        if valor_edital:
            desc = inteligencia.get("desconto_mediano_pct") or 0
            proposta = valor_edital * (1 - desc / 100)
            print()
            print(f"  Valor estimado do edital:     {_reais(valor_edital)}")
            print(f"  Proposta com desconto mediano ({_pct(desc)}): {_reais(proposta)}")
    print()

    print(SEP)
    t_total = time.time() - t_inicio
    print(f"  Tempo total de execução: {t_total:.1f}s")
    print(SEP)


if __name__ == "__main__":
    main()
