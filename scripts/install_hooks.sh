#!/bin/sh
# Installs GBO's git hooks (Dec 20 2026). Run once per clone:
#   sh scripts/install_hooks.sh
# pre-commit: stamps build_info.json for the Admin dashboard's version check.
ROOT="$(git rev-parse --show-toplevel)"
cat > "$ROOT/.git/hooks/pre-commit" <<'HOOK'
#!/bin/sh
# GBO: stamp build_info.json (scripts/build_stamp.py). Never blocks a commit.
python3 "$(git rev-parse --show-toplevel)/scripts/build_stamp.py" || echo "build stamp skipped"
exit 0
HOOK
chmod +x "$ROOT/.git/hooks/pre-commit"
echo "Installed .git/hooks/pre-commit"
