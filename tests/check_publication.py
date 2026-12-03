"""Check Git's staged snapshot for common secrets without printing secret values."""
import re
import subprocess
from pathlib import Path


def git(*args):
    return subprocess.check_output(['git', *args])


def main():
    paths = git('diff', '--cached', '--name-only', '--diff-filter=ACMR', '-z').decode().split('\0')
    secrets = []
    env = Path('.env')
    if env.exists():
        for line in env.read_text(encoding='utf-8-sig').splitlines():
            if '=' not in line or line.lstrip().startswith('#'):
                continue
            name, value = line.split('=', 1)
            value = value.strip().strip('\"\'')
            if re.search(r'KEY|TOKEN|SECRET|PASSWORD', name) and len(value) >= 8 and not value.startswith('change_this'):
                secrets.append(value.encode())
    patterns = [rb'AIza[0-9A-Za-z_-]{35}', rb'gh[pousr]_[0-9A-Za-z]{20,}', rb'github_pat_[0-9A-Za-z_]{20,}', rb'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----']
    problems = []
    for path in filter(None, paths):
        if (Path(path).name.startswith('.env') and Path(path).name != '.env.example') or path.endswith(('.log', '.pem', '.key', '.p12', '.pfx')) or path.startswith(('graphify-out/', 'uploads/', 'training/data/', 'models/current/', 'models/releases/')) and not path.endswith('.gitkeep'):
            problems.append(path + ': private/runtime file staged')
        data = git('show', ':' + path)
        if any(secret in data for secret in secrets) or any(re.search(pattern, data) for pattern in patterns):
            problems.append(path + ': possible credential found')
    if problems:
        raise SystemExit('\n'.join(problems))
    print('Publication check passed: no configured secret values or common credential patterns in staged files.')


if __name__ == '__main__':
    main()
