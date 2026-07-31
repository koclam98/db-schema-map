#!/usr/bin/env python3
"""ORM 스키마 지도 — 프로젝트의 ORM 을 감지해 알맞은 파서로 넘김.

DB 접속 없이 코드만 읽음. "DB에 뭐가 있나"가 아니라 "코드가 뭘 쓰나"를 답함.
유지보수 진입 시 도메인 구조 파악 + 스키마 변경 영향도 조회가 목적임.

  MyBatis XML  → mybatis_parser
  JPA/Hibernate → jpa_parser

둘 다 있으면(마이그레이션 중인 레거시에서 흔함) 양쪽을 순서대로 출력함.
"""
import argparse
import sys
from pathlib import Path

MIN_PYTHON = (3, 8)
if sys.version_info < MIN_PYTHON:
    # 여기서 걸러야 파서 모듈을 import 하다 알 수 없는 에러로 죽는 걸 막음
    sys.stderr.write(
        'Python %d.%d or newer is required (found %d.%d).\n'
        % (MIN_PYTHON + sys.version_info[:2]))
    raise SystemExit(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))

import jpa_parser  # noqa: E402
import mybatis_parser  # noqa: E402

PARSERS = {'mybatis': mybatis_parser, 'jpa': jpa_parser}


def detect(root: Path) -> list:
    """어떤 ORM 이 쓰였는지 판정. 증거(파일 수)가 있는 것만 돌려줌."""
    return [name for name, mod in PARSERS.items() if mod.detect(root) > 0]


def main():
    ap = argparse.ArgumentParser(
        description='MyBatis/JPA → table-centric schema map')
    ap.add_argument('root', nargs='?', default='.', help='project root')
    ap.add_argument('--format', choices=['md', 'json'], default='md')
    ap.add_argument('--table', help='look up one table (reverse impact)')
    ap.add_argument('--orm', choices=['auto', 'mybatis', 'jpa'], default='auto',
                    help='force a parser, ignoring auto-detection')
    ap.add_argument('--selfcheck', action='store_true')
    args = ap.parse_args()

    if args.selfcheck:
        for name, mod in PARSERS.items():
            print(f'[{name}] ', end='')
            mod.selfcheck()
        return

    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f'Not a directory: {root}', file=sys.stderr)
        sys.exit(1)

    targets = [args.orm] if args.orm != 'auto' else detect(root)
    if not targets:
        print(f'No MyBatis mappers or JPA entities found: {root}\n'
              f'(This tool supports MyBatis and JPA only.)', file=sys.stderr)
        sys.exit(1)

    # 한 프로젝트에 둘 다 있으면 어느 쪽 결과인지 밝히고 이어붙임
    show_header = len(targets) > 1 and args.format == 'md'
    codes = []
    for i, name in enumerate(targets):
        if show_header:
            print(('\n' if i else '') + f'<!-- ORM: {name} -->')
        codes.append(PARSERS[name].run(root, args.format, args.table))

    # --table 은 한쪽에만 있는 게 정상이라, 하나라도 찾았으면 성공으로 침
    sys.exit(0 if 0 in codes else 1)


if __name__ == '__main__':
    main()
