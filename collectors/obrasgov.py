import requests


URL = "https://api.obrasgov.gestao.gov.br/obrasgov/api/projeto-investimento"


def _cnpj_presente(obra: dict, cnpj: str) -> bool:
    """Verifica se o CNPJ aparece em tomadores ou executores."""
    cnpj_int = int(cnpj)
    for lista in (obra.get("tomadores", []), obra.get("executores", [])):
        if any(e.get("codigo") == cnpj_int for e in lista):
            return True
    return False


def buscar_obra_paralisada(cnpj: str = None):
    # Quando há filtro por CNPJ, buscamos mais registros para compensar
    # a ausência de filtro nativo na API.
    tamanho = 50 if cnpj else 1

    params = {
        "uf": "SP",
        "situacao": "Paralisada",
        "pagina": 0,
        "tamanhoPagina": tamanho,
    }

    try:
        response = requests.get(URL, params=params, timeout=20)
        response.raise_for_status()
        resultados = response.json().get("content", [])

        if cnpj:
            resultados = [o for o in resultados if _cnpj_presente(o, cnpj)]

        if not resultados:
            print("Nenhuma obra paralisada encontrada.")
            return None
        return resultados[0]
    except Exception as e:
        print(f"Erro ao buscar obra paralisada: {e}")
        return None
