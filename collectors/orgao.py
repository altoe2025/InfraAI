from concurrent.futures import ThreadPoolExecutor
from collectors.pncp import buscar_um_edital
from collectors.obrasgov import buscar_obra_paralisada
from collectors.tcesp import buscar_iegm
from collectors.contratos import buscar_aditivos


def analisar_orgao(cnpj: str, codigo_ibge: str = None) -> dict:
    with ThreadPoolExecutor(max_workers=4) as executor:
        future_edital   = executor.submit(buscar_um_edital, cnpj)
        future_obra     = executor.submit(buscar_obra_paralisada, cnpj)
        future_iegm     = executor.submit(buscar_iegm, codigo_ibge) if codigo_ibge else None
        future_aditivos = executor.submit(buscar_aditivos, cnpj)

    return {
        "edital":          future_edital.result(),
        "obra_paralisada": future_obra.result(),
        "iegm":            future_iegm.result() if future_iegm else None,
        "aditivos":        future_aditivos.result(),
    }
