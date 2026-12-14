#!/bin/sh
set -e
D="$(cd "$(dirname "$0")" && pwd)"
python3 -m venv "$D/.venv"
"$D/.venv/bin/pip" install -q -r "$D/requirements.txt"
mkdir -p ~/.local/bin
printf '#!/bin/sh\nexec "%s/.venv/bin/python" "%s/deepseek.py" "$@"\n' "$D" "$D" > ~/.local/bin/deepseek
chmod +x ~/.local/bin/deepseek
echo "installed: run 'deepseek' (make sure ~/.local/bin is on PATH)"
