import json
import os
import csv

DB_LOCAL = "auditorias_tucson.json"

def salvar_auditoria(dados):
    historico = []
    if os.path.exists(DB_LOCAL):
        with open(DB_LOCAL, "r", encoding="utf-8") as f:
            try:
                historico = json.load(f)
            except:
                pass
    historico.append(dados)
    with open(DB_LOCAL, "w", encoding="utf-8") as f:
        json.dump(historico, f, ensure_ascii=False, indent=4)

def ler_historico():
    if os.path.exists(DB_LOCAL):
        try:
            with open(DB_LOCAL, "r", encoding="utf-8") as f:
                conteudo = f.read().strip()
                return json.loads(conteudo) if conteudo else []
        except:
            return []
    return []

def exportar_para_csv(nome_ficheiro="relatorio_auditorias.csv"):
    dados = ler_historico()
    if not dados:
        return False, "Nenhum dado para exportar."
    
    # Recolhe todas as chaves únicas de todos os registos (evita erros se faltarem campos em registos antigos)
    chaves = set()
    for linha in dados:
        chaves.update(linha.keys())
    chaves = list(chaves)
    
    try:
        with open(nome_ficheiro, "w", newline="", encoding="utf-8-sig") as f:
            escritor = csv.DictWriter(f, fieldnames=chaves, restval="")
            escritor.writeheader()
            for linha in dados:
                escritor.writerow(linha)
        return True, nome_ficheiro
    except Exception as e:
        return False, str(e)