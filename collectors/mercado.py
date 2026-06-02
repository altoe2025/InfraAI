import csv
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from collectors.contratos import _PALAVRAS_INFRA


BASE_DIR        = Path(__file__).resolve().parent.parent
DB_PATH         = BASE_DIR / "data" / "pncp_infra.db"
MUNICIPIOS_PATH = BASE_DIR / "data" / "municipios_sp.csv"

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


# ---------------------------------------------------------------------------
# Helpers estatísticos
# ---------------------------------------------------------------------------
def _percentil(lst_sorted: list, p: float) -> float:
    """Percentil linear interpolado (lst_sorted já deve estar ordenado)."""
    n = len(lst_sorted)
    if n == 1:
        return lst_sorted[0]
    idx = p / 100 * (n - 1)
    lo, hi = int(idx), min(int(idx) + 1, n - 1)
    return lst_sorted[lo] + (idx - lo) * (lst_sorted[hi] - lst_sorted[lo])


def _metricas(descontos: list[float], total_linhas: int) -> dict:
    """
    Calcula métricas de desconto a partir de uma lista de descontos >= 0.
    total_linhas é o total de contratos do grupo (incluindo acréscimos).
    """
    s = sorted(descontos) if descontos else []
    if not s:
        s = [0.0]
    return {
        "total_contratos":    total_linhas,
        "desconto_mediano_pct": round(_percentil(s, 50), 2),
        "desconto_p25_pct":     round(_percentil(s, 25), 2),
        "desconto_p75_pct":     round(_percentil(s, 75), 2),
        "menor_desconto_pct":   round(s[0], 2),
        "maior_desconto_pct":   round(s[-1], 2),
    }


# ---------------------------------------------------------------------------
# Lookup de mesorregião
# ---------------------------------------------------------------------------
def _carregar_mesorregiao(codigo_ibge: str) -> tuple[str | None, list[str]]:
    """
    Lê municipios_sp.csv e retorna (nome_mesorregiao, ibges_da_mesorregiao).
    Retorna (None, []) se o município não for encontrado.
    """
    if not MUNICIPIOS_PATH.exists():
        return None, []

    mesorregiao_id   = None
    mesorregiao_nome = None
    todos: list[dict] = []

    with open(MUNICIPIOS_PATH, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            todos.append(row)
            if row["id"] == str(codigo_ibge):
                mesorregiao_id   = row["mesorregiao_id"]
                mesorregiao_nome = row["mesorregiao_nome"]

    if not mesorregiao_id:
        return None, []

    ibges_meso = [r["id"] for r in todos if r["mesorregiao_id"] == mesorregiao_id]
    return mesorregiao_nome, ibges_meso


# ---------------------------------------------------------------------------
# Função principal
# ---------------------------------------------------------------------------
def buscar_inteligencia_mercado(
    objeto_edital: str,
    codigo_ibge: str | None = None,
    uf: str = "SP",
    meses: int = 24,
) -> dict | None:
    # Verificar banco
    if not DB_PATH.exists():
        print("Banco local nao encontrado. Rode scripts/ingerir_pncp.py primeiro.")
        return None

    # Palavras-chave que batem com o objeto
    objeto_lower = objeto_edital.lower()
    keywords = [p for p in _PALAVRAS_INFRA if p in objeto_lower]
    if not keywords:
        keywords = objeto_lower.split()[:3]

    categoria = max(keywords, key=len)

    data_corte   = (datetime.today() - timedelta(days=meses * 30)).strftime("%Y-%m-%d")
    placeholders = ",".join("?" * len(keywords))

    conn = sqlite3.connect(DB_PATH)
    try:
        total_banco = conn.execute("SELECT COUNT(*) FROM contratacoes_infra").fetchone()[0]
        if total_banco == 0:
            print("Banco local vazio. Rode scripts/ingerir_pncp.py primeiro.")
            return None

        # Verifica se coluna desconto_valido existe
        colunas = {r[1] for r in conn.execute("PRAGMA table_info(contratacoes_infra)")}
        filtro_valido = "AND desconto_valido = 1" if "desconto_valido" in colunas else "AND desconto_pct >= 0 AND desconto_pct <= 35"

        rows = conn.execute(
            f"""
            SELECT desconto_pct, codigo_ibge, ano_publicacao, mesorregiao
            FROM contratacoes_infra
            WHERE categoria IN ({placeholders})
              AND uf = ?
              AND data_publicacao >= ?
              AND desconto_pct IS NOT NULL
              {filtro_valido}
            """,
            (*keywords, uf, data_corte),
        ).fetchall()

        # Por ano (uma linha por contrato, agrupamos em Python)
        rows_por_ano = conn.execute(
            f"""
            SELECT ano_publicacao, desconto_pct
            FROM contratacoes_infra
            WHERE categoria IN ({placeholders})
              AND uf = ?
              AND data_publicacao >= ?
              AND desconto_pct IS NOT NULL
              AND ano_publicacao IS NOT NULL
              {filtro_valido}
            ORDER BY ano_publicacao, desconto_pct
            """,
            (*keywords, uf, data_corte),
        ).fetchall()

        # Top mesorregiões por volume (uma linha por contrato, agrupamos em Python)
        rows_meso_ranking = conn.execute(
            f"""
            SELECT mesorregiao, desconto_pct
            FROM contratacoes_infra
            WHERE categoria IN ({placeholders})
              AND uf = ?
              AND data_publicacao >= ?
              AND desconto_pct IS NOT NULL
              AND mesorregiao IS NOT NULL
              {filtro_valido}
            ORDER BY mesorregiao, desconto_pct
            """,
            (*keywords, uf, data_corte),
        ).fetchall()

    finally:
        conn.close()

    if not rows:
        return None

    # ── Métricas SP completo ────────────────────────────────────────────────
    descontos_sp = [r[0] for r in rows]
    sp_metricas  = _metricas(descontos_sp, len(rows))

    # ── Por ano ─────────────────────────────────────────────────────────────
    anos: dict[int, list[float]] = {}
    for ano, desc_pct in rows_por_ano:
        if ano:
            anos.setdefault(ano, []).append(desc_pct)
    por_ano = [
        {
            "ano":              ano,
            "total":            len(descs),
            "desconto_mediano": round(_percentil(sorted(descs), 50), 2),
        }
        for ano, descs in sorted(anos.items())
    ]

    # ── Ranking de mesorregiões ──────────────────────────────────────────────
    mesos: dict[str, list[float]] = {}
    for meso, desc_pct in rows_meso_ranking:
        mesos.setdefault(meso, []).append(desc_pct)

    mesorregiao_ranking = sorted(
        [
            {
                "mesorregiao":      meso,
                "total":            len(descs),
                "desconto_mediano": round(_percentil(sorted(descs), 50), 2),
            }
            for meso, descs in mesos.items()
        ],
        key=lambda x: x["total"],
        reverse=True,
    )[:5]

    # ── Métricas mesorregião do município buscado ────────────────────────────
    meso_resultado = None
    if codigo_ibge:
        nome_meso, ibges_meso = _carregar_mesorregiao(str(codigo_ibge))
        if nome_meso and ibges_meso:
            ibges_set      = set(ibges_meso)
            rows_meso      = [r for r in rows if str(r[1]) in ibges_set]
            descontos_meso = [r[0] for r in rows_meso]
            if rows_meso:
                meso_resultado = {
                    "nome": nome_meso,
                    **_metricas(descontos_meso, len(rows_meso)),
                }

    return {
        "categoria":           categoria,
        "sp_completo":         sp_metricas,
        "mesorregiao":         meso_resultado,
        "por_ano":             por_ano,
        "mesorregiao_ranking": mesorregiao_ranking,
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
