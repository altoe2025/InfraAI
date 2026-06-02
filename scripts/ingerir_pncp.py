import csv
import sqlite3
import requests
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, date, timedelta

# ---------------------------------------------------------------------------
# Configuração
# ---------------------------------------------------------------------------

from pathlib import Path

ROOT         = Path(__file__).resolve().parent.parent
DB_PATH      = ROOT / "data" / "pncp_infra.db"
SQL_PATH     = ROOT / "data" / "schema.sql"
CSV_MUNICIPIOS = ROOT / "data" / "municipios_sp.csv"

URL_CONTRATACOES = "https://pncp.gov.br/api/consulta/v1/contratacoes/publicacao"
URL_CONTRATOS    = "https://pncp.gov.br/api/consulta/v1/contratos"

PALAVRAS_INFRA = {
    "pavimentação", "pavimentacao", "recapeamento", "asfalto", "cbuq",
    "fresagem", "tapa-buraco", "drenagem", "terraplenagem", "viária", "viaria",
    "calçada", "calcada", "meio-fio", "pavimento", "urbanização", "urbanizacao",
    "ponte", "viaduto", "contenção", "contencao", "talude", "muro de arrimo",
    "sarjeta", "bueiro", "galeria",
}

# ---------------------------------------------------------------------------
# Banco de dados
# ---------------------------------------------------------------------------

def init_db() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    schema = SQL_PATH.read_text(encoding="utf-8")
    conn.executescript(schema)
    conn.commit()
    return conn

# ---------------------------------------------------------------------------
# Coleta
# ---------------------------------------------------------------------------

def ingerir_contratos_direto(
    conn: sqlite3.Connection,
    mapa_municipios: dict[str, str],
    ano_inicio: int = 2023,
    ano_fim: int = 2025,
) -> int:
    """
    Ingere contratos de infra SP diretamente do endpoint /consulta/v1/contratos.
    Filtra SP client-side via ufSigla e categoriza por palavras-chave de infra.
    Não depende de cruzamento com contratacoes_infra.
    Retorna total de registros inseridos/atualizados.
    """
    _BACKOFF = [2, 5]
    hoje = date.today()
    total_inseridos = 0
    cursor = conn.cursor()

    for ano in range(ano_inicio, ano_fim + 1):
        if ano > ano_inicio:
            print(f"  Aguardando 15s antes do ano {ano}...", flush=True)
            time.sleep(15)

        data_ini = f"{ano}0101"
        data_fim = hoje.strftime("%Y%m%d") if ano == hoje.year else f"{ano}1231"
        inseridos_ano = 0
        pagina = 1

        print(f"\n=== Contratos diretos — {ano} ({data_ini}–{data_fim}) ===", flush=True)

        while True:
            time.sleep(1)

            resp = None
            for tentativa in range(1, 4):
                try:
                    r = requests.get(
                        URL_CONTRATOS,
                        params={
                            "uf":            "SP",
                            "dataInicial":   data_ini,
                            "dataFinal":     data_fim,
                            "pagina":        pagina,
                            "tamanhoPagina": 50,
                        },
                        timeout=60,
                    )
                    if r.status_code == 200 and r.text.strip():
                        body = r.json()
                        if "data" in body:
                            resp = body
                            break
                except Exception:
                    pass
                if tentativa < 3:
                    espera = _BACKOFF[tentativa - 1]
                    print(f"  [RETRY {tentativa}/3] ano={ano} pág={pagina} aguardando {espera}s", flush=True)
                    time.sleep(espera)

            if resp is None:
                print(f"  pág {pagina} — falhou após 3 tentativas, encerrando ano {ano}", flush=True)
                break

            itens = resp.get("data") or []
            total_paginas = resp.get("totalPaginas", 1)

            if not itens:
                break

            if pagina == 1:
                print(f"  total páginas: {total_paginas} | estimativa: {total_paginas * 50} contratos", flush=True)

            inseridos_pag = 0
            for item in itens:
                unidade = item.get("unidadeOrgao") or {}
                if (unidade.get("ufSigla") or "").upper() != "SP":
                    continue

                objeto = item.get("objetoContrato") or ""
                categoria = categorizar(objeto)
                if not categoria:
                    continue

                orgao = item.get("orgaoEntidade") or {}
                codigo_ibge = str(unidade.get("codigoIbge") or "")

                cursor.execute(
                    """
                    INSERT OR REPLACE INTO contratos_infra (
                        numero_controle, objeto, categoria, municipio_nome, codigo_ibge,
                        mesorregiao, uf, orgao_cnpj, orgao_nome,
                        vencedor_nome, vencedor_cnpj, valor_inicial, data_assinatura, ingerido_em
                    ) VALUES (
                        :numero_controle, :objeto, :categoria, :municipio_nome, :codigo_ibge,
                        :mesorregiao, :uf, :orgao_cnpj, :orgao_nome,
                        :vencedor_nome, :vencedor_cnpj, :valor_inicial, :data_assinatura, :ingerido_em
                    )
                    """,
                    {
                        "numero_controle": item.get("numeroControlePncpCompra"),
                        "objeto":          objeto,
                        "categoria":       categoria,
                        "municipio_nome":  unidade.get("municipioNome"),
                        "codigo_ibge":     codigo_ibge or None,
                        "mesorregiao":     mapa_municipios.get(codigo_ibge) or None,
                        "uf":              "SP",
                        "orgao_cnpj":      orgao.get("cnpj"),
                        "orgao_nome":      orgao.get("razaoSocial"),
                        "vencedor_nome":   item.get("nomeRazaoSocialFornecedor"),
                        "vencedor_cnpj":   item.get("niFornecedor"),
                        "valor_inicial":   item.get("valorInicial"),
                        "data_assinatura": item.get("dataAssinatura"),
                        "ingerido_em":     datetime.now().isoformat(),
                    },
                )
                inseridos_pag += 1

            conn.commit()
            inseridos_ano    += inseridos_pag
            total_inseridos  += inseridos_pag
            print(f"  pág {pagina}/{total_paginas} — {inseridos_pag} inseridos | ano={ano} total={inseridos_ano}", flush=True)

            if pagina >= total_paginas:
                break
            pagina += 1

        print(f"  Ano {ano}: {inseridos_ano} contratos de infra SP inseridos", flush=True)

    return total_inseridos


def buscar_pagina(modalidade: int, data_inicio: str, data_fim: str, pagina: int) -> dict:
    _BACKOFF = [2, 5]  # segundos de espera após tentativa 1 e 2

    time.sleep(0.3)
    for tentativa in range(1, 4):
        try:
            r = requests.get(
                URL_CONTRATACOES,
                params={
                    "codigoModalidadeContratacao": modalidade,
                    "uf":                          "SP",
                    "dataInicial":                 data_inicio,
                    "dataFinal":                   data_fim,
                    "pagina":                      pagina,
                    "tamanhoPagina":               50,
                },
                timeout=20,
            )
            if r.status_code == 200 and r.text.strip():
                body = r.json()
                if "data" in body:
                    # data presente mas vazia = fim de paginação, não erro
                    if not body["data"]:
                        return {"itens": [], "total_paginas": 1}
                    return {
                        "itens":         body["data"],
                        "total_paginas": body.get("totalPaginas", 1),
                    }
            # body vazio, status != 200 ou data ausente — cai no retry
        except Exception:
            pass

        if tentativa < 3:
            espera = _BACKOFF[tentativa - 1]
            print(f"[RETRY {tentativa}/3] modalidade={modalidade} pagina={pagina} aguardando {espera}s")
            time.sleep(espera)

    return {"itens": [], "total_paginas": 1}

# ---------------------------------------------------------------------------
# Transformação
# ---------------------------------------------------------------------------

_NORMALIZAR = {
    "pavimentacao":   "pavimentação",
    "viaria":         "viária",
    "urbanizacao":    "urbanização",
    "contencao":      "contenção",
    "calcada":        "calçada",
    "cbuq":           "recapeamento",
    "asfalto":        "recapeamento",
    "fresagem":       "recapeamento",
    "tapa-buraco":    "recapeamento",
    "pavimento":      "pavimentação",
    "meio-fio":       "calçada",
    "sarjeta":        "drenagem",
    "bueiro":         "drenagem",
    "galeria":        "drenagem",
    "talude":         "contenção",
    "muro de arrimo": "contenção",
}


def categorizar(objeto: str) -> str | None:
    obj = (objeto or "").lower()
    for palavra in PALAVRAS_INFRA:
        if palavra in obj:
            return _NORMALIZAR.get(palavra, palavra)
    return None


def processar_item(item: dict) -> dict | None:
    numero = item.get("numeroControlePNCP")
    if not numero:
        return None

    objeto     = item.get("objetoCompra") or ""
    categoria  = categorizar(objeto)
    unidade    = item.get("unidadeOrgao") or {}
    orgao      = item.get("orgaoEntidade") or {}
    estimado   = item.get("valorTotalEstimado") or 0.0
    homologado = item.get("valorTotalHomologado")

    desconto = None
    if homologado and homologado > 0 and estimado > 0:
        desconto = round((estimado - homologado) / estimado * 100, 4)

    return {
        "numero_controle":  numero,
        "objeto":           objeto,
        "categoria":        categoria,
        "municipio_nome":   unidade.get("municipioNome"),
        "codigo_ibge":      unidade.get("codigoIbge"),
        "uf":               unidade.get("ufSigla"),
        "orgao_cnpj":       orgao.get("cnpj"),
        "orgao_nome":       orgao.get("razaoSocial"),
        "valor_estimado":   estimado or None,
        "valor_homologado": homologado,
        "desconto_pct":     desconto,
        "modalidade":       item.get("modalidadeId"),
        "data_publicacao":  item.get("dataPublicacaoPncp"),
        "ingerido_em":      datetime.utcnow().isoformat(),
        "vencedor_nome":    None,
        "vencedor_cnpj":    None,
    }

# ---------------------------------------------------------------------------
# Ingestão por janela
# ---------------------------------------------------------------------------


def ingerir_janela(
    conn: sqlite3.Connection,
    modalidade: int,
    data_inicio: str,
    data_fim: str,
    modo: str = "amostra",
) -> int:
    resp1 = buscar_pagina(modalidade, data_inicio, data_fim, 1)
    if not resp1["itens"]:
        return 0

    total_paginas = resp1["total_paginas"]
    todos = list(resp1["itens"])

    if modo == "completo":
        infra_count = sum(1 for i in resp1["itens"] if (p := processar_item(i)) and p.get("categoria"))
        try:
            for pagina in range(2, total_paginas + 1):
                time.sleep(1)
                novos = buscar_pagina(modalidade, data_inicio, data_fim, pagina)["itens"]
                todos.extend(novos)
                infra_count += sum(1 for i in novos if (p := processar_item(i)) and p.get("categoria"))
                print(f"  pág {pagina}/{total_paginas} — ~{infra_count} infra coletados", flush=True)
                # commit parcial a cada página para não perder progresso
                infra_pag = [p for i in novos if (p := processar_item(i)) and p.get("categoria")]
                if infra_pag:
                    cursor = conn.cursor()
                    for processado in infra_pag:
                        cursor.execute(
                            """
                            INSERT OR REPLACE INTO contratacoes_infra (
                                numero_controle, objeto, categoria, municipio_nome, codigo_ibge,
                                uf, orgao_cnpj, orgao_nome, valor_estimado, valor_homologado,
                                desconto_pct, modalidade, data_publicacao, ingerido_em,
                                vencedor_nome, vencedor_cnpj
                            ) VALUES (
                                :numero_controle, :objeto, :categoria, :municipio_nome, :codigo_ibge,
                                :uf, :orgao_cnpj, :orgao_nome, :valor_estimado, :valor_homologado,
                                :desconto_pct, :modalidade, :data_publicacao, :ingerido_em,
                                :vencedor_nome, :vencedor_cnpj
                            )
                            """,
                            processado,
                        )
                    conn.commit()
                    print(f"  commit pág {pagina} — {len(infra_pag)} registros salvos", flush=True)
        except KeyboardInterrupt:
            conn.commit()
            count = conn.execute("SELECT COUNT(*) FROM contratacoes_infra").fetchone()[0]
            print(f"\n[INTERROMPIDO] ingerir_janela — {count} registros salvos no banco.", flush=True)
            raise
        # no modo completo o INSERT já foi feito por página acima; só processa pág 1
        infra_pag1 = [p for i in resp1["itens"] if (p := processar_item(i)) and p.get("categoria")]
        infra_pag1 = _enriquecer_vencedores(infra_pag1)
        inseridos = 0
        cursor = conn.cursor()
        for processado in infra_pag1:
            cursor.execute(
                """
                INSERT OR REPLACE INTO contratacoes_infra (
                    numero_controle, objeto, categoria, municipio_nome, codigo_ibge,
                    uf, orgao_cnpj, orgao_nome, valor_estimado, valor_homologado,
                    desconto_pct, modalidade, data_publicacao, ingerido_em,
                    vencedor_nome, vencedor_cnpj
                ) VALUES (
                    :numero_controle, :objeto, :categoria, :municipio_nome, :codigo_ibge,
                    :uf, :orgao_cnpj, :orgao_nome, :valor_estimado, :valor_homologado,
                    :desconto_pct, :modalidade, :data_publicacao, :ingerido_em,
                    :vencedor_nome, :vencedor_cnpj
                )
                """,
                processado,
            )
            inseridos += 1
        conn.commit()
        return infra_count
    else:
        def fetch(pagina: int) -> list:
            if pagina == 1:
                return resp1["itens"]
            return buscar_pagina(modalidade, data_inicio, data_fim, pagina)["itens"]
        with ThreadPoolExecutor(max_workers=5) as pool:
            for resultado in pool.map(fetch, range(2, total_paginas + 1)):
                todos.extend(resultado)

    infra = []
    for item in todos:
        processado = processar_item(item)
        if processado and processado.get("categoria"):
            infra.append(processado)

    try:
        infra = _enriquecer_vencedores(infra)
    except KeyboardInterrupt:
        conn.commit()
        count = conn.execute("SELECT COUNT(*) FROM contratacoes_infra").fetchone()[0]
        print(f"\n[INTERROMPIDO] enriquecimento — {count} registros salvos no banco.", flush=True)
        raise

    inseridos = 0
    cursor = conn.cursor()
    for processado in infra:
        cursor.execute(
            """
            INSERT OR REPLACE INTO contratacoes_infra (
                numero_controle, objeto, categoria, municipio_nome, codigo_ibge,
                uf, orgao_cnpj, orgao_nome, valor_estimado, valor_homologado,
                desconto_pct, modalidade, data_publicacao, ingerido_em,
                vencedor_nome, vencedor_cnpj
            ) VALUES (
                :numero_controle, :objeto, :categoria, :municipio_nome, :codigo_ibge,
                :uf, :orgao_cnpj, :orgao_nome, :valor_estimado, :valor_homologado,
                :desconto_pct, :modalidade, :data_publicacao, :ingerido_em,
                :vencedor_nome, :vencedor_cnpj
            )
            """,
            processado,
        )
        inseridos += 1

    conn.commit()
    return inseridos

# ---------------------------------------------------------------------------
# Municípios / mesorregiões
# ---------------------------------------------------------------------------

def carregar_municipios_sp() -> dict[str, str]:
    """Retorna {codigo_ibge: mesorregiao_nome} lendo data/municipios_sp.csv."""
    mapa: dict[str, str] = {}
    if not CSV_MUNICIPIOS.exists():
        print("AVISO: municipios_sp.csv nao encontrado — mesorregiao ficara vazia.")
        return mapa
    with open(CSV_MUNICIPIOS, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            mapa[row["id"]] = row["mesorregiao_nome"]
    return mapa

# ---------------------------------------------------------------------------
# Coleta de contratos
# ---------------------------------------------------------------------------

def buscar_pagina_contratos(
    modalidade: int,
    data_inicio: str,
    data_fim: str,
    pagina: int,
) -> dict:
    _BACKOFF = [2, 5]

    time.sleep(0.3)
    for tentativa in range(1, 4):
        try:
            r = requests.get(
                URL_CONTRATOS,
                params={
                    "dataInicial":   data_inicio,
                    "dataFinal":     data_fim,
                    "pagina":        pagina,
                    "tamanhoPagina": 50,
                },
                timeout=20,
            )
            if r.status_code == 200 and r.text.strip():
                body = r.json()
                if "data" in body:
                    if not body["data"]:
                        return {"itens": [], "total_paginas": 1}
                    return {
                        "itens":         body["data"],
                        "total_paginas": body.get("totalPaginas", 1),
                    }
        except Exception:
            pass

        if tentativa < 3:
            espera = _BACKOFF[tentativa - 1]
            print(f"[RETRY {tentativa}/3] contratos modalidade={modalidade} pagina={pagina} aguardando {espera}s")
            time.sleep(espera)

    return {"itens": [], "total_paginas": 1}


def processar_contrato(item: dict, mapa_municipios: dict[str, str]) -> dict | None:
    numero = item.get("numeroControlePNCP")
    if not numero:
        return None

    unidade = item.get("unidadeOrgao") or {}
    # filtro client-side: só SP (API ignora o parâmetro uf)
    if (unidade.get("ufSigla") or "").upper() != "SP":
        return None

    objeto    = item.get("objetoContrato") or ""
    categoria = categorizar(objeto)
    if not categoria:
        return None

    orgao       = item.get("orgaoEntidade") or {}
    codigo_ibge = str(unidade.get("codigoIbge") or "")
    mesorregiao = mapa_municipios.get(codigo_ibge, "")

    return {
        "numero_controle": numero,
        "objeto":          objeto,
        "categoria":       categoria,
        "municipio_nome":  unidade.get("municipioNome"),
        "codigo_ibge":     codigo_ibge or None,
        "mesorregiao":     mesorregiao or None,
        "uf":              unidade.get("ufSigla"),
        "orgao_cnpj":      orgao.get("cnpj"),
        "orgao_nome":      orgao.get("razaoSocial"),
        "vencedor_nome":   item.get("nomeRazaoSocialFornecedor"),
        "vencedor_cnpj":   item.get("niFornecedor"),
        "valor_inicial":   item.get("valorInicial"),
        "data_assinatura": item.get("dataAssinatura"),
        "ingerido_em":     datetime.now().isoformat(),
    }


def ingerir_contratos_janela(
    conn: sqlite3.Connection,
    modalidade: int,
    data_inicio: str,
    data_fim: str,
    mapa_municipios: dict[str, str],
    modo: str = "amostra",
) -> int:
    resp1 = buscar_pagina_contratos(modalidade, data_inicio, data_fim, 1)
    if not resp1["itens"]:
        return 0

    total_paginas = resp1["total_paginas"]
    todos = list(resp1["itens"])

    inseridos = 0
    cursor = conn.cursor()

    def _inserir_pagina(itens: list) -> int:
        count = 0
        for item in itens:
            processado = processar_contrato(item, mapa_municipios)
            if not processado:
                continue
            cursor.execute(
                """
                INSERT OR REPLACE INTO contratos_infra (
                    numero_controle, objeto, categoria, municipio_nome, codigo_ibge,
                    mesorregiao, uf, orgao_cnpj, orgao_nome,
                    vencedor_nome, vencedor_cnpj, valor_inicial, data_assinatura, ingerido_em
                ) VALUES (
                    :numero_controle, :objeto, :categoria, :municipio_nome, :codigo_ibge,
                    :mesorregiao, :uf, :orgao_cnpj, :orgao_nome,
                    :vencedor_nome, :vencedor_cnpj, :valor_inicial, :data_assinatura, :ingerido_em
                )
                """,
                processado,
            )
            count += 1
        return count

    # processa a página 1 já carregada
    inseridos += _inserir_pagina(resp1["itens"])
    conn.commit()
    print(f"  pág 1/{total_paginas} — {inseridos} registros salvos", flush=True)

    if modo == "completo":
        try:
            for pagina in range(2, total_paginas + 1):
                time.sleep(1)
                itens = buscar_pagina_contratos(modalidade, data_inicio, data_fim, pagina)["itens"]
                n = _inserir_pagina(itens)
                inseridos += n
                conn.commit()
                print(f"  pág {pagina}/{total_paginas} — {n} salvos | total={inseridos}", flush=True)
        except KeyboardInterrupt:
            conn.commit()
            count = conn.execute("SELECT COUNT(*) FROM contratos_infra").fetchone()[0]
            print(f"\n[INTERROMPIDO] ingerir_contratos_janela — {count} registros salvos no banco.", flush=True)
            raise
    else:
        def fetch(pagina: int) -> list:
            if pagina == 1:
                return []  # já processada acima
            return buscar_pagina_contratos(modalidade, data_inicio, data_fim, pagina)["itens"]
        with ThreadPoolExecutor(max_workers=5) as pool:
            for resultado in pool.map(fetch, range(2, total_paginas + 1)):
                if resultado:
                    inseridos += _inserir_pagina(resultado)
        conn.commit()

    return inseridos


def ingerir_contratos_janela_amostra(
    conn: sqlite3.Connection,
    modalidade: int,
    data_inicio: str,
    data_fim: str,
    mapa_municipios: dict[str, str],
    max_paginas: int = 5,
) -> tuple[int, int]:
    """Retorna (brutos, inseridos)."""
    brutos = 0
    inseridos = 0
    cursor = conn.cursor()
    for pagina in range(1, max_paginas + 1):
        resp = buscar_pagina_contratos(modalidade, data_inicio, data_fim, pagina)
        itens = resp["itens"]
        if not itens:
            break
        brutos += len(itens)
        for item in itens:
            processado = processar_contrato(item, mapa_municipios)
            if not processado:
                continue
            cursor.execute(
                """
                INSERT OR REPLACE INTO contratos_infra (
                    numero_controle, objeto, categoria, municipio_nome, codigo_ibge,
                    mesorregiao, uf, orgao_cnpj, orgao_nome,
                    vencedor_nome, vencedor_cnpj, valor_inicial, data_assinatura, ingerido_em
                ) VALUES (
                    :numero_controle, :objeto, :categoria, :municipio_nome, :codigo_ibge,
                    :mesorregiao, :uf, :orgao_cnpj, :orgao_nome,
                    :vencedor_nome, :vencedor_cnpj, :valor_inicial, :data_assinatura, :ingerido_em
                )
                """,
                processado,
            )
            inseridos += 1
        if pagina >= resp["total_paginas"]:
            break
    conn.commit()
    return brutos, inseridos

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def _janelas_completo() -> list[tuple[str, str]]:
    return [
        ("20230101", "20231231"),
        ("20240101", "20241231"),
        ("20250101", "20251231"),
    ]


def _janela_amostra() -> list[tuple[str, str]]:
    hoje = date.today()
    ini  = (hoje.replace(year=hoje.year - 1)).strftime("%Y%m%d")
    fim  = hoje.strftime("%Y%m%d")
    return [(ini, fim)]


def ingerir_janela_amostra(
    conn: sqlite3.Connection,
    modalidade: int,
    data_inicio: str,
    data_fim: str,
    max_paginas: int = 5,
) -> tuple[int, int]:
    """Retorna (brutos_processados, inseridos)."""
    brutos = 0
    infra  = []
    for pagina in range(1, max_paginas + 1):
        resp = buscar_pagina(modalidade, data_inicio, data_fim, pagina)
        itens = resp["itens"]
        if not itens:
            break
        brutos += len(itens)
        for item in itens:
            processado = processar_item(item)
            if processado and processado.get("categoria"):
                infra.append(processado)
        if pagina >= resp["total_paginas"]:
            break

    inseridos = 0
    cursor = conn.cursor()
    for processado in infra:
        cursor.execute(
            """
            INSERT OR REPLACE INTO contratacoes_infra (
                numero_controle, objeto, categoria, municipio_nome, codigo_ibge,
                uf, orgao_cnpj, orgao_nome, valor_estimado, valor_homologado,
                desconto_pct, modalidade, data_publicacao, ingerido_em,
                vencedor_nome, vencedor_cnpj
            ) VALUES (
                :numero_controle, :objeto, :categoria, :municipio_nome, :codigo_ibge,
                :uf, :orgao_cnpj, :orgao_nome, :valor_estimado, :valor_homologado,
                :desconto_pct, :modalidade, :data_publicacao, :ingerido_em,
                :vencedor_nome, :vencedor_cnpj
            )
            """,
            processado,
        )
        inseridos += 1
    conn.commit()
    return brutos, inseridos


def main(modo: str = "amostra"):
    conn = init_db()
    mapa_municipios = carregar_municipios_sp()
    print(f"Banco inicializado: {DB_PATH}", flush=True)
    print(f"Municípios SP carregados: {len(mapa_municipios)}", flush=True)
    print(f"Modo: {modo}", flush=True)
    print(flush=True)

    t_geral = time.time()

    try:
        if modo == "amostra":
            janelas = _janela_amostra()
            data_ini, data_fim = janelas[0]

            # --- Contratações (editais) ---
            total_brutos = 0
            total_contratacoes = 0
            print("=== CONTRATAÇÕES — Modalidade 4 (amostra: 5 páginas / últimos 365 dias) ===", flush=True)
            t0 = time.time()
            brutos, inseridos = ingerir_janela_amostra(conn, 4, data_ini, data_fim)
            elapsed = time.time() - t0
            total_brutos += brutos
            total_contratacoes += inseridos
            print(f"  {data_ini[:4]}-{data_fim[:4]}  {brutos:>5} brutos  {inseridos:>5} infra  ({elapsed:.1f}s)", flush=True)

            # --- Contratos diretos ---
            print(flush=True)
            print("Aguardando 30s antes de iniciar contratos (rate limit)...", flush=True)
            time.sleep(30)
            t0 = time.time()
            hoje_ano = date.today().year
            total_contratos = ingerir_contratos_direto(
                conn, mapa_municipios, ano_inicio=hoje_ano - 1, ano_fim=hoje_ano
            )
            elapsed = time.time() - t0

            elapsed_total = time.time() - t_geral
            print(flush=True)
            print(f"Contratações inseridas/atualizadas: {total_contratacoes}", flush=True)
            print(f"Contratos inseridos/atualizados:    {total_contratos}  ({elapsed:.1f}s)", flush=True)
            print(f"Tempo total: {elapsed_total:.1f}s", flush=True)
            print(flush=True)
            print(f"Modo amostra: {total_brutos} editais brutos, {total_contratacoes} de infra em contratacoes_infra.", flush=True)
            print("Estimativa modo completo: ~25.000 contratos de infraestrutura disponiveis", flush=True)
            print("(modalidade 4: ~3.900 | modalidade 6: ~21.000 -- baseado em 26,9% de taxa de infra)", flush=True)

        else:  # completo
            janelas = _janelas_completo()

            # --- Contratações ---
            total_contratacoes = 0
            print("=== CONTRATAÇÕES ===", flush=True)
            for modalidade in [4, 6]:
                total_mod = 0
                print(f"  Modalidade {modalidade}:", flush=True)
                for idx, (data_ini, data_fim) in enumerate(janelas):
                    if idx > 0:
                        print(f"    Aguardando 60s antes da próxima janela...", flush=True)
                        time.sleep(15)
                    t0 = time.time()
                    inseridos = ingerir_janela(conn, modalidade, data_ini, data_fim, modo=modo)
                    elapsed = time.time() - t0
                    total_mod          += inseridos
                    total_contratacoes += inseridos
                    print(f"    {data_ini[:4]}  {inseridos:>5} registros  ({elapsed:.1f}s)", flush=True)
                    # commit de segurança entre janelas
                    conn.commit()
                    print(f"    [commit] banco salvo após janela {data_ini[:4]}", flush=True)
                print(f"    Subtotal: {total_mod}", flush=True)
            print(flush=True)

            # --- Contratos diretos ---
            print("=== CONTRATOS ===", flush=True)
            t0 = time.time()
            total_contratos = ingerir_contratos_direto(
                conn, mapa_municipios, ano_inicio=2023, ano_fim=date.today().year
            )
            elapsed = time.time() - t0
            print(flush=True)

            elapsed_total = time.time() - t_geral
            print(f"Contratações total: {total_contratacoes}", flush=True)
            print(f"Contratos total:    {total_contratos}", flush=True)
            print(f"Tempo total: {elapsed_total:.1f}s", flush=True)

            if total_contratos < 100:
                print(flush=True)
                print("ATENCAO: menos de 100 contratos inseridos -- provavel instabilidade do PNCP.", flush=True)

    except KeyboardInterrupt:
        conn.commit()
        c_cont = conn.execute("SELECT COUNT(*) FROM contratacoes_infra").fetchone()[0]
        c_contr = conn.execute("SELECT COUNT(*) FROM contratos_infra").fetchone()[0]
        elapsed_total = time.time() - t_geral
        print(flush=True)
        print("[INTERROMPIDO] Ctrl+C detectado — banco salvo.", flush=True)
        print(f"  contratacoes_infra: {c_cont} registros", flush=True)
        print(f"  contratos_infra:    {c_contr} registros", flush=True)
        print(f"  Tempo decorrido: {elapsed_total:.1f}s", flush=True)

    finally:
        conn.close()


if __name__ == "__main__":
    import sys
    modo = sys.argv[1] if len(sys.argv) > 1 else "amostra"
    main(modo)
