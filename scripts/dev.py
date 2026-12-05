#!/usr/bin/env python3
"""Start the complete local MVP; Ctrl-C stops all child services."""
import argparse
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import time
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / '.runtime'
PLAYER_PORT = 8080
DEFAULT_AGENT_COUNT = 4


def port_in_use(port):
    with socket.socket() as probe:
        probe.settimeout(0.5)
        return probe.connect_ex(('127.0.0.1', port)) == 0


def simulator_configs(count):
    if not count:
        return []
    first_serial = os.getenv('ARTFRAME_DEVICE_SN', 'AF-156-001')
    serials = [first_serial]
    for number in range(2, count + 1):
        serial = f'AF-156-{number:03}'
        if serial == first_serial:
            serial = f'AF-156-{count + 1:03}'
        serials.append(serial)
    ports = [PLAYER_PORT]
    port = PLAYER_PORT + 1
    while len(ports) < count and port < 8200:
        if not port_in_use(port):
            ports.append(port)
        port += 1
    if len(ports) < count:
        raise SystemExit('Not enough free local player ports between 8081 and 8199.')
    return list(zip(serials, ports))


def node_binary():
    candidates = [os.getenv('ARTFRAME_NODE'), shutil.which('node')]
    versions = Path.home() / '.nvm/versions/node'
    if versions.exists():
        candidates += [str(p / 'bin/node') for p in sorted(versions.iterdir(), key=lambda p: tuple(int(n) for n in p.name.lstrip('v').split('.')), reverse=True)]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            version = subprocess.check_output([candidate, '--version'], text=True).strip()
            if int(version.lstrip('v').split('.')[0]) >= 22:
                return candidate
    raise SystemExit('Node.js 22+ required. Run nvm install 22 && nvm use 22.')


def wait_http(url, process, timeout=45):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if process.poll() is not None:
            raise RuntimeError('Service stopped; check .runtime/*.log')
        try:
            with urlopen(url, timeout=2) as response:
                if response.status == 200:
                    return
        except OSError:
            time.sleep(.3)
    raise RuntimeError('Service readiness timed out: ' + url)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--dev', action='store_true', help='Next dev server instead of production build')
    player_options = parser.add_mutually_exclusive_group()
    player_options.add_argument('--agents', type=int, choices=range(1, 17), default=DEFAULT_AGENT_COUNT,
                                metavar='1-16', help='number of local simulated frames (default: 4)')
    player_options.add_argument('--no-agent', action='store_true', help='start only the web and API services')
    parser.add_argument('--stop', action='store_true', help='Ask the running supervisor to shut down')
    args = parser.parse_args()
    stop_file = RUNTIME / 'stop-request'
    if args.stop:
        RUNTIME.mkdir(exist_ok=True)
        stop_file.touch()
        print('Stop requested. The supervisor exits within one second.')
        return
    node = node_binary()
    python = ROOT / 'apps/api/.venv/bin/python'
    if not python.exists() or not (ROOT / 'apps/web/node_modules').exists():
        raise SystemExit('Run bash scripts/setup.sh first.')
    required_ports = [8000, 3000] if args.no_agent else [8000, 3000, PLAYER_PORT]
    for port in required_ports:
        if port_in_use(port):
            raise SystemExit(f'Port {port} already in use. Stop the previous instance first.')
    simulators = simulator_configs(0 if args.no_agent else args.agents)
    env = {**os.environ, 'PATH': str(Path(node).parent) + os.pathsep + os.environ.get('PATH', ''), 'NEXT_TELEMETRY_DISABLED': '1', 'PYTHONUNBUFFERED': '1'}
    if not args.dev and not (ROOT / 'apps/web/.next/BUILD_ID').exists():
        subprocess.run([node, 'node_modules/next/dist/bin/next', 'build', '--webpack'], cwd=ROOT / 'apps/web', env=env, check=True)
    RUNTIME.mkdir(exist_ok=True)
    stop_file.unlink(missing_ok=True)
    children, handles = [], []
    def start(name, command, cwd):
        log = (RUNTIME / f'{name}.log').open('a')
        handles.append(log)
        child = subprocess.Popen(command, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT)
        children.append(child)
        print(f'{name}: PID {child.pid}, log .runtime/{name}.log', flush=True)
        return child
    def stop(_signal=None, _frame=None):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    try:
        backend = start('api', [str(python), '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '8000', '--ws', 'websockets', '--ws-max-size', '1048576'], ROOT / 'apps/api')
        wait_http('http://127.0.0.1:8000/api/health', backend)
        web = start('web', [node, 'node_modules/next/dist/bin/next', 'dev' if args.dev else 'start', '--hostname', '127.0.0.1', '--port', '3000'], ROOT / 'apps/web')
        wait_http('http://127.0.0.1:3000/zh', web)
        players = []
        for serial, port in simulators:
            log_name = 'agent' if port == PLAYER_PORT else f'agent-{port}'
            agent = start(log_name, [str(python), 'apps/device-agent/agent.py', '--sn', serial, '--port', str(port)], ROOT)
            players.append((serial, f'http://127.0.0.1:{port}', agent))
        for _, url, agent in players:
            wait_http(f'{url}/status', agent)
        print('\nConsole: http://127.0.0.1:3000/zh\nEnglish: http://127.0.0.1:3000/en\nAPI:     http://127.0.0.1:8000/docs')
        for serial, url, _ in players:
            print(f'Player {serial}: {url}')
        print('Ctrl-C stops all services.', flush=True)
        while all(p.poll() is None for p in children):
            if stop_file.exists():
                stop_file.unlink()
                raise KeyboardInterrupt
            time.sleep(.5)
        raise RuntimeError('A service exited; check .runtime/*.log')
    except KeyboardInterrupt:
        print('Stopping services...', flush=True)
    finally:
        for p in reversed(children):
            if p.poll() is None:
                p.terminate()
        for p in children:
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill(); p.wait()
        for log in handles:
            log.close()


if __name__ == '__main__':
    main()
