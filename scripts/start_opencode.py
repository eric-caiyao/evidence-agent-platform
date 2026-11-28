"""Start an authenticated, loopback-only OpenCode V2 service for this project."""
import argparse
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

from dotenv import dotenv_values, set_key
import httpx

ROOT = Path(__file__).resolve().parents[1]


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=4097)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error('port must be between 1 and 65535')
    binary = shutil.which('opencode')
    if not binary:
        raise SystemExit('Install OpenCode V2 first: https://opencode.ai/docs/')
    workspace = ROOT / 'data' / 'opencode-workspace'
    workspace.mkdir(parents=True, exist_ok=True)
    config_path = workspace / 'opencode.json'
    if config_path.exists():
        config = json.loads(config_path.read_text())
        agent = config.get('agents', {}).get('evidence-decision', {})
        if agent.get('steps') != 1 or agent.get('permissions') != [{'action': '*', 'resource': '*', 'effect': 'deny'}]:
            raise SystemExit('Existing local agent configuration is not deny-all / steps=1; inspect it before starting.')
    else:
        config_path.write_text((ROOT / 'examples' / 'opencode' / 'opencode.json').read_text())
    env_path = ROOT / '.env'
    values = dotenv_values(env_path)
    password = os.getenv('OPENCODE_PASSWORD') or values.get('OPENCODE_PASSWORD') or secrets.token_urlsafe(36)
    username = os.getenv('OPENCODE_USERNAME') or values.get('OPENCODE_USERNAME') or 'opencode'
    if username != 'opencode':
        raise SystemExit('The managed local OpenCode service uses username opencode.')
    url = f'http://127.0.0.1:{args.port}'
    pid_path = ROOT / 'data' / 'opencode-server.pid'
    existing_log = ROOT / 'data' / 'opencode-server.log'
    if existing_log.exists():
        os.chmod(existing_log, 0o600)
    with httpx.Client(trust_env=False, timeout=2, auth=(username, password)) as client:
        try:
            response = client.get(url + '/api/info')
        except httpx.HTTPError:
            response = None
        if response is not None and response.status_code != 200:
            raise SystemExit('This port is already serving another instance or different credentials. Choose another --port.')
        if response is not None:
            if not str(response.json().get('version', '')).startswith('2.'):
                raise SystemExit('The existing service is not OpenCode V2.')
            pid = response.json().get('pid')
        else:
            log_path = ROOT / 'data' / 'opencode-server.log'
            fd = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            os.chmod(log_path, 0o600)
            with os.fdopen(fd, 'w') as log:
                process = subprocess.Popen([binary, 'serve', '--hostname', '127.0.0.1', '--port', str(args.port)],
                    cwd=workspace, env={**os.environ, 'OPENCODE_PASSWORD': password}, stdin=subprocess.DEVNULL,
                    stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            pid = process.pid
            pid_path.write_text(str(pid))
            for _ in range(40):
                if process.poll() is not None:
                    raise SystemExit('OpenCode exited. Inspect data/opencode-server.log locally; it may contain a server credential.')
                time.sleep(.25)
                try:
                    response = client.get(url + '/api/info')
                    if response.status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
            else:
                process.terminate()
                raise SystemExit('OpenCode did not become ready within 10 seconds.')
    for key, value in {'OPENCODE_BASE_URL': url, 'OPENCODE_USERNAME': username,
                       'OPENCODE_PASSWORD': password, 'OPENCODE_AGENT': 'evidence-decision',
                       'OPENCODE_DIRECTORY': str(workspace)}.items():
        set_key(env_path, key, value)
    os.chmod(env_path, 0o600)
    print(f'OpenCode service ready: {url} (PID {pid}).')
    print('Connection settings saved in the ignored local .env. Restart the platform, then choose OpenCode V2.')
    print('The server uses your existing OpenCode model/provider configuration. No credentials are printed.')


if __name__ == '__main__':
    run()
