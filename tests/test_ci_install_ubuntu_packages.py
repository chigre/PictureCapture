"""CI native fixtures cannot depend on unrelated runner package feeds."""
from pathlib import Path
import runpy
import subprocess
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
install = runpy.run_path(str(ROOT / 'scripts/ci_install_ubuntu_packages.py'))['install_packages']


def test_update_and_install_share_only_distribution_sources(tmp_path):
    source = tmp_path / 'ubuntu.sources'
    source.touch()
    with patch('subprocess.run') as run:
        install(['fonts-dejavu-core', 'xvfb'], sources=source)
    prefix = ['sudo', 'apt-get', '-o', f'Dir::Etc::sourcelist={source}',
              '-o', 'Dir::Etc::sourceparts=-', '-o', 'Acquire::Retries=3',
              '-o', 'APT::Update::Error-Mode=any']
    assert [call.args[0] for call in run.call_args_list] == [
        [*prefix, 'update'], [*prefix, 'install', '-y', 'fonts-dejavu-core', 'xvfb'],
    ]
    assert all(call.kwargs == {'check': True} for call in run.call_args_list)


def test_failed_refresh_prevents_install(tmp_path):
    source = tmp_path / 'ubuntu.sources'
    source.touch()
    with patch('subprocess.run', side_effect=subprocess.CalledProcessError(100, 'apt-get')) as run:
        with pytest.raises(subprocess.CalledProcessError):
            install(['fonts-dejavu-core'], sources=source)
    assert run.call_count == 1


@pytest.mark.parametrize('packages', [[], ['--allow-unauthenticated'], ['unreviewed-package']])
def test_unreviewed_arguments_never_run_apt(tmp_path, packages):
    with patch('subprocess.run') as run:
        with pytest.raises(ValueError):
            install(packages, sources=tmp_path / 'ubuntu.sources')
    run.assert_not_called()


def test_missing_distribution_sources_never_fall_back(tmp_path):
    with patch('subprocess.run') as run:
        with pytest.raises(FileNotFoundError):
            install(['fonts-dejavu-core'], sources=tmp_path / 'missing.sources')
    run.assert_not_called()
