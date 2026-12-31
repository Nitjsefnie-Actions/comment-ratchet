"""Merge-skew, rename repair and over-record notice paths."""
from __future__ import annotations

import json

import pytest

from tests.test_ci_comment_baseline import cli, commit, git, init_repo, policy, repo, write_records  # pylint: disable=unused-import


def skewed_repo(tmp_path, shrink, add):
    """Two green branches merge into a tree whose records lag the tree."""
    origin = tmp_path / 'origin'
    origin.mkdir()
    init_repo(origin)
    source = origin / 'a.py'
    # (40, 125); line 3 keeps branch edits apart.
    source.write_text('#' + 'c' * 39 + '\n' + 'x' * 60 + '\n' + 'x' * 25 + '\n')
    (origin / 'b.py').write_text('x = 1\n')
    write_records(origin, {'a.py': [40, 125]})
    commit(origin, 'base')
    git(origin, 'branch', '-M', 'main')
    # Each branch commits before its check: the asserts judge its own diff.
    git(origin, 'checkout', '-q', '-b', 'brA')
    shrink(origin)
    commit(origin, 'branch a')
    first = cli(origin, '--base-ref', git(origin, 'rev-parse', 'main'))
    assert first.returncode == 0, first.stderr
    git(origin, 'checkout', '-q', 'main')
    git(origin, 'merge', '--no-edit', '-q', 'brA')
    git(origin, 'checkout', '-q', '-b', 'brB', 'main~1')
    add(origin)
    commit(origin, 'branch b')
    second = cli(origin, '--base-ref', git(origin, 'rev-parse', 'main~1'))
    assert second.returncode == 0, second.stderr
    git(origin, 'checkout', '-q', 'main')
    git(origin, 'merge', '--no-edit', '-q', 'brB')
    return origin

def test_out_of_date_merge_does_not_wedge_untouched_files(tmp_path):
    # brA graduates a.py; brB adds comments within the old record: the
    # merge sits above target with no entry, and an untouched PR passes.
    def shrink(origin):
        source = origin / 'a.py'
        source.write_text('#' + 'c' * 14 + '\n' + 'x' * 60 + '\n' + 'x' * 25 + '\n')  # (15, 100): at target, graduates
        write_records(origin, {})

    def add(origin):
        with (origin / 'a.py').open('a') as handle:
            handle.write('#' + 'c' * 3 + '\n' + 'x' * 13 + '\n')

    origin = skewed_repo(tmp_path, shrink, add)
    # The merge holds the skew: (19, 117), no entry.
    assert json.loads((origin / '.github/comment-share.json').read_text()) == {}
    (origin / 'b.py').write_text('x = 1\ny = 2\n')
    commit(origin, 'a pull request that does not touch a.py')
    result = cli(origin, '--base-ref', git(origin, 'rev-parse', 'HEAD~1'))
    assert result.returncode == 0, result.stderr

def test_touching_the_skewed_file_names_the_entry_to_carry(tmp_path):
    def shrink(origin):
        source = origin / 'a.py'
        source.write_text('#' + 'c' * 14 + '\n' + 'x' * 60 + '\n' + 'x' * 25 + '\n')  # (15, 100): at target, graduates
        write_records(origin, {})

    def add(origin):
        with (origin / 'a.py').open('a') as handle:
            handle.write('#' + 'c' * 3 + '\n' + 'x' * 13 + '\n')

    origin = skewed_repo(tmp_path, shrink, add)
    # A PR touching the skewed file is judged against the target: the
    # repair is trimming, never recording.
    with (origin / 'a.py').open('a') as handle:
        handle.write('x\n')
    commit(origin, 'a pull request that touches a.py')
    result = cli(origin, '--base-ref', git(origin, 'rev-parse', 'HEAD~1'))
    assert result.returncode == 1
    assert ('a.py: (19, 118) exceeds the target (15, 100); trim the file, ' 'never record it') in result.stderr
    # The same PR trims the file below the target and passes.
    (origin / 'a.py').write_text('#' + 'c' * 13 + '\n' + 'x' * 85 + '\n')
    commit(origin, 'trim the file below the target')
    # The PR base is the skew-holding merge, one commit back.
    assert cli(origin, '--base-ref', git(origin, 'rev-parse', 'HEAD~2')).returncode == 0

def test_merged_pair_exceeding_the_record_fails_touching_prs(tmp_path):
    # brA raises the share with no new comments; brB adds comments at an
    # equal share: both pass; the merge exceeds the record tighten cannot raise.
    origin = tmp_path / 'origin'
    origin.mkdir()
    init_repo(origin)
    source = origin / 'a.py'
    # (40, 110); line 3 keeps branch edits apart.
    source.write_text('#' + 'c' * 39 + '\n' + 'x' * 60 + '\n' + 'x' * 10 + '\n')
    (origin / 'b.py').write_text('x = 1\n')
    write_records(origin, {'a.py': [40, 110]})
    base0 = commit(origin, 'base')
    git(origin, 'branch', '-M', 'main')

    git(origin, 'checkout', '-q', '-b', 'brA')
    # (40, 90): raised share, no new comments, nothing to carry.
    source.write_text('#' + 'c' * 39 + '\n' + 'x' * 40 + '\n' + 'x' * 10 + '\n')
    commit(origin, 'branch a')
    first = cli(origin, '--base-ref', base0)
    assert first.returncode == 0, first.stderr
    git(origin, 'checkout', '-q', 'main')
    git(origin, 'merge', '--no-edit', '-q', 'brA')
    git(origin, 'checkout', '-q', '-b', 'brB', base0)
    # Appended (4, 12): brB's share stays at or below base's.
    with source.open('a') as handle:
        handle.write('#' + 'c' * 3 + '\n' + 'x' * 12 + '\n')
    commit(origin, 'branch b')
    second = cli(origin, '--base-ref', base0)
    assert second.returncode == 0, second.stderr
    git(origin, 'checkout', '-q', 'main')
    git(origin, 'merge', '--no-edit', '-q', 'brB')
    # Merge (44, 106): above the record share, so the limit is [40, 110].
    source = origin / 'a.py'
    base = git(origin, 'rev-parse', 'HEAD')
    (origin / 'b.py').write_text('x = 1\ny = 2\n')
    commit(origin, 'untouched')
    assert cli(origin, '--base-ref', base).returncode == 0
    git(origin, 'reset', '-q', '--hard', base)
    with source.open('a') as handle:
        handle.write('x\n')
    commit(origin, 'touching')
    result = cli(origin, '--base-ref', base)
    assert result.returncode == 1
    assert 'a.py: (44, 107) exceeds [40, 110]' in result.stderr
    git(origin, 'reset', '-q', '--hard', base)
    # (38, 130): fewer comments at a lower share lands the lowered record.
    source.write_text('#' + 'c' * 37 + '\n' + 'x' * 92 + '\n')
    commit(origin, 'reduce')
    result = cli(origin, '--base-ref', base)
    assert result.returncode == 1
    assert '~ a.py: required [38, 130], recorded [40, 110]' in result.stderr
    write_records(origin, {'a.py': [38, 130]})
    commit(origin, 'land the lowered record')
    assert cli(origin, '--base-ref', base).returncode == 0

def test_deleted_recorded_file_drops_its_entry(repo):
    (repo / 'a.py').write_text('#' + 'c' * 39 + '\n' + 'x' * 60 + '\n')
    write_records(repo, {'a.py': [40, 100]})
    base = commit(repo, 'base')
    git(repo, 'rm', '-q', 'a.py')
    commit(repo, 'pr deletes a recorded file')
    result = cli(repo, '--base-ref', base)
    assert result.returncode == 1
    assert '- a.py: recorded [40, 100]' in result.stderr
    write_records(repo, {})
    commit(repo, 'carry the drop')
    assert cli(repo, '--base-ref', base).returncode == 0

def test_new_above_target_file_fails_until_trimmed(tmp_path):
    # Judged against the target, not admitted by carrying its own record:
    # the repair is trimming, never recording.
    origin = tmp_path / 'origin'
    origin.mkdir()
    init_repo(origin)
    (origin / 'x.py').write_text('# hi\nx=1\n')
    write_records(origin, {'x.py': [3, 6]})
    base = commit(origin, 'base')
    (origin / 'new.sh').write_text('# yes\n')
    commit(origin, 'pr adds a file above target')
    result = cli(origin, '--base-ref', base)
    assert result.returncode == 1
    assert 'new.sh: (4, 4) exceeds the target (15, 100)' in result.stderr
    write_records(origin, {'x.py': [3, 6], 'new.sh': [4, 4]})
    commit(origin, 'pr records its own file instead')
    recorded = cli(origin, '--base-ref', base)
    assert recorded.returncode == 1
    assert 'new.sh: (4, 4) exceeds the target (15, 100)' in recorded.stderr
    assert '+ new.sh' not in recorded.stderr
    (origin / 'new.sh').write_text('x = 1\n')
    write_records(origin, {'x.py': [3, 6]})
    commit(origin, 'pr trims the file below the target')
    assert cli(origin, '--base-ref', base).returncode == 0

def test_records_diff_and_violation_print_in_one_run(repo):
    source = repo / 'x.py'
    source.write_text('#' + 'c' * 39 + '\n' + 'x' * 60 + '\n')
    write_records(repo, {'x.py': [40, 100]})
    commit(repo, 'record policy')
    source.write_text('#' + 'c' * 39 + '\n' + 'x' * 160 + '\n')
    base = commit(repo, 'default branch adds code')
    source.write_text('#' + 'c' * 44 + '\n' + 'x' * 175 + '\n')
    write_records(repo, {'x.py': [3, 6]})
    commit(repo, 'pr head with a wrong records edit')
    result = cli(repo, '--base-ref', base)
    assert result.returncode == 1
    assert '~ x.py: required [40, 100], recorded [3, 6]' in result.stderr
    assert 'x.py: (45, 220) exceeds [40, 200]' in result.stderr


def test_renamed_recorded_file_moves_its_entry(repo):
    # --no-renames judges a rename delete+add: the old entry drops instead
    # of riding on under the new name.
    (repo / 'a.py').write_text('#' + 'c' * 39 + '\n' + 'x' * 60 + '\n')
    write_records(repo, {'a.py': [40, 100]})
    base = commit(repo, 'base')
    git(repo, 'mv', 'a.py', 'renamed.py')
    commit(repo, 'pr renames a recorded file')
    result = cli(repo, '--base-ref', base)
    assert result.returncode == 1
    assert '- a.py: recorded [40, 100]' in result.stderr
    assert ('renamed.py: (40, 100) exceeds the target (15, 100); trim the ' 'file, never record it') in result.stderr
    # The rename survives by trimming below the target and dropping the
    # entry.
    (repo / 'renamed.py').write_text('x' * 60 + '\n')
    write_records(repo, {})
    commit(repo, 'trim the renamed file and drop the entry')
    assert cli(repo, '--base-ref', base).returncode == 0

def test_unchanged_over_record_file_named_not_failed(repo):
    # A grown file every gate let past; an untouched pull request passes
    # with the notice.
    (repo / 'a.py').write_text('#' + 'c' * 44 + '\n' + 'x' * 60 + '\n')
    (repo / 'b.py').write_text('x = 1\n')
    write_records(repo, {'a.py': [40, 100]})
    base = commit(repo, 'main holds a file above its record')
    (repo / 'b.py').write_text('x = 1\ny = 2\n')
    commit(repo, 'a pull request that does not touch a.py')
    result = cli(repo, '--base-ref', base)
    assert result.returncode == 0, result.stderr
    assert 'a.py: (45, 105) exceeds its record [40, 100]' in result.stderr
    assert 'a pull request touching the file must bring it back' in result.stderr
    assert '::notice::' in result.stdout
    assert 'a.py: (45, 105)' in result.stdout


def test_changed_over_record_file_takes_the_failure_not_the_notice(tmp_path):
    # The base source measures above the record, so no substituted limit
    # masks the notice branch's changed-path conjunct.
    origin = tmp_path / 'origin'
    origin.mkdir()
    init_repo(origin)
    (origin / 'a.py').write_text('#' + 'c' * 44 + '\n' + 'x' * 60 + '\n')
    (origin / 'b.py').write_text('x = 1\n')
    write_records(origin, {'a.py': [40, 100]})
    base = commit(origin, 'main holds a file above its record')
    (origin / 'b.py').write_text('x = 1\ny = 2\n')
    (origin / 'a.py').write_text('#' + 'c' * 44 + '\n' + 'x' * 59 + '\n')
    commit(origin, 'a pull request that touches a.py')
    result = cli(origin, '--base-ref', base)
    assert result.returncode == 1, result.stderr
    assert 'a.py: (45, 104) exceeds its record [40, 100]' in result.stderr
    assert '::notice::' not in result.stdout



def test_skew_named_in_an_untouched_pr_and_repaired_by_records_only(tmp_path):
    # The merge holds a.py (19, 117) above target with no entry: an
    # untouched PR passes AND names the entry to add, which a records-only
    # PR lands; a looser records-only edit fails naming the required pair.
    def shrink(origin):
        source = origin / 'a.py'
        source.write_text('#' + 'c' * 14 + '\n' + 'x' * 60 + '\n' + 'x' * 25 + '\n')
        write_records(origin, {})

    def add(origin):
        with (origin / 'a.py').open('a') as handle:
            handle.write('#' + 'c' * 3 + '\n' + 'x' * 13 + '\n')

    origin = skewed_repo(tmp_path, shrink, add)
    skew = git(origin, 'rev-parse', 'HEAD')
    (origin / 'b.py').write_text('x = 1\ny = 2\n')
    commit(origin, 'a pull request that does not touch a.py')
    result = cli(origin, '--base-ref', git(origin, 'rev-parse', 'HEAD~1'))
    assert result.returncode == 0, result.stderr
    assert 'a.py: (19, 117) exceeds the target (15, 100)' in result.stderr
    assert 'may land the entry [19, 117]' in result.stderr
    assert '::notice::' in result.stdout
    # A records-only PR landing exactly the named entry passes.
    write_records(origin, {'a.py': [19, 117]})
    commit(origin, 'a records-only pull request lands the named entry')
    assert cli(origin, '--base-ref', skew).returncode == 0
    # A looser records-only edit fails naming the required pair.
    write_records(origin, {'a.py': [19, 200]})
    commit(origin, 'a looser records-only edit')
    wrong = cli(origin, '--base-ref', skew)
    assert wrong.returncode == 1
    assert '~ a.py: required [19, 117], recorded [19, 200]' in wrong.stderr


def test_records_only_lowering_of_an_untouched_file_passes(repo):
    # A records-only PR may lower an untouched record (fewer comment bytes
    # at a share not above it), as in v1; a raising edit fails.
    (repo / 'a.py').write_text('#' + 'c' * 39 + '\n' + 'x' * 60 + '\n')
    write_records(repo, {'a.py': [40, 100]})
    base = commit(repo, 'base')
    write_records(repo, {'a.py': [38, 98]})
    commit(repo, 'a records-only lowering')
    assert cli(repo, '--base-ref', base).returncode == 0
    write_records(repo, {'a.py': [40, 200]})
    commit(repo, 'a raising records-only edit')
    raised = cli(repo, '--base-ref', base)
    assert raised.returncode == 1
    assert '~ a.py: required [40, 100], recorded [40, 200]' in raised.stderr
    write_records(repo, {'a.py': [30, 70]})
    commit(repo, 'a share-raising records-only edit')
    share = cli(repo, '--base-ref', base)
    assert share.returncode == 1
    assert '~ a.py: required [40, 100], recorded [30, 70]' in share.stderr


def test_every_untouched_over_record_entry_is_named(tmp_path):
    # Both notice kinds at once, untouched: over-record, and missing-entry
    # skew. Every entry is named with its pairs.
    origin = tmp_path / 'origin'
    origin.mkdir()
    init_repo(origin)
    (origin / 'a.py').write_text('#' + 'c' * 44 + '\n' + 'x' * 60 + '\n')
    (origin / 'c.sh').write_text('# yes\n')
    (origin / 'b.py').write_text('x = 1\n')
    write_records(origin, {'a.py': [40, 100]})
    base = commit(origin, 'main holds two loose entries')
    (origin / 'b.py').write_text('x = 1\ny = 2\n')
    commit(origin, 'a pull request that touches neither')
    result = cli(origin, '--base-ref', base)
    assert result.returncode == 0, result.stderr
    assert 'a.py: (45, 105) exceeds its record [40, 100]' in result.stderr
    assert 'c.sh: (4, 4) exceeds the target (15, 100)' in result.stderr
    assert 'may land the entry [4, 4]' in result.stderr
    assert result.stdout.count('::notice::') == 2


def test_stale_pr_judged_against_the_merge_base(tmp_path):
    # Main moves f.py after the branch point: a stale PR touching only
    # b.py is judged on its merge-base diff and passes.
    origin = tmp_path / 'origin'
    origin.mkdir()
    init_repo(origin)
    (origin / 'f.py').write_text('#' + 'c' * 39 + '\n' + 'x' * 60 + '\n')
    (origin / 'b.py').write_text('x = 1\n')
    write_records(origin, {'f.py': [40, 100]})
    commit(origin, 'base')
    git(origin, 'branch', '-M', 'main')
    git(origin, 'checkout', '-q', '-b', 'pr')
    (origin / 'b.py').write_text('x = 1\ny = 2\n')
    commit(origin, 'a pull request that touches only b.py')
    git(origin, 'checkout', '-q', 'main')
    # Main halves f.py at the same share and lowers its record.
    (origin / 'f.py').write_text('#' + 'c' * 19 + '\n' + 'x' * 30 + '\n')
    write_records(origin, {'f.py': [20, 50]})
    commit(origin, 'main halves f.py')
    git(origin, 'checkout', '-q', 'pr')
    main_tip = git(origin, 'rev-parse', 'main')
    result = cli(origin, '--base-ref', main_tip)
    assert result.returncode == 0, result.stderr
    assert '~ f.py' not in result.stderr
    assert '- f.py' not in result.stderr
    assert '+ f.py' not in result.stderr
    (origin / 'f.py').write_text('#' + 'c' * 44 + '\n' + 'x' * 60 + '\n')
    write_records(origin, {'f.py': [44, 105]})
    commit(origin, 'the pull request also moves f.py')
    moved = cli(origin, '--base-ref', main_tip)
    assert moved.returncode == 1
    assert '~ f.py: required [20, 50], recorded [44, 105]' in moved.stderr


def test_main_movements_past_the_branch_point_are_not_the_prs(tmp_path):
    origin = tmp_path / 'origin'
    origin.mkdir()
    init_repo(origin)
    (origin / 'g.py').write_text('#' + 'c' * 44 + '\n' + 'x' * 60 + '\n')
    (origin / 'h.py').write_text('x' * 90 + '\n')
    (origin / 'b.py').write_text('x = 1\n')
    # The branch point holds h.py's entry, so the pull request carries it.
    write_records(origin, {'h.py': [40, 100]})
    commit(origin, 'base')
    git(origin, 'branch', '-M', 'main')
    git(origin, 'checkout', '-q', '-b', 'pr')
    (origin / 'b.py').write_text('x = 1\ny = 2\n')
    commit(origin, 'a stale pull request touching only b.py')
    git(origin, 'checkout', '-q', 'main')
    # Main adds the skew entry for g.py and drops h.py's in one records edit.
    write_records(origin, {'g.py': [45, 105]})
    commit(origin, 'main adds g.py and drops h.py')
    git(origin, 'checkout', '-q', 'pr')
    result = cli(origin, '--base-ref', git(origin, 'rev-parse', 'main'))
    assert result.returncode == 0, result.stderr
    assert '+ g.py' not in result.stderr
    assert '- h.py' not in result.stderr


@pytest.mark.parametrize('point,comments,main,tight,failure', [
    ([40, 100], 30, [30, 100], False, None), ([40, 100], 30, [30, 100], True, None),
    ([40, 100], 28, [30, 100], False, None), ([40, 100], 28, [30, 100], True, '~ x.py: required [28, 98]'),
    ([40, 100], 35, [30, 100], False, 'x.py: (35, 105) exceeds its record [30, 100]'),
    ([40, 100], 10, None, False, None), (None, 30, [30, 100], False, None),
], ids=['lowered', 'lowered-tight', 'cut-further', 'cut-further-tight', 'grown', 'dropped', 'added'])
def test_a_record_the_pr_left_alone_merges_as_the_bases(repo, capsys, point, comments, main, tight, failure):
    # The default branch's records commit lands after a pull request changing x.py branched off.
    source = repo / 'x.py'
    source.write_text('#' + 'c' * 29 + '\n' + 'x' * 70 + '\n')  # (30, 100)
    write_records(repo, {'x.py': point} if point else {})
    commit(repo, 'cut comments')
    git(repo, 'branch', 'main-records')
    source.write_text('#' + 'c' * (comments - 1) + '\n' + 'y' * 70 + '\n')
    head = commit(repo, 'a version bump')
    git(repo, 'checkout', '-q', 'main-records')
    write_records(repo, {'x.py': main} if main else {})
    base = commit(repo, 'ci: tighten comment-ratchet records')
    git(repo, 'checkout', '-q', head)
    status = policy().run(repo, '.github/comment-share.json', 'check', 15, base, require_tight=tight)
    assert status == (failure is not None)
    assert (failure or '') in capsys.readouterr().err
