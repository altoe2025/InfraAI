import re
from pathlib import Path

import pandas as pd

CEIS_PATH = Path(__file__).resolve().parent.parent / "data" / "20260529_CEIS.csv"

# Cache do DataFrame para não reler o arquivo a cada consulta
_df_ceis: pd.DataFrame | None = None


def _normalizar_cnpj(valor: str) -> str:
    return re.sub(r"[\.\-/]", "", str(valor or "")).strip()


def _carregar_ceis() -> pd.DataFrame | None:
    global _df_ceis
    if _df_ceis is not None:
        return _df_ceis
    if not CEIS_PATH.exists():
        print(f"AVISO: arquivo CEIS não encontrado em {CEIS_PATH}")
        return None
    _df_ceis = pd.read_csv(
        CEIS_PATH,
        sep=";",
        encoding="latin-1",
        dtype=str,
        quotechar='"',
    )
    # Normalizar coluna de CNPJ para busca rápida
    _df_ceis["_cnpj_norm"] = _df_ceis["CPF OU CNPJ DO SANCIONADO"].apply(_normalizar_cnpj)
    return _df_ceis


def buscar_sancoes(cnpj: str) -> list | None:
    df = _carregar_ceis()
    if df is None:
        return None

    cnpj_norm = _normalizar_cnpj(cnpj)
    # Só CNPJs têm 14 dígitos; CPFs têm 11 — filtrar apenas PJ
    mask = (df["_cnpj_norm"] == cnpj_norm) & (df["TIPO DE PESSOA"] == "J")
    encontrados = df[mask]

    resultado = []
    for _, row in encontrados.iterrows():
        resultado.append({
            "tipo":              row.get("CATEGORIA DA SANÇÃO", ""),
            "data_inicio":       row.get("DATA INÍCIO SANÇÃO", ""),
            "data_fim":          row.get("DATA FINAL SANÇÃO", ""),
            "orgao_sancionador": row.get("ÓRGÃO SANCIONADOR", ""),
        })
    return resultado
