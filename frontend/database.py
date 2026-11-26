import logging
import mysql.connector
from mysql.connector import Error

logger = logging.getLogger("scaar")


class Database:
    def __init__(self):
        self.host = '127.0.0.1'
        self.user = 'admin'
        self.password = '123456'
        self.database = 'monitoramento'
        self.conexao = None

    def conectar(self):
        try:
            self.conexao = mysql.connector.connect(
                host=self.host,
                user=self.user,
                password=self.password,
                database=self.database
            )
            return self.conexao
        except Error as e:
            logger.error(f"[SCAAR-DB-001] [Database] Erro ao conectar no MariaDB ({self.host}): {e}")
            self.conexao = None
            return None

    def fechar(self):
        if self.conexao and self.conexao.is_connected():
            self.conexao.close()
