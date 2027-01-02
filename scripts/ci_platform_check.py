from __future__ import annotations

import subprocess
import tkinter

from ocr_setup import CPU_PROFILE, GPU_PROFILES, platform_support, profile_supported, sync_command


def main() -> int:
    support = platform_support()
    print(f"Platform support: {support}")
    print(f"Tkinter: {tkinter.TkVersion}")

    # Use the installer's canonical profile definitions and locked sync command.
    # A dry-run checks package resolution for the runner's OS/ABI without
    # installing CUDA packages or claiming that GPU hardware is available.
    for profile in (CPU_PROFILE, *GPU_PROFILES):
        if not profile_supported(profile, support):
            print(f"{profile['extra']} dry-run skipped: unsupported platform/architecture.")
            continue
        command = [*sync_command(profile), "--dry-run"]
        print("> " + " ".join(command), flush=True)
        completed = subprocess.run(command, check=False)
        if completed.returncode:
            return int(completed.returncode)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
