import requests, json

r = requests.get(
    "https://pncp.gov.br/api/consulta/v1/contratos",
    params={
        "uf": "SP",
        "dataInicial": "20260101",
        "dataFinal": "20260602",
        "pagina": 1,
        "tamanhoPagina": 10
    },
    timeout=20
)

print("Status:", r.status_code)
data = r.json()
print("Total páginas:", data.get("totalPaginas"))
print("Total registros:", data.get("totalRegistros"))
if data.get("data"):
    print("UF do primeiro:", data["data"][0].get("unidadeOrgao", {}).get("ufSigla"))
    print("UF do último:", data["data"][-1].get("unidadeOrgao", {}).get("ufSigla"))
