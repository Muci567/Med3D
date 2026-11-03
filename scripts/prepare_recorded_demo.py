"""Create a new isolated demo from an existing image/run and pinned source JSON."""
import argparse
import json
from pathlib import Path

from backend.app.services.import_service import prepare_recorded_demo


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('image', 'run', 'workspace', 'source_json'):
        parser.add_argument('--' + name.replace('_', '-'), required=True, type=Path)
    args = parser.parse_args()
    result = prepare_recorded_demo(args.image, args.run, args.workspace,
                                   provenance=json.loads(args.source_json.read_text(encoding='utf-8')))
    print(json.dumps(result, ensure_ascii=False, indent=2))
