"""Tests for FlakeService based on TypeScript test scenarios."""

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from update_flake_inputs.flake_service import FlakeService

from .updatable import GIT, write_updatable_flake


def _commit_all(repo: Path) -> None:
    subprocess.run([*GIT, "init", "-b", "main"], cwd=repo, check=True)
    subprocess.run([*GIT, "add", "."], cwd=repo, check=True)
    subprocess.run([*GIT, "commit", "-m", "Initial commit"], cwd=repo, check=True)


class TestFlakeService:
    """Test cases for FlakeService."""

    @pytest.fixture
    def flake_service(self) -> FlakeService:
        """Create a FlakeService instance."""
        return FlakeService()

    @pytest.fixture
    def fixtures_path(self) -> Path:
        """Get path to test fixtures."""
        return Path(__file__).parent / "fixtures"

    def test_discover_flake_files(
        self,
        flake_service: FlakeService,
        fixtures_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Test discovering all flake.nix files and their inputs."""
        # Change to fixtures directory
        monkeypatch.chdir(fixtures_path)

        # Discover flakes
        flakes = flake_service.discover_flake_files()

        # Should find simple/flake.nix, minimal/flake.nix, subflake/flake.nix
        # and subflake/sub/flake.nix
        min_expected_flakes = 4
        assert len(flakes) >= min_expected_flakes

        # Find the simple flake
        simple_flake = next((f for f in flakes if f.file_path == "simple/flake.nix"), None)
        assert simple_flake is not None
        assert "nixos-hardware" in simple_flake.inputs
        assert "flake-utils" in simple_flake.inputs
        simple_flake_input_count = 2
        assert len(simple_flake.inputs) == simple_flake_input_count

        # Find the root subflake
        root_subflake = next((f for f in flakes if f.file_path == "subflake/flake.nix"), None)
        assert root_subflake is not None
        assert "flake-utils" in root_subflake.inputs
        assert len(root_subflake.inputs) == 1

        # Find the nested subflake
        nested_subflake = next((f for f in flakes if f.file_path == "subflake/sub/flake.nix"), None)
        assert nested_subflake is not None
        assert "flake-utils" in nested_subflake.inputs
        assert "nixos-hardware" in nested_subflake.inputs
        nested_subflake_input_count = 2
        assert len(nested_subflake.inputs) == nested_subflake_input_count

        # Find the minimal flake
        minimal_flake = next((f for f in flakes if f.file_path == "minimal/flake.nix"), None)
        assert minimal_flake is not None
        assert "flake-utils" in minimal_flake.inputs
        assert len(minimal_flake.inputs) == 1

        # Verify that flakes without lock files are skipped
        no_lock_flake = next((f for f in flakes if f.file_path == "no-lock/flake.nix"), None)
        assert no_lock_flake is None

        # Verify that flakes with local inputs are skipped
        local_flake = next((f for f in flakes if f.file_path == "local-flake-repo/flake.nix"), None)
        assert local_flake is None

    def test_discover_flake_files_with_exclude_patterns(
        self,
        flake_service: FlakeService,
        fixtures_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Test respecting exclude patterns for files."""
        monkeypatch.chdir(fixtures_path)

        # Exclude all subflake files
        flakes = flake_service.discover_flake_files("subflake/**")

        # Should exclude all subflake files
        subflake_files = [f for f in flakes if f.file_path.startswith("subflake/")]
        assert len(subflake_files) == 0

        # Should still include simple/flake.nix
        simple_flake = next((f for f in flakes if f.file_path == "simple/flake.nix"), None)
        assert simple_flake is not None

    def test_discover_flake_files_with_input_excludes(
        self,
        flake_service: FlakeService,
        fixtures_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Test respecting exclude patterns for specific inputs."""
        monkeypatch.chdir(fixtures_path)

        # Exclude flake-utils input from all flakes
        flakes = flake_service.discover_flake_files("**/flake.nix#flake-utils")

        # All flakes should still be discovered
        min_expected_flakes = 4
        assert len(flakes) >= min_expected_flakes

        # But flake-utils should be excluded from all inputs
        for flake in flakes:
            assert "flake-utils" not in flake.inputs

        # Other inputs should still be present
        simple_flake = next((f for f in flakes if f.file_path == "simple/flake.nix"), None)
        assert simple_flake is not None
        assert "nixos-hardware" in simple_flake.inputs

        nested_subflake = next((f for f in flakes if f.file_path == "subflake/sub/flake.nix"), None)
        assert nested_subflake is not None
        assert "nixos-hardware" in nested_subflake.inputs

    def test_discover_flake_files_with_mixed_excludes(
        self,
        flake_service: FlakeService,
        fixtures_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Test handling mixed exclude patterns."""
        monkeypatch.chdir(fixtures_path)

        # Exclude simple/** completely and nixos-hardware from subflake/sub/flake.nix
        flakes = flake_service.discover_flake_files(
            "simple/**,subflake/sub/flake.nix#nixos-hardware"
        )

        # simple/flake.nix should be completely excluded
        simple_flake = next((f for f in flakes if f.file_path == "simple/flake.nix"), None)
        assert simple_flake is None

        # subflake/sub/flake.nix should exist but without nixos-hardware
        nested_subflake = next((f for f in flakes if f.file_path == "subflake/sub/flake.nix"), None)
        assert nested_subflake is not None
        assert "flake-utils" in nested_subflake.inputs
        assert "nixos-hardware" not in nested_subflake.inputs

    def test_update_flake_input(
        self,
        flake_service: FlakeService,
        tmp_path: Path,
    ) -> None:
        """Test updating a flake input and modifying the lock file."""
        repo = tmp_path / "repo"
        write_updatable_flake(repo, tmp_path / "dep")
        _commit_all(repo)

        original_lock = json.loads((repo / "flake.lock").read_text())

        flake_service.update_flake_input("flake-utils", "flake.nix", str(repo))

        updated_lock = json.loads((repo / "flake.lock").read_text())
        locked = updated_lock["nodes"]["flake-utils"]["locked"]
        assert "narHash" in locked
        assert locked["rev"] != original_lock["nodes"]["flake-utils"]["locked"]["rev"]

    def test_update_subflake_input(
        self,
        flake_service: FlakeService,
        tmp_path: Path,
    ) -> None:
        """Test updating a flake input in a subdirectory (subflake)."""
        repo = tmp_path / "repo"
        sub_dir = repo / "sub"
        write_updatable_flake(repo, tmp_path / "dep")
        write_updatable_flake(sub_dir, tmp_path / "sub-dep")
        _commit_all(repo)

        def locked_rev(flake_dir: Path) -> str:
            lock = json.loads((flake_dir / "flake.lock").read_text())
            rev: str = lock["nodes"]["flake-utils"]["locked"]["rev"]
            return rev

        original_root_rev = locked_rev(repo)
        original_sub_rev = locked_rev(sub_dir)

        flake_service.update_flake_input("flake-utils", "flake.nix", str(repo))
        assert locked_rev(repo) != original_root_rev
        assert locked_rev(sub_dir) == original_sub_rev

        flake_service.update_flake_input("flake-utils", "sub/flake.nix", str(repo))
        assert locked_rev(sub_dir) != original_sub_rev

    def test_update_nonexistent_input(
        self,
        flake_service: FlakeService,
        fixtures_path: Path,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Test handling updating a non-existent input gracefully."""
        # Create a temporary directory for the test
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)

            # Copy minimal flake to temp directory
            shutil.copy(
                fixtures_path / "minimal" / "flake.nix",
                temp_path / "flake.nix",
            )
            shutil.copy(
                fixtures_path / "minimal" / "flake.lock",
                temp_path / "flake.lock",
            )

            # Initialize git repo
            subprocess.run(["git", "init"], cwd=temp_path, check=True)
            subprocess.run(["git", "add", "."], cwd=temp_path, check=True)
            subprocess.run(
                ["git", "commit", "-m", "Initial commit"],
                cwd=temp_path,
                check=True,
                env={
                    **os.environ,
                    "GIT_AUTHOR_NAME": "Test User",
                    "GIT_AUTHOR_EMAIL": "test@example.com",
                    "GIT_COMMITTER_NAME": "Test User",
                    "GIT_COMMITTER_EMAIL": "test@example.com",
                },
            )

            original_lock_content = (temp_path / "flake.lock").read_text()

            # This should not throw an error, just log a warning
            flake_service.update_flake_input("nonexistent", "flake.nix", str(temp_path))

            # The lock file should remain unchanged
            current_lock_content = (temp_path / "flake.lock").read_text()
            assert current_lock_content == original_lock_content

            # Check that a warning was logged
            assert any(
                "Failed to update input nonexistent" in record.message for record in caplog.records
            )
