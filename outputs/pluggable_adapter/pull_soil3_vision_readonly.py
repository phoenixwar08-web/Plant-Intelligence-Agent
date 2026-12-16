"""
Strictly read-only pull of real soil3 vision.v1 JSON records from remote host.
Configure connection via environment variables:
  VISION_SSH_HOST, VISION_SSH_PORT, VISION_SSH_USER, VISION_SSH_PASS.
Does not write, modify, or restart anything on the remote host.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import paramiko

HOST = os.environ.get("VISION_SSH_HOST", "")
PORT = int(os.environ.get("VISION_SSH_PORT", "22"))
USER = os.environ.get("VISION_SSH_USER", "root")
PASS = os.environ.get("VISION_SSH_PASS", "")

OUT_DIR = Path(__file__).resolve().parent / "real_data"
OUT_FILE = OUT_DIR / "soil3_vision_v1.json"

REMOTE_PY = r"""
import glob, json, os
base = "/root/water/data/soil3/vision/records"
files = sorted(glob.glob(os.path.join(base, "*", "*.json")))
records = []
for fp in files:
    try:
        with open(fp, "r", encoding="utf-8") as f:
            records.append(json.load(f))
    except Exception:
        pass
records.sort(key=lambda r: r.get("captured_at") or r.get("analyzed_at") or "")
print(json.dumps(records, ensure_ascii=False))
"""


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(HOST, port=PORT, username=USER, password=PASS, timeout=15)
    try:
        stdin, stdout, stderr = client.exec_command("python3 -", timeout=60)
        stdin.write(REMOTE_PY)
        stdin.channel.shutdown_write()
        raw = stdout.read().decode("utf-8", errors="replace").strip()
        err = stderr.read().decode("utf-8", errors="replace").strip()
        if err:
            print("REMOTE STDERR:", err[:500])
        records = json.loads(raw) if raw else []
        OUT_FILE.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
        days = sorted({(r.get("captured_at") or "")[:10] for r in records if r.get("captured_at")})
        print(f"Pulled {len(records)} vision.v1 records across {len(days)} days.")
        if days:
            print(f"Date range: {days[0]} .. {days[-1]}")
        print(f"Saved to: {OUT_FILE}")
    finally:
        client.close()


if __name__ == "__main__":
    main()
