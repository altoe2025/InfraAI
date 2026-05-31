from concurrent.futures import ThreadPoolExecutor, as_completed

from collectors.sancoes import buscar_sancoes


def _sancao_mais_recente(sancoes: list) -> dict | None:
    com_data = [s for s in sancoes if s.get("dataInicioSancao")]
    if not com_data:
        return None
    mais_recente = max(com_data, key=lambda s: s["dataInicioSancao"])
    return {
        "tipo":              mais_recente.get("tipoPena"),
        "data_inicio":       mais_recente.get("dataInicioSancao"),
        "data_fim":          mais_recente.get("dataFimSancao"),
        "orgao_sancionador": mais_recente.get("orgaoSancionador"),
    }


def _enriquecer(fornecedor: dict) -> dict:
    try:
        sancoes = buscar_sancoes(fornecedor.get("cnpj", ""))
    except Exception:
        sancoes = []
    fornecedor["tem_sancao"]        = bool(sancoes)
    fornecedor["sancoes_count"]     = len(sancoes)
    fornecedor["sancao_mais_recente"] = _sancao_mais_recente(sancoes)
    return fornecedor


def analisar_fornecedores(fornecedores: list) -> list:
    if not fornecedores:
        return []

    resultados = [None] * len(fornecedores)

    with ThreadPoolExecutor(max_workers=3) as executor:
        futures = {
            executor.submit(_enriquecer, dict(f)): i
            for i, f in enumerate(fornecedores)
        }
        for future in as_completed(futures):
            idx = futures[future]
            try:
                resultados[idx] = future.result()
            except Exception:
                original = dict(fornecedores[idx])
                original["tem_sancao"]          = False
                original["sancoes_count"]        = 0
                original["sancao_mais_recente"]  = None
                resultados[idx] = original

    return resultados
