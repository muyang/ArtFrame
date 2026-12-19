#!/usr/bin/env python3
"""Start the complete local stack: API, buyer website (:3000), content console (:3001) and simulated frames.
Ctrl-C stops all child services.

--demo creates the test accounts first (a member, an artist, a member who is also an artist, an administrator; see
apps/api/app/demo.py). Their four frames (AF-TEST-01..04) are started whenever their credentials exist."""
import argparse
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import time
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / '.runtime'
PLAYER_PORT = 8080
STORE_PORT, CONSOLE_PORT = 3000, 3001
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
    return list(zip(serials, [PLAYER_PORT] + free_ports(count - 1, PLAYER_PORT + 1)))


def free_ports(count, first):
    ports, port = [], first
    while len(ports) < count and port < 8200:
        if not port_in_use(port):
            ports.append(port)
        port += 1
    if len(ports) < count:
        raise SystemExit(f'Not enough free local player ports between {first} and 8199.')
    return ports


def test_frames(api_origin):
    """Serial numbers of the test accounts' frames whose stored credentials are for this API (written by app.demo)."""
    found = []
    for folder in sorted(RUNTIME.glob('AF-TEST-*')):
        try:
            if json.loads((folder / 'credentials.json').read_text()).get('api_url') == api_origin:
                found.append(folder.name)
        except (OSError, ValueError):
            pass
    return found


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
    parser.add_argument('--dev', action='store_true', help='Next dev server instead of production build (one server on :3000 serves both sites)')
    player_options = parser.add_mutually_exclusive_group()
    player_options.add_argument('--agents', type=int, choices=range(1, 17), default=DEFAULT_AGENT_COUNT,
                                metavar='1-16', help='number of local simulated frames (default: 4)')
    player_options.add_argument('--no-agent', action='store_true', help='start only the web and API services')
    parser.add_argument('--host', default='127.0.0.1',
                        help='Address for the websites and simulated players (e.g. a Tailscale IP); the API stays on 127.0.0.1')
    parser.add_argument('--proxy', action='store_true',
                        help='Old single-origin mode: the browser reaches the API through the website (/api rewrites)')
    parser.add_argument('--demo', action='store_true',
                        help='Create the test accounts (member, artist, member + artist, administrator) if they are not there yet')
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
    split = not args.dev  # `next dev` cannot run twice on one folder: in --dev mode one server serves both sites
    web_ports = [STORE_PORT, CONSOLE_PORT] if split else [STORE_PORT]
    required_ports = [8000, *web_ports] + ([] if args.no_agent else [PLAYER_PORT])
    for port in required_ports:
        if port_in_use(port):
            raise SystemExit(f'Port {port} already in use. Stop the previous instance first.')
    simulators = simulator_configs(0 if args.no_agent else args.agents)
    env = {**os.environ, 'PATH': str(Path(node).parent) + os.pathsep + os.environ.get('PATH', ''), 'NEXT_TELEMETRY_DISABLED': '1', 'PYTHONUNBUFFERED': '1'}
    if not args.dev and not (ROOT / 'apps/web/.next/BUILD_ID').exists():
        subprocess.run([node, 'node_modules/next/dist/bin/next', 'build', '--webpack'], cwd=ROOT / 'apps/web', env=env, check=True)
    # Frontend and backend are separate origins: the browser calls the API at http://<host>:8000 directly,
    # and the API only accepts cross-origin calls from the console's origin. Local agents keep 127.0.0.1
    # (their stored credentials name that URL); a second listener on --host serves browsers and remote frames.
    api_origin = 'http://127.0.0.1:8000'
    api_hosts = ['--host', '127.0.0.1'] + (['--host', args.host] if args.host != '127.0.0.1' else [])
    public_api = f'http://{args.host}:8000'
    env['ARTFRAME_PUBLIC_API_URL'] = '' if args.proxy else public_api
    # The websites' servers read the published website content from the API directly (see apps/web/src/lib/website-server.ts).
    env['ARTFRAME_INTERNAL_API_URL'] = 'http://127.0.0.1:8000'
    def origins(port):
        return list(dict.fromkeys([f'http://{args.host}:{port}', f'http://127.0.0.1:{port}', f'http://localhost:{port}']))
    store_url = f'http://{args.host}:{STORE_PORT}'
    console_url = f'http://{args.host}:{CONSOLE_PORT}' if split else store_url
    # The API answers both websites; its back-office routes (admin, ops, artist) only the console's origin.
    env['ARTFRAME_WEB_ORIGINS'] = ','.join(origins(STORE_PORT) + (origins(CONSOLE_PORT) if split else []))
    env['ARTFRAME_CONSOLE_ORIGINS'] = ','.join(origins(CONSOLE_PORT)) if split else ''
    env['ARTFRAME_STORE_URL'], env['ARTFRAME_CONSOLE_URL'] = store_url, console_url
    RUNTIME.mkdir(exist_ok=True)
    stop_file.unlink(missing_ok=True)
    children, handles = [], []
    def start(name, command, cwd, extra=None):
        log = (RUNTIME / f'{name}.log').open('a')
        handles.append(log)
        child = subprocess.Popen(command, cwd=cwd, env={**env, **(extra or {})}, stdout=log, stderr=subprocess.STDOUT)
        children.append(child)
        print(f'{name}: PID {child.pid}, log .runtime/{name}.log', flush=True)
        return child
    def stop(_signal=None, _frame=None):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    try:
        if args.demo:
            subprocess.run([str(python), '-m', 'app.demo', '--api', api_origin], cwd=ROOT / 'apps/api', env=env, check=True)
        if not args.no_agent:
            serials = test_frames(api_origin)
            taken = max(port for _, port in simulators) if simulators else PLAYER_PORT
            simulators += list(zip(serials, free_ports(len(serials), taken + 1)))
        backend = start('api', [str(python), '-m', 'app.serve', *api_hosts, '--port', '8000'], ROOT / 'apps/api')
        wait_http(f'{api_origin}/api/health', backend)
        next_bin = [node, 'node_modules/next/dist/bin/next', 'dev' if args.dev else 'start', '--hostname', args.host]
        web = start('web', [*next_bin, '--port', str(STORE_PORT)], ROOT / 'apps/web', {'ARTFRAME_SITE': 'store' if split else ''})
        console = start('console', [*next_bin, '--port', str(CONSOLE_PORT)], ROOT / 'apps/web', {'ARTFRAME_SITE': 'console'}) if split else None
        wait_http(f'{store_url}/zh', web)
        if console:
            wait_http(f'{console_url}/zh/console', console)
        players = []
        for serial, port in simulators:
            log_name = 'agent' if port == PLAYER_PORT else f'agent-{port}'
            agent = start(log_name, [str(python), 'apps/device-agent/agent.py', '--sn', serial, '--api', api_origin, '--host', args.host, '--port', str(port)], ROOT)
            players.append((serial, f'http://{args.host}:{port}', agent))
        for _, url, agent in players:
            wait_http(f'{url}/status', agent)
        print(f'\nWebsite (buyers):        {store_url}/zh  (English: /en)'
              f'\nContent console (team):  {console_url}/zh/console'
              f'\nAPI:                     {public_api}/docs  (OpenAPI: {public_api}/openapi.json)')
        for serial, url, _ in players:
            print(f"Player {serial}: {url}{'  (test account frame)' if serial.startswith('AF-TEST-') else ''}")
        if any(serial.startswith('AF-TEST-') for serial, _, _ in players):
            print('Test accounts: member@ / artist@ / duo@ / admin@artframe.test  (password: see `python -m app.demo` in apps/api)')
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
