"""A transient network fault of the records push, or of the branch read after it, is retried."""
from __future__ import annotations

import os
import subprocess
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from scripts.ci import push_records
from tests.test_ci_comment_baseline import git, write_records
from tests.test_push_records import action_env, advance, consumer, tip  # pylint: disable=unused-import

LOST = (128, 'ssh: Could not resolve hostname github.com: Temporary failure in name resolution\nfatal: Could not read from remote repository.')

@pytest.fixture
def push(consumer, monkeypatch):
    """Runs main() on a stopped clock and returns its status and pauses. Each named git
    verb first gives its faults: a (status, stderr), or None for a timeout."""
    repo, _, sha = consumer
    real, pauses = push_records.git, []
    write_records(repo, {'x.py': [3, 6]})
    def run(faults, during_pause=lambda: None):
        def git_call(root, *args, **kwargs):
            if not faults.get(args[0]):
                return real(root, *args, **kwargs)
            fault = faults[args[0]].pop(0)
            if fault is None:
                raise subprocess.TimeoutExpired('git', 120)
            return subprocess.CompletedProcess(args, fault[0], '', fault[1])
        def sleep(pause):
            pauses.append(pause)
            during_pause()
        monkeypatch.setattr(push_records, 'git', git_call)
        monkeypatch.setattr(push_records, 'time', SimpleNamespace(sleep=sleep, monotonic=lambda: sum(pauses)))
        with patch.dict(os.environ, action_env(repo, sha, 'test-key')):
            return push_records.main(), pauses
    return run

@pytest.mark.parametrize('fault', [LOST, None, (128, 'git@github.com: Permission denied (publickey).'),
    *((1, f' ! [remote rejected] a1 -> main ({reason})') for reason in ('failed', 'failure', 'unpacker error', 'Internal Server Error'))])
def test_a_transient_push_fault_is_retried(consumer, push, fault):
    assert push({'push': [fault, fault]}) == (0, [1, 2])
    assert git(consumer[1], 'rev-parse', 'main^') == consumer[2]

def test_a_connection_git_reports_lost_is_retried(consumer, push):
    ssh = consumer[0].parent / 'bin' / 'ssh'
    serving = ssh.read_text()
    ssh.write_text('#!/bin/sh\necho kex_exchange_identification: Connection reset by peer >&2\nexit 255\n')
    assert push({}, lambda: ssh.write_text(serving)) == (0, [1])
    assert git(consumer[1], 'rev-parse', 'main^') == consumer[2]

def test_a_branch_that_moves_between_attempts_yields(consumer, push, capsys):
    repo, origin, sha = consumer
    assert push({'push': [LOST], 'fetch': [LOST, None]}, lambda: tip(origin) != sha or advance(repo, origin)) == (0, [1, 1, 2])
    assert f'::notice::main moved past {sha}' in capsys.readouterr().out
    assert git(origin, 'log', '-1', '--format=%s', 'main') == 'a newer push'

def test_an_outage_fails_after_a_bounded_wait(consumer, push, capsys):
    # The branch read retries only in the time the push left of the 300 s.
    assert push({'push': [None] * 99, 'fetch': [LOST] * 99}) == (1, [1, 2, 4, 8, 16, 32, 64, 128, 1, 2, 4, 8, 16])
    err = capsys.readouterr().err
    assert 'git push failed, retrying in 1s: git push timed out after 120 s' in err
    assert f'refused: git push timed out after 120 s; reading main failed: {LOST[1]}' in err
    assert tip(consumer[1]) == consumer[2]

@pytest.mark.parametrize('refusal', [(128, 'Warning: Permanently added github.com.\nERROR: The key you are authenticating with has been marked as read only.'),
    (128, 'Host key verification failed.'), (1, ' ! [remote rejected] a1 -> main (pre-receive hook declined)'), (1, ' ! [rejected] a1 -> main (fetch first)')])
def test_a_verdict_is_not_retried(push, refusal):
    assert push({'push': [refusal], 'fetch': [(128, "fatal: couldn't find remote ref refs/heads/main")]}) == (1, [])
