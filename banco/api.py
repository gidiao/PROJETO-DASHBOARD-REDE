import os
import re
import logging
from datetime import datetime
from logging.handlers import RotatingFileHandler
from flask import Flask, jsonify, request, send_file, Response
from flask_cors import CORS
from database import Database
from estat import EstatisticaService

# =====================================
# CONFIGURAÇÃO DE LOGS PERSISTENTES
# =====================================
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_FILE_PATH = os.path.join(BASE_DIR, "scaar_erros.log")

logger = logging.getLogger("scaar")
logger.setLevel(logging.INFO)

if not logger.handlers:
    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )

    # Arquivo rotativo (máx. 2 MB por arquivo, mantém 3 backups para proteger o cartão SD)
    file_handler = RotatingFileHandler(
        LOG_FILE_PATH,
        maxBytes=2 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8"
    )
    file_handler.setLevel(logging.ERROR)
    file_handler.setFormatter(formatter)

    # Saída no console/systemd
    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(formatter)

    logger.addHandler(file_handler)
    logger.addHandler(console_handler)

app = Flask(__name__)
CORS(app)


def resposta_erro(codigo, titulo, mensagem, status_code, modulo="API", detalhe_log=None, registrar_log=True):
    """Monta resposta JSON padronizada para o frontend e registra detalhes técnicos no log."""
    if registrar_log:
        logger.error(f"[{codigo}] [{modulo}] {detalhe_log or mensagem}")

    return jsonify({
        "codigo": codigo,
        "titulo": titulo,
        "mensagem": mensagem,
        "modulo": modulo,
        "horario": datetime.now().strftime("%d/%m/%Y %H:%M:%S")
    }), status_code


# =====================================
# ROTAS SILENCIOSAS (EVITAM RUÍDO NO LOG)
# =====================================
@app.route('/favicon.ico')
@app.route('/robots.txt')
def ignorar_ruido_navegador():
    return '', 204


# =====================================
# TRATAMENTO GLOBAL DE ERROS HTTP
# =====================================
@app.errorhandler(404)
def erro_nao_encontrado(e):
    ip_cliente = request.remote_addr or "desconhecido"
    # Só grava no log se for uma tentativa real de acessar um endpoint da API
    deve_registrar = request.path.startswith("/api/")

    return resposta_erro(
        codigo="SCAAR-API-404",
        titulo="Recurso não encontrado",
        mensagem="A rota solicitada não existe no servidor de monitoramento.",
        status_code=404,
        modulo=f"Rota ({request.path})",
        detalhe_log=f"Rota não encontrada: {request.method} {request.path} (origem: {ip_cliente})",
        registrar_log=deve_registrar
    )


@app.errorhandler(405)
def metodo_nao_permitido(e):
    ip_cliente = request.remote_addr or "desconhecido"
    deve_registrar = request.path.startswith("/api/")

    return resposta_erro(
        codigo="SCAAR-API-405",
        titulo="Método HTTP não permitido",
        mensagem="O método utilizado não é suportado para esta rota.",
        status_code=405,
        modulo=f"Rota ({request.path})",
        detalhe_log=f"Método não permitido: {request.method} {request.path} (origem: {ip_cliente})",
        registrar_log=deve_registrar
    )


@app.errorhandler(500)
def erro_interno_servidor(e):
    ip_cliente = request.remote_addr or "desconhecido"
    return resposta_erro(
        codigo="SCAAR-API-500",
        titulo="Erro interno no servidor",
        mensagem="Ocorreu uma falha inesperada ao processar a solicitação.",
        status_code=500,
        modulo=f"Rota ({request.path})",
        detalhe_log=f"Exceção interna não tratada em {request.method} {request.path} (origem: {ip_cliente}): {e}"
    )


# =====================================
# ROTAS DE MONITORAMENTO
# =====================================
@app.route('/api/estado', methods=['GET'])
def obter_estado():
    db = Database()
    db.conectar()
    if not db.conexao:
        return resposta_erro(
            codigo="SCAAR-DB-001",
            titulo="Falha de conexão com o banco de dados",
            mensagem="Não foi possível estabelecer conexão com a base de dados de monitoramento.",
            status_code=500,
            modulo="Dashboard (/api/estado)",
            registrar_log=False  # Já registrado em database.py
        )

    cursor = db.conexao.cursor(dictionary=True)
    try:
        # Tolerância de 45s para manter máquinas online durante o teste de rede (~20s)
        cursor.execute("""
            SELECT h.id_host, h.nome_maquina, h.sistema_operacional, h.endereco_ip,
                   m.cpu_percentual, m.memoria_usada_mb, m.memoria_total_mb, 
                   m.data_hora_coleta, m.erros_rede_in, m.erros_rede_out
            FROM hosts h
            JOIN metricas_hardware m ON h.id_host = m.id_host
            WHERE m.id_metrica_hw = (
                SELECT MAX(id_metrica_hw) 
                FROM metricas_hardware 
                WHERE id_host = h.id_host
            )
            AND m.data_hora_coleta >= NOW() - INTERVAL 45 SECOND
            ORDER BY m.data_hora_coleta DESC
        """)
        hosts_ativos = cursor.fetchall()

        maquinas = []
        for hw in hosts_ativos:
            cursor.execute(
                "SELECT * FROM testes_rede WHERE id_host = %s ORDER BY data_hora_teste DESC LIMIT 1",
                (hw['id_host'],)
            )
            tr = cursor.fetchone()

            hw['data_hora_coleta'] = str(hw['data_hora_coleta']) if hw['data_hora_coleta'] else None
            if tr and tr.get('data_hora_teste'):
                tr['data_hora_teste'] = str(tr['data_hora_teste'])

            maquinas.append({
                "host": {
                    "id_host": hw['id_host'],
                    "nome_maquina": hw['nome_maquina'],
                    "sistema_operacional": hw['sistema_operacional'],
                    "endereco_ip": hw['endereco_ip']
                },
                "hardware": hw,
                "teste_rede": tr or {}
            })

        return jsonify(maquinas)
    except Exception as e:
        return resposta_erro(
            codigo="SCAAR-DB-002",
            titulo="Erro ao consultar dados",
            mensagem="O servidor encontrou uma falha ao consultar o estado atual das máquinas.",
            status_code=500,
            modulo="Dashboard (/api/estado)",
            detalhe_log=f"Erro SQL em /api/estado: {e}"
        )
    finally:
        cursor.close()
        db.fechar()


@app.route('/api/testes-rede', methods=['GET'])
def testes_rede():
    limite = request.args.get('limite', 100, type=int)
    db = Database()
    db.conectar()
    if not db.conexao:
        return resposta_erro(
            codigo="SCAAR-DB-001",
            titulo="Falha de conexão com o banco de dados",
            mensagem="Não foi possível estabelecer conexão com a base de dados de monitoramento.",
            status_code=500,
            modulo="Testes de Rede (/api/testes-rede)",
            registrar_log=False
        )

    cursor = db.conexao.cursor(dictionary=True)
    try:
        sql = """
            SELECT t.*, h.nome_maquina 
            FROM testes_rede t
            LEFT JOIN hosts h ON t.id_host = h.id_host
            ORDER BY t.data_hora_teste DESC
            LIMIT %s
        """
        cursor.execute(sql, (limite,))
        resultados = cursor.fetchall()

        for row in resultados:
            if 'data_hora_teste' in row and row['data_hora_teste']:
                row['data_hora_teste'] = str(row['data_hora_teste'])

        return jsonify(resultados)
    except Exception as e:
        return resposta_erro(
            codigo="SCAAR-DB-002",
            titulo="Erro ao consultar dados",
            mensagem="O servidor encontrou uma falha ao consultar o histórico de testes de rede.",
            status_code=500,
            modulo="Testes de Rede (/api/testes-rede)",
            detalhe_log=f"Erro SQL em /api/testes-rede: {e}"
        )
    finally:
        cursor.close()
        db.fechar()


@app.route('/api/estatisticas', methods=['GET'])
def get_estatisticas():
    data_inicio = request.args.get('inicio')
    data_fim = request.args.get('fim')

    if not data_inicio or not data_fim:
        return resposta_erro(
            codigo="SCAAR-API-400",
            titulo="Parâmetros inválidos",
            mensagem="Informe as datas de início e fim no formato AAAA-MM-DD para consultar as estatísticas.",
            status_code=400,
            modulo="Estatísticas (/api/estatisticas)",
            detalhe_log=f"Parâmetros ausentes: inicio={data_inicio}, fim={data_fim}"
        )

    try:
        datetime.strptime(data_inicio, "%Y-%m-%d")
        datetime.strptime(data_fim, "%Y-%m-%d")
    except ValueError:
        return resposta_erro(
            codigo="SCAAR-API-400",
            titulo="Formato de data inválido",
            mensagem="As datas informadas devem estar no formato AAAA-MM-DD.",
            status_code=400,
            modulo="Estatísticas (/api/estatisticas)",
            detalhe_log=f"Formato de data inválido: inicio={data_inicio}, fim={data_fim}"
        )

    servico = EstatisticaService()
    resultado = servico.obter_estatisticas(data_inicio, data_fim)

    if "codigo" in resultado:
        return jsonify({
            "codigo": resultado["codigo"],
            "titulo": resultado["titulo"],
            "mensagem": resultado["mensagem"],
            "modulo": resultado.get("modulo", "Estatísticas (/api/estatisticas)"),
            "horario": datetime.now().strftime("%d/%m/%Y %H:%M:%S")
        }), resultado["status_code"]

    return jsonify(resultado["dados"]), resultado["status_code"]


# =====================================
# ROTAS DE LOGS DE ERRO
# =====================================
LOG_LINE_PATTERN = re.compile(
    r"^(?P<data_hora>\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})\s*\|\s*"
    r"(?P<nivel>[A-Z]+)\s*\|\s*"
    r"(?:\[(?P<codigo>SCAAR-[A-Z]+-\d+)\]\s*)?"
    r"(?:\[(?P<modulo>[^\]]+)\]\s*)?"
    r"(?P<mensagem>.*)$"
)


@app.route('/api/logs', methods=['GET'])
def obter_logs():
    limite = request.args.get('limite', 200, type=int)
    limite = max(1, min(limite, 1000))
    filtro_codigo = (request.args.get('codigo') or '').strip().upper()

    if not os.path.exists(LOG_FILE_PATH):
        return jsonify({
            "total": 0,
            "arquivo": os.path.basename(LOG_FILE_PATH),
            "logs": []
        })

    try:
        with open(LOG_FILE_PATH, "r", encoding="utf-8", errors="replace") as arquivo:
            linhas = [linha.strip() for linha in arquivo if linha.strip()]

        registros = []
        for linha in reversed(linhas):
            match = LOG_LINE_PATTERN.match(linha)
            if match:
                item = {
                    "data_hora": match.group("data_hora"),
                    "nivel": match.group("nivel"),
                    "codigo": match.group("codigo") or "SCAAR-API-500",
                    "modulo": match.group("modulo") or "Sistema",
                    "mensagem": match.group("mensagem").strip(),
                    "linha_bruta": linha
                }
            else:
                item = {
                    "data_hora": "--",
                    "nivel": "ERROR",
                    "codigo": "SCAAR-API-500",
                    "modulo": "Sistema",
                    "mensagem": linha,
                    "linha_bruta": linha
                }

            if filtro_codigo and filtro_codigo != "TODOS" and item["codigo"] != filtro_codigo:
                continue

            registros.append(item)
            if len(registros) >= limite:
                break

        return jsonify({
            "total": len(registros),
            "arquivo": os.path.basename(LOG_FILE_PATH),
            "logs": registros
        })
    except Exception as e:
        return resposta_erro(
            codigo="SCAAR-API-500",
            titulo="Erro ao ler arquivo de logs",
            mensagem="Não foi possível carregar o histórico de logs armazenado no servidor.",
            status_code=500,
            modulo="Logs (/api/logs)",
            detalhe_log=f"Falha ao ler {LOG_FILE_PATH}: {e}"
        )


@app.route('/api/logs/frontend', methods=['POST'])
def registrar_logs_frontend():
    dados = request.get_json(silent=True) or {}
    eventos = dados.get("logs", [])

    if not isinstance(eventos, list) or not eventos:
        return jsonify({"salvos": 0}), 200

    ip_cliente = request.remote_addr or "desconhecido"
    salvos = 0

    for ev in eventos:
        codigo = str(ev.get("codigo") or "SCAAR-NET-001").strip()
        modulo = str(ev.get("modulo") or "Frontend").strip()
        horario_origem = str(ev.get("horario") or "--").strip()
        mensagem = str(ev.get("mensagem") or "Falha de comunicação com a API.").strip()

        logger.error(
            f"[{codigo}] [{modulo}] {mensagem} "
            f"(ocorrido em: {horario_origem} | origem: {ip_cliente})"
        )
        salvos += 1

    return jsonify({"salvos": salvos}), 201


@app.route('/api/logs/download', methods=['GET'])
def baixar_logs():
    if not os.path.exists(LOG_FILE_PATH):
        return Response(
            "Nenhum erro registrado até o momento.\n",
            mimetype="text/plain; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=scaar_erros.log"}
        )

    return send_file(
        LOG_FILE_PATH,
        as_attachment=True,
        download_name="scaar_erros.log",
        mimetype="text/plain"
    )


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=True)
