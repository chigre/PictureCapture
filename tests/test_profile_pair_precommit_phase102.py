"""Verify paired payloads while rollback evidence still exists."""
import json
from pathlib import Path

import pytest

from picture_capture.persistence import file_publication as pub
from picture_capture.persistence import profile_pair_publication as pair


@pytest.mark.parametrize('originals', [(None, None), (b'old settings', b'old profile'), (None, b'old profile')])
@pytest.mark.parametrize('fault', ['changed', 'missing'])
def test_payload_fault_before_commit_rolls_back(tmp_path, monkeypatch, originals, fault):
    targets = (tmp_path / 'settings.json', tmp_path / 'dictionary_profile.json')
    for target, data in zip(targets, originals):
        if data is not None:
            target.write_bytes(data)
    native = pub._replace_verified
    def replace(source, target):
        native(source, target)
        if target == targets[1] and source.name.endswith('.tmp'):
            if fault == 'changed':
                targets[0].write_bytes(b'corrupted')
            else:
                targets[0].unlink()
    monkeypatch.setattr(pub, '_replace_verified', replace)
    with pytest.raises(RuntimeError, match='publication could not be verified'):
        pair.publish_profile_pair(tmp_path, targets[0].name, expected=originals,
                                  payloads=(b'new settings', b'new profile'))
    assert pair.read_profile_pair(tmp_path, targets[0].name) == originals
    assert set(tmp_path.iterdir()) == {p for p, data in zip(targets, originals) if data is not None}


@pytest.mark.parametrize('missing_index', [0, 1])
def test_committed_missing_target_preserves_backup(tmp_path, missing_index):
    targets = (tmp_path / 'settings.json', tmp_path / 'dictionary_profile.json')
    token = 'c' * 32
    backups = [p.with_name(f'.{p.name}.{token}.bak') for p in targets]
    stages = [p.with_name(f'.{p.name}.{"d" * 32}.tmp') for p in targets]
    for target, backup in zip(targets, backups):
        target.write_bytes(b'new')
        backup.write_bytes(b'old')
    targets[missing_index].unlink()
    journal = pub.journal_path(tmp_path, token, 'committed', namespace='settings-profile')
    journal.write_text(json.dumps({'version': 1, 'originals': [
        {'target': str(p), 'backup': str(b), 'existed': True} for p, b in zip(targets, backups)],
        'staged': [str(p) for p in stages]}), encoding='utf-8')
    before = {p: p.read_bytes() for p in tmp_path.iterdir()}
    with pytest.raises(ValueError, match='Committed Settings/Profile target'):
        pair.recover_profile_pair(tmp_path, targets[0].name)
    assert {p: p.read_bytes() for p in tmp_path.iterdir()} == before


def test_verified_pair_commit_preserves_existing_format(tmp_path):
    payloads = (b'new settings', b'new profile')
    assert pair.publish_profile_pair(tmp_path, 'settings.json', expected=(None, None), payloads=payloads)
    assert pair.read_profile_pair(tmp_path, 'settings.json') == payloads
    assert set(p.name for p in tmp_path.iterdir()) == {'settings.json', 'dictionary_profile.json'}
