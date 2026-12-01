#!/usr/bin/env bash
# Build a Hugging Face Spaces (Docker SDK) bundle for one app. Free CPU Spaces need no credit card.
#   bash deploy/hf/make-bundle.sh wattwise /tmp/hf-wattwise
#   bash deploy/hf/make-bundle.sh f1       /tmp/hf-f1
# Add a third argument "gradio" if your account only offers the Static/Gradio SDKs (no Docker):
#   bash deploy/hf/make-bundle.sh wattwise /tmp/hf-wattwise gradio
# Then push the OUT dir to your Space's git repo (see deploy/hf/README.md).
set -euo pipefail
APP="${1:?usage: make-bundle.sh wattwise|f1 OUTDIR}"
OUT="${2:?usage: make-bundle.sh wattwise|f1 OUTDIR [gradio]}"
MODE="${3:-docker}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"

case "$APP" in
  wattwise) DIR=wattwise-lab; MOD=wattwise; FE_ENV=WATTWISE_FRONTEND_DIR; SEED=1
            TITLE="WATTWISE LAB (TRIALFORGE)"; EMOJI="⚡";;
  f1)       DIR=f1-setup-lab; MOD=f1lab;    FE_ENV=F1LAB_FRONTEND_DIR;    SEED=0
            TITLE="F1 SETUP LAB (TRIALFORGE, synthetic mode)"; EMOJI="🏎️";;
  *) echo "app must be wattwise or f1" >&2; exit 2;;
esac

rm -rf "$OUT"; mkdir -p "$OUT/scripts"
tar -C "$ROOT" \
  --exclude='__pycache__' --exclude='*.pyc' --exclude='.venv' --exclude='.pytest_cache' \
  --exclude='.ruff_cache' --exclude='.hypothesis' --exclude='node_modules' --exclude='*.egg-info' \
  --exclude='*.db' --exclude='*.db-wal' --exclude='*.db-shm' \
  --exclude="$DIR/docs/screenshots" --exclude="$DIR/.env" \
  --exclude='.DS_Store' --exclude='*/.DS_Store' \
  --exclude="$DIR/tests" --exclude="$DIR/test-results" --exclude="$DIR/docker" \
  -cf - skeleton/packages/trialforge-core pyproject.toml db "$DIR" LICENSE | tar -C "$OUT" -xf -
cp "$ROOT/scripts/seed-wattwise-meter.py" "$OUT/scripts/"

cat > "$OUT/README.md" <<README
---
title: $TITLE
emoji: $EMOJI
colorFrom: blue
colorTo: green
sdk: docker
app_port: 7860
pinned: false
license: mit
---

# $TITLE

Hosted demo for the Kiroween 2026 Skeleton Crew entry. Runs in **synthetic mode**: no real Speed Dreams
simulator and no real household data. State resets whenever the Space restarts (free tier, no persistent disk).
Source: see the GitHub repository for the TRIALFORGE SDK, both apps and the .kiro configuration.
README

cat > "$OUT/Dockerfile" <<DOCKER
FROM python:3.12-slim
RUN useradd -m -u 1000 user
WORKDIR /app
COPY . /app
RUN pip install --no-cache-dir -e "skeleton/packages/trialforge-core[optuna]" -e . "fastapi>=0.110" "uvicorn>=0.29" "sqlalchemy>=2" \\
 && chmod +x /app/start.sh && chown -R user:user /app
ENV PYTHONPATH=/app/$DIR/backend \\
    $FE_ENV=/app/$DIR/frontend \\
    TRIALFORGE_DB=/tmp/trialforge.db \\
    PORT=7860
USER user
EXPOSE 7860
CMD ["/app/start.sh"]
DOCKER

cat > "$OUT/start.sh" <<START
#!/bin/sh
set -e
cd /app
python -m db.migrate --db "\$TRIALFORGE_DB"
python -m $MOD --host 0.0.0.0 --port "\${PORT:-7860}" &
PID=\$!
if [ "$SEED" = "1" ]; then
  for i in \$(seq 1 90); do
    python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:\${PORT:-7860}/api/health',timeout=2)" 2>/dev/null && break
    sleep 1
  done
  python scripts/seed-wattwise-meter.py "http://127.0.0.1:\${PORT:-7860}" || echo "seed failed (continuing without demo data)"
fi
wait \$PID
START
chmod +x "$OUT/start.sh"

if [ "$MODE" = "gradio" ]; then
  # Gradio-SDK Space: HF runs `python app.py` on port 7860. app.py just launches our FastAPI app (gradio is never imported).
  rm -f "$OUT/Dockerfile" "$OUT/start.sh"
  cat > "$OUT/README.md" <<README
---
title: $TITLE
emoji: $EMOJI
colorFrom: blue
colorTo: green
sdk: gradio
app_file: app.py
python_version: "3.12"
pinned: false
license: mit
---

# $TITLE

Hosted demo for the Kiroween 2026 Skeleton Crew entry. Runs in **synthetic mode**: no real Speed Dreams
simulator and no real household data. State resets whenever the Space restarts (free tier, no persistent disk).
README
  cat > "$OUT/requirements.txt" <<'REQ'
pydantic>=2.6,<3
SQLAlchemy>=2.0,<3
numpy>=1.26
scipy>=1.11
optuna>=3.5
fastapi>=0.110
uvicorn>=0.29
REQ
  cat > "$OUT/app.py" <<'APPPY'
"""Space entrypoint (Gradio SDK Space used as a plain Python host): migrate the DB, start the app, seed demo data."""
import os, subprocess, sys, time, urllib.request

# Free-tier Spaces run on ZeroGPU hardware, which refuses to start unless at
# least one @spaces.GPU function exists. This no-op satisfies that check; the
# real app is the FastAPI server started below on port 7860.
try:
    import spaces
    import gradio as gr
    import threading

    @spaces.GPU(duration=1)
    def _zerogpu_placeholder() -> str:
        return "ok"

    _demo = gr.Interface(fn=_zerogpu_placeholder, inputs=None, outputs="text")
    threading.Thread(
        target=lambda: _demo.launch(server_name="127.0.0.1", server_port=7861),
        daemon=True,
    ).start()
except Exception:
    pass

ROOT = os.path.dirname(os.path.abspath(__file__))
PORT = os.environ.get("PORT", "7860")
DB = "/tmp/trialforge.db"
env = dict(os.environ)
env["PYTHONPATH"] = os.pathsep.join([ROOT, ROOT + "/skeleton/packages/trialforge-core/src", ROOT + "/__DIR__/backend"])
env["__FE_ENV__"] = ROOT + "/__DIR__/frontend"
env["TRIALFORGE_DB"] = DB

subprocess.run([sys.executable, "-m", "db.migrate", "--db", DB], check=True, cwd=ROOT, env=env)
proc = subprocess.Popen([sys.executable, "-m", "__MOD__", "--host", "0.0.0.0", "--port", PORT], cwd=ROOT, env=env)

if __SEED__:
    for _ in range(90):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/health", timeout=2)
            break
        except Exception:
            time.sleep(1)
    subprocess.run([sys.executable, "scripts/seed-wattwise-meter.py", f"http://127.0.0.1:{PORT}"], cwd=ROOT, env=env)

sys.exit(proc.wait())
APPPY
  sed -i.bak "s#__DIR__#$DIR#g; s#__FE_ENV__#$FE_ENV#g; s#__MOD__#$MOD#g; s#__SEED__#$([ "$SEED" = 1 ] && echo True || echo False)#g" "$OUT/app.py"
  rm -f "$OUT/app.py.bak"
fi
echo "bundle ready: $OUT ($MODE)"; du -sh "$OUT"
