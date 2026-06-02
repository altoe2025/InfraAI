import sqlite3
from pathlib import Path

DB_PATH = Path("data/pncp_infra.db")

conn = sqlite3.connect(DB_PATH)

# Adiciona coluna se não existir
try:
    conn.execute("ALTER TABLE contratacoes_infra ADD COLUMN desconto_valido INTEGER DEFAULT 0")
    print("Coluna desconto_valido criada.")
except:
    print("Coluna já existe.")

# Marca registros válidos: desconto entre 0% e 35%
conn.execute("""
    UPDATE contratacoes_infra
    SET desconto_valido = CASE
        WHEN desconto_pct >= 0 AND desconto_pct <= 35 THEN 1
        ELSE 0
    END
""")
conn.commit()

# Relatório
total = conn.execute("SELECT COUNT(*) FROM contratacoes_infra").fetchone()[0]
validos = conn.execute("SELECT COUNT(*) FROM contratacoes_infra WHERE desconto_valido = 1").fetchone()[0]
invalidos = total - validos

print(f"Total:    {total}")
print(f"Válidos:  {validos} ({validos/total*100:.1f}%)")
print(f"Inválidos:{invalidos} ({invalidos/total*100:.1f}%)")

conn.close()
