CREATE TABLE IF NOT EXISTS contratacoes_infra (
    numero_controle     TEXT PRIMARY KEY,
    objeto              TEXT,
    categoria           TEXT,
    municipio_nome      TEXT,
    codigo_ibge         TEXT,
    uf                  TEXT,
    orgao_cnpj          TEXT,
    orgao_nome          TEXT,
    valor_estimado      REAL,
    valor_homologado    REAL,
    desconto_pct        REAL,
    modalidade          INTEGER,
    data_publicacao     TEXT,
    ingerido_em         TEXT,
    vencedor_nome       TEXT,
    vencedor_cnpj       TEXT
);

CREATE INDEX IF NOT EXISTS idx_categoria ON contratacoes_infra(categoria);
CREATE INDEX IF NOT EXISTS idx_uf ON contratacoes_infra(uf);
CREATE INDEX IF NOT EXISTS idx_data ON contratacoes_infra(data_publicacao);
CREATE INDEX IF NOT EXISTS idx_vencedor ON contratacoes_infra(vencedor_cnpj);

CREATE TABLE IF NOT EXISTS contratos_infra (
    numero_controle      TEXT PRIMARY KEY,
    objeto               TEXT,
    categoria            TEXT,
    municipio_nome       TEXT,
    codigo_ibge          TEXT,
    mesorregiao          TEXT,
    uf                   TEXT,
    orgao_cnpj           TEXT,
    orgao_nome           TEXT,
    vencedor_nome        TEXT,
    vencedor_cnpj        TEXT,
    valor_inicial        REAL,
    data_assinatura      TEXT,
    ingerido_em          TEXT
);

CREATE INDEX IF NOT EXISTS idx_contratos_categoria ON contratos_infra(categoria);
CREATE INDEX IF NOT EXISTS idx_contratos_mesorregiao ON contratos_infra(mesorregiao);
CREATE INDEX IF NOT EXISTS idx_contratos_vencedor ON contratos_infra(vencedor_cnpj);
