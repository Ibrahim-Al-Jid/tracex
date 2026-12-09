from sqlalchemy import text


def find(conn, name):
    return conn.execute(text("SELECT * FROM users WHERE name = :name"), {"name": name})
