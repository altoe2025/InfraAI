import unicodedata
import requests
from datetime import datetime, timedelta


URL = "https://pncp.gov.br/api/consulta/v1/contratacoes/publicacao"

PALAVRAS_CHAVE = [
    "pavimentacao", "obra", "infraestrutura", "saneamento",
    "construcao", "reforma", "viaduto", "ponte", "drenagem", "terraplanagem",
]


def _normalizar(texto: str) -> str:
    """Remove acentos e converte para minúsculas."""
    sem_acento = unicodedata.normalize("NFD", texto)
    sem_acento = "".join(c for c in sem_acento if unicodedata.category(c) != "Mn")
    return sem_acento.lower()


def _e_infraestrutura(edital: dict) -> bool:
    objeto = _normalizar(edital.get("objetoCompra") or "")
    return any(palavra in objeto for palavra in PALAVRAS_CHAVE)


MODALIDADES = {
    4: "Concorrência",
    6: "Pregão Eletrônico",
}


def _buscar_por_modalidade(modalidade: int, params_base: dict, cnpj: str = None) -> dict | None:
    params = {**params_base, "codigoModalidadeContratacao": modalidade}
    try:
        response = requests.get(URL, params=params, timeout=10)
        response.raise_for_status()
        resultados = response.json().get("data", [])
        for edital in resultados:
            # Validação client-side: a API ignora cnpjOrgao em alguns casos
            if cnpj and edital.get("orgaoEntidade", {}).get("cnpj") != cnpj:
                continue
            if _e_infraestrutura(edital):
                return edital
    except Exception as e:
        print(f"Erro ao buscar modalidade {modalidade}: {e}")
    return None


def buscar_um_edital(cnpj: str = None):
    hoje = datetime.today()
    trinta_dias_atras = hoje - timedelta(days=30)

    params_base = {
        "dataInicial": trinta_dias_atras.strftime("%Y%m%d"),
        "dataFinal": hoje.strftime("%Y%m%d"),
        "uf": "SP",
        "pagina": 1,
        "tamanhoPagina": 10,
    }

    if cnpj:
        params_base["cnpjOrgao"] = cnpj

    for codigo, nome in MODALIDADES.items():
        edital = _buscar_por_modalidade(codigo, params_base, cnpj)
        if edital:
            print(f"Edital encontrado na modalidade {codigo} ({nome}).")
            return edital

    print("Nenhum edital de infraestrutura encontrado nos últimos 10 resultados de cada modalidade.")
    return None
