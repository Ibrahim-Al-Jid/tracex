import socket
import ssl


def connect(host, port):
    raw = socket.create_connection((host, port))
    context = ssl.create_default_context()
    return context.wrap_socket(raw, server_hostname=host)
