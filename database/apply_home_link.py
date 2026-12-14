"""홈·활동 기록 연결 공간(aimeal_home)을 적용한다. 팀 테이블은 바꾸지 않는다.

순서: migrations/20261209_home_link_before.sql
   → migrations/20261209_home_activity.sql (유진님 홈 설치, search_path=aimeal_home이라 홈 테이블이 aimeal_home에 생김)
   → migrations/20261209_home_link_after.sql

사용: python database/apply_home_link.py --url <DB 주소>            적용
      python database/apply_home_link.py --url <DB 주소> --dry-run  실행 후 전부 되돌림 (오류 확인용)
      python database/apply_home_link.py --env                       .env의 DATABASE_URL로 적용
접속 주소는 출력하지 않는다.
"""
import argparse
import os
from pathlib import Path

import psycopg

MIGRATIONS = Path(__file__).resolve().parent / 'migrations'
STEPS = [
    ('20261209_home_link_before.sql', 'public, extensions'),
    ('20261209_home_activity.sql', 'aimeal_home, public, extensions'),
    ('20261209_home_link_after.sql', 'public, extensions'),
]


def statements(name):
    """각 파일의 BEGIN/COMMIT은 빼고 하나의 트랜잭션으로 묶는다 (중간에 실패하면 아무것도 남지 않음)."""
    text = (MIGRATIONS / name).read_text(encoding='utf-8')
    lines = [line for line in text.splitlines() if line.strip().upper() not in ('BEGIN;', 'COMMIT;')]
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser()
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--url')
    source.add_argument('--env', action='store_true')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    url = args.url
    if args.env:
        from dotenv import load_dotenv
        load_dotenv(Path(__file__).resolve().parent.parent / '.env')
        url = os.environ['DATABASE_URL']
    with psycopg.connect(url, connect_timeout=20, prepare_threshold=None) as conn:
        with conn.transaction(force_rollback=args.dry_run):
            for name, path in STEPS:
                conn.execute(f'SET LOCAL search_path TO {path}')
                conn.execute(statements(name), prepare=False)
                print('ok', name)
    print('되돌림 (dry-run)' if args.dry_run else '적용 완료')


if __name__ == '__main__':
    main()
