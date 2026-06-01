# LicitaTech Intel — Contexto do Projeto

> Documento de referência para novas sessões de desenvolvimento.  
> Leia este arquivo antes de qualquer alteração no código.

---

## O que o projeto faz

O **licitatech-intel** é um pipeline de inteligência sobre órgãos públicos brasileiros.  
Dado um **CNPJ de órgão** (e opcionalmente um código IBGE), ele coleta e consolida dados de **quatro fontes públicas** em paralelo:

| # | O que coleta | Fonte |
|---|---|---|
| 1 | Último edital de infraestrutura publicado | PNCP |
| 2 | Obras paralisadas registradas | ObrasGov |
| 3 | Índice de Efetividade da Gestão Municipal | TCE-SP / IEG-M |
| 4 | Análise de aditivos nos contratos recentes | PNCP |

O objetivo final é compor um **score de risco** por órgão para apoiar análise de editais e contratos públicos.

---

## Estrutura de arquivos

```
licitatech-intel/
│
├── main.py                      # Entry point. Chama analisar_orgao() e imprime os 4 blocos.
│
├── collectors/                  # Módulos de coleta — um por fonte de dados
│   ├── orgao.py                 # Orquestrador: chama os 4 collectors em paralelo (ThreadPoolExecutor)
│   ├── pncp.py                  # Busca edital de infraestrutura no PNCP por CNPJ e modalidade
│   ├── obrasgov.py              # Busca obras paralisadas no ObrasGov por CNPJ
│   ├── tcesp.py                 # Baixa planilha XLS do IEG-M via sessão anônima no Pentaho TCE-SP
│   ├── contratos.py             # Busca histórico e análise de aditivos de contratos via PNCP
│   └── sancoes.py               # Busca sanções no CEIS (Portal da Transparência) — para empresas
│
├── data/                        # Arquivos baixados e processados
│   └── iegm_2023.xls            # Planilha IEG-M 2023 (644 municípios SP), baixada automaticamente
│
├── .env                         # Variáveis de ambiente (não versionado)
├── .env.example                 # Modelo do .env (versionado)
├── requirements.txt             # Dependências Python
├── CONTEXTO.md                  # Este arquivo
└── venv/                        # Ambiente virtual Python (não versionado)
```

### Descrição dos collectors

#### `collectors/orgao.py`
Função central: `analisar_orgao(cnpj, codigo_ibge=None)`.  
Dispara os 4 collectors em paralelo com `ThreadPoolExecutor(max_workers=4)` e retorna:
```python
{
    "edital":          dict | None,
    "obra_paralisada": dict | None,
    "iegm":            dict | None,
    "aditivos":        dict | None,
}
```

#### `collectors/pncp.py`
Função: `buscar_um_edital(cnpj=None)`.  
- Tenta modalidades 4 (Concorrência) e 6 (Pregão Eletrônico), nessa ordem.  
- Filtra por palavras-chave de infraestrutura no `objetoCompra`.  
- Valida o CNPJ client-side (a API ignora o filtro `cnpjOrgao` em alguns casos).  
- API: `GET https://pncp.gov.br/api/consulta/v1/contratacoes/publicacao`

#### `collectors/obrasgov.py`
Função: `buscar_obra_paralisada(cnpj=None)`.  
- Busca obras com `situacao=Paralisada` e `uf=SP`.  
- Quando CNPJ informado, filtra client-side pelo campo `codigo` em `tomadores`/`executores`.  
- API: `GET https://api.obrasgov.gestao.gov.br/obrasgov/api/projeto-investimento`

#### `collectors/tcesp.py`
Função: `buscar_iegm(codigo_ibge, ano=2023)`.  
- Obtém sessão anônima no Pentaho do TCE-SP (credenciais públicas: `userid=anony&password=zero`).  
- Baixa o XLS com os resultados de todos os 644 municípios de SP via `doQuery` com `outputType=xls`.  
- Lê com pandas e localiza o município pelo código IBGE.  
- Retorna: `municipio`, `ano`, `indice_geral` (faixa A/B+/B/C+/C/D), `classificacao` (texto).  
- **Nota:** o endpoint `doQuery` do Pentaho retorna 501 para usuários anônimos em queries SQL — só o download XLS funciona com sessão anônima.

#### `collectors/contratos.py`
Funções: `buscar_historico_contratos(cnpj)` e `buscar_aditivos(cnpj)`.  
- Ambas usam `GET https://pncp.gov.br/api/consulta/v1/contratos`.  
- `buscar_historico_contratos`: retorna os 10 contratos mais recentes (últimos 365 dias).  
- `buscar_aditivos`: percorre 2 páginas de 200 contratos (400 total) e calcula:  
  total analisado, quantos têm `numeroRetificacao > 0`, percentual e o contrato com mais aditivos.  
- **Nota:** O Portal da Transparência (`/api-de-dados/contratos`) só cobre órgãos federais via código SIAFI — não aceita CNPJ de municípios. Por isso usamos o PNCP.

#### `collectors/sancoes.py`
Função: `buscar_sancoes(cnpj)`.  
- Busca sanções no CEIS (Cadastro de Empresas Inidôneas e Suspensas).  
- **Uso:** análise de **empresas fornecedoras**, não de órgãos públicos.  
- Ainda não integrado ao `main.py` — reservado para a etapa de análise de empresas.  
- API: `GET https://api.portaldatransparencia.gov.br/api-de-dados/ceis`  
- Header: `chave-api-dados: <TRANSPARENCIA_API_KEY>`

---

## Fontes de dados

### 1. PNCP — Portal Nacional de Contratações Públicas
- **Editais:** `https://pncp.gov.br/api/consulta/v1/contratacoes/publicacao`
- **Contratos:** `https://pncp.gov.br/api/consulta/v1/contratos`
- Autenticação: nenhuma (API aberta)
- Cobre: federal, estadual e municipal
- Parâmetros relevantes: `cnpjOrgao`, `codigoModalidadeContratacao`, `dataInicial`, `dataFinal`, `pagina`, `tamanhoPagina` (mínimo 10)

### 2. ObrasGov
- **Obras:** `https://api.obrasgov.gestao.gov.br/obrasgov/api/projeto-investimento`
- Autenticação: nenhuma (API aberta)
- Parâmetros: `uf`, `situacao` (ex: `Paralisada`), `pagina`, `tamanhoPagina`
- Filtro por CNPJ: feito client-side via campo `codigo` em `tomadores`/`executores`

### 3. TCE-SP — IEG-M
- **Painel:** `https://iegm.tce.sp.gov.br` → redireciona para Pentaho
- **Download XLS:** `https://painel.tce.sp.gov.br/pentaho/plugin/cda/api/doQuery`  
  com `dataAccessId=faixaTodosMunicipiosPeriodo`, `outputType=xls`
- Sessão anônima: `GET https://painel.tce.sp.gov.br/pentaho/api/repos/%3Apublic%3Aieg_m%3Aiegm.wcdf/generatedContent?userid=anony&password=zero`
- Colunas do XLS: `exercicio_ref`, `ano_apuracao`, `codigo_municipio`, `nome`, `iegm`, `iplanejamento`, `ifiscal`, `ieduc`, `isaude`, `iamb`, `icidade`, `igov`
- Faixas: A (Altamente Eficaz), B+/B (Eficaz), C+/C (Em Fase de Adequação), D (Ineficaz)

### 4. Portal da Transparência — CEIS
- **Sanções:** `https://api.portaldatransparencia.gov.br/api-de-dados/ceis`
- Header obrigatório: `chave-api-dados` (não `chave-api`)
- Cadastro de chave: `portaldatransparencia.gov.br/api-de-dados/cadastrar-email`
- Parâmetros: `cnpjSancionado`, `pagina`
- Campos retornados: `tipoSancao.descricaoResumida`, `dataInicioSancao`, `dataFimSancao`, `orgaoSancionador.nome`, `fundamentacao[0].codigo`

---

## Variáveis de ambiente (.env)

```env
TRANSPARENCIA_API_KEY=sua_chave_aqui
```

Obtenha a chave em: `portaldatransparencia.gov.br/api-de-dados/cadastrar-email`

---

## Órgão de teste atual

| Campo | Valor |
|---|---|
| Órgão | Prefeitura Municipal de Campinas — SP |
| CNPJ | `51885242000140` |
| Código IBGE | `3509502` |
| IEG-M 2023 | C — Em Fase de Adequação |

Configurado em `main.py`:
```python
cnpj        = "51885242000140"
codigo_ibge = "3509502"
```

---

## Como rodar

```bash
# Ativar o ambiente virtual
venv\Scripts\activate          # Windows
# source venv/bin/activate     # Linux/macOS

# Rodar o pipeline
python main.py
```

---

## Dependências instaladas

| Pacote | Versão | Uso |
|---|---|---|
| requests | 2.34.2 | Requisições HTTP |
| python-dotenv | 1.2.2 | Leitura do .env |
| pandas | 3.0.3 | Leitura do XLS do IEG-M |
| xlrd | 2.0.2 | Engine para Excel 97-2003 (.xls) |
| openpyxl | 3.1.5 | Engine para .xlsx (reservado) |

---

## Próximos passos planejados

### Etapa 2 — Análise de empresas fornecedoras
- Usar `collectors/sancoes.py` para checar o CNPJ de empresas vencedoras de licitações no CEIS
- Cruzar fornecedores dos contratos (`nomeRazaoSocialFornecedor` + `niFornecedor`) com sanções
- Criar `collectors/empresa.py` com `analisar_empresa(cnpj_fornecedor)`

### Etapa 3 — Score consolidado de risco
- Compor um score por órgão combinando:
  - IEG-M (gestão geral)
  - % de contratos aditivados (risco de superfaturamento)
  - Obras paralisadas (execução)
  - Histórico de sanções em fornecedores recorrentes
- Criar `processors/score.py` com `calcular_score(resultado_analisar_orgao)`

### Infraestrutura de ingestão (pré-requisito para vencedores por mesorregião)
- Contratar VPS simples (ex: DigitalOcean ~$6/mês)
- Rodar `ingerir_pncp.py` modo completo em background semanalmente
- Endpoint `/contratos` ignora `uf` — ingestão precisa de rate limit controlado e paciência (só viável em servidor dedicado, não na máquina de desenvolvimento)
- Quando `contratos_infra` estiver populada, `buscar_vencedores()` em `mercado.py` retorna ranking por mesorregião diretamente do banco (instantâneo)

### Etapa 4 — Analisador de editais
- Dado um edital (objeto + valor estimado), comparar com contratos anteriores do mesmo órgão
- Identificar padrões de direcionamento (mesmo fornecedor recorrente, valores próximos)
- Usar dados do PNCP: contratos + compras vinculadas (`numeroControlePncpCompra`)

---

## Decisões técnicas registradas

- **`buscar_fornecedores_infra` usa `cnpjOrgao` como parâmetro** — o CNPJ é extraído automaticamente do edital encontrado pelo pipeline, não informado pelo usuário.

- **Abordagem por `uf=SP` + filtro client-side por IBGE foi descartada** — a API retorna 116k+ contratos em ordem aleatória para SP; seria necessário varrer centenas de páginas por janela anual, inviável em tempo e agressivo para a API.

- **Endpoint `/cadastro/v1/orgaos` não existe ou é bloqueado no PNCP** — a conexão é derrubada imediatamente (connection reset). Não usar.

- **`numeroRetificacao` não representa aditivos reais** — o campo é um contador de retificações do registro no PNCP, não de aditivos contratuais. Aditivos reais são buscados via `GET /api/pncp/v1/orgaos/{cnpj}/contratos/{ano}/{sequencial}/aditivos`.

- **`buscar_aditivos()` em `contratos.py` ainda usa `numeroRetificacao`** — essa função é usada no pipeline principal (`analisar_orgao`). Precisa ser corrigida na Etapa 3 (score consolidado).

- **PNCP tem cobertura limitada para anos anteriores** — municípios que aderiram recentemente ao portal não têm contratos indexados em anos passados. O campo `anos_com_dados` no retorno de `buscar_fornecedores_infra` reflete a cobertura real disponível.

- **São Paulo capital e municípios com portais próprios podem não estar no PNCP** — o PNCP rejeita CNPJs não cadastrados com 422 "CNPJ do Órgão/Entidade inválido". Não é erro de código — o município simplesmente não aderiu ao portal.

- **`valorTotalHomologado` está disponível mesmo com `situacaoCompraNome = 'Divulgada no PNCP'`** — o PNCP não atualiza a situação após homologação. Não usar situação como critério de encerramento; usar `valorTotalHomologado > 0` como indicador de licitação concluída.

- **API de contratações limita janela a 365 dias** — `mercado.py` itera em duas janelas anuais para cobrir os 24 meses padrão da análise de mercado.

- **Mediana é mais representativa que média para valores de obras** — a média é distorcida por outliers grandes (contratos acima de R$ 5M puxam a média para cima). Os campos `valor_mediano_*` e `desconto_mediano_pct` são os valores primários; `valor_medio_estimado` e `desconto_medio_pct` são mantidos como referência secundária.

- **Descontos negativos (homologado > estimado) são acréscimos, não descontos** — tratados separadamente nos campos `acrescimos_count` e `acrescimos_pct_total`. Os campos de desconto mínimo/máximo/mediano consideram apenas contratos com `desconto_pct >= 0`.

- **`buscar_inteligencia_mercado` consulta banco local (`pncp_infra.db`) em vez de API ao vivo** — retorna `None` se o banco não existir ou estiver vazio. Banco deve ser populado com `scripts/ingerir_pncp.py` antes de usar.

- **Ingestão completa (~3–4h) deve rodar em infraestrutura dedicada futuramente** — não na máquina de desenvolvimento. Modo `'amostra'` (~13s) é o padrão para desenvolvimento.

- **`amostra_confiavel: True` se `total_analisado >= 10`** — valor atual no código; considerar elevar para 15 quando a base estiver populada com modo completo.

- **Endpoint `/contratos` do PNCP ignora o filtro `uf`** — retorna contratos do Brasil inteiro (~2,16M registros). Filtro SP feito client-side via `unidadeOrgao.ufSigla`. Taxa de aproveitamento ~6% (SP/total Brasil), tornando ingestão em volume inviável na máquina de desenvolvimento.

- **Ingestão de contratos em volume causa rate limit após ~530s de chamadas sequenciais** — o PNCP bloqueia temporariamente após uso intenso da API. Não rodar `contratos_infra` no modo amostra encadeado com contratações. Reservado para VPS dedicada.

- **Vencedores por mesorregião dependem de ingestão de `contratos_infra` em volume** — adiado para quando houver infraestrutura dedicada. A tabela `contratos_infra` existe no banco mas ficará vazia até lá.

- **Para o MVP: `buscar_inteligencia_mercado` (descontos) funciona com editais do banco** — `contratacoes_infra` é populada normalmente pelo modo amostra (~86s). Vencedores históricos por mesorregião ficam para etapa posterior com servidor dedicado.

---

## Limitações conhecidas das APIs

### PNCP — Portal Nacional de Contratações Públicas

| Limitação | Endpoint | Impacto |
|---|---|---|
| Filtro `cnpjOrgao` ignorado em /contratacoes | /contratacoes/publicacao | Validação feita client-side |
| Janela máxima de 365 dias por requisição | ambos | Iterar em janelas anuais |
| `tamanhoPagina` mínimo 10, máximo 50 em /contratacoes | /contratacoes/publicacao | Máximo 50 itens por página |
| `tamanhoPagina` máximo 200 em /contratos | /contratos | 200 itens por página |
| Filtro `uf` ignorado em /contratos | /contratos | Retorna Brasil inteiro (2,16M registros) — filtrar client-side |
| Filtro `codigoModalidadeContratacao` ignorado em /contratos | /contratos | Sem filtro de modalidade disponível |
| `numeroControlePncpCompra` ignorado em /contratos | /contratos | Cruzamento edital→contrato não funciona via API |
| Rate limit após ~530s de chamadas sequenciais | ambos | Ingestão em volume só em VPS dedicada |
| Instabilidade frequente — body vazio com status 200 | ambos | Retry com backoff implementado |
| Cobertura municipal incompleta — anos anteriores a 2024 retornam 204 | ambos | anos_com_dados reflete cobertura real |

### ObrasGov

| Limitação | Impacto |
|---|---|
| Filtro por CNPJ ignorado na API | Filtrar client-side pelo campo `codigo` em `tomadores`/`executores` |

### TCE-SP — IEG-M

| Limitação | Impacto |
|---|---|
| Endpoint `doQuery` retorna 501 para usuários anônimos | Só download XLS funciona com sessão anônima |
| Dados disponíveis apenas para municípios de SP | Não cobre outros estados |

### Portal da Transparência — CEIS/CNEP

| Limitação | Impacto |
|---|---|
| Header deve ser `chave-api-dados` (não `chave-api`) | Erro silencioso se usar nome errado |
| Cobre apenas empresas — não órgãos públicos | Não usar para análise de órgãos |
| Filtro `cnpjSancionado` ignorado na API CEIS e CNEP — retorna primeiros 15 registros globais | **Substituído por leitura local do CSV** — baixar mensalmente em `portaldatransparencia.gov.br/download-de-dados/ceis` |
| Download direto bloqueado por AWS WAF/CAPTCHA | Download manual via browser necessário |

---

## Banco de dados local

Arquivo: `data/pncp_infra.db` (SQLite)
Schema: `data/schema.sql`
Ingestão: `scripts/ingerir_pncp.py`

**Arquivos de dados locais:**
- `data/pncp_infra.db` — banco SQLite com contratações e contratos de infra em SP
- `data/municipios_sp.csv` — 645 municípios de SP com mesorregião (gerado via API IBGE)
- `data/20260529_CEIS.csv` — base completa de sanções CEIS (~23k registros, encoding latin-1, separador `;`)
  Atualizar mensalmente via download manual em `portaldatransparencia.gov.br/download-de-dados/ceis`
  Após baixar novo arquivo, atualizar a constante `CEIS_PATH` em `collectors/sancoes.py`

**Modos de ingestão:**
- `modo='amostra'` (padrão): modalidade 4, últimos 365 dias, 5 páginas — ~13s
- `modo='completo'`: modalidade 4 e 6, 3 anos, todas as páginas — ~3–4h

**Estimativa base completa: ~25.000 contratos de infraestrutura em SP**
- Modalidade 4 (Concorrência): ~3.900
- Modalidade 6 (Pregão): ~21.000
- Taxa de infraestrutura observada: ~26,9% dos contratos brutos

**Visualização:** DB Browser for SQLite (sqlitebrowser.org)

**Campos armazenados:** `numero_controle`, `objeto`, `categoria`, `municipio_nome`,
`codigo_ibge`, `uf`, `orgao_cnpj`, `orgao_nome`, `valor_estimado`, `valor_homologado`,
`desconto_pct`, `modalidade`, `data_publicacao`, `ingerido_em`

**Categorias normalizadas (campo `categoria`):**
- `recapeamento`  ← asfalto, cbuq, fresagem, tapa-buraco
- `pavimentação`  ← pavimentacao, pavimento
- `drenagem`      ← sarjeta, bueiro, galeria
- `viária`        ← viaria
- `contenção`     ← contencao, talude, muro de arrimo
- `calçada`       ← calcada, meio-fio
- `ponte`
- `urbanização`   ← urbanizacao

---

## Collectors implementados

| Arquivo | Função principal | Parâmetro | O que retorna |
|---|---|---|---|
| `pncp.py` | `buscar_um_edital(cnpj)` | CNPJ do órgão | Último edital de infra |
| `obrasgov.py` | `buscar_obra_paralisada(cnpj)` | CNPJ do órgão | Obras paralisadas |
| `tcesp.py` | `buscar_iegm(codigo_ibge)` | Código IBGE | Índice IEG-M |
| `contratos.py` | `buscar_aditivos(cnpj)` | CNPJ do órgão | % contratos aditivados |
| `contratos.py` | `buscar_fornecedores_infra(cnpj)` | CNPJ do órgão | Top 5 fornecedores de infra |
| `mercado.py` | `buscar_inteligencia_mercado(objeto_edital)` | Objeto do edital | Desconto mediano, faixa de descontos — consulta banco local `pncp_infra.db` |
| `sancoes.py` | `buscar_sancoes(cnpj)` | CNPJ da empresa | Sanções no CEIS |

---

## Módulo Analisador

Diretório: `analisador/` — módulos de análise e enriquecimento de dados, independentes dos collectors de coleta ao vivo.

### Arquivos

| Arquivo | O que faz |
|---|---|
| `analisador/sinapi.py` | Consulta SINAPI SP — `buscar_preco_sinapi(codigo, desonerado=False)`, `buscar_por_descricao(texto, desonerado=False)`, `info_tabela()` |
| `analisador/extrator.py` | Extrai planilha orçamentária de PDF — `detectar_e_extrair(caminho)` autodetecta se PDF tem texto (custo zero via pdfplumber) ou imagem (usa API Claude Vision ~$0.20) |

### Fonte de dados SINAPI

- **Arquivo:** `data/sinapi/SINAPI_Referência_2026_04.xlsx`
- **Mês de referência:** 04/2026
- **Total de composições:** 10.378

### Estrutura das abas

| Aba | Regime | Uso |
|---|---|---|
| `Analítico` | — | Códigos reais + descrições (única aba onde `Código da Composição` é legível — nas abas CSD/CCD o campo contém fórmulas sem cache e retorna `0`) |
| `CSD` | Sem desoneração (padrão) | Preços por estado — SP na coluna índice 54 |
| `CCD` | Com desoneração | Preços por estado — SP na coluna índice 54 (estrutura idêntica à CSD) |

### Tabelas de referência

- **Aba CSD:** composições sem desoneração (padrão)
- **Aba CCD:** composições com desoneração
- Ambas no mesmo arquivo, estrutura idêntica, SP na coluna índice 54
- Cache duplo em memória — `_df_sinapi_sd` (CSD) e `_df_sinapi_cd` (CCD)

### Decisões técnicas

- **Cruzamento por descrição exata:** a coluna de código nas abas CSD/CCD retorna `0` (fórmulas sem cache de valor). O código real só é legível na aba `Analítico`. O join é feito por `descricao` (texto idêntico nas duas abas).
- **`drop_duplicates('descricao', keep='first')` na CSD/CCD antes do merge** — existem ~108 descrições duplicadas que causariam linhas extras no join.
- **`header=8` na aba Analítico** → colunas ficam `Unnamed: 0..7`; usar `iloc` para selecionar por posição. Cabeçalhos das composições identificados por `Tipo Item == NaN` (col índice 2).
- **`header=9` nas abas CSD/CCD** → linha 10 do Excel é o cabeçalho de estados.

### Extrator de PDF

- **PDFs digitais:** extração por texto com pdfplumber — custo zero
- **PDFs escaneados/imagem:** extração via Claude API Vision — ~$0.20 por planilha
- **`detectar_e_extrair()`** autodetecta o tipo: se pág 1 tiver > 100 chars de texto usa pdfplumber; caso contrário usa API
- **Páginas de audit trail** (Adobe Acrobat Sign / "Final Audit Report") são ignoradas automaticamente
- **`MODO_DESENVOLVIMENTO = True`** exige confirmação explícita (Enter) antes de chamar a API — evita gastos acidentais
- Extração por texto: regex linha a linha com junção de linhas de continuação; bancos suportados: SINAPI, CDHU, SICRO3, SIURB INFRA, COMPOSIÇÃO

### Tabelas de referência de preços

- **MVP usa apenas SINAPI SP** como referência de comparação
- Itens de outros bancos (CDHU, SICRO3, SIURB INFRA) são comparados com SINAPI como proxy — marcados com alerta "referência aproximada"
- Cobertura típica SINAPI em obras municipais paulistas: ~38% do valor
- Tabelas pendentes para implementação futura:
  * **CDHU** — requer cadastro em `app.cdhu.sp.gov.br/boletim` — verificar se gratuito
  * **SICRO3** — DNIT, obras rodoviárias
  * **SIURB INFRA** — Prefeitura de SP, obras municipais da capital

---

## Módulo Analisador — Estado atual (31/05/2026)

### O que é
Ferramenta independente do pipeline de órgãos. Analisa planilhas orçamentárias e cronogramas financeiros de obras públicas.  
Entry point futuro: `main_analisador.py` (ainda não criado)  
Pasta: `licitatech-intel/analisador/`

### Arquivos implementados

| Arquivo | Função principal | Status |
|---|---|---|
| `analisador/sinapi.py` | `buscar_preco_sinapi(codigo, desonerado=False)`, `buscar_por_descricao(texto)` | ✅ Pronto |
| `analisador/extrator.py` | `detectar_e_extrair(caminho_pdf)` — extrai planilha PDF | ✅ Pronto |

### Arquivos a construir

| Arquivo | O que faz | Prioridade |
|---|---|---|
| `analisador/referencia.py` | Compara itens da planilha com SINAPI — desvio por item | 1 |
| `analisador/estrutural.py` | Curva ABC, BDI, cronograma, duplicatas | 2 |
| `analisador/simulador.py` | Decomposição BDI, lucro, desconto, ponto equilíbrio | 3 |
| `main_analisador.py` | Entry point que orquestra tudo | 4 |

### Tabelas de referência disponíveis
- `data/sinapi/SINAPI_Referência_2026_04.xlsx` — SINAPI abril/2026 SP
  - Aba CSD: sem desoneração (padrão)
  - Aba CCD: com desoneração
  - Cruzamento por descrição (códigos zerados na CSD/CCD — fórmulas sem cache)
  - 10.378 composições disponíveis

### Tabelas pendentes para implementação futura
- **CDHU SP** — requer cadastro em `app.cdhu.sp.gov.br/boletim`
- **SICRO3** — DNIT, obras rodoviárias
- **SIURB INFRA** — Prefeitura de SP

### Decisão MVP
Usar SINAPI como única referência de comparação.  
Itens de outros bancos (CDHU, SICRO3, SIURB) são comparados com SINAPI como proxy — marcados com alerta "referência aproximada".  
Cobertura típica SINAPI em obras municipais paulistas: ~38% do valor.

### PDFs de teste disponíveis na raiz do projeto
- **PanilhaOrcamentaria.pdf** — Cabreúva/SP, 93 itens, R$ 1.524.221,57
  - Bancos: CDHU 60,8% | SINAPI 38,3% | SICRO3 0,9% | SIURB INFRA 0,1%
  - BDI: 23,37% não desonerado
  - Referência: SINAPI 03/26; SICRO3 01/26; CDHU 04/26; SIURB INFRA 01/26
- **cronograma.pdf** — Cronograma físico financeiro da mesma obra

### Seções planejadas do produto
1. **Estrutural** — curva ABC, BDI, coerência cronograma, duplicatas
2. **Referência** — comparação item a item com SINAPI (+ proxy para outros bancos)
3. **Simulador** — decomposição BDI, lucro, ponto de equilíbrio, desconto

### Como o extrator funciona
- PDFs digitais: extração por texto com pdfplumber — custo zero
- PDFs escaneados/imagem: extração via Claude API Vision — ~$0.20 por planilha
- `detectar_e_extrair()` autodetecta o tipo e usa a abordagem correta
- Páginas de audit trail (Adobe Acrobat Sign) são ignoradas automaticamente
- `MODO_DESENVOLVIMENTO = True` em `extrator.py` exige confirmação antes de chamar API
