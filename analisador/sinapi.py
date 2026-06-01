"""
analisador/sinapi.py

Consulta de preços SINAPI para o estado de SP.

Fonte: SINAPI_Referência_2026_04.xlsx
  - Aba 'Analítico': código real + descrição (coluna de código legível aqui)
  - Aba 'CSD': preços sem desoneração — col índice 54 = SP
  - Aba 'CCD': preços com desoneração  — col índice 54 = SP

Cruzamento: join inner por descrição exata entre Analítico e CSD/CCD.
Cache em memória: cada regime é carregado uma única vez por processo.
"""

import os
import pandas as pd

# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------
_BASE_DIR      = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SINAPI_PATH    = os.path.join(_BASE_DIR, "data", "sinapi", "SINAPI_Referência_2026_04.xlsx")
MES_REFERENCIA = "04/2026"

# Cache global — duas entradas, uma por regime
_df_sinapi_sd: pd.DataFrame | None = None   # sem desoneração (CSD)
_df_sinapi_cd: pd.DataFrame | None = None   # com desoneração  (CCD)


# ---------------------------------------------------------------------------
# Carregamento e cache
# ---------------------------------------------------------------------------
def _carregar_tabela_sinapi(desonerado: bool = False) -> pd.DataFrame:
    """
    Carrega e cruza as abas Analítico + CSD (ou CCD se desonerado=True).
    Cada regime é cacheado separadamente.
    """
    global _df_sinapi_sd, _df_sinapi_cd

    if desonerado:
        if _df_sinapi_cd is not None:
            return _df_sinapi_cd
        aba_precos = "CCD"
    else:
        if _df_sinapi_sd is not None:
            return _df_sinapi_sd
        aba_precos = "CSD"

    # --- Aba Analítico (header=8 → colunas ficam Unnamed: 0..7) ---
    # Estrutura confirmada por inspeção:
    #   col 0 = Grupo | col 1 = Código | col 2 = Tipo Item | col 3 = Cód. Item
    #   col 4 = Descrição | col 5 = Unidade | col 6 = Coeficiente | col 7 = Situação
    df_analitico = pd.read_excel(
        SINAPI_PATH,
        sheet_name="Analítico",
        header=8,
        engine="openpyxl",
    )

    # Filtrar só linhas-cabeçalho das composições (Tipo Item == NaN)
    cabecalhos = df_analitico[df_analitico.iloc[:, 2].isna()].copy()
    cabecalhos = cabecalhos.iloc[:, [1, 4, 5]].copy()
    cabecalhos.columns = ["codigo", "descricao", "unidade"]
    cabecalhos = cabecalhos.dropna(subset=["descricao"])
    cabecalhos["codigo"] = cabecalhos["codigo"].astype(str).str.strip()

    # --- Aba de preços CSD ou CCD (header=9 → linha 10 do Excel é o cabeçalho) ---
    # col índice 2 = Descrição | col índice 54 = Custo SP (confirmado em ambas as abas)
    df_precos = pd.read_excel(
        SINAPI_PATH,
        sheet_name=aba_precos,
        header=9,
        engine="openpyxl",
    )
    colunas = df_precos.columns.tolist()
    df_precos = df_precos.rename(columns={
        colunas[2]:  "descricao",
        colunas[54]: "preco_sp",
    })
    precos = (
        df_precos[["descricao", "preco_sp"]]
        .dropna(subset=["descricao"])
        .drop_duplicates(subset=["descricao"], keep="first")
    )

    # --- Merge inner por descrição exata ---
    merged = cabecalhos.merge(precos, on="descricao", how="inner")
    merged = merged[["codigo", "descricao", "unidade", "preco_sp"]].copy()
    merged["preco_sp"] = pd.to_numeric(merged["preco_sp"], errors="coerce")

    if desonerado:
        _df_sinapi_cd = merged
    else:
        _df_sinapi_sd = merged

    return merged


# ---------------------------------------------------------------------------
# API pública
# ---------------------------------------------------------------------------
def buscar_preco_sinapi(codigo: str | int, desonerado: bool = False) -> dict | None:
    """
    Retorna preço SP para o código SINAPI informado.

    Parâmetros:
        codigo     — código SINAPI (ex: 94267 ou "94267")
        desonerado — False = CSD (sem desoneração, padrão)
                     True  = CCD (com desoneração)
    """
    df = _carregar_tabela_sinapi(desonerado)
    codigo_str = str(codigo).strip()
    linha = df[df["codigo"] == codigo_str]
    if linha.empty:
        return None
    r = linha.iloc[0]
    return {
        "codigo":         r["codigo"],
        "descricao":      r["descricao"],
        "unidade":        r["unidade"],
        "preco_sp":       float(r["preco_sp"]),
        "mes_referencia": MES_REFERENCIA,
        "regime":         "com desoneração" if desonerado else "sem desoneração",
    }


def buscar_por_descricao(
    texto: str,
    desonerado: bool = False,
    limite: int = 5,
) -> list[dict]:
    """
    Retorna até `limite` composições cuja descrição contenha `texto`
    (busca case-insensitive).

    Útil quando o código SINAPI não está disponível na planilha.
    """
    df = _carregar_tabela_sinapi(desonerado)
    mascara = df["descricao"].str.contains(texto.upper(), case=False, na=False)
    resultado = df[mascara].head(limite)
    regime = "com desoneração" if desonerado else "sem desoneração"
    return [
        {
            "codigo":         row["codigo"],
            "descricao":      row["descricao"],
            "unidade":        row["unidade"],
            "preco_sp":       float(row["preco_sp"]),
            "mes_referencia": MES_REFERENCIA,
            "regime":         regime,
        }
        for _, row in resultado.iterrows()
    ]


def info_tabela() -> dict:
    """
    Retorna informações gerais sobre a tabela SINAPI carregada.
    Usa o regime sem desoneração (CSD) como referência de contagem.
    """
    df = _carregar_tabela_sinapi(desonerado=False)
    return {
        "arquivo":           os.path.basename(SINAPI_PATH),
        "mes_referencia":    MES_REFERENCIA,
        "total_composicoes": len(df),
    }
