import requests
import pandas as pd
from io import BytesIO

PAINEL_URL = "https://painel.tce.sp.gov.br"
WCDF_PATH  = "/pentaho/api/repos/%3Apublic%3Aieg_m%3Aiegm.wcdf/generatedContent"
QUERY_PATH = "/pentaho/plugin/cda/api/doQuery"
ANO_PADRAO = 2023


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
    return pd.read_excel(BytesIO(r.content), engine="xlrd")


def buscar_iegm(codigo_ibge: str, ano: int = ANO_PADRAO) -> dict | None:
    try:
        sessao = _obter_sessao()
        df = _baixar_xls(ano, sessao)
        row = df[df["codigo_municipio"] == int(codigo_ibge)]
        if row.empty:
            print(f"Município {codigo_ibge} não encontrado no IEG-M {ano}.")
            return None
        r = row.iloc[0]
        return {
            "municipio":      r["nome"],
            "ano":            int(r["exercicio_ref"]),
            "indice_geral":   r["iegm"],
            "classificacao":  _classificar(r["iegm"]),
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
