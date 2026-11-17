"""Run independent node test suites in separate processes to avoid module collisions."""
from __future__ import annotations
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--node3-dir', type=Path, default=ROOT / 'node3')
    parser.add_argument('--node4-dir', type=Path, default=ROOT / 'node4')
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    env = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONUTF8='1')
    results = {}
    for name, directory in [('node1', ROOT/'node1'), ('node3', args.node3_dir), ('node4', args.node4_dir)]:
        process = subprocess.run([sys.executable, '-m', 'unittest', 'discover', '-s',
                                  str(directory/'tests'), '-v'], cwd=ROOT, env=env,
                                  text=True, encoding='utf-8', capture_output=True, timeout=120)
        print(f'=== {name} ===', flush=True)
        print(process.stdout, end='')
        print(process.stderr, end='')
        count = re.search(r'Ran (\d+) tests?', process.stderr)
        results[name] = {'tests': int(count.group(1)) if count else None, 'passed': process.returncode == 0}
        if process.returncode:
            return process.returncode
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(results, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    print('All node suites passed:', json.dumps(results))
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
