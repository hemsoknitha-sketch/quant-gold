"""Encrypted DB backup to a PRIVATE Hugging Face dataset repo.
Env (VPS .env only, never git/chat): HF_TOKEN, HF_BACKUP_REPO (user/repo),
BACKUP_PASSPHRASE. Snapshot via SQLite backup API -> openssl AES-256-CBC
PBKDF2 encryption -> HF commit API. Restore needs the passphrase."""
from __future__ import annotations
import base64, hashlib, json, os, sqlite3, subprocess, tempfile, time
import urllib.request
from datetime import datetime, timezone

def _env(name):
    v = os.environ.get(name, "").strip()
    if not v:
        raise RuntimeError(f"Missing {name} in .env")
    return v

def snapshot(db_path):
    fd, tmp = tempfile.mkstemp(suffix=".db"); os.close(fd)
    src = sqlite3.connect(db_path); dst = sqlite3.connect(tmp)
    src.backup(dst); dst.close(); src.close()
    return tmp

def encrypt(path, passphrase):
    out = path + ".enc"
    env = dict(os.environ, QG_BP=passphrase)
    subprocess.run(["openssl", "enc", "-aes-256-cbc", "-salt", "-pbkdf2",
                    "-iter", "200000", "-in", path, "-out", out,
                    "-pass", "env:QG_BP"], check=True, env=env,
                   capture_output=True, timeout=120)
    return out

def decrypt(enc_path, out_path, passphrase):
    env = dict(os.environ, QG_BP=passphrase)
    subprocess.run(["openssl", "enc", "-d", "-aes-256-cbc", "-pbkdf2",
                    "-iter", "200000", "-in", enc_path, "-out", out_path,
                    "-pass", "env:QG_BP"], check=True, env=env,
                   capture_output=True, timeout=120)
    return out_path

def hf_upload(repo, token, local_path, repo_path):
    with open(local_path, "rb") as fh:
        content = base64.b64encode(fh.read()).decode()
    lines = [
        json.dumps({"key": "header", "value": {"summary": f"quant-gold backup {repo_path}"}}),
        json.dumps({"key": "file", "value": {"path": repo_path, "encoding": "base64",
                                             "content": content}}),
    ]
    req = urllib.request.Request(
        f"https://huggingface.co/api/datasets/{repo}/commit/main",
        data=("\n".join(lines)).encode(),
        headers={"Authorization": f"Bearer {token}",
                 "Content-Type": "application/x-ndjson"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode())

def backup_now(db_path):
    token, repo, passphrase = _env("HF_TOKEN"), _env("HF_BACKUP_REPO"), _env("BACKUP_PASSPHRASE")
    snap = snapshot(db_path)
    try:
        enc = encrypt(snap, passphrase)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        repo_path = f"backups/quant_gold-{stamp}.db.enc"
        sha = hashlib.sha256(open(enc, "rb").read()).hexdigest()[:16]
        hf_upload(repo, token, enc, repo_path)
        size = os.path.getsize(enc)
        os.unlink(enc)
        return f"✅ Backup encrypted+uploaded: {repo}/{repo_path} ({size} bytes, sha256:{sha})"
    finally:
        if os.path.exists(snap):
            os.unlink(snap)
