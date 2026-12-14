"""DB(Docker) + Flask + Vite를 한 번에 띄운다. 설정: config.toml, Ctrl+C로 함께 종료."""
import argparse
import os
import shutil
import subprocess
import sys
import time
import tomllib
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def wait_http(url, seconds=60):
    for _ in range(seconds):
        try:
            urllib.request.urlopen(url, timeout=2)
            return True
        except Exception:
            time.sleep(1)
    return False


def stop(proc):
    if proc.poll() is not None:
        return
    if os.name == "nt":  # npm은 cmd → node 자식을 만들므로 트리째 종료
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
    else:
        proc.terminate()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default=ROOT / "config.toml", type=Path)
    cfg = tomllib.loads(parser.parse_args().config.read_text(encoding="utf-8"))
    db, be, fe = cfg["db"], cfg["backend"], cfg["frontend"]

    if db["enabled"]:
        print("[run] DB 시작 (docker compose up -d --wait)")
        subprocess.run(["docker", "compose", "up", "-d", "--wait"], cwd=ROOT, check=True)

    venv = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    python = be.get("python") or str(venv)
    api = f"http://{be['host']}:{be['port']}"
    procs = [
        subprocess.Popen([python, "-m", "flask", "--app", "backend.app:create_app", "run",
                          "--host", be["host"], "--port", str(be["port"]), "--no-reload"], cwd=ROOT),
        subprocess.Popen([shutil.which("npm") or "npm", "run", "dev", "--", "--host", fe["host"],
                          "--port", str(fe["port"]), "--strictPort"],
                         cwd=ROOT / "frontend", env={**os.environ, "API_TARGET": api}),
    ]
    try:
        ok = wait_http(f"{api}/api/goals") and wait_http(f"http://{fe['host']}:{fe['port']}")
        print(f"[run] {'준비됨' if ok else '일부 서버가 응답하지 않음'}: 화면 http://{fe['host']}:{fe['port']}  API {api}")
        print("[run] Ctrl+C로 종료")
        while all(p.poll() is None for p in procs):
            time.sleep(1)
        print("[run] 서버 하나가 종료되어 나머지도 닫습니다.")
    except KeyboardInterrupt:
        pass
    finally:
        for p in procs:
            stop(p)
        if db["enabled"] and db["stop_on_exit"]:
            subprocess.run(["docker", "compose", "stop"], cwd=ROOT)
        print("[run] 종료")


if __name__ == "__main__":
    sys.exit(main())
