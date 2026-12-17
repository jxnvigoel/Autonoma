#!/bin/bash
# Runs the Python engine on its own, outside the app window, so builds keep going when the app is closed.
# The app (and `npm run dev`) find this engine through data/engine-background.pid and use it instead of
# starting their own. While it runs, macOS is kept from idle-sleeping (caffeinate, built into macOS);
# closing the lid on battery still sleeps the Mac and pauses the build until it wakes.
#
#   scripts/engine-background.sh start | stop | status
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PIDFILE="$ROOT/data/engine-background.pid"
LOG="$ROOT/data/logs/engine-background.log"
PORT="${ENGINE_PORT:-8765}"

alive() { [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; }

pick_python() {
  [ -n "${PYTHON_PATH:-}" ] && { echo "$PYTHON_PATH"; return; }
  for p in "$ROOT/.venv/bin/python3" "$ROOT/venv/bin/python3" "$ROOT/engine/venv/bin/python3" python3 \
           /usr/local/bin/python3 /opt/homebrew/bin/python3 \
           /Library/Frameworks/Python.framework/Versions/Current/bin/python3 /usr/bin/python3; do
    command -v "$p" >/dev/null 2>&1 || continue
    "$p" -c "import fastapi, uvicorn, requests, dotenv, pydantic, yaml" >/dev/null 2>&1 && { echo "$p"; return; }
  done
  return 1
}

case "${1:-status}" in
  start)
    if alive; then echo "Background engine already running (pid $(cat "$PIDFILE"))."; exit 0; fi
    if lsof -nP -tiTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
      echo "Port $PORT is already in use (the app's own engine?). Quit the app first, then run this again."; exit 1
    fi
    PY="$(pick_python)" || { echo "No Python with the engine packages found (pip install -r requirements.txt)."; exit 1; }
    mkdir -p "$(dirname "$LOG")"
    cd "$ROOT" || exit 1
    PYTHONUNBUFFERED=1 ENGINE_PORT="$PORT" nohup "$PY" "$ROOT/engine/main.py" >>"$LOG" 2>&1 </dev/null &
    PID=$!
    echo "$PID" >"$PIDFILE"
    command -v caffeinate >/dev/null 2>&1 && nohup caffeinate -i -w "$PID" >/dev/null 2>&1 </dev/null &
    for _ in $(seq 1 60); do
      curl -s -m 2 -o /dev/null "http://127.0.0.1:$PORT/auth/me" && { echo "Background engine running (pid $PID). Log: $LOG"; exit 0; }
      kill -0 "$PID" 2>/dev/null || { echo "The engine exited; see $LOG"; rm -f "$PIDFILE"; exit 1; }
      sleep 1
    done
    echo "Engine started (pid $PID) but is not answering yet; see $LOG"
    ;;
  stop)
    if alive; then
      PID="$(cat "$PIDFILE")"; kill "$PID"
      for _ in $(seq 1 10); do kill -0 "$PID" 2>/dev/null || break; sleep 1; done
      kill -0 "$PID" 2>/dev/null && kill -9 "$PID"
      # Commands the build started run in their own session; stop the ones still running in this project's
      # worktrees (a hung test would otherwise keep running after the engine is gone).
      for CHILD in $(pgrep -f "unittest|compileall|src.server" 2>/dev/null); do
        CWD="$(lsof -a -p "$CHILD" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p')"
        case "$CWD" in "$ROOT"/data/projects/*/.virtualoffice/wt/*) kill "$CHILD" 2>/dev/null ;; esac
      done
      echo "Background engine stopped (pid $PID)."
    else
      echo "No background engine is running."
    fi
    rm -f "$PIDFILE"
    ;;
  status)
    if alive; then echo "Background engine running (pid $(cat "$PIDFILE")). Log: $LOG"; else echo "No background engine is running."; fi
    ;;
  *) echo "usage: $0 start|stop|status"; exit 2 ;;
esac
