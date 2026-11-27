# ===== CoreBase AI link: paste as a NEW cell after the setup cell of the Kaggle notebook =====
# Restarts llama-server with a bigger context and an API key, opens a Cloudflare quick tunnel,
# and registers the tunnel with CoreBase (or prints the URL + key to paste into
# CoreBase → Site Settings → AI Assistant). Then keeps the session alive.
# Optional Kaggle secret (Add-ons → Secrets): COREBASE_AI_SECRET = the same value as AI_REGISTER_SECRET on Render.
import os, re, secrets, subprocess, time, json, requests
from pathlib import Path

COREBASE_URL = "https://corebase-u1qn.onrender.com"
MODEL_ALIAS = "personal-qwen"
work = Path("/kaggle/temp/personal-qwen-huihui")
# reuse what the setup cell left behind (prebuilt release or source build)
server_bin = Path(globals().get("server") or next(p for p in work.rglob("llama-server") if p.is_file()))
gguf = Path(globals().get("model") or next(work.joinpath("weights").rglob("*.gguf")))
env = globals().get("environment") or os.environ.copy()
api_key_file = work / "api_key"
api_key = api_key_file.read_text().strip() if api_key_file.exists() else secrets.token_urlsafe(24)
api_key_file.write_text(api_key)

# 1) (re)start llama-server: 16k context (tool results need room), quantised KV cache, API key
if "llama_process" in globals() and llama_process.poll() is None:
    llama_process.terminate(); llama_process.wait(30)
subprocess.run(["pkill", "-f", "llama-server"], check=False); time.sleep(3)
for ctx in (16384, 12288, 8192):
    log = open(work / "server.log", "w")
    llama_process = subprocess.Popen([str(server_bin), "-m", str(gguf), "--alias", MODEL_ALIAS, "--host", "127.0.0.1", "--port", "8080",
                                      "-ngl", "99", "--split-mode", "layer", "--tensor-split", "1,1", "-c", str(ctx), "-np", "1",
                                      "--jinja", "-fa", "on", "--cache-type-k", "q8_0", "--cache-type-v", "q8_0", "--api-key", api_key],
                                     stdout=log, stderr=subprocess.STDOUT, env=env)
    for _ in range(240):
        if llama_process.poll() is not None:
            break
        try:
            if requests.get("http://127.0.0.1:8080/health", timeout=2).ok:
                break
        except requests.RequestException:
            pass
        time.sleep(2)
    if llama_process.poll() is None:
        print(f"llama-server ready with {ctx}-token context"); break
    print(f"context {ctx} did not fit, trying smaller…")
else:
    raise RuntimeError((work / "server.log").read_text()[-4000:])

# 2) Cloudflare quick tunnel (free, no account). The URL changes every session.
cf = work / "cloudflared"
if not cf.exists():
    r = requests.get("https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64", timeout=120)
    cf.write_bytes(r.content); cf.chmod(0o755)
if "tunnel_process" in globals() and tunnel_process.poll() is None:
    tunnel_process.terminate()
tlog = work / "tunnel.log"
tunnel_process = subprocess.Popen([str(cf), "tunnel", "--no-autoupdate", "--url", "http://127.0.0.1:8080"],
                                  stdout=open(tlog, "w"), stderr=subprocess.STDOUT)
public_url = None
for _ in range(60):
    m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", tlog.read_text())
    if m:
        public_url = m.group(0); break
    time.sleep(1)
assert public_url, tlog.read_text()[-2000:]
for _ in range(30):  # wait until the tunnel answers
    try:
        if requests.get(public_url + "/v1/models", headers={"Authorization": f"Bearer {api_key}"}, timeout=10).ok:
            break
    except requests.RequestException:
        pass
    time.sleep(2)

# 3) Register with CoreBase
secret = None
try:
    from kaggle_secrets import UserSecretsClient
    secret = UserSecretsClient().get_secret("COREBASE_AI_SECRET")
except Exception:
    pass
if secret:
    r = requests.post(COREBASE_URL + "/api/ai/register", headers={"X-CoreBase-AI-Secret": secret},
                      json={"url": public_url, "key": api_key, "model": MODEL_ALIAS, "contextTokens": ctx}, timeout=90)
    print("Registered with CoreBase:", r.status_code, r.text[:200])
else:
    print("Paste these into CoreBase → Site Settings → AI Assistant, then Save and Test connection:")
    print("  Model URL :", public_url)
    print("  Model name:", MODEL_ALIAS)
    print("  API key   :", api_key)

# 4) Keep the session busy so it isn't stopped as idle. Interrupt this cell (■) to stop.
print("Serving. Leave this tab open; stop the session when you're done to save GPU quota.")
while llama_process.poll() is None and tunnel_process.poll() is None:
    time.sleep(60)
    print(time.strftime("%H:%M"), "alive", end=" | ", flush=True)
print("\nStopped:", (work / "server.log").read_text()[-1500:])
