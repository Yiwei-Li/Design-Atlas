#!/bin/bash
set -euo pipefail
cd -P "$(dirname "$0")"
[[ "$(uname -s)" == Darwin ]] || { echo "Setup requires macOS."; exit 1; }
for tool in uv node npm; do
  command -v "$tool" >/dev/null || { echo "Install $tool first. See README.md."; exit 1; }
done
node -e 'const [a,b]=process.versions.node.split(".").map(Number); if (!(a>=23||a==22&&b>=12||a==20&&b>=19)) process.exit(1)' || { echo "Use Node 22.12+."; exit 1; }
echo "Building Design Atlas in this project folder."
umask 077
UV_CACHE_DIR="$PWD/.cache/uv" UV_PYTHON_INSTALL_DIR="$PWD/.cache/python" uv sync --locked
npm ci --cache "$PWD/.cache/npm" --no-audit --no-fund
npm run build
app="$PWD/Design Atlas.app"
for folder in "$app" "$app/Contents" "$app/Contents/MacOS" "$app/Contents/Resources"; do
  [[ ! -L "$folder" ]] || { echo "Use a real app folder, without symbolic links."; exit 1; }
done
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
cp "$PWD/public/Atlas.icns" "$app/Contents/Resources/Atlas.icns"

.venv/bin/python - "$app" <<'PY'
import os
import plistlib
import sys
from hashlib import sha256
from pathlib import Path

app = Path(sys.argv[1])
contents = app / "Contents"
instance = sha256(os.fsencode(app.parent)).hexdigest()[:12]
payload = dict(
    CFBundleIdentifier=f"local.designatlas.launcher.{instance}",
    CFBundleName="Design Atlas",
    CFBundleExecutable="Launch",
    CFBundlePackageType="APPL",
    CFBundleIconFile="Atlas.icns",
    CFBundleVersion="2",
)
(contents / "Info.plist").write_bytes(plistlib.dumps(payload))

launcher = contents / "MacOS/Launch"
launcher.write_text("""#!/bin/bash
project="$(cd -P "$(dirname "$0")/../../.." && pwd)" || exit 1
if ! details=$("$project/.venv/bin/python" "$project/server.py" --open 2>&1); then
  /usr/bin/osascript - "$details" <<'APPLESCRIPT'
on run args
    display dialog (item 1 of args) with title "Design Atlas" buttons {"OK"} default button "OK" with icon stop
end run
APPLESCRIPT
  exit 1
fi
""")
launcher.chmod(0o755)
PY
plutil -lint "$app/Contents/Info.plist"
echo "Double-click Design Atlas.app in Finder or drag it to the Dock."
