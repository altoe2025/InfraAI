import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from collectors.contratos import _PALAVRAS_INFRA


BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH  = BASE_DIR / "data" / "pncp_infra.db"

_NORMALIZAR = {
    "pavimentacao": "pavimentação",
    "viaria":       "viária",
    "urbanizacao":  "urbanização",
    "contencao":    "contenção",
    "calcada":      "calçada",
    "cbuq":         "recapeamento",
    "asfalto":      "recapeamento",
    "fresagem":     "recapeamento",
    "tapa-buraco":  "recapeamento",
    "pavimento":    "pavimentação",
    "meio-fio":     "calçada",
    "sarjeta":      "drenagem",
    "bueiro":       "drenagem",
    "galeria":      "drenagem",
    "talude":       "contenção",
    "muro de arrimo": "contenção",
}


def _mediana(lst: list) -> float:
    s = sorted(lst)
    n = len(s)
    mid = n // 2
    return s[mid] if n % 2 else (s[mid - 1] + s[mid]) / 2


def buscar_inteligencia_mercado(objeto_edital: str, uf: str = "SP", meses: int = 24) -> dict | None:
    # Verificar banco
    if not DB_PATH.exists():
        print("Banco local nao encontrado. Rode scripts/ingerir_pncp.py primeiro.")
        return None

    # Palavras-chave que batem com o objeto
    objeto_lower = objeto_edital.lower()
    keywords = [p for p in _PALAVRAS_INFRA if p in objeto_lower]
    if not keywords:
        keywords = objeto_lower.split()[:3]

    tipo_obra = max(keywords, key=len)

    data_corte = (datetime.today() - timedelta(days=meses * 30)).strftime("%Y-%m-%d")
    placeholders = ",".join("?" * len(keywords))

    conn = sqlite3.connect(DB_PATH)
    try:
        # Verificar se a tabela tem registros
        total_banco = conn.execute("SELECT COUNT(*) FROM contratacoes_infra").fetchone()[0]
        if total_banco == 0:
            print("Banco local nao encontrado. Rode scripts/ingerir_pncp.py primeiro.")
            return None

        rows = conn.execute(
            f"""
            SELECT desconto_pct, valor_estimado, valor_homologado,
                   orgao_nome, municipio_nome, objeto, numero_controle
            FROM contratacoes_infra
            WHERE categoria IN ({placeholders})
              AND uf = ?
              AND data_publicacao >= ?
              AND desconto_pct IS NOT NULL
            """,
            (*keywords, uf, data_corte),
        ).fetchall()
    finally:
        conn.close()

    if not rows:
        return None

    descontos    = []
    acrescimos   = []
    exemplos_raw = []

    for desconto_pct, estimado, homologado, orgao, municipio, objeto, numero in rows:
        if desconto_pct >= 0:
            descontos.append(desconto_pct)
        else:
            acrescimos.append(desconto_pct)
        exemplos_raw.append({
            "orgao":            orgao or "",
            "municipio":        municipio or "",
            "objeto":           objeto or "",
            "valor_estimado":   estimado,
            "valor_homologado": homologado,
            "desconto_pct":     round(desconto_pct, 2),
            "numero_controle":  numero or "",
        })

    pcts_desc = descontos or [0.0]
    n = len(rows)
    exemplos = sorted(exemplos_raw, key=lambda x: x["desconto_pct"], reverse=True)[:3]

    amostra_confiavel = n >= 10
    nota_cobertura = (
        f"{n} contratos encontrados no banco local (últimos {meses} meses, uf={uf})."
        if amostra_confiavel
        else f"Amostra pequena ({n} contratos) — rode ingerir_pncp.py para ampliar a base."
    )

    return {
        "tipo_obra":            tipo_obra,
        "total_analisado":      n,
        "acrescimos_count":     len(acrescimos),
        "acrescimos_pct_total": round(len(acrescimos) / n * 100, 1),
        "desconto_mediano_pct": round(_mediana(pcts_desc), 2),
        "desconto_medio_pct":   round(sum(pcts_desc) / len(pcts_desc), 2),
        "desconto_minimo_pct":  round(min(pcts_desc), 2),
        "desconto_maximo_pct":  round(max(pcts_desc), 2),
        "amostra_confiavel":    amostra_confiavel,
        "nota_cobertura":       nota_cobertura,
        "exemplos":             exemplos,
    }


def buscar_vencedores(objeto_edital: str, uf: str = "SP", meses: int = 24) -> dict | None:
    if not DB_PATH.exists():
        print("Banco local nao encontrado. Rode scripts/ingerir_pncp.py primeiro.")
        return None

    objeto_lower = objeto_edital.lower()
    keywords = [p for p in _PALAVRAS_INFRA if p in objeto_lower]
    if not keywords:
        keywords = objeto_lower.split()[:3]

    categorias   = list({_NORMALIZAR.get(k, k) for k in keywords})
    tipo_obra    = max(keywords, key=len)
    data_corte   = (datetime.today() - timedelta(days=meses * 30)).strftime("%Y-%m-%d")
    placeholders = ",".join("?" * len(categorias))

    conn = sqlite3.connect(DB_PATH)
    try:
        total_banco = conn.execute("SELECT COUNT(*) FROM contratacoes_infra").fetchone()[0]
        if total_banco == 0:
            print("Banco local vazio. Rode scripts/ingerir_pncp.py primeiro.")
            return None

        total_analisados = conn.execute(
            f"SELECT COUNT(*) FROM contratacoes_infra "
            f"WHERE categoria IN ({placeholders}) AND uf = ? AND data_publicacao >= ?",
            (*categorias, uf, data_corte),
        ).fetchone()[0]

        total_com_vencedor = conn.execute(
            f"SELECT COUNT(*) FROM contratacoes_infra "
            f"WHERE categoria IN ({placeholders}) AND uf = ? AND data_publicacao >= ? "
            f"AND vencedor_cnpj IS NOT NULL",
            (*categorias, uf, data_corte),
        ).fetchone()[0]

        rows = conn.execute(
            f"""
            SELECT vencedor_nome, vencedor_cnpj,
                   COUNT(*) AS vitorias,
                   SUM(valor_homologado) AS valor_total_vencido
            FROM contratacoes_infra
            WHERE categoria IN ({placeholders})
              AND uf = ?
              AND data_publicacao >= ?
              AND vencedor_cnpj IS NOT NULL
            GROUP BY vencedor_cnpj
            ORDER BY vitorias DESC
            LIMIT 5
            """,
            (*categorias, uf, data_corte),
        ).fetchall()
    finally:
        conn.close()

    if not rows:
        return None

    base = total_com_vencedor or 1
    vencedores = [
        {
            "nome":                nome or "",
            "cnpj":                cnpj,
            "vitorias":            vitorias,
            "valor_total_vencido": round(valor or 0.0, 2),
            "participacao_pct":    round(vitorias / base * 100, 1),
        }
        for nome, cnpj, vitorias, valor in rows
    ]

    return {
        "tipo_obra":                  tipo_obra,
        "total_contratos_analisados": total_analisados,
        "vencedores":                 vencedores,
    }
