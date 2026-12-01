"""Build a flake whose input has a newer commit than its lock file."""

import subprocess
from pathlib import Path

GIT = ["git", "-c", "user.name=Test User", "-c", "user.email=test@example.com"]


def write_updatable_flake(flake_dir: Path, dep_dir: Path) -> None:
    """Write flake.nix and flake.lock to flake_dir with an outdated `flake-utils` input.

    The input is a local git repository in dep_dir, so updating it needs
    no network access.
    """
    dep_dir.mkdir()
    (dep_dir / "flake.nix").write_text("{ outputs = _: { }; }\n")
    subprocess.run([*GIT, "init", "-b", "main"], cwd=dep_dir, check=True)
    subprocess.run([*GIT, "add", "."], cwd=dep_dir, check=True)
    subprocess.run([*GIT, "commit", "-m", "First"], cwd=dep_dir, check=True)

    flake_dir.mkdir(parents=True, exist_ok=True)
    (flake_dir / "flake.nix").write_text(f"""{{
  inputs.flake-utils.url = "git+file://{dep_dir}";

  outputs = {{ self, flake-utils }}: {{ }};
}}
""")
    subprocess.run(
        ["nix", "--extra-experimental-features", "nix-command flakes", "flake", "lock"],
        cwd=flake_dir,
        check=True,
    )

    subprocess.run([*GIT, "commit", "--allow-empty", "-m", "Second"], cwd=dep_dir, check=True)
