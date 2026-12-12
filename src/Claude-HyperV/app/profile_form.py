import json
import os
import re
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'host'))
def create(request, root=ROOT):
    name = request['name']
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,42}', name) or name.lower() == 'template' or os.path.isreserved(name):
        raise ValueError()
    data = request['profile']
    from simple_route import create as make_route
    save(name, make_route(data), root)


def save(name, data, root):
    folder = root / 'profiles'
    staged = folder / ('.' + uuid.uuid4().hex + '.pending')
    try:
        with staged.open('x', encoding='utf-8') as out:
            json.dump(data, out, indent=2)
            out.flush()
            os.fsync(out.fileno())
        staged.rename(folder / (name + '.json'))
    finally:
        staged.unlink(missing_ok=True)


if __name__ == '__main__':
    try:
        create(json.loads(sys.stdin.buffer.readline().decode('utf-8-sig')))
    except Exception:
        sys.exit(1)
