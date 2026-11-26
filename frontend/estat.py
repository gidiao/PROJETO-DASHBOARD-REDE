import logging
from database import Database

logger = logging.getLogger("scaar")


class EstatisticaService:
    def __init__(self):
        # Parâmetros de Literatura (Limiares de Decisão)
        self.LIMITE_CPU_ALERTA = 85.0
        self.LIMITE_RAM_ALERTA = 85.0
        self.LIMITE_PING_CRITICO = 150.0
        self.LIMITE_JITTER_ALERTA = 30.0

    def avaliar_saude(self, max_cpu, max_ram, avg_ping, max_jitter, pacotes_perdidos, erros_hw):
        """Gera um diagnóstico automatizado para tomada de decisão"""
        alertas = []

        if max_cpu >= self.LIMITE_CPU_ALERTA:
            alertas.append("Gargalo de CPU")
        if max_ram >= self.LIMITE_RAM_ALERTA:
            alertas.append("Esgotamento de RAM")
        if avg_ping >= self.LIMITE_PING_CRITICO:
            alertas.append("Latência Crítica")
        if max_jitter >= self.LIMITE_JITTER_ALERTA:
            alertas.append("Jitter Alto")
        if pacotes_perdidos > 0:
            alertas.append("Perda de Pacotes")
        if erros_hw > 0:
            alertas.append("Erros na Interface")

        if not alertas:
            return "Normal"
        return " | ".join(alertas)

    def obter_estatisticas(self, data_inicio, data_fim):
        """Busca e cruza os dados de hardware e rede no banco de dados"""
        inicio_formatado = f"{data_inicio} 00:00:00"
        fim_formatado = f"{data_fim} 23:59:59"

        db = Database()
        db.conectar()

        if not db.conexao:
            return {
                "codigo": "SCAAR-DB-001",
                "titulo": "Falha de conexão com o banco de dados",
                "mensagem": "Não foi possível estabelecer conexão com a base de dados de monitoramento.",
                "modulo": "Estatísticas (/api/estatisticas)",
                "status_code": 500
            }

        cursor = db.conexao.cursor(dictionary=True)

        try:
            query = """
                WITH hw_stats AS (
                    SELECT 
                        id_host, 
                        CAST(DATE(data_hora_coleta) AS CHAR) AS data_coleta, 
                        HOUR(data_hora_coleta) AS hora,
                        AVG(cpu_percentual) AS avg_cpu, 
                        MAX(cpu_percentual) AS max_cpu,
                        AVG((memoria_usada_mb / memoria_total_mb) * 100) AS avg_ram_pct,
                        MAX((memoria_usada_mb / memoria_total_mb) * 100) AS max_ram_pct,
                        SUM(erros_rede_in + erros_rede_out) AS erros_interface
                    FROM metricas_hardware
                    WHERE data_hora_coleta BETWEEN %s AND %s
                    GROUP BY id_host, DATE(data_hora_coleta), HOUR(data_hora_coleta)
                ),
                net_stats AS (
                    SELECT 
                        id_host, 
                        CAST(DATE(data_hora_teste) AS CHAR) AS data_teste, 
                        HOUR(data_hora_teste) AS hora,
                        AVG(ping_ms) AS avg_ping, 
                        MAX(ping_ms) AS max_ping,
                        AVG(jitter_ms) AS avg_jitter, 
                        MAX(jitter_ms) AS max_jitter,
                        SUM(pacotes_descartados) AS total_pacotes_perdidos
                    FROM testes_rede
                    WHERE data_hora_teste BETWEEN %s AND %s
                    GROUP BY id_host, DATE(data_hora_teste), HOUR(data_hora_teste)
                )
                SELECT 
                    h.nome_maquina,
                    hw.data_coleta, 
                    hw.hora, 
                    hw.avg_cpu, hw.max_cpu, 
                    hw.avg_ram_pct, hw.max_ram_pct, hw.erros_interface,
                    COALESCE(ns.avg_ping, 0) AS avg_ping, 
                    COALESCE(ns.max_ping, 0) AS max_ping, 
                    COALESCE(ns.avg_jitter, 0) AS avg_jitter, 
                    COALESCE(ns.max_jitter, 0) AS max_jitter, 
                    COALESCE(ns.total_pacotes_perdidos, 0) AS total_pacotes_perdidos
                FROM hw_stats hw
                JOIN hosts h ON hw.id_host = h.id_host
                LEFT JOIN net_stats ns 
                    ON hw.id_host = ns.id_host 
                    AND hw.data_coleta = ns.data_teste 
                    AND hw.hora = ns.hora
                ORDER BY h.nome_maquina, hw.data_coleta, hw.hora;
            """

            cursor.execute(query, (inicio_formatado, fim_formatado, inicio_formatado, fim_formatado))
            resultados = cursor.fetchall()

            dados_formatados = []
            for linha in resultados:
                max_cpu = round(float(linha['max_cpu'] or 0), 2)
                max_ram = round(float(linha['max_ram_pct'] or 0), 2)
                avg_ping = round(float(linha['avg_ping'] or 0), 2)
                max_jitter = round(float(linha['max_jitter'] or 0), 2)
                pacotes_perd = int(linha['total_pacotes_perdidos'] or 0)
                erros_hw = int(linha['erros_interface'] or 0)

                status = self.avaliar_saude(max_cpu, max_ram, avg_ping, max_jitter, pacotes_perd, erros_hw)

                dados_formatados.append({
                    'maquina': linha['nome_maquina'],
                    'data': linha['data_coleta'],
                    'hora': linha['hora'],
                    'estatisticas_hardware': {
                        'media_cpu_pct': round(float(linha['avg_cpu'] or 0), 2),
                        'pico_cpu_pct': max_cpu,
                        'media_ram_pct': round(float(linha['avg_ram_pct'] or 0), 2),
                        'pico_ram_pct': max_ram,
                        'erros_interface': erros_hw
                    },
                    'estatisticas_rede': {
                        'media_ping_ms': avg_ping,
                        'pico_ping_ms': round(float(linha['max_ping'] or 0), 2),
                        'media_jitter_ms': round(float(linha['avg_jitter'] or 0), 2),
                        'pico_jitter_ms': max_jitter,
                        'pacotes_descartados': pacotes_perd
                    },
                    'status_decisao': status
                })

            return {"dados": dados_formatados, "status_code": 200}

        except Exception as e:
            logger.error(f"[SCAAR-DB-002] [Estatísticas] Erro ao executar consulta SQL: {e}")
            return {
                "codigo": "SCAAR-DB-002",
                "titulo": "Erro ao consultar estatísticas",
                "mensagem": "O servidor encontrou uma falha ao consultar o histórico de desempenho no banco de dados.",
                "modulo": "Estatísticas (/api/estatisticas)",
                "status_code": 500
            }
        finally:
            cursor.close()
            db.fechar()
