"""Install CI fixtures using only the hosted Ubuntu image's distribution sources."""
from __future__ import annotations

import argparse
from pathlib import Path
import subprocess

UBUNTU_SOURCES = Path('/etc/apt/sources.list.d/ubuntu.sources')
PACKAGES = ('tesseract-ocr', 'tesseract-ocr-eng', 'fonts-dejavu-core', 'xvfb')


def install_packages(packages: list[str], *, sources: Path = UBUNTU_SOURCES) -> None:
    if not packages or any(package not in PACKAGES for package in packages):
        raise ValueError('Unreviewed CI fixture package')
    if not sources.is_file():
        raise FileNotFoundError(f'Expected hosted Ubuntu distribution sources: {sources}')
    command = [
        'sudo', 'apt-get',
        '-o', f'Dir::Etc::sourcelist={sources}',
        '-o', 'Dir::Etc::sourceparts=-',
        '-o', 'Acquire::Retries=3',
        '-o', 'APT::Update::Error-Mode=any',
    ]
    # Both operations use the same restricted source list; keep normal APT
    # signature verification and fail closed if distribution refresh fails.
    subprocess.run([*command, 'update'], check=True)
    subprocess.run([*command, 'install', '-y', *packages], check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('packages', nargs='+', choices=PACKAGES)
    install_packages(parser.parse_args().packages)


if __name__ == '__main__':
    main()
