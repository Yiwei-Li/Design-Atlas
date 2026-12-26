#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
[[ "$(uname -s)" == Darwin ]] || { echo "Setup requires macOS."; exit 1; }
for tool in uv node npm; do
  command -v "$tool" >/dev/null || { echo "Install $tool first. See README.md."; exit 1; }
done
node -e 'const [a,b]=process.versions.node.split(".").map(Number); if (!(a>=23||a==22&&b>=12||a==20&&b>=19)) process.exit(1)' || { echo "Use Node 22.12+."; exit 1; }
echo "This installs or updates the Design Atlas login service for your Mac account."
uv sync --locked
npm ci --no-audit --no-fund
npm run build
python="$PWD/.venv/bin/python"
label=local.designatlas
domain="gui/$(id -u)"
agent="$HOME/Library/LaunchAgents/$label.plist"
mkdir -p "$HOME/Library/LaunchAgents"
port=$("$python" - "$agent" "$label" <<'PY'
import plistlib, sys
from pathlib import Path
from server import port, ROOT
from library import atomic
if not 1024 <= port <= 65535:
    sys.exit("Use a port between 1024 and 65535.")
payload = dict(Label=sys.argv[2], ProgramArguments=[sys.executable, str(ROOT/'server.py')],
               WorkingDirectory=str(ROOT), RunAtLoad=True, KeepAlive=dict(SuccessfulExit=False),
               ThrottleInterval=15, Umask=0o077)
atomic(Path(sys.argv[1]), plistlib.dumps(payload).decode())
print(port)
PY
)
plutil -lint "$agent"
if launchctl print "$domain/$label" >/dev/null 2>&1; then
  launchctl bootout "$domain/$label"
fi
launchctl bootstrap "$domain" "$agent"
url="http://127.0.0.1:$port"
for i in {1..30}; do
  if curl --noproxy '*' -fs "$url/health" | grep -q '"ok":true'; then
    echo "Design Atlas is running at $url. In Safari choose File → Add to Dock (macOS 14+)."
    open -a Safari "$url"
    exit 0
  fi
  sleep 1
done
echo "Startup failed. Check port $port, folder permissions and launchctl print $domain/$label."
exit 1
