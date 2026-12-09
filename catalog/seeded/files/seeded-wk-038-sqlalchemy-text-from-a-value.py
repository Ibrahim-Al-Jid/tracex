from sqlalchemy import text


def find(conn, name):
    return conn.execute(text(f"SELECT * FROM users WHERE name = '{name}'"))
