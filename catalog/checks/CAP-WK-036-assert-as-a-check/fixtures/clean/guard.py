class NotAllowed(Exception):
    pass


def delete(user, record):
    if not user.is_admin:
        raise NotAllowed("admin only")
    return record.delete()
