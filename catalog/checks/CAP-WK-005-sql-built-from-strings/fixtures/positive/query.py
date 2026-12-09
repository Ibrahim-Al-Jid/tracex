def find(cursor, name):
    cursor.execute("SELECT * FROM users WHERE name = '%s'" % name)
    cursor.execute(f"SELECT * FROM users WHERE name = '{name}'")
    return cursor.fetchall()
