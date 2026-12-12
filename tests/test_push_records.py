"""A default-branch push commits its own tightened records."""
from __future__ import annotations

import errno
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
from ruamel.yaml import YAML

from scripts.ci import push_records
from tests.test_ci_comment_baseline import commit, git, init_repo, write_records

ROOT = Path(__file__).resolve().parents[1]
RECORDS = '.github/comment-share.json'
STANDALONE = 'owner/consumer/.github/workflows/comment-share.yml@refs/heads/main'
CALLER = 'owner/consumer/.github/workflows/tests.yml@refs/heads/main'
# Read from action.yml's measuring step, the one run.py runs in: a key renamed
# there but not in run.py fails the called rows; one moved out of it fails collection.
MEASURING = next(step for step in YAML(typ='safe', pure=True).load(ROOT / 'action.yml')['runs']['steps'] if step.get('id') == 'ratchet')
[JOB_REF_ENV] = [name for name, value in MEASURING['env'].items() if value == '${{ job.workflow_ref }}']
# Records each call, then serves git@github.com:owner/consumer.git from the
# local bare repository.
FAKE_SSH = '''#!{python}
import json, os, shlex, stat, subprocess, sys
args = sys.argv[1:]
options = [args[at + 1] for at, arg in enumerate(args) if arg == '-o']
identity = args[args.index('-i') + 1]
hosts = next(option.split('=', 1)[1] for option in options if option.startswith('UserKnownHostsFile='))
verb, path = shlex.split(args[-1])
with open(os.environ['FAKE_SSH_LOG'], 'a') as log:
    log.write(json.dumps({{
        'host': args[-2], 'path': path, 'options': options,
        'mode': stat.S_IMODE(os.stat(identity).st_mode),
        'key': open(identity).read(), 'hosts': open(hosts).read(),
        'key_in_env': 'COMMENT_RATCHET_PUSH_KEY' in os.environ}}) + '\\n')
if os.environ.get('FAKE_SSH_REFUSE') == verb:
    sys.exit('ERROR: Repository not found.')
sys.exit(subprocess.call(['git', verb.removeprefix('git-'), os.environ['FAKE_SSH_REPO']]))
'''

# Records whether each git call's environment carries the key, then runs git,
# or fails the one call FAKE_GIT_FAIL names as git does.
FAKE_GIT = '''#!{python}
import json, os, sys
with open(os.environ['FAKE_GIT_LOG'], 'a') as log:
    log.write(json.dumps({{'args': sys.argv[1:], 'key_in_env': 'COMMENT_RATCHET_PUSH_KEY' in os.environ}}) + '\\n')
if sys.argv[3:] == json.loads(os.environ.get('FAKE_GIT_FAIL', 'null')):
    print('fatal: injected read failure', file=sys.stderr)
    sys.exit(128)
os.execv({git!r}, ['git', *sys.argv[1:]])
'''

@pytest.fixture
def consumer(tmp_path):
    """A checkout of a default branch whose x.py record [4, 6] tighten lowers to [3, 6]."""
    origin = tmp_path / 'origin.git'
    subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', str(origin)], check=True)
    repo = tmp_path / 'checkout'
    repo.mkdir()
    init_repo(repo)
    git(repo, 'checkout', '-q', '-b', 'main')
    (repo / 'x.py').write_text('# hi\nx = 1\n')
    (repo / 'notes.txt').write_text('kept\n')
    write_records(repo, {'x.py': [4, 6]})
    sha = commit(repo, 'default branch tip')
    git(repo, 'push', '-q', str(origin), 'main')
    git(repo, 'checkout', '-q', '--detach', sha)
    (tmp_path / 'runner').mkdir()
    (tmp_path / 'bin').mkdir()
    ssh = tmp_path / 'bin' / 'ssh'
    ssh.write_text(FAKE_SSH.format(python=sys.executable))
    ssh.chmod(0o755)
    return repo, origin, sha

def ssh_calls(repo):
    log = repo.parent / 'ssh.log'
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

def action_env(repo, sha, key):
    output = repo.parent / 'output'
    output.write_text('')
    return dict(os.environ, GITHUB_WORKSPACE=str(repo), GITHUB_EVENT_NAME='push', GITHUB_REF='refs/heads/main', GITHUB_SHA=sha,
               GITHUB_REPOSITORY='owner/consumer', GITHUB_OUTPUT=str(output), RUNNER_TEMP=str(repo.parent / 'runner'), COMMENT_RATCHET_DEFAULT_BRANCH='main',
               COMMENT_RATCHET_MODE='auto', COMMENT_RATCHET_RECORDS=RECORDS, COMMENT_RATCHET_PUSH_KEY=key,
               COMMENT_RATCHET_PUSH_KEY_SET=str(bool(key)).lower(), GITHUB_WORKFLOW='comment share', GITHUB_WORKFLOW_REF=STANDALONE,
               **{JOB_REF_ENV: STANDALONE}, PATH=f'{repo.parent / "bin"}{os.pathsep}{os.environ["PATH"]}',
               FAKE_SSH_LOG=str(repo.parent / 'ssh.log'), FAKE_SSH_REPO=str(repo.parent / 'origin.git'))

def run_action(repo, sha, key='test-key', **overrides):
    env = action_env(repo, sha, key)
    env.update(overrides)
    # As in action.yml, the measuring step never receives the key.
    measuring = {name: value for name, value in env.items() if name != 'COMMENT_RATCHET_PUSH_KEY'}
    measured = subprocess.run([sys.executable, '-I', str(ROOT / 'run.py')], cwd=repo, env=measuring, capture_output=True, text=True, check=False)
    if measured.returncode or Path(env['GITHUB_OUTPUT']).read_text() != 'changed=true\n':
        return measured, None
    pushed = subprocess.run([sys.executable, '-I', str(ROOT / 'scripts/ci/push_records.py')], cwd=repo, env=env, capture_output=True, text=True, check=False)
    return measured, pushed

def tip(origin):
    return git(origin, 'rev-parse', 'refs/heads/main')

def test_the_key_reaches_only_the_gated_push_step():
    steps = YAML(typ='safe', pure=True).load(ROOT / 'action.yml')['runs']['steps']
    measuring = next(step for step in steps if step.get('id') == 'ratchet')
    pushing = [step for step in steps if 'inputs.push-key }}' in str(step.get('env'))]
    assert [step['if'] for step in pushing] == ["steps.ratchet.outputs.changed == 'true'"]
    assert steps.index(measuring) < steps.index(pushing[0])
    assert measuring['env']['COMMENT_RATCHET_PUSH_KEY_SET'] == "${{ inputs.push-key != '' }}"
    leaked = [step for step in steps if step not in pushing and 'inputs.push-key }}' in str(step)]
    assert not leaked

def test_a_default_branch_push_tightens_and_pushes(consumer):
    repo, origin, sha = consumer
    # A dirty working tree must not reach the records commit.
    (repo / 'notes.txt').write_text('edited\n')
    measured, pushed = run_action(repo, sha)
    assert measured.returncode == 0, measured.stderr
    assert pushed is not None and pushed.returncode == 0, pushed and pushed.stderr
    new = tip(origin)
    assert git(origin, 'rev-parse', f'{new}^') == sha
    assert git(origin, 'diff', '--name-only', sha, new) == RECORDS
    assert json.loads(git(origin, 'show', f'{new}:{RECORDS}')) == {'x.py': [3, 6]}
    assert git(origin, 'log', '-1', '--format=%an <%ae>|%cn <%ce>|%B', new).strip() == (
        'github-actions[bot] <41898282+github-actions[bot]@users.noreply.github.com>|'
        'github-actions[bot] <41898282+github-actions[bot]@users.noreply.github.com>|' 'ci: tighten comment-ratchet records')
    # The key file never outlives the push step.
    assert not list((repo.parent / 'runner').iterdir())
    [call] = ssh_calls(repo)
    assert call['host'] == 'git@github.com' and call['path'] == 'owner/consumer.git'
    assert call['key'] == 'test-key\n' and call['mode'] == 0o600
    assert not call['key_in_env']
    assert call['hosts'] == ''.join(f'github.com {host}\n' for host in push_records.HOST_KEYS)
    assert {'IdentitiesOnly=yes', 'StrictHostKeyChecking=yes'} <= set(call['options'])
    # The records commit's own run finds nothing to tighten and pushes nothing.
    git(repo, 'fetch', '-q', str(origin), 'main')
    git(repo, 'checkout', '-q', '-f', new)
    again, pushed = run_action(repo, new)
    assert again.returncode == 0, again.stderr
    assert pushed is None
    assert tip(origin) == new

def advance(repo, origin):
    (repo / 'y.py').write_text('y = 1\n')
    newer = commit(repo, 'a newer push')
    git(repo, 'push', '-q', str(origin), f'{newer}:refs/heads/main')
    return newer

def refuse_push(origin):
    hook = origin / 'hooks' / 'pre-receive'
    hook.write_text('#!/bin/sh\necho denied by the ruleset >&2\nexit 1\n')
    hook.chmod(0o755)

@pytest.mark.parametrize('moved', [True, False])
def test_probe_cleanup_preserves_the_push_verdict(consumer, moved, monkeypatch, capsys):
    repo, origin, sha = consumer
    if moved:
        advance(repo, origin)
    else:
        refuse_push(origin)
    rmdir, attempts = os.rmdir, []
    def busy(path, **kwargs):
        if Path(path).name == 'objects':
            attempts.append(path)
            if not moved or len(attempts) == 1:
                raise OSError(errno.ENOTEMPTY, 'Directory not empty')
        return rmdir(path, **kwargs)
    with patch.dict(os.environ, action_env(repo, sha, 'test-key')):
        monkeypatch.setattr(os, 'rmdir', busy)
        assert push_records.main() == (0 if moved else 1)
    out, err = capsys.readouterr()
    assert len(attempts) >= 2 and not list((repo.parent / 'runner').rglob('key'))
    if moved:
        assert f'::notice::main moved past {sha}' in out and not list((repo.parent / 'runner').iterdir())
    else:
        assert 'denied by the ruleset' in err and '::notice::' not in out

def test_a_moved_branch_passes_without_pushing(consumer):
    repo, origin, sha = consumer
    newer = advance(repo, origin)
    git(repo, 'checkout', '-q', sha)
    refs = git(repo, 'for-each-ref')
    trace = repo.parent / 'git-events.json'
    measured, pushed = run_action(repo, sha, GIT_TRACE2_EVENT=str(trace))
    assert measured.returncode == 0, measured.stderr
    assert pushed is not None and pushed.returncode == 0, pushed and pushed.stderr
    assert f'::notice::main moved past {sha}' in pushed.stdout
    assert tip(origin) == newer
    events = [json.loads(line) for line in trace.read_text().splitlines()]
    [fetch] = [e['sid'] for e in events if e['event'] == 'start' and 'fetch' in e['argv'] and any(arg.endswith('/probe') for arg in e['argv'])]
    assert not [e['argv'] for e in events if e['event'] == 'child_start' and e['sid'] == fetch and 'maintenance' in e['argv']]
    # Reading the tip, an object the workspace holds, leaves its refs and FETCH_HEAD alone.
    assert git(repo, 'for-each-ref') == refs
    assert not (repo / '.git' / 'FETCH_HEAD').exists()

def test_a_shallow_checkout_reads_a_moved_branch(consumer):
    repo, origin, _ = consumer
    # A second commit puts the depth-1 clone's boundary above a parent it lacks.
    (repo / 'notes.txt').write_text('second\n')
    sha = commit(repo, 'a second commit')
    git(repo, 'push', '-q', str(origin), f'{sha}:refs/heads/main')
    shallow = repo.parent / 'shallow'
    subprocess.run(['git', 'clone', '-q', '--depth', '1', f'file://{origin}', str(shallow)], check=True)
    assert git(shallow, 'rev-parse', '--is-shallow-repository') == 'true'
    newer = advance(repo, origin)
    measured, pushed = run_action(shallow, sha)
    assert measured.returncode == 0, measured.stderr
    assert pushed.returncode == 0, pushed.stderr
    assert f'::notice::main moved past {sha}' in pushed.stdout
    assert tip(origin) == newer

@pytest.mark.parametrize('refused,want,verbs', [(False, 0, {'commit-tree', 'push'}), (True, 1, {'commit-tree', 'push', 'fetch'})])
def test_no_git_call_receives_the_key(consumer, refused, want, verbs):
    repo, origin, sha = consumer
    if refused:
        refuse_push(origin)
    fake = repo.parent / 'bin' / 'git'
    fake.write_text(FAKE_GIT.format(python=sys.executable, git=shutil.which('git')))
    fake.chmod(0o755)
    log = repo.parent / 'git.log'
    _, pushed = run_action(repo, sha, FAKE_GIT_LOG=str(log))
    assert pushed is not None and pushed.returncode == want, pushed and pushed.stderr
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    assert verbs <= {call['args'][2] for call in calls if call['args'][:1] == ['-C']}
    assert [call['args'] for call in calls if call['key_in_env']] == []

def run_refused(repo, sha, **overrides):
    measured, pushed = run_action(repo, sha, **overrides)
    assert measured.returncode == 0, measured.stderr
    assert pushed is not None and pushed.returncode == 1, pushed and pushed.stderr
    assert '::notice::' not in pushed.stdout
    return pushed

def test_a_tip_without_github_sha_fails_naming_it(consumer):
    repo, origin, sha = consumer
    other = repo.parent / 'other'
    other.mkdir()
    init_repo(other)
    (other / 'z.py').write_text('z = 1\n')
    rewritten = commit(other, 'unrelated history')
    git(other, 'push', '-q', str(origin), f'+{rewritten}:refs/heads/main')
    refs = git(repo, 'for-each-ref')
    pushed = run_refused(repo, sha)
    assert f'main is at {rewritten}, which does not contain {sha}' in pushed.stderr
    assert tip(origin) == rewritten
    # The unrelated history was read to decide, but the workspace keeps none of
    # it: exit 1 is a missing object, where a broken probe of the repository exits 128.
    kept = subprocess.run(['git', '-C', str(repo), 'cat-file', '-e', rewritten], check=False)
    assert kept.returncode == 1
    assert git(repo, 'for-each-ref') == refs
    assert not (repo / '.git' / 'FETCH_HEAD').exists()

def test_a_refusal_without_movement_fails_naming_it(consumer):
    repo, origin, sha = consumer
    refuse_push(origin)
    pushed = run_refused(repo, sha)
    assert f'refused while main stood at {sha}' in pushed.stderr
    assert 'denied by the ruleset' in pushed.stderr
    assert tip(origin) == sha
    assert not list((repo.parent / 'runner').iterdir())

def test_a_checkout_off_github_sha_fails_before_tightening(consumer):
    repo, origin, sha = consumer
    before = (repo / RECORDS).read_bytes()
    (repo / 'y.py').write_text('y = 1\n')
    commit(repo, 'checkout moved off the pushed commit')
    measured, pushed = run_action(repo, sha)
    assert measured.returncode == 1
    assert 'is not github.sha' in measured.stderr
    assert pushed is None
    assert (repo / RECORDS).read_bytes() == before
    assert tip(origin) == sha

@pytest.mark.parametrize('require_tight,want', [('false', 0), ('true', 1)])
def test_an_empty_key_names_each_loose_entry(consumer, require_tight, want):
    repo, origin, sha = consumer
    measured, pushed = run_action(repo, sha, key='', COMMENT_RATCHET_REQUIRE_TIGHT=require_tight)
    assert measured.returncode == want, measured.stderr
    assert pushed is None
    report = '~ x.py: required [3, 6], recorded [4, 6] (input push-key is unset'
    assert report in measured.stderr
    assert (f'::warning::{report}' in measured.stdout) is (require_tight == 'false')
    assert tip(origin) == sha

# A called job's workflow_ref names the reusable file while github.workflow_ref
# names the caller's; the workflow name decides nothing, and an unknown job ref
# is a plain step.
@pytest.mark.parametrize('workflow,job_ref,require_tight,called', [('tests', CALLER, 'true', False), ('tests', CALLER, 'false', False),
    ('tests', '', 'true', False), ('tests', STANDALONE, 'true', True),
    ('tests', STANDALONE, 'false', True), ('Comment Share', STANDALONE, 'true', True)],
    ids=['plain-step', 'plain-step-loose', 'unknown-job-ref', 'called', 'called-loose', 'caller-named-alike'])
def test_only_a_called_keyless_run_leaves_loose_entries_to_the_standalone_run(consumer, workflow, job_ref, require_tight, called):
    repo, origin, sha = consumer
    (repo / 'y.py').write_text('# hi\ny = 1\n')
    write_records(repo, {'x.py': [4, 6], 'y.py': [4, 6]})
    head = commit(repo, 'a second loose entry')
    measured, pushed = run_action(repo, head, key='', GITHUB_WORKFLOW=workflow, GITHUB_WORKFLOW_REF=CALLER, **{JOB_REF_ENV: job_ref},
                                  COMMENT_RATCHET_REQUIRE_TIGHT=require_tight)
    assert measured.returncode == (not called and require_tight == 'true'), measured.stderr
    assert pushed is None
    for name in ('x.py', 'y.py'):
        entry = f'~ {name}: required [3, 6], recorded [4, 6]'
        notice = f'{entry} (a called run reads push-key empty; the standalone comment share run commits'
        unset = f'{entry} (input push-key is unset, so this run cannot commit the tightened records)'
        assert (f'::notice::{notice}' in measured.stdout) is called
        assert (unset in measured.stderr) is not called
        assert (f'::warning::{unset}' in measured.stdout) is (not called and require_tight == 'false')
    assert ('::warning::' in measured.stdout) is (not called and require_tight == 'false')
    assert tip(origin) == sha

def test_a_pull_request_never_pushes(consumer):
    repo, origin, sha = consumer
    measured, pushed = run_action(repo, sha, GITHUB_EVENT_NAME='pull_request', GITHUB_REF='refs/pull/1/merge', COMMENT_RATCHET_BASE_REF=sha)
    assert measured.returncode == 0, measured.stderr
    assert pushed is None
    assert tip(origin) == sha

def test_a_malformed_records_file_fails(consumer):
    repo, _, _ = consumer
    (repo / RECORDS).write_text('not json\n')
    sha = commit(repo, 'break the records')
    measured, pushed = run_action(repo, sha)
    assert measured.returncode == 1
    assert 'invalid records' in measured.stderr
    assert pushed is None

def test_an_ambient_ssh_command_cannot_replace_the_pinned_one(consumer):
    repo, origin, sha = consumer
    _, pushed = run_action(repo, sha, GIT_SSH_COMMAND='false')
    assert pushed is not None and pushed.returncode == 0, pushed and pushed.stderr
    assert len(ssh_calls(repo)) == 1
    assert tip(origin) != sha

def test_an_unreadable_branch_after_a_refusal_fails(consumer):
    repo, origin, sha = consumer
    refuse_push(origin)
    pushed = run_refused(repo, sha, FAKE_SSH_REFUSE='git-upload-pack')
    assert 'reading main failed' in pushed.stderr
    assert tip(origin) == sha

@pytest.mark.parametrize('call', [['rev-parse', 'FETCH_HEAD'], ['merge-base', '--is-ancestor']])
def test_a_failed_tip_read_after_a_refusal_fails_naming_it(consumer, call):
    repo, origin, sha = consumer
    refuse_push(origin)
    fake = repo.parent / 'bin' / 'git'
    fake.write_text(FAKE_GIT.format(python=sys.executable, git=shutil.which('git')))
    fake.chmod(0o755)
    # The branch stays at sha, so the ancestry call reads sha against itself.
    failing = call + [sha, sha] if call[0] == 'merge-base' else call
    pushed = run_refused(repo, sha, FAKE_GIT_LOG=str(repo.parent / 'git.log'), FAKE_GIT_FAIL=json.dumps(failing))
    assert 'Traceback' not in pushed.stderr
    assert pushed.stderr.startswith('comment-ratchet push refused: ')
    assert 'denied by the ruleset' in pushed.stderr
    assert 'reading main failed: fatal: injected read failure' in pushed.stderr
    assert not list((repo.parent / 'runner').iterdir())

def test_a_key_without_a_step_output_fails(consumer):
    repo, origin, sha = consumer
    measured, pushed = run_action(repo, sha, GITHUB_OUTPUT='')
    assert measured.returncode == 1
    assert 'GITHUB_OUTPUT is unset' in measured.stderr
    assert pushed is None and tip(origin) == sha
