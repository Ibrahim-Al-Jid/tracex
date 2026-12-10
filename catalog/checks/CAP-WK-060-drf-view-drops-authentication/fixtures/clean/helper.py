class ConnectionPool:
    authentication_classes = []

    def __init__(self, size):
        self.size = size
