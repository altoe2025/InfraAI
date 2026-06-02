import requests, json

cnpj = "45298569000113"
numero_controle = "45298569000113-1-000004/2024"

r = requests.get(
    "https://pncp.gov.br/api/consulta/v1/contratos",
    params={
        "cnpjOrgao": cnpj,
        "dataInicial": "20240101",
        "dataFinal": "20241231",
        "pagina": 1,
        "tamanhoPagina": 50
    },
    timeout=20
)

print("Status:", r.status_code)
data = r.json()
print(f"Total contratos: {len(data.get('data', []))}")

encontrou = False
for c in data.get("data", []):
    if c.get("numeroControlePncpCompra") == numero_controle:
        print("\nENCONTROU:")
        print(json.dumps(c, indent=2, ensure_ascii=False)[:500])
        encontrou = True
        break

if not encontrou:
    print("\nNao encontrou. numeroControlePncpCompra disponiveis:")
    for c in data.get("data", [])[:5]:
        print(" ", c.get("numeroControlePncpCompra"))
