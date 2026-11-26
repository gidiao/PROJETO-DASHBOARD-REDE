"""
Suíte de Testes Automatizados de Erros — SCAAR (Backend)
========================================================
Reproduz todos os códigos de erro do catálogo SCAAR de forma isolada e segura
(usando Flask test_client e mocks, sem precisar parar o MariaDB nem alterar
arquivos reais do sistema).

Como executar (na pasta onde estão api.py, database.py e estat.py):
    python3 test_erros_unitarios.py
ou com pytest:
    pytest -v test_erros_unitarios.py
"""

import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import api


class TestCodigosErroSCAAR(unittest.TestCase):
    def setUp(self):
        api.app.config["TESTING"] = True
        self.client = api.app.test_client()

        # Usa um arquivo de log temporário para não poluir o scaar_erros.log de produção
        self.temp_log = tempfile.NamedTemporaryFile(delete=False, suffix=".log")
        self.temp_log.close()
        self.original_log_path = api.LOG_FILE_PATH
        api.LOG_FILE_PATH = self.temp_log.name

    def tearDown(self):
        api.LOG_FILE_PATH = self.original_log_path
        if os.path.exists(self.temp_log.name):
            os.remove(self.temp_log.name)

    # ------------------------------------------------------------------
    # CT-ERR-404: Rota inexistente em /api/* + silenciamento de ruídos
    # ------------------------------------------------------------------
    def test_ct_err_404_rota_inexistente(self):
        resp = self.client.get("/api/teste-invalido")
        self.assertEqual(resp.status_code, 404)
        dados = resp.get_json()
        self.assertEqual(dados["codigo"], "SCAAR-API-404")
        self.assertIn("horario", dados)

    def test_ct_err_ruido_favicon_e_robots_silenciados(self):
        resp_fav = self.client.get("/favicon.ico")
        resp_rob = self.client.get("/robots.txt")
        self.assertEqual(resp_fav.status_code, 204)
        self.assertEqual(resp_rob.status_code, 204)

    # ------------------------------------------------------------------
    # CT-ERR-400: Parâmetros ausentes e formato de data inválido
    # ------------------------------------------------------------------
    def test_ct_err_400_parametros_ausentes(self):
        resp = self.client.get("/api/estatisticas")
        self.assertEqual(resp.status_code, 400)
        dados = resp.get_json()
        self.assertEqual(dados["codigo"], "SCAAR-API-400")

    def test_ct_err_400_data_invalida(self):
        resp = self.client.get("/api/estatisticas?inicio=2026-99-99&fim=2026-11-25")
        self.assertEqual(resp.status_code, 400)
        dados = resp.get_json()
        self.assertEqual(dados["codigo"], "SCAAR-API-400")

    # ------------------------------------------------------------------
    # CT-ERR-405: Método HTTP não permitido
    # ------------------------------------------------------------------
    def test_ct_err_405_metodo_nao_permitido(self):
        resp = self.client.post("/api/estado")
        self.assertEqual(resp.status_code, 405)
        dados = resp.get_json()
        self.assertEqual(dados["codigo"], "SCAAR-API-405")

    # ------------------------------------------------------------------
    # CT-ERR-DB-001: Falha de conexão com o MariaDB (mock sem parar serviço)
    # ------------------------------------------------------------------
    @patch("api.Database")
    def test_ct_err_db_001_estado_sem_banco(self, mock_db_cls):
        instancia = mock_db_cls.return_value
        instancia.conexao = None
        instancia.conectar.return_value = None

        resp = self.client.get("/api/estado")
        self.assertEqual(resp.status_code, 500)
        dados = resp.get_json()
        self.assertEqual(dados["codigo"], "SCAAR-DB-001")

    @patch("estat.Database")
    def test_ct_err_db_001_estatisticas_sem_banco(self, mock_db_cls):
        instancia = mock_db_cls.return_value
        instancia.conexao = None
        instancia.conectar.return_value = None

        resp = self.client.get("/api/estatisticas?inicio=2026-11-01&fim=2026-11-25")
        self.assertEqual(resp.status_code, 500)
        dados = resp.get_json()
        self.assertEqual(dados["codigo"], "SCAAR-DB-001")

    # ------------------------------------------------------------------
    # CT-ERR-DB-002: Erro durante execução de consulta SQL
    # ------------------------------------------------------------------
    @patch("api.Database")
    def test_ct_err_db_002_erro_sql_testes_rede(self, mock_db_cls):
        mock_cursor = MagicMock()
        mock_cursor.execute.side_effect = Exception("Table 'monitoramento.testes_rede_erro' doesn't exist")

        mock_conn = MagicMock()
        mock_conn.cursor.return_value = mock_cursor

        instancia = mock_db_cls.return_value
        instancia.conexao = mock_conn
        instancia.conectar.return_value = mock_conn

        resp = self.client.get("/api/testes-rede")
        self.assertEqual(resp.status_code, 500)
        dados = resp.get_json()
        self.assertEqual(dados["codigo"], "SCAAR-DB-002")

    @patch("estat.Database")
    def test_ct_err_db_002_erro_sql_estatisticas(self, mock_db_cls):
        mock_cursor = MagicMock()
        mock_cursor.execute.side_effect = Exception("Unknown column 'erro_simulado'")

        mock_conn = MagicMock()
        mock_conn.cursor.return_value = mock_cursor

        instancia = mock_db_cls.return_value
        instancia.conexao = mock_conn
        instancia.conectar.return_value = mock_conn

        resp = self.client.get("/api/estatisticas?inicio=2026-11-01&fim=2026-11-25")
        self.assertEqual(resp.status_code, 500)
        dados = resp.get_json()
        self.assertEqual(dados["codigo"], "SCAAR-DB-002")

    # ------------------------------------------------------------------
    # CT-ERR-500: Falha interna ao ler arquivo de logs (simula chmod 000)
    # ------------------------------------------------------------------
    @patch("builtins.open", side_effect=PermissionError("Permission denied: scaar_erros.log"))
    def test_ct_err_500_falha_leitura_log(self, _mock_open):
        resp = self.client.get("/api/logs")
        self.assertEqual(resp.status_code, 500)
        dados = resp.get_json()
        self.assertEqual(dados["codigo"], "SCAAR-API-500")

    # ------------------------------------------------------------------
    # CT-ERR-NET-001: Sincronização de erro offline do frontend via POST
    # ------------------------------------------------------------------
    def test_ct_err_net_001_sincronizacao_frontend(self):
        payload = {
            "logs": [
                {
                    "codigo": "SCAAR-NET-001",
                    "modulo": "Dashboard (/api/estado)",
                    "mensagem": "Não foi possível estabelecer comunicação com o servidor de monitoramento.",
                    "horario": "25/11/2026 21:00:00"
                }
            ]
        }
        resp = self.client.post("/api/logs/frontend", json=payload)
        self.assertEqual(resp.status_code, 201)
        dados = resp.get_json()
        self.assertEqual(dados["salvos"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
