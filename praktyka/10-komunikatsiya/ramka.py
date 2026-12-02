import json
import os
import socket
import struct

HOST = os.environ.get("BROKER_HOST", "127.0.0.1")


def nadislaty(sock, obj):
    dani = json.dumps(obj, ensure_ascii=False).encode()
    sock.sendall(struct.pack(">I", len(dani)) + dani)


def otrymaty_rivno(sock, n):
    shmatky, zalyshylos = [], n
    while zalyshylos:
        sh = sock.recv(min(zalyshylos, 65536))
        if not sh:
            raise ConnectionError(
                f"з'єднання закрито: бракує {zalyshylos} з {n} байтів")
        shmatky.append(sh)
        zalyshylos -= len(sh)
    return b"".join(shmatky)


def otrymaty(sock):
    (dovzhyna,) = struct.unpack(">I", otrymaty_rivno(sock, 4))
    return json.loads(otrymaty_rivno(sock, dovzhyna).decode())


def pidkliuchytys(port, taimaut=None):
    sock = socket.create_connection((HOST, port), timeout=taimaut)
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    return sock


def zapyt(sock, obj):
    nadislaty(sock, obj)
    return otrymaty(sock)
