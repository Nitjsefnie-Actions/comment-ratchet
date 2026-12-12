#!/usr/bin/env python3
"""Commit the tightened records on github.sha and push it to the default branch."""
from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

# GitHub's SSH host keys from GET https://api.github.com/meta, never ssh-keyscan.
HOST_KEYS = (
    'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl',
    'ecdsa-sha2-nistp256 AAAAE2VjZHNhLXNoYTItbmlzdHAyNTYAAAAIbmlzdHAyNTYAAABBBEmKSENjQEezOmxkZMy7opKgwFB9nkt5YRrYMjNuG5N87uRgg6CLrbo5wAdT/y6v0mKV0U2w0WZ2YB/++Tpockg=',
    'ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABgQCj7ndNxQowgcQnjshcLrqPEiiphnt+VTTvDP6mHBL9j1aNUkY4Ue1gvwnGLVlOhGeYrnZaMgRK6+PKCUXaDbC7qtbW8gIkhL7aGCsOr/C56SJMy/BCZfxd1nWzAOxSDPgVsmerOBYfNqltV9/hWCqBywINIR+5dIg6JTJ72pcEpEjcYgXkE2YEFXV1JHnsKgbLWNlhScqb2UmyRkQyytRLtL+38TGxkxCflmO+5Z8CSSNY7GidjMIZ7Q4zMjA2n1nGrlTDkzwDCsw+wqFPGQA179cnfGWOWRVruj16z6XyvxvjJwbz0wQZ75XK5tKSb7FNyeIEs4TT4jk+S4dhPeAUC5y+bDYirYgM4GC7uEnztnZyaVWQ7B381AK4Qdrwt51ZqExKbQpTUNn+EjqoTwvqNj4kqx5QUCI0ThS/YkOxJCXmPUWZbhjpCg56i+2aB6CmK2JGhn57K5mj0MNdBXA4/WnwH6XoPWJzK5Nyu2zB3nAZp+S5hpQs+p1vN1/wsjk=',
)
MESSAGE = 'ci: tighten comment-ratchet records'
# Verdicts git exits 128 for, as it does for a lost connection. GitHub at times gives
# a valid key `Permission denied (publickey)`, so that is retried.
ANSWERED = re.compile(r"^ERROR: |Host key verification failed|couldn't find remote ref", re.MULTILINE)
SERVER_FAULT = re.compile(r'\[remote rejected\].*\((?:failed|failure|unpacker error|Internal Server Error)\)')
RETRY_SECONDS = 300
BOT = {f'GIT_{role}_{field}': value for role in ('AUTHOR', 'COMMITTER')
       for field, value in (('NAME', 'github-actions[bot]'),
                            ('EMAIL', '41898282+github-actions[bot]@users.noreply.github.com'))}


def git(root: Path, *args: str, env: dict[str, str] | None = None,
        check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(['git', '-C', str(root), *args], capture_output=True, text=True,
                          check=check, timeout=120, env=env)


def remote_git(root: Path, *args: str, env: dict[str, str], deadline: float) -> subprocess.CompletedProcess:
    """git, run again after a doubling pause until the deadline while a transient fault fails it."""
    pause = 1
    while True:
        try:
            done = git(root, *args, env=env, check=False)
        except subprocess.TimeoutExpired as error:
            done = subprocess.CompletedProcess(error.cmd, 128, '', f'git {args[0]} timed out after {error.timeout} s')
        transient = (done.returncode == 128 and not ANSWERED.search(done.stderr)) or SERVER_FAULT.search(done.stderr)
        if not transient or time.monotonic() + pause > deadline:
            return done
        print(f'git {args[0]} failed, retrying in {pause}s: {done.stderr.strip()}', file=sys.stderr)
        time.sleep(pause)
        pause *= 2


def records_commit(root: Path, sha: str, records: str) -> str:
    """A commit on sha that changes the records file alone, built without hooks."""
    blob = git(root, 'hash-object', '-w', '--no-filters', '--', records).stdout.strip()
    mode = git(root, 'ls-tree', sha, '--', records).stdout.split()[:1]
    mode = '100755' if mode == ['100755'] else '100644'
    with tempfile.TemporaryDirectory() as directory:
        index = {**os.environ, 'GIT_INDEX_FILE': str(Path(directory) / 'index')}
        git(root, 'read-tree', sha, env=index)
        git(root, 'update-index', '--add', '--cacheinfo', f'{mode},{blob},{records}', env=index)
        tree = git(root, 'write-tree', env=index).stdout.strip()
    return git(root, 'commit-tree', tree, '-p', sha, '-m', MESSAGE,
               env={**os.environ, **BOT}).stdout.strip()


def branch_tip(root: Path, probe: Path, remote: str, branch: str, sha: str,
               env: dict[str, str], deadline: float) -> tuple[str, bool]:
    """The branch's tip and whether it contains sha, read through a scratch repository
    that borrows the workspace's objects, so the fetch adds none to the workspace."""
    def path(name: str) -> Path:
        return Path(git(root, 'rev-parse', '--path-format=absolute', '--git-path', name).stdout.strip())
    probe.mkdir()
    git(probe, 'init', '-q', '--bare')
    (probe / 'objects' / 'info' / 'alternates').write_text(f'{path("objects")}\n')
    if path('shallow').is_file():
        shutil.copyfile(path('shallow'), probe / 'shallow')
    # A ref at sha lets the fetch negotiate from it rather than take the tip's whole
    # history; it changes only the transfer, so no test fails without it.
    git(probe, 'update-ref', 'refs/heads/github-sha', sha)
    # A detached maintenance process can still be writing when the probe is removed.
    remote_git(probe, 'fetch', '--no-auto-maintenance', '-q', remote, f'refs/heads/{branch}',
               env=env, deadline=deadline).check_returncode()
    tip = git(probe, 'rev-parse', 'FETCH_HEAD').stdout.strip()
    ancestry = git(probe, 'merge-base', '--is-ancestor', sha, tip, check=False)
    if ancestry.returncode > 1:
        raise subprocess.CalledProcessError(ancestry.returncode, ancestry.args, stderr=ancestry.stderr)
    return tip, ancestry.returncode == 0


def main() -> int:
    root = Path(os.environ.get('GITHUB_WORKSPACE', os.getcwd())).resolve()
    names = ('COMMENT_RATCHET_PUSH_KEY', 'COMMENT_RATCHET_RECORDS',
             'COMMENT_RATCHET_DEFAULT_BRANCH', 'GITHUB_SHA', 'GITHUB_REPOSITORY')
    missing = [name for name in names if not os.environ.get(name)]
    if missing:
        print(f'comment-ratchet push failed: {", ".join(missing)} unset', file=sys.stderr)
        return 1
    key, records, branch, sha, repository = (os.environ[name] for name in names)
    # No git call, push included, inherits the key; only ssh reads it, from a file.
    del os.environ['COMMENT_RATCHET_PUSH_KEY']
    remote = f'git@github.com:{repository}.git'
    try:
        commit = records_commit(root, sha, records)
    except (OSError, subprocess.SubprocessError) as error:
        print(f'comment-ratchet push failed: {error}', file=sys.stderr)
        return 1
    scratch = Path(tempfile.mkdtemp(dir=os.environ.get('RUNNER_TEMP')))
    identity, hosts = scratch / 'key', scratch / 'known_hosts'
    try:
        with os.fdopen(os.open(identity, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w') as handle:
            handle.write(key.strip() + '\n')
        hosts.write_text(''.join(f'github.com {host}\n' for host in HOST_KEYS))
        # GIT_SSH_COMMAND outranks any ambient ssh setting; ssh never sees the key text.
        ssh = {**os.environ, 'GIT_SSH_COMMAND': shlex.join([
            'ssh', '-i', str(identity), '-o', 'IdentitiesOnly=yes',
            '-o', f'UserKnownHostsFile={hosts}', '-o', 'StrictHostKeyChecking=yes'])}
        deadline = time.monotonic() + RETRY_SECONDS
        pushed = remote_git(root, 'push', remote, f'{commit}:refs/heads/{branch}', env=ssh, deadline=deadline)
        if pushed.returncode == 0:
            print(f'pushed {commit}, the tightened {records}, to {branch}')
            return 0
        refusal = pushed.stderr.strip()
        try:
            tip, contained = branch_tip(root, scratch / 'probe', remote, branch, sha, ssh, deadline)
        except (OSError, subprocess.SubprocessError) as error:
            read_error = (error.stderr if isinstance(error, subprocess.CalledProcessError)
                          else str(error)).strip()
            print(f'comment-ratchet push refused: {refusal}; reading {branch} failed: '
                  f'{read_error}', file=sys.stderr)
            return 1
    finally:
        # Remove the key before touching the probe. Cleanup must preserve the push verdict.
        try:
            identity.unlink(missing_ok=True)
            shutil.rmtree(scratch)
        except OSError:
            shutil.rmtree(scratch, ignore_errors=True)
    if not contained:
        print(f'comment-ratchet push refused: {refusal}; {branch} is at {tip}, '
              f'which does not contain {sha}', file=sys.stderr)
        return 1
    if tip != sha:
        # The newer push's own run measures again; a records file is never merged.
        print(f'::notice::{branch} moved past {sha} while this run measured; '
              'nothing pushed, the newer run tightens its own tree')
        return 0
    print(f'comment-ratchet push refused while {branch} stood at {sha}: {refusal}',
          file=sys.stderr)
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
