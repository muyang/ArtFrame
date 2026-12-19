"""Run the API in one process listening on several addresses (e.g. 127.0.0.1 and a Tailscale IP).

    python -m app.serve --host 127.0.0.1 --host 100.x.y.z --port 8000

The API keeps device connections in process memory, so it must stay a single process; this binds
extra sockets instead of starting another server.
"""
import argparse
import socket

import uvicorn


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--host', action='append', required=True)
    parser.add_argument('--port', type=int, default=8000)
    args = parser.parse_args()
    sockets = []
    for host in dict.fromkeys(args.host):
        sock = socket.socket(socket.AF_INET6 if ':' in host else socket.AF_INET)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, args.port))
        sockets.append(sock)
    config = uvicorn.Config('app.main:app', ws='websockets', ws_max_size=1048576)
    uvicorn.Server(config).run(sockets=sockets)


if __name__ == '__main__':
    main()
