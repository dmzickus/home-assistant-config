#!/usr/bin/env python3
"""Nightly export of this Home Assistant config to GitHub (dmzickus/home-assistant-config).

Runs inside the HA core container (shell_command), standard library + PyYAML only, so it needs no
add-ons and no git. It snapshots a whitelist of config files, scrubs secrets and location, and
commits the snapshot through the GitHub API, skipping the commit if nothing changed.

Token: a fine-grained PAT (Contents: read/write on this one repo), stored in secrets.yaml as
`github_export_token`. Dry run: python3 export.py --dry-run /tmp/out
"""
import base64, glob, json, os, re, sys, urllib.request, urllib.error
from datetime import datetime, timezone

CONFIG = os.environ.get("HA_CONFIG", "/config")
REPO = "dmzickus/home-assistant-config"
BRANCH = "main"

# what gets published (path in /config -> path in repo)
YAML_FILES = ["configuration.yaml", "automations.yaml", "scripts.yaml", "scenes.yaml",
              "mqtt.yaml", "templates.yaml", "customize.yaml", "groups.yaml"]
YAML_GLOBS = ["packages/**/*.yaml", "blueprints/**/*.yaml", "themes/**/*.yaml", "custom_templates/**/*.jinja"]
# roommates' personal dashboards stay out (their rooms, their call)
SKIP_DASHBOARDS = {"cole_s_room", "gabe_s_room"}
STORAGE = {  # .storage file -> repo path (UI-managed config, JSON)
    "lovelace_dashboards": "dashboards/_index.json",
    "lovelace_resources": "dashboards/_resources.json",
    "input_boolean": "helpers/input_boolean.json", "input_button": "helpers/input_button.json",
    "input_datetime": "helpers/input_datetime.json", "input_number": "helpers/input_number.json",
    "input_select": "helpers/input_select.json", "input_text": "helpers/input_text.json",
    "counter": "helpers/counter.json", "timer": "helpers/timer.json", "schedule": "helpers/schedule.json",
}

# ---------------------------------------------------------------- scrubbing
# exact key names only (fullmatch), so e.g. border-radius or a room_token variable are left alone
SECRET_KEYS = re.compile(r"(?:access_|refresh_|api_|auth_)?token|webhook_id|password|passwd|api_?key|"
                         r"(?:client_)?secret|access_key|latitude|longitude|elevation", re.I)
YAML_KV = re.compile(r"^(\s*-?\s*)(['\"]?)([A-Za-z0-9_]+)\2(\s*:\s*)(.+?)\s*$")
URL_CREDS = re.compile(r"(https?://)[^/\s:@'\"]+:[^/\s@'\"]+@")
URL_TOKEN = re.compile(r"([?&](?:token|access_token|api_key|key|auth)=)[^&\s'\"]+", re.I)


def scrub_text(text):
    out = []
    for line in text.splitlines():
        m = YAML_KV.match(line)
        if m and SECRET_KEYS.fullmatch(m.group(3)) and not m.group(5).startswith(("!secret", "{{", "!input")) \
                and m.group(5) not in ("|", ">", "|-", ">-"):
            line = f"{m.group(1)}{m.group(2)}{m.group(3)}{m.group(2)}{m.group(4)}REDACTED"
        line = URL_CREDS.sub(r"\1REDACTED@", line)
        line = URL_TOKEN.sub(r"\1REDACTED", line)
        out.append(line)
    return "\n".join(out) + "\n"


def scrub_json(obj):
    if isinstance(obj, dict):
        return {k: ("REDACTED" if SECRET_KEYS.fullmatch(k) and isinstance(v, (str, int, float)) and v != ""
                    else scrub_json(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [scrub_json(v) for v in obj]
    if isinstance(obj, str):
        return URL_TOKEN.sub(r"\1REDACTED", URL_CREDS.sub(r"\1REDACTED@", obj))
    return obj


# ---------------------------------------------------------------- snapshot
def snapshot():
    files = {}
    for f in YAML_FILES:
        p = os.path.join(CONFIG, f)
        if os.path.isfile(p):
            files[f] = scrub_text(open(p, encoding="utf-8", errors="replace").read())
    for g in YAML_GLOBS:
        for p in glob.glob(os.path.join(CONFIG, g), recursive=True):
            rel = os.path.relpath(p, CONFIG)
            if rel.startswith("blueprints/") and "/homeassistant/" in rel:
                continue  # stock blueprints that ship with HA
            files[rel] = scrub_text(open(p, encoding="utf-8", errors="replace").read())
    st = os.path.join(CONFIG, ".storage")
    for name, rel in STORAGE.items():
        p = os.path.join(st, name)
        if os.path.isfile(p):
            files[rel] = json.dumps(scrub_json(json.load(open(p)).get("data", {})), indent=2, ensure_ascii=False) + "\n"
    for p in sorted(glob.glob(os.path.join(st, "lovelace*"))):
        name = os.path.basename(p)
        if name in ("lovelace_dashboards", "lovelace_resources"):
            continue
        slug = name.split(".", 1)[1] if "." in name else "default"
        if slug in SKIP_DASHBOARDS:
            continue
        cfg = json.load(open(p)).get("data", {}).get("config", {})
        files[f"dashboards/{slug}.json"] = json.dumps(scrub_json(cfg), indent=2, ensure_ascii=False) + "\n"
    files["README.md"] = README
    return files


README = """# home-assistant-config

The live [Home Assistant](https://www.home-assistant.io/) configuration for my apartment, exported
nightly by [`github_export/export.py`](github_export/export.py), which runs inside HA itself.
Secrets, webhook IDs and the home location are stripped on export.

- `automations.yaml`, `scripts.yaml`, `scenes.yaml`: everything built in the UI, including:
  - presence-aware room lighting
  - a smart button and a rotary-knob light control (the knob runs custom ESP32 firmware)
  - holiday automations
  - a light-effects engine (`script.fx_*`) that snapshots bulbs, runs rainbow, spooky or holiday
    patterns per room, and restores everything afterwards
- `dashboards/`: Lovelace dashboards (JSON from `.storage`)
- `helpers/`: input_select / input_boolean / etc. helpers
- `packages/`, `mqtt.yaml`, `templates.yaml`: YAML-defined MQTT devices and template sensors

Devices: Zigbee via ZHA, hand-written Arduino/ESP firmware over MQTT
([embedded-projects](https://github.com/dmzickus/embedded-projects)), and Alexa for voice.
The rest of the homelab: [homelab](https://github.com/dmzickus/homelab).
"""
# the exporter publishes itself too
SELF = os.path.abspath(__file__)


# ---------------------------------------------------------------- GitHub API
def token():
    for line in open(os.path.join(CONFIG, "secrets.yaml"), encoding="utf-8"):
        m = re.match(r"\s*github_export_token\s*:\s*['\"]?([^'\"\s#]+)", line)
        if m:
            return m.group(1)
    sys.exit("github_export_token missing from secrets.yaml")


def api(method, path, body=None, tok=None):
    req = urllib.request.Request(f"https://api.github.com/repos/{REPO}{path}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json",
                                          "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "ha-github-export"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code in (404, 409) and method == "GET":
            return None
        raise SystemExit(f"GitHub {method} {path}: {e.code} {e.read()[:300]!r}")


def push(files, tok):
    ref = api("GET", f"/git/ref/heads/{BRANCH}", tok=tok)
    if ref is None:  # empty repo: seed it so the git data API works
        api("PUT", "/contents/README.md", {"message": "Initialize", "branch": BRANCH,
                                          "content": base64.b64encode(README.encode()).decode()}, tok)
        ref = api("GET", f"/git/ref/heads/{BRANCH}", tok=tok)
    parent = ref["object"]["sha"]
    base_tree = api("GET", f"/git/commits/{parent}", tok=tok)["tree"]["sha"]
    tree = [{"path": p, "mode": "100644", "type": "blob", "content": c} for p, c in sorted(files.items())]
    new_tree = api("POST", "/git/trees", {"tree": tree}, tok)["sha"]  # full snapshot: deletions included
    if new_tree == base_tree:
        print("no changes")
        return
    msg = "Nightly export " + datetime.now(timezone.utc).strftime("%Y-%m-%d")
    commit = api("POST", "/git/commits", {"message": msg, "tree": new_tree, "parents": [parent]}, tok)["sha"]
    api("PATCH", f"/git/refs/heads/{BRANCH}", {"sha": commit}, tok)
    print(f"pushed {commit[:7]} ({len(files)} files)")


if __name__ == "__main__":
    files = snapshot()
    files["github_export/export.py"] = open(SELF, encoding="utf-8").read()
    if len(sys.argv) > 2 and sys.argv[1] == "--dry-run":
        for rel, c in files.items():
            os.makedirs(os.path.dirname(os.path.join(sys.argv[2], rel)) or sys.argv[2], exist_ok=True)
            open(os.path.join(sys.argv[2], rel), "w", encoding="utf-8").write(c)
        print(f"wrote {len(files)} files to {sys.argv[2]}")
    else:
        push(files, token())
