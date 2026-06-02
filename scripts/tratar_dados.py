"""
scripts/tratar_dados.py
-----------------------
Tratamento e enriquecimento do banco pncp_infra.db após ingestão.

O que faz:
  1. Adiciona colunas novas se ainda não existirem:
       desconto_valido  INTEGER  -- 1 = válido para estatística, 0 = excluído
       desconto_flag    TEXT     -- NULL | 'negativo' | 'irreal' | 'suspeito'
       mesorregiao      TEXT     -- preenchida via municipios_sp.csv
       ano_publicacao   INTEGER  -- extraído de data_publicacao

  2. Classifica cada registro de contratacoes_infra:
       negativo  → desconto_pct < 0      (homologado > estimado)
       irreal    → desconto_pct > 40     (acima do teto aceito)
       suspeito  → desconto_pct > 30 e <= 40  (faixa de atenção)
       válido    → desconto_pct entre 0 e 30 (inclusive)
       NULL      → sem desconto cadastrado (desconto_valido = NULL)

  3. Preenche mesorregiao cruzando codigo_ibge com municipios_sp.csv

  4. Extrai ano_publicacao de data_publicacao (primeiros 4 chars)

  5. Cria índices nos novos campos

  6. Imprime resumo final com contagens por flag e por mesorregião.

Uso:
  python scripts/tratar_dados.py
"""

import csv
import sqlite3
from pathlib import Path

ROOT            = Path(__file__).resolve().parent.parent
DB_PATH         = ROOT / "data" / "pncp_infra.db"
CSV_MUNICIPIOS  = ROOT / "data" / "municipios_sp.csv"

# Critérios de desconto
TETO_VALIDO    = 40.0   # acima disso → irreal
TETO_SUSPEITO  = 30.0   # entre 30 e 40 → suspeito
PISO_VALIDO    = 0.0    # abaixo disso → negativo


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def carregar_municipios() -> dict[str, str]:
    """Retorna {codigo_ibge: mesorregiao_nome}."""
    mapa: dict[str, str] = {}
    if not CSV_MUNICIPIOS.exists():
        print("AVISO: municipios_sp.csv não encontrado — mesorregiao ficará vazia.")
        return mapa
    with open(CSV_MUNICIPIOS, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            mapa[str(row["id"])] = row["mesorregiao_nome"]
    return mapa


def adicionar_coluna_se_nao_existe(conn: sqlite3.Connection, tabela: str, coluna: str, tipo: str):
    colunas = {r[1] for r in conn.execute(f"PRAGMA table_info({tabela})")}
    if coluna not in colunas:
        conn.execute(f"ALTER TABLE {tabela} ADD COLUMN {coluna} {tipo}")
        print(f"  [+] coluna '{coluna}' adicionada em {tabela}")
    else:
        print(f"  [ ] coluna '{coluna}' já existe em {tabela}")


# ---------------------------------------------------------------------------
# Etapas
# ---------------------------------------------------------------------------

def step1_adicionar_colunas(conn: sqlite3.Connection):
    print("\n--- Etapa 1: adicionar colunas ---")
    adicionar_coluna_se_nao_existe(conn, "contratacoes_infra", "desconto_valido", "INTEGER")
    adicionar_coluna_se_nao_existe(conn, "contratacoes_infra", "desconto_flag",   "TEXT")
    adicionar_coluna_se_nao_existe(conn, "contratacoes_infra", "mesorregiao",     "TEXT")
    adicionar_coluna_se_nao_existe(conn, "contratacoes_infra", "ano_publicacao",  "INTEGER")
    conn.commit()


def step2_classificar_descontos(conn: sqlite3.Connection):
    print("\n--- Etapa 2: classificar descontos ---")

    # Sem desconto cadastrado
    r = conn.execute("""
        UPDATE contratacoes_infra
        SET desconto_valido = NULL,
            desconto_flag   = NULL
        WHERE desconto_pct IS NULL
    """)
    print(f"  sem desconto (NULL):  {r.rowcount} registros")

    # Negativos (acréscimo)
    r = conn.execute(f"""
        UPDATE contratacoes_infra
        SET desconto_valido = 0,
            desconto_flag   = 'negativo'
        WHERE desconto_pct < {PISO_VALIDO}
    """)
    print(f"  negativos (<0%):      {r.rowcount} registros")

    # Irreais (acima do teto)
    r = conn.execute(f"""
        UPDATE contratacoes_infra
        SET desconto_valido = 0,
            desconto_flag   = 'irreal'
        WHERE desconto_pct > {TETO_VALIDO}
    """)
    print(f"  irreais (>{TETO_VALIDO}%):       {r.rowcount} registros")

    # Suspeitos (entre teto_suspeito e teto_valido)
    r = conn.execute(f"""
        UPDATE contratacoes_infra
        SET desconto_valido = 1,
            desconto_flag   = 'suspeito'
        WHERE desconto_pct > {TETO_SUSPEITO} AND desconto_pct <= {TETO_VALIDO}
    """)
    print(f"  suspeitos ({TETO_SUSPEITO}–{TETO_VALIDO}%):  {r.rowcount} registros")

    # Válidos
    r = conn.execute(f"""
        UPDATE contratacoes_infra
        SET desconto_valido = 1,
            desconto_flag   = NULL
        WHERE desconto_pct >= {PISO_VALIDO} AND desconto_pct <= {TETO_SUSPEITO}
    """)
    print(f"  válidos (0–{TETO_SUSPEITO}%):    {r.rowcount} registros")

    conn.commit()


def step3_preencher_mesorregiao(conn: sqlite3.Connection):
    print("\n--- Etapa 3: preencher mesorregiao ---")
    mapa = carregar_municipios()
    if not mapa:
        return

    atualizados = 0
    sem_match   = 0
    cursor = conn.cursor()
    for ibge, meso in mapa.items():
        r = cursor.execute(
            "UPDATE contratacoes_infra SET mesorregiao = ? WHERE codigo_ibge = ? AND mesorregiao IS NULL",
            (meso, ibge),
        )
        atualizados += r.rowcount

    # Conta os que ficaram sem match
    sem_match = conn.execute(
        "SELECT COUNT(*) FROM contratacoes_infra WHERE mesorregiao IS NULL"
    ).fetchone()[0]

    conn.commit()
    print(f"  preenchidos: {atualizados} | sem match de IBGE: {sem_match}")


def step4_extrair_ano(conn: sqlite3.Connection):
    print("\n--- Etapa 4: extrair ano_publicacao ---")
    r = conn.execute("""
        UPDATE contratacoes_infra
        SET ano_publicacao = CAST(SUBSTR(data_publicacao, 1, 4) AS INTEGER)
        WHERE data_publicacao IS NOT NULL
          AND ano_publicacao IS NULL
    """)
    conn.commit()
    print(f"  ano_publicacao preenchido: {r.rowcount} registros")


def step5_criar_indices(conn: sqlite3.Connection):
    print("\n--- Etapa 5: criar índices ---")
    indices = [
        ("idx_desconto_valido",  "contratacoes_infra(desconto_valido)"),
        ("idx_desconto_flag",    "contratacoes_infra(desconto_flag)"),
        ("idx_mesorregiao",      "contratacoes_infra(mesorregiao)"),
        ("idx_ano_publicacao",   "contratacoes_infra(ano_publicacao)"),
    ]
    for nome, expr in indices:
        conn.execute(f"CREATE INDEX IF NOT EXISTS {nome} ON {expr}")
        print(f"  índice '{nome}' OK")
    conn.commit()


def step6_resumo(conn: sqlite3.Connection):
    print("\n--- Resumo final ---")

    total = conn.execute("SELECT COUNT(*) FROM contratacoes_infra").fetchone()[0]
    print(f"\n  Total de registros: {total}")

    print("\n  Por desconto_flag:")
    rows = conn.execute("""
        SELECT COALESCE(desconto_flag, 'válido'), COUNT(*)
        FROM contratacoes_infra
        GROUP BY desconto_flag
        ORDER BY COUNT(*) DESC
    """).fetchall()
    for flag, cnt in rows:
        pct = cnt / total * 100
        print(f"    {flag:<12} {cnt:>5}  ({pct:.1f}%)")

    print("\n  Por ano_publicacao:")
    rows = conn.execute("""
        SELECT ano_publicacao, COUNT(*),
               ROUND(AVG(CASE WHEN desconto_valido = 1 THEN desconto_pct END), 2)
        FROM contratacoes_infra
        GROUP BY ano_publicacao
        ORDER BY ano_publicacao
    """).fetchall()
    for ano, cnt, media in rows:
        print(f"    {ano}  {cnt:>5} registros  desconto médio válido: {media}%")

    print("\n  Por mesorregiao (top 10):")
    rows = conn.execute("""
        SELECT COALESCE(mesorregiao, '(sem mesorregiao)'), COUNT(*),
               ROUND(AVG(CASE WHEN desconto_valido = 1 THEN desconto_pct END), 2)
        FROM contratacoes_infra
        GROUP BY mesorregiao
        ORDER BY COUNT(*) DESC
        LIMIT 10
    """).fetchall()
    for meso, cnt, media in rows:
        print(f"    {meso:<35} {cnt:>5} registros  desconto médio válido: {media}%")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    print(f"Banco: {DB_PATH}")
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA journal_mode=WAL")

    step1_adicionar_colunas(conn)
    step2_classificar_descontos(conn)
    step3_preencher_mesorregiao(conn)
    step4_extrair_ano(conn)
    step5_criar_indices(conn)
    step6_resumo(conn)

    conn.close()
    print("\nTratamento concluído.")


if __name__ == "__main__":
    main()
