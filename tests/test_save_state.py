import sqlite3
import subprocess
from pathlib import Path

import pytest


def git(repo, *args):
    result = subprocess.run(['git', *args], cwd=repo, text=True, capture_output=True)
    if result.returncode:
        raise AssertionError(f'Local test git command failed: {args[0]}: {result.stderr}')
    return result.stdout.strip()


def identity(repo):
    git(repo, 'config', 'user.name', 'Tracker Test')
    git(repo, 'config', 'user.email', 'tracker-test@example.invalid')


def change_database(repo, value):
    with sqlite3.connect(repo/'data/flights.db') as db:
        db.execute('INSERT INTO example VALUES(?)', (value,))
    db.close()


@pytest.fixture
def repos(tmp_path):
    remote=tmp_path/'remote.git'
    remote.mkdir()
    git(remote,'init','--bare','--initial-branch=main')
    work=tmp_path/'work'
    work.mkdir()
    git(work,'init','--initial-branch=main')
    identity(work)
    (work/'data').mkdir()
    with sqlite3.connect(work/'data/flights.db') as db:
        db.execute('CREATE TABLE example(value INTEGER)')
    db.close()
    (work/'watchlist.csv').write_text('old\n',encoding='utf-8')
    git(work,'add','data/flights.db','watchlist.csv')
    git(work,'commit','-m','initial')
    git(work,'remote','add','origin',str(remote))
    git(work,'push','-u','origin','main')
    other=tmp_path/'other'
    git(tmp_path,'clone',str(remote),str(other))
    identity(other)
    return work,other


def test_no_changes_no_commit(repos):
    from scripts.save_state import save_state
    work,_=repos
    before=git(work,'rev-parse','HEAD')
    assert save_state(work)=='unchanged'
    assert git(work,'rev-parse','HEAD')==before


def test_push_preserves_remote_csv_edit(repos):
    from scripts.save_state import save_state
    work,other=repos
    (other/'watchlist.csv').write_text('new\n',encoding='utf-8')
    git(other,'add','watchlist.csv')
    git(other,'commit','-m','edit watchlist')
    git(other,'push')
    change_database(work,1)
    assert save_state(work)=='pushed'
    assert (work/'watchlist.csv').read_text(encoding='utf-8')=='new\n'
    git(other,'pull','--ff-only')
    with sqlite3.connect(other/'data/flights.db') as db:
        assert db.execute('SELECT value FROM example').fetchall()==[(1,)]


def test_diverged_database_fails_without_force(repos):
    from scripts.save_state import SaveStateError, save_state
    work,other=repos
    change_database(other,2)
    git(other,'add','data/flights.db')
    git(other,'commit','-m','remote state')
    git(other,'push')
    remote_head=git(other,'rev-parse','HEAD')
    change_database(work,1)
    with pytest.raises(SaveStateError, match='database changed'):
        save_state(work)
    assert git(other,'rev-parse','origin/main')==remote_head
    with sqlite3.connect(work/'data/flights.db') as db:
        assert db.execute('SELECT value FROM example').fetchall()==[(1,)]


def test_push_failure_is_reported(repos):
    from scripts.save_state import SaveStateError, save_state
    work,_=repos
    git(work,'remote','set-url','origin',str(work/'does-not-exist.git'))
    change_database(work,1)
    with pytest.raises(SaveStateError): save_state(work)


def test_unrelated_staged_changes_are_not_committed(repos):
    from scripts.save_state import SaveStateError, save_state
    work,_=repos
    (work/'watchlist.csv').write_text('user edit\n',encoding='utf-8')
    git(work,'add','watchlist.csv')
    change_database(work,1)
    head=git(work,'rev-parse','HEAD')
    with pytest.raises(SaveStateError): save_state(work)
    assert git(work,'rev-parse','HEAD')==head
