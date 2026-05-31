import datetime
import os
import requests
import pandas as pd
from io import BytesIO

PAINEL_URL = "https://painel.tce.sp.gov.br"
WCDF_PATH  = "/pentaho/api/repos/%3Apublic%3Aieg_m%3Aiegm.wcdf/generatedContent"
QUERY_PATH = "/pentaho/plugin/cda/api/doQuery"

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")


def _obter_sessao() -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = "Mozilla/5.0"
    s.get(f"{PAINEL_URL}{WCDF_PATH}?userid=anony&password=zero", timeout=15)
    return s


def _baixar_xls(ano: int, sessao: requests.Session) -> pd.DataFrame:
    params = (
        f"?path=/public/ieg_m/iegm.cda"
        f"&dataAccessId=faixaTodosMunicipiosPeriodo"
        f"&parampExercicio_mapa={ano}"
        f"&parampRegiao=-1"
        f"&outputType=xls"
        f"&settingattachmentName=ListagemGeralFaixa.xls"
    )
    r = sessao.get(f"{PAINEL_URL}{QUERY_PATH}{params}", timeout=45)
    r.raise_for_status()
    df = pd.read_excel(BytesIO(r.content), engine="xlrd")
    if len(df) > 0 and "codigo_municipio" in df.columns:
        # Salva localmente para reutilizar em execuções futuras
        os.makedirs(DATA_DIR, exist_ok=True)
        caminho = os.path.join(DATA_DIR, f"iegm_{ano}.xls")
        with open(caminho, "wb") as f:
            f.write(r.content)
    return df


def _carregar_xls(ano: int, sessao: requests.Session) -> pd.DataFrame | None:
    """Carrega do cache local se disponível; caso contrário baixa e salva."""
    caminho = os.path.join(DATA_DIR, f"iegm_{ano}.xls")
    if os.path.exists(caminho):
        try:
            df = pd.read_excel(caminho, engine="xlrd")
            if len(df) > 0 and "codigo_municipio" in df.columns:
                return df
        except Exception:
            pass  # arquivo corrompido — tenta baixar novamente
    try:
        df = _baixar_xls(ano, sessao)
        if len(df) > 0 and "codigo_municipio" in df.columns:
            return df
    except Exception:
        pass
    return None


def _ano_mais_recente(sessao: requests.Session) -> int:
    """Tenta anos em ordem decrescente e retorna o primeiro com dados válidos."""
    ano_atual = datetime.date.today().year
    anos = [ano_atual - i for i in range(3)]   # ex: [2026, 2025, 2024]
    for ano in anos:
        df = _carregar_xls(ano, sessao)
        if df is not None:
            return ano
    return anos[-1]   # fallback: ano mais antigo testado


def buscar_iegm(codigo_ibge: str, ano: int = None) -> dict | None:
    try:
        sessao = _obter_sessao()
        if ano is None:
            ano = _ano_mais_recente(sessao)
        df = _carregar_xls(ano, sessao)
        if df is None:
            print(f"IEG-M: nenhum dado disponível para o ano {ano}.")
            return None
        row = df[df["codigo_municipio"] == int(codigo_ibge)]
        if row.empty:
            print(f"Município {codigo_ibge} não encontrado no IEG-M {ano}.")
            return None
        r = row.iloc[0]
        return {
            "municipio":     r["nome"],
            "ano":           int(r["exercicio_ref"]),
            "indice_geral":  r["iegm"],
            "classificacao": _classificar(r["iegm"]),
        }
    except Exception as e:
        print(f"Erro ao buscar IEG-M: {e}")
        return None


def _classificar(faixa: str) -> str:
    mapa = {
        "A":  "Altamente Eficaz",
        "B+": "Eficaz",
        "B":  "Eficaz",
        "C+": "Em Fase de Adequação",
        "C":  "Em Fase de Adequação",
        "D":  "Ineficaz",
    }
    return mapa.get(str(faixa).strip(), "Não classificado")
