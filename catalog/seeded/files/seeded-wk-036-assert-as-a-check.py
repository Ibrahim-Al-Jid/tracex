def delete(user, record):
    assert user.is_admin
    return record.delete()
