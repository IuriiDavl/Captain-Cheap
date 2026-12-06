"""Commit and push only the closed tracker database, without overwriting remote state."""
from __future__ import annotations

import argparse
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path

DB = 'data/flights.db'


class SaveStateError(RuntimeError):
    pass


def command(repo: Path, *args: str, check=True) -> subprocess.CompletedProcess:
    result = subprocess.run(['git', *args], cwd=repo, text=True, capture_output=True)
    if check and result.returncode:
        # Git error output may contain a remote URL with credentials; keep it private.
        raise SaveStateError(f'Git {args[0]} failed; local database retained')
    return result


def save_state(repo: Path) -> str:
    repo = repo.resolve()
    path = repo/DB
    if not path.exists():
        if command(repo,'ls-files','--',DB).stdout.strip():
            raise SaveStateError('Tracked database missing; refusing deletion')
        return 'unchanged'
    if any(Path(str(path)+suffix).exists() for suffix in ('-wal','-shm','-journal')):
        raise SaveStateError('Database journal present; close/check database before saving')
    if path.stat().st_size > 90*1024*1024:
        raise SaveStateError('Database exceeds 90 MiB; review retention/size before Git push')
    try:
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)) as db:
            if db.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                raise SaveStateError('SQLite integrity check failed')
    except sqlite3.Error:
        raise SaveStateError('Cannot validate database') from None
    for args in (('diff','--name-only'), ('diff','--cached','--name-only')):
        changed = command(repo,*args).stdout.splitlines()
        if any(name != DB for name in changed):
            raise SaveStateError('Unrelated tracked changes present; refusing to commit them')
    command(repo,'add','--',DB)
    if command(repo,'diff','--cached','--quiet','--',DB,check=False).returncode == 0:
        return 'unchanged'
    branch = command(repo,'symbolic-ref','--quiet','--short','HEAD').stdout.strip()
    command(repo,'commit','--only','-m','chore: update flight tracker state','--',DB)
    target = f'HEAD:refs/heads/{branch}'
    if command(repo,'push','origin',target,check=False).returncode == 0:
        return 'pushed'
    command(repo,'fetch','origin',branch)
    common = command(repo,'merge-base','HEAD','FETCH_HEAD').stdout.strip()
    if command(repo,'diff','--name-only',common,'FETCH_HEAD','--',DB).stdout.strip():
        raise SaveStateError('Remote database changed; refusing binary merge or force push')
    rebase = command(repo,'rebase','FETCH_HEAD',check=False)
    if rebase.returncode:
        command(repo,'rebase','--abort',check=False)
        raise SaveStateError('Rebase conflict; local database retained')
    command(repo,'push','origin',target)
    return 'pushed'


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args(argv)
    try:
        print('State: ' + save_state(args.repo))
        return 0
    except (SaveStateError, OSError) as exc:
        print(str(exc) if isinstance(exc,SaveStateError) else 'Cannot execute Git; local database retained')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
