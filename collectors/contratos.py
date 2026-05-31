import re
import requests
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta


URL = "https://pncp.gov.br/api/consulta/v1/contratos"
PAGINAS_AMOSTRA = 2      # 2 x 200 = até 400 contratos para análise de aditivos
TAMANHO_AMOSTRA = 200


def buscar_historico_contratos(cnpj: str, dias: int = 365) -> list:
    """
    Busca os 10 contratos mais recentes via PNCP.
    Usa PNCP pois o Portal da Transparência só cobre órgãos federais (código SIAFI).
    """
    hoje = datetime.today()
    params = {
        "cnpjOrgao":     cnpj,
        "dataInicial":   (hoje - timedelta(days=dias)).strftime("%Y%m%d"),
        "dataFinal":     hoje.strftime("%Y%m%d"),
        "pagina":        1,
        "tamanhoPagina": 10,
    }
    try:
        response = requests.get(URL, params=params, timeout=15)
        response.raise_for_status()
        return [_extrair(c) for c in response.json().get("data", [])]
    except Exception as e:
        print(f"Erro ao buscar contratos: {e}")
        return []


def buscar_aditivos(cnpj: str, dias: int = 365) -> dict | None:
    """
    Analisa aditivos nos contratos do órgão.
    Percorre até PAGINAS_AMOSTRA páginas de 200 registros para montar o resumo.
    """
    hoje = datetime.today()
    params_base = {
        "cnpjOrgao":     cnpj,
        "dataInicial":   (hoje - timedelta(days=dias)).strftime("%Y%m%d"),
        "dataFinal":     hoje.strftime("%Y%m%d"),
        "tamanhoPagina": TAMANHO_AMOSTRA,
    }

    todos = []
    try:
        for pagina in range(1, PAGINAS_AMOSTRA + 1):
            r = requests.get(URL, params={**params_base, "pagina": pagina}, timeout=15)
            r.raise_for_status()
            body = r.json()
            dados = body.get("data", [])
            todos.extend(dados)
            if pagina >= body.get("totalPaginas", 1):
                break

        total = len(todos)
        if total == 0:
            return None

        com_aditivo = [c for c in todos if (c.get("numeroRetificacao") or 0) > 0]
        n_aditivos  = len(com_aditivo)

        top = max(todos, key=lambda c: c.get("numeroRetificacao") or 0)

        return {
            "total_contratos":     total,
            "com_aditivos":        n_aditivos,
            "percentual":          round(n_aditivos / total * 100, 1),
            "maior_aditivo": {
                "objeto":       top.get("objetoContrato"),
                "valor_inicial": top.get("valorInicial"),
                "valor_atual":  top.get("valorGlobal"),
                "qtd_aditivos": top.get("numeroRetificacao", 0),
            },
        }
    except Exception as e:
        print(f"Erro ao buscar aditivos: {e}")
        return None


_PALAVRAS_INFRA = {
    "pavimentação", "pavimentacao", "recapeamento", "asfalto", "cbuq",
    "drenagem", "terraplenagem", "viária", "viaria", "calçada", "calcada",
    "meio-fio", "obras viárias",
    "fresagem", "tapa-buraco", "restauração de vias", "restauracao de vias",
    "reconstrução", "reconstrucao", "bueiro", "galeria de águas", "galeria de aguas",
    "sarjeta", "pavimento", "pista", "via pública", "via publica", "obra de arte",
    "ponte", "viaduto", "contenção", "contencao", "talude", "muro de arrimo",
    "urbanização", "urbanizacao", "infraestrutura urbana",
}


_RE_CONTRATO = re.compile(r"(\d+)-(\d+)-(\d+)/(\d+)")


def buscar_fornecedores_infra(cnpj: str, anos: int = 3) -> dict | None:
    # A API do PNCP rejeita janelas maiores que 365 dias; iteramos ano a ano.
    hoje = datetime.today()
    todos = []
    anos_com_dados: list[int] = []
    try:
        for ano_offset in range(anos):
            data_fim    = hoje - timedelta(days=ano_offset * 365)
            data_ini    = data_fim - timedelta(days=364)
            params_base = {
                "cnpjOrgao":     cnpj,
                "dataInicial":   data_ini.strftime("%Y%m%d"),
                "dataFinal":     data_fim.strftime("%Y%m%d"),
                "tamanhoPagina": 200,
            }
            registros_janela = 0
            for pagina in range(1, 3):  # até 2 x 200 = 400 por janela anual
                r = requests.get(URL, params={**params_base, "pagina": pagina}, timeout=15)
                if r.status_code == 204 or not r.text.strip():
                    break
                r.raise_for_status()
                try:
                    body = r.json()
                except Exception:
                    break
                dados = body.get("data", [])
                todos.extend(dados)
                registros_janela += len(dados)
                if pagina >= body.get("totalPaginas", 1):
                    break
            if registros_janela > 0:
                anos_com_dados.append(data_fim.year)
    except Exception as e:
        print(f"Erro ao buscar fornecedores de infra: {e}")
        return None

    def _eh_infra(contrato: dict) -> bool:
        objeto = (contrato.get("objetoContrato") or "").lower()
        return any(palavra in objeto for palavra in _PALAVRAS_INFRA)

    infra = [c for c in todos if _eh_infra(c)]

    if not infra:
        return {
            "total_contratos_infra": 0,
            "janela_anos":           anos,
            "anos_com_dados":        anos_com_dados,
            "cobertura_real_anos":   len(anos_com_dados),
            "fornecedores":          [],
        }

    # Agrupa por CNPJ do fornecedor (niFornecedor / nomeRazaoSocialFornecedor)
    contratos_por_ni: dict[str, list[dict]] = {}
    agrupado: dict[str, dict] = {}
    for c in infra:
        ni = c.get("niFornecedor") or ""
        if ni not in agrupado:
            agrupado[ni] = {
                "nome":            c.get("nomeRazaoSocialFornecedor", ""),
                "cnpj":            ni,
                "total_contratos": 0,
                "valor_total":     0.0,
                "tem_aditivos":    False,
            }
            contratos_por_ni[ni] = []
        agrupado[ni]["total_contratos"] += 1
        agrupado[ni]["valor_total"]     += float(c.get("valorInicial") or 0)
        contratos_por_ni[ni].append(c)

    top5 = sorted(agrupado.values(), key=lambda x: x["total_contratos"], reverse=True)[:5]

    # Consulta aditivos pelo endpoint real: /orgaos/{cnpj}/contratos/{ano}/{sequencial}/aditivos
    # numeroControlePNCP formato: "CNPJ-tipo-sequencial/ano"
    def _tem_aditivos(contrato: dict) -> bool:
        num = contrato.get("numeroControlePNCP") or ""
        m = _RE_CONTRATO.match(num)
        if not m:
            return False
        cnpj_orgao, _, sequencial, ano = m.groups()
        url_adi = (
            f"https://pncp.gov.br/api/pncp/v1/orgaos/{cnpj_orgao}"
            f"/contratos/{ano}/{sequencial}/aditivos"
        )
        try:
            r = requests.get(url_adi, timeout=10)
            if r.status_code == 204 or not r.text.strip():
                return False
            r.raise_for_status()
            return len(r.json()) > 0
        except Exception:
            return False

    for fornecedor in top5:
        contratos = contratos_por_ni.get(fornecedor["cnpj"], [])
        with ThreadPoolExecutor(max_workers=5) as pool:
            fornecedor["tem_aditivos"] = any(pool.map(_tem_aditivos, contratos))

    return {
        "total_contratos_infra": len(infra),
        "janela_anos":           anos,
        "anos_com_dados":        anos_com_dados,
        "cobertura_real_anos":   len(anos_com_dados),
        "fornecedores":          top5,
    }


def _extrair(c: dict) -> dict:
    return {
        "numero":        c.get("numeroContratoEmpenho") or c.get("numeroControlePNCP"),
        "objeto":        c.get("objetoContrato"),
        "valor_inicial": c.get("valorInicial"),
        "valor_atual":   c.get("valorGlobal"),
        "data_inicio":   c.get("dataVigenciaInicio"),
        "data_fim":      c.get("dataVigenciaFim"),
        "qtd_aditivos":  c.get("numeroRetificacao", 0),
        "fornecedor":    c.get("nomeRazaoSocialFornecedor"),
    }
