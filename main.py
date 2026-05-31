from collectors.orgao import analisar_orgao
from collectors.contratos import buscar_fornecedores_infra


def _fmt_reais(valor) -> str:
    if valor is None:
        return "Não informado"
    return f"R$ {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def imprimir_edital(edital: dict):
    numero    = edital.get("numeroControlePNCP", "N/A")
    orgao     = edital.get("orgaoEntidade", {}).get("razaoSocial", "N/A")
    objeto    = edital.get("objetoCompra", "N/A")
    valor     = edital.get("valorTotalEstimado")
    publicado = edital.get("dataPublicacaoPncp", "N/A")

    print("=" * 60)
    print("           EDITAL ENCONTRADO — PNCP")
    print("=" * 60)
    print(f"  Número:      {numero}")
    print(f"  Órgão:       {orgao}")
    print(f"  Objeto:      {objeto}")
    print(f"  Valor est.:  {_fmt_reais(valor)}")
    print(f"  Publicação:  {publicado}")
    print("=" * 60)


def imprimir_obra(obra: dict):
    nome      = obra.get("nome", "N/A")
    situacao  = obra.get("situacao", "N/A")
    uf        = obra.get("uf", "N/A")

    executores = obra.get("executores", [])
    orgao = executores[0].get("nome", "Não informado") if executores else "Não informado"

    fontes = obra.get("fontesDeRecurso", [])
    valor = sum(f.get("valorInvestimentoPrevisto") or 0 for f in fontes) or None

    percentual = obra.get("percentualExecucaoFisica")
    percentual_fmt = f"{percentual}%" if percentual is not None else "Não informado"

    municipio        = obra.get("municipio", "Não informado")
    data_atualizacao = obra.get("dataSituacao", "N/A")

    print("=" * 60)
    print("        OBRA PARALISADA — OBRASGOV.BR")
    print("=" * 60)
    print(f"  Nome:        {nome}")
    print(f"  Município:   {municipio} / {uf}")
    print(f"  Órgão:       {orgao}")
    print(f"  Valor prev.: {_fmt_reais(valor)}")
    print(f"  Execução:    {percentual_fmt}")
    print(f"  Situação:    {situacao}")
    print(f"  Atualização: {data_atualizacao}")
    print("=" * 60)


def imprimir_iegm(iegm: dict):
    print("=" * 60)
    print("         IEG-M — TCE-SP / EFETIVIDADE DA GESTÃO")
    print("=" * 60)
    print(f"  Município:      {iegm.get('municipio', 'N/A')}")
    print(f"  Ano:            {iegm.get('ano', 'N/A')}")
    print(f"  Índice Geral:   {iegm.get('indice_geral', 'N/A')}")
    print(f"  Classificação:  {iegm.get('classificacao', 'N/A')}")
    print("=" * 60)


def imprimir_aditivos(resumo: dict):
    maior = resumo.get("maior_aditivo", {})
    objeto = (maior.get("objeto") or "N/A")[:70]

    print("=" * 60)
    print("      ANÁLISE DE ADITIVOS — PNCP (últimos 365 dias)")
    print("=" * 60)
    print(f"  Total analisado:   {resumo['total_contratos']} contratos")
    print(f"  Com aditivos:      {resumo['com_aditivos']} ({resumo['percentual']}%)")
    print(f"  Maior aditivo:     {maior.get('qtd_aditivos', 0)} aditivo(s)")
    print(f"  Objeto:            {objeto}")
    print(f"  Valor inicial:     {_fmt_reais(maior.get('valor_inicial'))}")
    print(f"  Valor atual:       {_fmt_reais(maior.get('valor_atual'))}")
    print("=" * 60)


def main():
    cnpj        = "51885242000140"  # Prefeitura de Campinas
    codigo_ibge = "3509502"

    print("=" * 60)
    print(f"   ANÁLISE DO ÓRGÃO — CNPJ {cnpj}")
    print("=" * 60)
    print()

    resultado = analisar_orgao(cnpj, codigo_ibge=codigo_ibge)

    edital = resultado["edital"]
    if edital is None:
        print("Nenhum edital de infraestrutura encontrado para este órgão.")
    else:
        imprimir_edital(edital)

    print()

    obra = resultado["obra_paralisada"]
    if obra is None:
        print("Nenhuma obra paralisada encontrada para este órgão.")
    else:
        imprimir_obra(obra)

    print()

    iegm = resultado["iegm"]
    if iegm is None:
        print("IEG-M não disponível para este órgão.")
    else:
        imprimir_iegm(iegm)

    print()

    aditivos = resultado["aditivos"]
    if aditivos is None:
        print("Não foi possível analisar aditivos.")
    else:
        imprimir_aditivos(aditivos)


def imprimir_fornecedores_infra(resultado: dict):
    print("=" * 60)
    print("   FORNECEDORES DE INFRA — PNCP (últimos 3 anos)")
    print("=" * 60)
    print(f"  Total contratos de infra: {resultado['total_contratos_infra']}")
    print(f"  Janela analisada:         {resultado['janela_anos']} anos")
    fornecedores = resultado.get("fornecedores", [])
    if not fornecedores:
        print("  Nenhum fornecedor encontrado.")
    else:
        print()
        for i, f in enumerate(fornecedores, 1):
            aditivos = "Sim" if f["tem_aditivos"] else "Não"
            print(f"  {i}. {f['nome']}")
            print(f"     CNPJ:            {f['cnpj']}")
            print(f"     Contratos:       {f['total_contratos']}")
            print(f"     Valor total:     {_fmt_reais(f['valor_total'])}")
            print(f"     Tem aditivos:    {aditivos}")
            print()
    print("=" * 60)


if __name__ == "__main__":
    main()

    print()
    print("=" * 60)
    print("   TESTE — buscar_fornecedores_infra")
    print("=" * 60)
    infra = buscar_fornecedores_infra("51885242000140")
    if infra is None:
        print("Erro ao buscar fornecedores de infra.")
    else:
        imprimir_fornecedores_infra(infra)
