import sqlite3


class DBManager:

    DB_PATH = "database/wm9qf_group.sqlite"

    @staticmethod
    def get_connection():

        return sqlite3.connect(DBManager.DB_PATH)
