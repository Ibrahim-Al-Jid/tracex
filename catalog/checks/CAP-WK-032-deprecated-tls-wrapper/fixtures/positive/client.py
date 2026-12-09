import socket
import ssl


def connect(host, port):
    raw = socket.create_connection((host, port))
    return ssl.wrap_socket(raw)
