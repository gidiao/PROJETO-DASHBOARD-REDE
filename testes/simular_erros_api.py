"""
Simulador de Erros em Tempo Real — SCAAR (Integração HTTP)
==========================================================
Executa requisições reais contra a API Flask na Raspberry Pi para gerar
evidências no arquivo scaar_erros.log e validar os códigos HTTP/JSON retornados.

Como executar (do PC ou da própria Raspberry Pi):
    python3 simular_erros_api.py
    python3 simular_erros_api.py http://192.168.0.110:5000
"""

import json
import sys
import urllib.error
import urllib.request
from datetime import datetime

BASE_URL = (sys.argv[1] if len(sys.argv) > 1 else "http://192.168.0.110:5000").rstrip("/")


def requisitar(metodo, caminho, body=None, base_url=BASE_URL, timeout=5):
    url = f"{base_url}{caminho}"
    data = None
    headers = {}

    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=data, headers=headers, method=metodo)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            conteudo = resp.read().decode("utf-8", errors="replace")
            try:
                return resp.status, json.loads(conteudo) if conteudo else None
            except json.JSONDecodeError:
                return resp.status, conteudo
    except urllib.error.HTTPError as err:
        conteudo = err.read().decode("utf-8", errors="replace")
        try:
            return err.code, json.loads(conteudo) if conteudo else None
        except json.JSONDecodeError:
            return err.code, conteudo
    except urllib.error.URLError as err:
        return None, str(err.reason)


def imprimir_resultado(id_teste, descricao, passou, detalhe):
    status = "PASSOU" if passou else "FALHOU"
    print(f"[{status}] {id_teste:<12} | {descricao:<40} | {detalhe}")


def executar_simulacoes():
    print("=" * 95)
    print(f"SIMULAÇÃO DE TESTES DE ERRO — SCAAR | Alvo: {BASE_URL}")
    print("=" * 95)

    resultados = []

    # 1. SCAAR-API-404
    status, payload = requisitar("GET", "/api/teste-invalido")
    ok = status == 404 and isinstance(payload, dict) and payload.get("codigo") == "SCAAR-API-404"
    imprimir_resultado("CT-ERR-404", "Rota inexistente (/api/teste-invalido)", ok, f"HTTP {status} | codigo={payload.get('codigo') if isinstance(payload, dict) else payload}")
    resultados.append(ok)

    # 2. SCAAR-API-400 (sem parâmetros)
    status, payload = requisitar("GET", "/api/estatisticas")
    ok = status == 400 and isinstance(payload, dict) and payload.get("codigo") == "SCAAR-API-400"
    imprimir_resultado("CT-ERR-400A", "Estatísticas sem parâmetros", ok, f"HTTP {status} | codigo={payload.get('codigo') if isinstance(payload, dict) else payload}")
    resultados.append(ok)

    # 3. SCAAR-API-400 (data inválida)
    status, payload = requisitar("GET", "/api/estatisticas?inicio=2026-99-99&fim=2026-11-25")
    ok = status == 400 and isinstance(payload, dict) and payload.get("codigo") == "SCAAR-API-400"
    imprimir_resultado("CT-ERR-400B", "Estatísticas com data inválida", ok, f"HTTP {status} | codigo={payload.get('codigo') if isinstance(payload, dict) else payload}")
    resultados.append(ok)

    # 4. SCAAR-API-405 (método POST em rota GET)
    status, payload = requisitar("POST", "/api/estado")
    ok = status == 405 and isinstance(payload, dict) and payload.get("codigo") == "SCAAR-API-405"
    imprimir_resultado("CT-ERR-405", "POST em /api/estado (somente GET)", ok, f"HTTP {status} | codigo={payload.get('codigo') if isinstance(payload, dict) else payload}")
    resultados.append(ok)

    # 5. Silenciamento de ruído (/favicon.ico)
    status, _ = requisitar("GET", "/favicon.ico")
    ok = status == 204
    imprimir_resultado("CT-RUIDO-01", "Silenciamento de /favicon.ico", ok, f"HTTP {status} (esperado 204)")
    resultados.append(ok)

    # 6. SCAAR-NET-001 (simulação de porta fechada + sincronização via POST /api/logs/frontend)
    status_off, motivo_off = requisitar("GET", "/api/estado", base_url="http://127.0.0.1:59999", timeout=2)
    falha_rede_detectada = status_off is None
    horario_agora = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
    status_sync, payload_sync = requisitar(
        "POST",
        "/api/logs/frontend",
        body={
            "logs": [
                {
                    "codigo": "SCAAR-NET-001",
                    "modulo": "Simulador (/api/estado)",
                    "mensagem": f"Simulação de queda de conexão detectada ({motivo_off}).",
                    "horario": horario_agora
                }
            ]
        }
    )
    ok = falha_rede_detectada and status_sync == 201 and isinstance(payload_sync, dict) and payload_sync.get("salvos") == 1
    imprimir_resultado("CT-ERR-NET", "Queda de rede + sync SCAAR-NET-001", ok, f"Sync HTTP {status_sync} | salvos={payload_sync.get('salvos') if isinstance(payload_sync, dict) else payload_sync}")
    resultados.append(ok)

    # 7. Verificação final na rota /api/logs
    status_logs, payload_logs = requisitar("GET", "/api/logs?limite=50")
    codigos_gravados = set()
    if status_logs == 200 and isinstance(payload_logs, dict):
        codigos_gravados = {item.get("codigo") for item in payload_logs.get("logs", [])}
    esperados = {"SCAAR-API-404", "SCAAR-API-400", "SCAAR-API-405", "SCAAR-NET-001"}
    ok_logs = status_logs == 200 and esperados.issubset(codigos_gravados)
    imprimir_resultado("CT-LOG-01", "Persistência em scaar_erros.log", ok_logs, f"Códigos encontrados: {sorted(codigos_gravados)}")
    resultados.append(ok_logs)

    print("=" * 95)
    aprovados = sum(resultados)
    print(f"Resumo: {aprovados}/{len(resultados)} testes aprovados.")
    print("Obs.: Para simular SCAAR-DB-001, SCAAR-DB-002 e SCAAR-API-500 sem afetar o servidor,")
    print("      execute 'python3 test_erros_unitarios.py' na Raspberry Pi.")
    print("=" * 95)


if __name__ == "__main__":
    executar_simulacoes()
