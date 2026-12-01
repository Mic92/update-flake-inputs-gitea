{
  description = "Update Nix flake inputs and create pull requests on Gitea";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs =
    { self, nixpkgs }:
    let
      systems = [
        "x86_64-linux"
        "aarch64-linux"
        "aarch64-darwin"
      ];
      forAllSystems = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});

      perSystem =
        pkgs:
        let
          update-flake-inputs = pkgs.callPackage ./package.nix { };
          python = pkgs.python313;
          pythonEnv = python.withPackages (
            ps: with ps; [
              update-flake-inputs
              pytest
            ]
          );

          mypyEnv = python.withPackages (
            ps: with ps; [
              update-flake-inputs
              mypy
              pytest
            ]
          );

          pytestCheck =
            pkgs.runCommand "pytest"
              {
                nativeBuildInputs = [
                  pythonEnv
                  pkgs.git
                  pkgs.nix
                ];
              }
              ''
                cp -r ${./.} ./src
                chmod +w -R ./src
                cd ./src

                # Give the inner nix a private store/state inside $TMPDIR so
                # it can freely add and mutate store paths without needing
                # write access to the outer /nix/store (which the sandboxed
                # build user does not have).
                export HOME=$TMPDIR
                export NIX_STORE_DIR=$TMPDIR/store
                export NIX_STATE_DIR=$TMPDIR/nix
                export NIX_CONF_DIR=$TMPDIR/etc
                mkdir -p "$NIX_STORE_DIR" "$NIX_CONF_DIR"
                echo "experimental-features = nix-command flakes" > "$NIX_CONF_DIR/nix.conf"

                export GIT_AUTHOR_NAME="Test User"
                export GIT_AUTHOR_EMAIL="test@example.com"
                export GIT_COMMITTER_NAME="Test User"
                export GIT_COMMITTER_EMAIL="test@example.com"

                python -m pytest tests/

                touch $out
              '';

          treefmt = pkgs.treefmt.withConfig {
            runtimeInputs = [
              pkgs.nixfmt-rs
              pkgs.ruff
            ];
            settings.formatter = {
              nixfmt = {
                command = "nixfmt";
                includes = [ "*.nix" ];
              };
              ruff-check = {
                command = "ruff";
                options = [
                  "check"
                  "--fix"
                ];
                includes = [ "*.py" ];
              };
              ruff-format = {
                command = "ruff";
                options = [ "format" ];
                includes = [ "*.py" ];
              };
            };
          };
        in
        {
          packages = {
            inherit update-flake-inputs;
            default = update-flake-inputs;
          };

          devShells.default = pkgs.callPackage ./shell.nix { inherit update-flake-inputs; };

          formatter = treefmt;

          checks = {
            pytest = pytestCheck;
            mypy = pkgs.runCommand "mypy" { nativeBuildInputs = [ mypyEnv ]; } ''
              cp -r ${./.} ./src
              chmod +w -R ./src
              cd ./src

              export HOME=$TMPDIR
              mypy .

              touch $out
            '';
            treefmt = treefmt.check self;
          };
        };
    in
    {
      packages = forAllSystems (pkgs: (perSystem pkgs).packages);
      devShells = forAllSystems (pkgs: (perSystem pkgs).devShells);
      formatter = forAllSystems (pkgs: (perSystem pkgs).formatter);
      checks = forAllSystems (pkgs: (perSystem pkgs).checks);
    };
}
