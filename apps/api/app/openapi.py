"""Export the API contract that the web console's typed client is generated from.

    python -m app.openapi            # write apps/api/openapi.json
    python -m app.openapi --check    # exit 1 if the committed file is out of date (CI)

Then, in apps/web: `npm run gen:api` regenerates src/lib/api-schema.d.ts.
"""
import importlib
import json
import sys
from pathlib import Path

TARGET = Path(__file__).resolve().parents[1] / 'openapi.json'


def render() -> str:
    main = importlib.import_module('.main', __package__)
    return json.dumps(main.app.openapi(), ensure_ascii=False, indent=2, sort_keys=True) + '\n'


if __name__ == '__main__':
    text = render()
    if '--check' in sys.argv:
        if not TARGET.exists() or TARGET.read_text() != text:
            print(f'{TARGET} is out of date: run `python -m app.openapi` in apps/api', file=sys.stderr)
            sys.exit(1)
        print('openapi.json is up to date')
    else:
        TARGET.write_text(text)
        print(f'wrote {TARGET} ({len(text)} bytes)')
