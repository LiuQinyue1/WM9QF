from database.db_manager import DBManager


class DashboardService:

    @staticmethod
    def get_total_users():

        conn = DBManager.get_connection()

        cursor = conn.cursor()

        cursor.execute("""
            SELECT COUNT(*)
            FROM user_info
            WHERE is_active = 1
            """)

        result = cursor.fetchone()[0]

        conn.close()

        return result

    @staticmethod
    def get_total_resources():

        conn = DBManager.get_connection()

        cursor = conn.cursor()

        cursor.execute("""
            SELECT COUNT(*)
            FROM resource_info
            """)

        result = cursor.fetchone()[0]

        conn.close()

        return result
