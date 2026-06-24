"""Localhost web UI for Wisper Free: Onboarding, Dashboard and Settings.

Runs in a background thread inside the menu-bar app (same process, so it can read
the live engine, persist settings and toggle the Login Item). The menu items open
the browser at the right URL. Pure stdlib — no extra deps. Bound to 127.0.0.1
only, so it is never reachable off the machine.
"""
from __future__ import annotations

import html
import json
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# ../experiment (config, state, …) + this folder (history, settings, …) on sys.path.
_HERE = Path(__file__).resolve().parent
for _p in (str(_HERE.parent / "experiment"), str(_HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import downloader  # noqa: E402
import history  # noqa: E402
import loginitem  # noqa: E402
import permissions  # noqa: E402
import uninstall  # noqa: E402
from settings import get_settings, update_settings  # noqa: E402

try:
    from backend import BACKEND
except Exception:  # pragma: no cover
    BACKEND = "mlx"

try:
    from model_picker import MODELS, resolve_repo
except Exception:  # pragma: no cover
    MODELS = []

    def resolve_repo(name):
        return name

# Model pre-selected in onboarding (good speed/accuracy default for most Macs).
DEFAULT_ONBOARD_MODEL = "mlx-community/whisper-medium-mlx"

try:
    from state import load_state, save_state
except Exception:  # pragma: no cover
    def load_state():
        return {}

    def save_state(**_):
        pass


class _Ctx:
    engine = None  # injected by start()


# Friendly hold-to-talk key choices -> pynput key names.
HOTKEYS = [
    ("alt_r", "Right Option  ⌥"),
    ("alt_l", "Left Option  ⌥"),
    ("cmd_r", "Right Command  ⌘"),
    ("cmd_l", "Left Command  ⌘"),
    ("ctrl_r", "Right Control  ⌃"),
    ("ctrl_l", "Left Control  ⌃"),
    ("f5", "F5"),
    ("f6", "F6"),
    ("caps_lock", "Caps Lock  ⇪"),
]

# --------------------------------------------------------------------- styling
_CSS = """
:root{
  --bg:#0b0d12; --panel:#12161f; --panel2:#151a25; --line:#222a3a;
  --text:#eef1f6; --muted:#9aa3b8; --brand:#3b7bff; --brand2:#7aa2ff;
  --ok:#43d27f; --warn:#ffb454; --danger:#ff6b6b; color-scheme:dark;
}
*{box-sizing:border-box;margin:0;padding:0}
body{font:15px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,sans-serif;
  background:radial-gradient(1100px 600px at 50% -260px,#16213f 0%,var(--bg) 55%);
  color:var(--text);-webkit-font-smoothing:antialiased;min-height:100vh}
a{color:var(--brand2);text-decoration:none}
.wrap{max-width:880px;margin:0 auto;padding:26px}
header{position:sticky;top:0;z-index:5;background:rgba(15,18,26,.85);
  backdrop-filter:saturate(140%) blur(10px);border-bottom:1px solid var(--line);
  padding:14px 26px;display:flex;align-items:center;gap:14px}
header h1{font-size:17px;margin:0;font-weight:650;display:flex;gap:9px;align-items:center}
header .tabs{margin-left:auto;display:flex;gap:6px}
header .tabs a{color:var(--muted);padding:8px 15px;border-radius:9px;font-size:14px;
  font-weight:500;display:flex;align-items:center;gap:7px}
header .tabs a:hover{background:#1b2230;color:#fff}
header .tabs a.active{background:var(--brand);color:#fff}
h2{font-size:17px;font-weight:650;margin:0}
.muted{color:var(--muted)}
.section-title{display:flex;align-items:center;margin:0 0 14px;gap:10px}
/* stat cards */
.stat-row{display:flex;gap:14px;margin-bottom:22px;flex-wrap:wrap}
.stat{flex:1;min-width:150px;background:var(--panel);border:1px solid var(--line);
  border-radius:14px;padding:16px 18px}
.stat .n{font-size:27px;font-weight:750;letter-spacing:-.5px}
.stat .l{color:var(--muted);font-size:13px;margin-top:2px}
/* search */
.search{width:100%;background:var(--panel);border:1px solid var(--line);color:var(--text);
  border-radius:11px;padding:11px 14px;font-size:14px;margin-bottom:16px}
.search:focus{outline:none;border-color:var(--brand)}
/* history entries */
.entry{background:var(--panel);border:1px solid var(--line);border-radius:13px;
  padding:13px 16px;margin-bottom:11px;transition:.12s}
.entry:hover{border-color:#2c3650}
.entry .meta{display:flex;gap:10px;align-items:center;color:var(--muted);font-size:12px;margin-bottom:6px}
.badge{background:#1b2230;border-radius:6px;padding:2px 8px;font-size:11.5px}
.badge.ok{background:rgba(67,210,127,.15);color:var(--ok)}
.entry .text{white-space:pre-wrap;word-wrap:break-word}
.entry .copy{margin-left:auto;color:var(--text);cursor:pointer;font-size:14px;font-weight:600;
  background:#26304a;border:1px solid var(--line);border-radius:9px;padding:7px 18px;transition:.12s}
.entry .copy:hover{color:#fff;background:var(--brand);border-color:var(--brand)}
.empty{text-align:center;color:var(--muted);padding:70px 0}
.empty .big{font-size:42px;margin-bottom:10px}
/* settings */
.card{background:var(--panel);border:1px solid var(--line);border-radius:14px;
  padding:6px 22px;margin-bottom:18px}
.group-label{font-size:12px;text-transform:uppercase;letter-spacing:.08em;
  color:var(--muted);margin:22px 4px 8px}
.field{display:flex;align-items:center;gap:18px;padding:15px 0;border-bottom:1px solid #1b2230}
.field:last-child{border-bottom:none}
.field .lbl{flex:1}
.field .lbl b{font-weight:550}
.eye{display:inline-flex;align-items:center;justify-content:center;width:22px;height:22px;
  border-radius:7px;background:#1b2230;border:1px solid var(--line);font-size:12px;
  margin-left:5px;text-decoration:none;vertical-align:middle;transition:.12s}
.eye:hover{background:var(--brand);border-color:var(--brand)}
/* help / docs page */
.doc{max-width:760px}
.doc h2{font-size:24px;margin-bottom:6px}
.doc .lead{color:var(--muted);font-size:15px;margin-bottom:8px}
.doc h3{font-size:16px;font-weight:650;margin:0 0 4px}
.doc .step{display:flex;gap:14px;margin-bottom:6px}
.doc .step .num{flex:none;width:28px;height:28px;border-radius:50%;background:var(--brand);
  color:#fff;font-weight:700;font-size:14px;display:flex;align-items:center;justify-content:center}
.doc .step .body{flex:1}
.doc .step .body p{color:var(--muted);font-size:13.5px;margin-top:2px}
.doc code{background:#0e121b;border:1px solid #2b3346;border-radius:6px;padding:2px 7px;
  font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12.5px;color:#cfe0ff}
.doc ul{margin:6px 0 6px 2px;list-style:none}
.doc ul li{color:var(--muted);font-size:13.5px;padding:3px 0 3px 20px;position:relative}
.doc ul li:before{content:"•";color:var(--brand2);position:absolute;left:4px}
.doc .note{background:#101a30;border:1px solid #25324f;border-radius:11px;padding:13px 16px;
  font-size:13.5px;color:#c7d2ea;margin:4px 0}
.doc table{width:100%;border-collapse:collapse;margin:4px 0;font-size:13px}
.doc th,.doc td{text-align:left;padding:8px 10px;border-bottom:1px solid #1b2230}
.doc th{color:var(--muted);font-weight:600}
.doc td code{font-size:12px}
.back-link{display:inline-block;color:var(--muted);font-size:13.5px;margin-bottom:10px}
.field .lbl small{display:block;color:var(--muted);font-weight:400;font-size:12.5px;margin-top:2px}
input[type=text],input[type=number],select{background:#0e121b;border:1px solid #2b3346;
  color:var(--text);border-radius:9px;padding:9px 11px;min-width:240px;font-size:14px}
input:focus,select:focus{outline:none;border-color:var(--brand)}
/* toggle switch */
.switch{position:relative;width:46px;height:28px;flex:none}
.switch input{opacity:0;width:0;height:0}
.switch .sl{position:absolute;inset:0;background:#2b3346;border-radius:999px;
  transition:.2s;cursor:pointer}
.switch .sl:before{content:"";position:absolute;width:22px;height:22px;left:3px;top:3px;
  background:#fff;border-radius:50%;transition:.2s}
.switch input:checked + .sl{background:var(--brand)}
.switch input:checked + .sl:before{transform:translateX(18px)}
/* buttons */
.btn{background:var(--brand);color:#fff;border:0;border-radius:10px;padding:11px 22px;
  font-size:14px;font-weight:600;cursor:pointer;transition:.15s;display:inline-flex;
  align-items:center;gap:8px}
.btn:hover{filter:brightness(1.08)}
.btn.secondary{background:#1b2230;color:#cdd5e6}
.btn.ghost{background:transparent;border:1px solid var(--line);color:#cdd5e6}
.btn.danger{background:var(--danger);color:#fff}
.btn:disabled{opacity:.5;cursor:default}
/* permission badges */
.perm-badge{display:inline-flex;align-items:center;gap:7px;font-size:13px;font-weight:550;
  background:#1b2230;border:1px solid var(--line);border-radius:999px;padding:5px 12px}
.perm-badge .dot{width:9px;height:9px;border-radius:50%;background:var(--muted);flex:none}
.perm-badge.ok{color:var(--ok)} .perm-badge.ok .dot{background:var(--ok)}
.perm-badge.warn{color:var(--warn)} .perm-badge.warn .dot{background:var(--warn)}
.perm-badge.bad{color:var(--danger)} .perm-badge.bad .dot{background:var(--danger)}
/* range slider */
input[type=range]{-webkit-appearance:none;appearance:none;height:6px;border-radius:999px;
  background:#2b3346;min-width:200px;outline:none}
input[type=range]::-webkit-slider-thumb{-webkit-appearance:none;width:18px;height:18px;
  border-radius:50%;background:var(--brand);cursor:pointer;border:2px solid #0e121b}
.vol-val{min-width:42px;text-align:right;color:var(--muted);font-variant-numeric:tabular-nums}
/* danger zone */
.card.danger{border-color:rgba(255,107,107,.45)}
.card.danger .group-label{color:var(--danger)}
.check{display:flex;align-items:center;gap:9px;color:var(--muted);font-size:13px;
  padding:4px 0 14px;cursor:pointer}
.check input{width:16px;height:16px;accent-color:var(--danger)}
.actions{display:flex;gap:12px;align-items:center;padding:18px 0 6px}
.saved{color:var(--ok);font-size:14px}
.danger-link{color:var(--danger);font-size:13px}
/* onboarding */
.ob{max-width:540px;margin:0 auto;padding:46px 24px 60px}
.ob .logo{font-size:40px;text-align:center;margin-bottom:6px}
.steps-dots{display:flex;justify-content:center;gap:8px;margin:18px 0 30px}
.steps-dots i{width:30px;height:5px;border-radius:3px;background:#26304a;display:block;transition:.2s}
.steps-dots i.on{background:var(--brand)}
.ob-card{background:var(--panel);border:1px solid var(--line);border-radius:18px;
  padding:30px 28px;text-align:center;box-shadow:0 30px 80px rgba(0,0,0,.45)}
.ob-card .ic{font-size:34px;margin-bottom:14px}
.ob-card h2{font-size:22px;margin-bottom:10px}
.ob-card p{color:var(--muted);margin-bottom:8px}
.ob-nav{display:flex;justify-content:space-between;align-items:center;margin-top:24px}
.ob-status{font-size:13.5px;margin-top:14px;min-height:18px}
.ob-status.ok{color:var(--ok)} .ob-status.warn{color:var(--warn)}
.hk-display{font-size:20px;font-weight:650;background:#0e121b;border:1px solid #2b3346;
  border-radius:12px;padding:16px;margin:14px 0}
.hidden{display:none}
.pill{display:inline-block;border:1px solid var(--line);background:#10141d;color:var(--muted);
  border-radius:999px;padding:5px 12px;font-size:12.5px;margin-bottom:18px}
/* onboarding model cards */
.mcard{display:flex;gap:12px;align-items:flex-start;background:#0e121b;border:1px solid #2b3346;
  border-radius:12px;padding:13px 15px;margin-bottom:10px;cursor:pointer;text-align:left;transition:.12s}
.mcard:hover{border-color:#3a4666}
.mcard input{margin-top:3px;accent-color:var(--brand);width:16px;height:16px;flex:none}
.mcard:has(input:checked){border-color:var(--brand);background:#101a30}
.mcard .mtop{display:flex;gap:9px;align-items:center;margin-bottom:3px}
.mcard small{color:var(--muted)}
/* download progress */
.prog{height:10px;background:#0e121b;border:1px solid #2b3346;border-radius:999px;
  overflow:hidden;margin:18px 0 10px}
.prog-bar{height:100%;width:0;background:linear-gradient(90deg,var(--brand),var(--brand2));
  transition:width .4s}
.prog-bar.indet{width:40%;animation:indet 1.2s ease-in-out infinite}
@keyframes indet{0%{margin-left:-40%}100%{margin-left:100%}}
"""


def _page(title: str, active: str, body: str, nav: bool = True) -> str:
    tabs = ""
    if nav:
        def tab(name, label):
            cls = "active" if name == active else ""
            return f'<a class="{cls}" href="/{name}">{label}</a>'
        tabs = (f'<nav class="tabs">{tab("dashboard","📊 History")}'
                f'{tab("settings","⚙ Settings")}</nav>')
    head = (f'<header><h1>🎙️ Wisper Free</h1>{tabs}</header>'
            if nav else "")
    return f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)} · Wisper Free</title><style>{_CSS}</style></head>
<body>{head}{body}</body></html>"""


# ----------------------------------------------------------------- Dashboard
_DASH_JS = """
<script>
function flt(q){q=q.toLowerCase();document.querySelectorAll('.entry').forEach(e=>{
  e.style.display=e.dataset.t.includes(q)?'':'none';});}
function cp(btn){navigator.clipboard.writeText(btn.dataset.c);
  const o=btn.textContent;btn.textContent='Copied';setTimeout(()=>btn.textContent=o,1000);}
</script>
"""


def _dashboard_html() -> str:
    st = history.stats()
    entries = history.all_entries()
    stat_row = (
        '<div class="stat-row">'
        f'<div class="stat"><div class="n">{st["count"]}</div><div class="l">transcripts</div></div>'
        f'<div class="stat"><div class="n">{st["words"]:,}</div><div class="l">words dictated</div></div>'
        f'<div class="stat"><div class="n">{st["chars"]:,}</div><div class="l">characters</div></div>'
        "</div>"
    )
    if not entries:
        body = (stat_row + '<div class="empty"><div class="big">🎙️</div>'
                "<b>No transcripts yet</b><br>Hold your hotkey anywhere and start "
                "talking — your words will appear here.</div>")
        return _page("History", "dashboard", f'<div class="wrap">{body}</div>')

    rows = []
    for e in entries:
        text = str(e.get("text", ""))
        model = html.escape(str(e.get("model", "")).split("/")[-1])
        badge = ' <span class="badge ok">cleaned</span>' if e.get("cleaned") else ""
        dur = float(e.get("duration", 0) or 0)
        took = float(e.get("took", 0) or 0)
        timing = ""
        if dur > 0:
            timing += f'<span class="badge">🎙 {dur:.1f}s rec</span>'
        if took > 0:
            timing += f'<span class="badge">⚡ {took:.1f}s run</span>'
        rows.append(
            f'<div class="entry" data-t="{html.escape(text.lower())}">'
            '<div class="meta">'
            f'<span>{html.escape(str(e.get("when","")))}</span>'
            f'<span class="badge">{model}</span>{badge}{timing}'
            f'<button class="copy" data-c="{html.escape(text)}" onclick="cp(this)">Copy</button>'
            f'</div><div class="text">{html.escape(text)}</div></div>'
        )
    top = ('<div class="section-title"><h2>History</h2>'
           '<a class="danger-link" style="margin-left:auto" href="/clear-history" '
           'onclick="return confirm(\'Delete all transcript history?\')">Clear all</a></div>')
    search = ('<input class="search" placeholder="Search transcripts…" '
              'oninput="flt(this.value)">')
    body = stat_row + top + search + "".join(rows) + _DASH_JS
    return _page("History", "dashboard", f'<div class="wrap">{body}</div>')


# ------------------------------------------------------------------ Settings
CUSTOM_MODEL_OPT = "__custom__"


def _model_select(current: str) -> str:
    repos = {m["repo"] for m in MODELS}
    is_custom = bool(current) and current not in repos
    opts = []
    for m in MODELS:
        sel = " selected" if m["repo"] == current else ""
        opts.append(f'<option value="{html.escape(m["repo"])}"{sel}>'
                    f'{html.escape(m["label"])} — {html.escape(m["size"])} · '
                    f'{html.escape(m["note"])}</option>')
    opts.append(f'<option value="{CUSTOM_MODEL_OPT}"'
                f'{" selected" if is_custom else ""}>'
                '✏️  Custom Hugging Face repo…</option>')
    select = (f'<select name="model" id="model-select" onchange="onModelChange()">'
              f'{"".join(opts)}</select>')
    custom_val = html.escape(current) if is_custom else ""
    backend_fmt = "MLX-format" if BACKEND == "mlx" else "CTranslate2 (faster-whisper)"
    custom = (
        f'<input type="text" name="model_custom" id="model-custom" value="{custom_val}" '
        f'placeholder="owner/repo · e.g. mlx-community/whisper-large-v3-turbo" '
        f'style="{"" if is_custom else "display:none"}">'
        f'<small class="muted" id="model-custom-note" '
        f'style="display:{"block" if is_custom else "none"};font-size:12px;margin-top:2px">'
        f'Any {backend_fmt} Whisper repo on Hugging Face. It downloads on save. '
        f'<a href="/help/models">Learn how to find one →</a></small>'
    )
    return (f'<div style="display:flex;flex-direction:column;align-items:flex-end;gap:6px">'
            f'{select}{custom}</div>')


def _help_models_html() -> str:
    """Standalone page explaining how to find & use a custom Hugging Face model."""
    if BACKEND == "mlx":
        fmt = "MLX"
        org = "mlx-community"
        search_url = "https://huggingface.co/models?library=mlx&search=whisper"
        org_url = "https://huggingface.co/mlx-community?search_models=whisper"
        fmt_note = ("On Apple Silicon, Wisper Free runs Whisper through Apple’s "
                    "<b>MLX</b> framework, so the repo must be in <b>MLX format</b>. "
                    "The easiest source is the <code>mlx-community</code> org, which "
                    "publishes ready-to-use MLX Whisper conversions.")
        example = "mlx-community/whisper-large-v3-turbo"
        good = ["mlx-community/whisper-large-v3-turbo",
                "mlx-community/whisper-large-v3-mlx",
                "mlx-community/whisper-medium.en-mlx"]
    else:
        fmt = "CTranslate2"
        org = "Systran"
        search_url = "https://huggingface.co/models?search=faster-whisper"
        org_url = "https://huggingface.co/Systran?search_models=faster-whisper"
        fmt_note = ("On this platform, Wisper Free runs Whisper through "
                    "<b>faster-whisper</b>, so the repo must be in <b>CTranslate2 "
                    "format</b>. The <code>Systran</code> org and many "
                    "<code>faster-whisper</code> conversions work out of the box.")
        example = "deepdml/faster-whisper-large-v3-turbo-ct2"
        good = ["Systran/faster-whisper-large-v3",
                "deepdml/faster-whisper-large-v3-turbo-ct2",
                "Systran/faster-whisper-medium.en"]

    good_rows = "".join(f"<li><code>{html.escape(g)}</code></li>" for g in good)

    body = f"""
<div class="wrap doc">
<a class="back-link" href="/settings">← Back to Settings</a>
<div class="section-title"><h2>Using a custom Hugging Face model</h2></div>
<p class="lead">Wisper Free ships with a curated list of Whisper models, but you can
point it at <b>any compatible model on Hugging Face</b> — for a different size,
a language-specialised fine-tune, or the very latest release.</p>

<div class="note">{fmt_note}</div>

<div class="group-label">Find a model</div>
<div class="card">
  <div class="field"><div class="step"><span class="num">1</span><div class="body">
    <h3>Open Hugging Face</h3>
    <p>Browse the {fmt}-compatible Whisper models here:</p>
    <p><a href="{search_url}" target="_blank" rel="noopener">{search_url}</a><br>
       <span class="muted">Or browse the <a href="{org_url}" target="_blank" rel="noopener">{org} org</a> directly.</span></p>
  </div></div></div>
  <div class="field"><div class="step"><span class="num">2</span><div class="body">
    <h3>Pick a Whisper model</h3>
    <p>It must be a <b>Whisper</b> model in <b>{fmt} format</b>. Bigger models
    (<code>large-v3</code>) are more accurate but slower and larger to download;
    <code>*-turbo</code> variants are a great speed/accuracy balance;
    <code>.en</code> variants are English-only and a bit faster.</p>
  </div></div></div>
  <div class="field"><div class="step"><span class="num">3</span><div class="body">
    <h3>Copy the repo id</h3>
    <p>The repo id is the <code>owner/name</code> shown at the top of the model
    page (there’s a copy button next to it). For example:
    <code>{html.escape(example)}</code>.</p>
  </div></div></div>
</div>

<div class="group-label">Use it in Wisper Free</div>
<div class="card">
  <div class="field"><div class="step"><span class="num">4</span><div class="body">
    <h3>Paste &amp; save</h3>
    <p>In <a href="/settings">Settings → Model</a>, choose
    <b>“✏️ Custom Hugging Face repo…”</b>, paste the <code>owner/name</code> id
    into the box, and click <b>Save changes</b>. The model downloads once
    (this can take a few minutes for large models) and then loads automatically.</p>
  </div></div></div>
</div>

<div class="group-label">Examples that work</div>
<div class="card" style="padding:14px 22px">
  <ul>{good_rows}</ul>
</div>

<div class="group-label">Good to know</div>
<div class="card" style="padding:14px 22px">
  <ul>
    <li>Only <b>Whisper</b> models in <b>{fmt} format</b> are supported — other
      architectures (e.g. raw OpenAI <code>.pt</code> checkpoints) won’t load.</li>
    <li>The download happens once and is cached; switching back to a model you’ve
      used before is instant.</li>
    <li>If a repo id is wrong or incompatible, Wisper Free keeps your previous
      model and shows an error — your setup won’t break.</li>
    <li>Most Whisper repos are public. <b>Gated</b> or private repos need a Hugging
      Face token — set <code>HF_TOKEN</code> or run <code>hf auth login</code>.</li>
  </ul>
</div>

<div class="actions">
  <a class="btn" href="/settings">← Back to Settings</a>
  <a class="btn ghost" href="{search_url}" target="_blank" rel="noopener">Browse models on Hugging Face ↗</a>
</div>
</div>
"""
    return _page("Custom models", "settings", body)


def _hotkey_select(current: str) -> str:
    opts = []
    known = {k for k, _ in HOTKEYS}
    if current not in known:
        opts.append(f'<option value="{html.escape(current)}" selected>'
                    f'{html.escape(current)}</option>')
    for key, label in HOTKEYS:
        sel = " selected" if key == current else ""
        opts.append(f'<option value="{key}"{sel}>{html.escape(label)}</option>')
    return f'<select name="hotkey">{"".join(opts)}</select>'


def _switch(name: str, on: bool) -> str:
    return (f'<label class="switch"><input type="checkbox" name="{name}" value="true"'
            f'{" checked" if on else ""}><span class="sl"></span></label>')


def _settings_html(saved: bool = False) -> str:
    s = get_settings()
    saved_msg = '<span class="saved">✓ Saved</span>' if saved else ""
    li = loginitem.status()
    if li["available"]:
        login_field = _switch("__login", li["enabled"])
        login_note = "Start Wisper Free automatically when you log in"
    else:
        login_field = '<span class="muted" style="font-size:13px">Build the app first</span>'
        login_note = "Available once you run as Wisper Free.app (not in dev mode)"

    body = f"""
<div class="wrap">
<div class="section-title"><h2>Settings</h2><span style="margin-left:auto">{saved_msg}</span></div>
<form method="post" action="/settings">
  <div class="group-label">Transcription</div>
  <div class="card">
    <div class="field"><div class="lbl"><b>Model <a class="eye" href="/help/models" title="How to find &amp; use Hugging Face models">👁</a></b><small>Whisper model used to transcribe your speech</small></div>{_model_select(s['model'])}</div>
    <div class="field"><div class="lbl"><b>Language</b><small>ISO code like “en”; leave blank to auto-detect</small></div><input type="text" name="language" value="{html.escape(str(s['language']))}" placeholder="en"></div>
    <div class="field"><div class="lbl"><b>Partial interval</b><small>Seconds between live partial transcriptions</small></div><input type="number" step="0.1" min="0.3" name="partial_interval" value="{s['partial_interval']}"></div>
  </div>

  <div class="group-label">Input &amp; Output</div>
  <div class="card">
    <div class="field"><div class="lbl"><b>Hotkey</b><small>Hold this key to record</small></div>{_hotkey_select(s['hotkey'])}</div>
    <div class="field"><div class="lbl"><b>Auto-paste</b><small>Paste into the focused app (Cmd+V) when you finish</small></div>{_switch('inject_text', s['inject_text'])}</div>
    <div class="field"><div class="lbl"><b>Sounds</b><small>Play a cue on record start/stop</small></div>{_switch('play_sounds', s['play_sounds'])}</div>
    <div class="field"><div class="lbl"><b>Pause music</b><small>Pause Music/Spotify while recording, resume when you stop</small></div>{_switch('pause_media', s['pause_media'])}</div>
    <div class="field"><div class="lbl"><b>Sound volume</b><small>Loudness of the start/stop cues</small></div>
      <input type="range" name="sound_volume" min="0" max="1" step="0.05" value="{float(s['sound_volume'])}"
        oninput="document.getElementById('vol-val').textContent=Math.round(this.value*100)+'%'">
      <span class="vol-val" id="vol-val">{round(float(s['sound_volume'])*100)}%</span>
      <button class="btn ghost" type="button" onclick="previewSound()">▶ Test</button>
    </div>
  </div>

  <div class="group-label">Cleanup &amp; Startup</div>
  <div class="card">
    <div class="field"><div class="lbl"><b>LLM cleanup</b><small>Tidy punctuation &amp; remove filler with a local Ollama model</small></div>{_switch('cleanup', s['cleanup'])}</div>
    <div class="field"><div class="lbl"><b>Cleanup model</b><small>Ollama model name (e.g. gemma3:4b)</small></div><input type="text" name="ollama_model" value="{html.escape(str(s['ollama_model']))}"></div>
    <div class="field"><div class="lbl"><b>Open at login</b><small>{login_note}</small></div>{login_field}</div>
  </div>

  <div class="actions"><button class="btn" type="submit">Save changes</button>
    <a class="btn ghost" href="/onboarding">Re-run setup</a></div>
</form>
<p class="muted" style="font-size:13px">Model &amp; hotkey changes take a moment to apply while things reload.</p>

<div class="group-label">Permissions</div>
<div class="card">
  <div class="field"><div class="lbl"><b>Microphone</b><small>Required to hear what you say</small></div>
    <span class="perm-badge" id="perm-mic"><span class="dot"></span>Checking…</span>
    <button class="btn ghost" type="button" onclick="openPerm('mic')">Open Settings</button></div>
  <div class="field"><div class="lbl"><b>Accessibility</b><small>Required for the global hotkey &amp; auto-paste</small></div>
    <span class="perm-badge" id="perm-ax"><span class="dot"></span>Checking…</span>
    <button class="btn ghost" type="button" onclick="openPerm('accessibility')">Open Settings</button></div>
  <div class="actions">
    <button class="btn secondary" type="button" onclick="refreshPerms(true)">↻ Refresh permissions</button>
    <span class="muted" id="perm-refreshed" style="font-size:13px"></span>
  </div>
</div>
{_PERMS_JS}

<div class="group-label">Danger zone</div>
<div class="card danger">
  <div class="field"><div class="lbl">
    <b>Remove Wisper Free from this Mac</b>
    <small>Quits the app and deletes it along with its Login Item, auto-start
    entry, settings and transcript history. This can't be undone.</small>
  </div>
  <button class="btn danger" type="button" id="uninstall-btn" onclick="doUninstall()">Uninstall…</button>
  </div>
  <label class="check"><input type="checkbox" id="rm-models">
    Also delete downloaded Whisper models (frees several GB)</label>
  <div class="ob-status" id="uninstall-status"></div>
</div>
{_UNINSTALL_JS}
</div>
"""
    return _page("Settings", "settings", body)


_PERMS_JS = """
<script>
function permBadge(id,cls,label){
  const el=document.getElementById(id);if(!el)return;
  el.className='perm-badge '+cls;
  el.innerHTML='<span class="dot"></span>'+label;
}
async function refreshPerms(manual){
  try{
    const j=await(await fetch('/api/permissions')).json();
    if(j.mic==='granted')permBadge('perm-mic','ok','Granted');
    else if(j.mic==='denied')permBadge('perm-mic','bad','Denied');
    else if(j.mic==='unknown')permBadge('perm-mic','warn','Unknown');
    else permBadge('perm-mic','warn','Not granted');
    if(j.accessibility===true)permBadge('perm-ax','ok','Granted');
    else permBadge('perm-ax','bad','Not granted');
    if(manual){const t=document.getElementById('perm-refreshed');
      t.textContent='Last checked '+new Date().toLocaleTimeString();}
  }catch(e){
    permBadge('perm-mic','warn','Error');permBadge('perm-ax','warn','Error');
  }
}
async function openPerm(which){
  await fetch('/api/permissions/'+which,{method:'POST',
    headers:{'Content-Type':'application/json'},body:JSON.stringify({open:true})}).catch(()=>{});
  setTimeout(()=>refreshPerms(true),900);
}
async function previewSound(){
  const v=document.querySelector('input[name=sound_volume]').value;
  await fetch('/api/play-sound',{method:'POST',
    headers:{'Content-Type':'application/json'},body:JSON.stringify({volume:Number(v)})}).catch(()=>{});
}
function onModelChange(){
  const sel=document.getElementById('model-select');
  const inp=document.getElementById('model-custom');
  const note=document.getElementById('model-custom-note');
  if(!sel||!inp)return;
  const custom=sel.value==='__custom__';
  inp.style.display=custom?'':'none';
  if(note)note.style.display=custom?'block':'none';
  if(custom)inp.focus();
}
document.addEventListener('DOMContentLoaded',()=>{refreshPerms(false);
  setInterval(()=>refreshPerms(false),4000);});
</script>
"""


_UNINSTALL_JS = """
<script>
async function doUninstall(){
  const models=document.getElementById('rm-models').checked;
  const msg='This will quit Wisper Free and permanently remove it from your Mac'
    +(models?', including the downloaded Whisper models':'')
    +'.\\n\\nContinue?';
  if(!confirm(msg))return;
  const btn=document.getElementById('uninstall-btn');
  const st=document.getElementById('uninstall-status');
  btn.disabled=true;btn.textContent='Removing…';st.className='ob-status';
  st.textContent='Removing Wisper Free…';
  try{
    const r=await fetch('/api/uninstall',{method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({models})});
    const j=await r.json();
    st.className='ob-status ok';
    st.textContent='✓ Wisper Free has been removed. The app will now quit — you can close this tab.';
  }catch(e){
    // The app may be killed mid-response; that still means it worked.
    st.className='ob-status ok';
    st.textContent='✓ Wisper Free is being removed. You can close this tab.';
  }
}
</script>
"""


# ---------------------------------------------------------------- Onboarding
_OB_JS = """
<script>
let step=0;const steps=document.querySelectorAll('.ob-step');
const dots=document.querySelectorAll('.steps-dots i');
function show(n){step=n;steps.forEach((s,i)=>s.classList.toggle('hidden',i!==n));
  dots.forEach((d,i)=>d.classList.toggle('on',i<=n));
  if(n===steps.length-1)startDownloadPolling();}
function next(){if(step<steps.length-1)show(step+1);}
function back(){if(step>0)show(step-1);}
// --- model choice + download ---
function chooseModel(){
  const sel=document.querySelector('input[name=ob-model]:checked');
  if(sel){fetch('/api/download',{method:'POST',
    headers:{'Content-Type':'application/json'},
    body:JSON.stringify({repo:sel.value})}).catch(()=>{});}
  next();
}
function fmt(b){if(!b)return '0 MB';const mb=b/1048576;
  return mb>=1024?(mb/1024).toFixed(1)+' GB':Math.round(mb)+' MB';}
let dlTimer=null;
async function pollDownload(){
  try{
    const j=await(await fetch('/api/download')).json();
    const bar=document.getElementById('dl-bar');
    const st=document.getElementById('dl-status');
    if(j.status==='done'){
      if(dlTimer){clearInterval(dlTimer);dlTimer=null;}
      document.getElementById('dl-view').classList.add('hidden');
      document.getElementById('done-view').classList.remove('hidden');
      // If Accessibility isn't active yet, the hotkey won't fire until the app
      // is relaunched — tell the user so dictation doesn't seem broken.
      try{const p=await(await fetch('/api/permissions')).json();
        const note=document.getElementById('ax-note');
        if(note&&p.accessibility!==true){note.className='ob-status warn';
          note.textContent='One more thing: quit Wisper Free (🎙️ menu → Quit) and reopen it once so the Accessibility permission for the hotkey takes effect.';}
      }catch(e){}
      return;
    }
    if(j.status==='error'){
      st.className='ob-status warn';
      st.textContent='Download failed: '+(j.error||'unknown')+' — check your connection and reopen setup.';
      return;
    }
    if(j.percent>=0){bar.classList.remove('indet');bar.style.width=j.percent+'%';
      st.textContent=j.percent+'% · '+fmt(j.downloaded)+' of '+fmt(j.total);}
    else{bar.classList.add('indet');st.textContent='Downloading… '+fmt(j.downloaded);}
  }catch(e){}
}
function startDownloadPolling(){
  if(dlTimer)return;pollDownload();dlTimer=setInterval(pollDownload,800);
}
// --- permissions ---
function setBadge(id,btnId,ok,denied,deniedMsg){
  const el=document.getElementById(id),btn=document.getElementById(btnId);
  if(ok){el.className='ob-status ok';el.textContent='✓ Granted — you\\'re all set';
    if(btn){btn.textContent='✓ Enabled';btn.disabled=true;}}
  else if(denied){el.className='ob-status warn';
    el.textContent=deniedMsg||'Denied — toggle it on in System Settings, then come back here';
    if(btn){btn.disabled=false;}}
  else{el.className='ob-status';el.textContent='Not granted yet';if(btn)btn.disabled=false;}
}
async function refreshPerms(){
  try{const j=await(await fetch('/api/permissions')).json();
    setBadge('mic-status','mic-btn',j.mic==='granted',j.mic==='denied',
      'Denied — click “Allow microphone” again to reset it and show the prompt');
    setBadge('ax-status','ax-btn',j.accessibility===true,false);}catch(e){}
}
async function grantMic(){const st=document.getElementById('mic-status');
  st.className='ob-status';st.textContent='Requesting…';
  try{const j=await(await fetch('/api/permissions/mic',{method:'POST'})).json();
    if(j&&j.needs_restart){st.className='ob-status warn';
      st.textContent='Microphone was previously blocked. I’ve reset it — now quit Wisper Free (🎙️ menu → Quit) and reopen it, then click “Allow microphone” again.';
      return;}
  }catch(e){}
  setTimeout(refreshPerms,900);}
async function grantAx(){document.getElementById('ax-status').textContent='Opening System Settings…';
  await fetch('/api/permissions/accessibility',{method:'POST'});setTimeout(refreshPerms,900);}
setInterval(refreshPerms,2500);
async function refreshLogin(){
  const r=await fetch('/api/login-item');const j=await r.json();
  const btn=document.getElementById('li-btn');const st=document.getElementById('li-status');
  if(!j.available){btn.disabled=true;btn.textContent='Available after building the app';
    st.className='ob-status warn';st.textContent='You\\'re running in dev mode — this turns on automatically once installed as Wisper Free.app.';return;}
  if(j.enabled){btn.textContent='✓ Enabled';btn.disabled=true;
    st.className='ob-status ok';st.textContent='Wisper Free will start when you log in.';}
  else{btn.disabled=false;btn.textContent='Add to Login Items';st.className='ob-status';st.textContent='';}
}
async function enableLogin(){
  const st=document.getElementById('li-status');st.textContent='Adding…';
  const r=await fetch('/api/login-item',{method:'POST'});const j=await r.json();
  refreshLogin();
}
// live hotkey capture
const HK={'AltRight':'alt_r','AltLeft':'alt_l','MetaRight':'cmd_r','MetaLeft':'cmd_l',
 'ControlRight':'ctrl_r','ControlLeft':'ctrl_l','ShiftRight':'shift_r','ShiftLeft':'shift_l',
 'CapsLock':'caps_lock','Space':'space','F1':'f1','F2':'f2','F3':'f3','F4':'f4','F5':'f5',
 'F6':'f6','F7':'f7','F8':'f8','F9':'f9','F10':'f10','F11':'f11','F12':'f12'};
const NICE={'alt_r':'Right Option ⌥','alt_l':'Left Option ⌥','cmd_r':'Right Command ⌘',
 'cmd_l':'Left Command ⌘','ctrl_r':'Right Control ⌃','ctrl_l':'Left Control ⌃',
 'shift_r':'Right Shift ⇧','shift_l':'Left Shift ⇧','caps_lock':'Caps Lock ⇪','space':'Space'};
function nice(n){return NICE[n]||n;}
let capturing=false;
function startCapture(){capturing=true;
  document.getElementById('hk-disp').textContent='Press a key…';}
window.addEventListener('keydown',e=>{
  if(!capturing)return;e.preventDefault();
  let name=HK[e.code];
  if(!name && e.key.length===1)name=e.key.toLowerCase();
  if(!name)return;
  capturing=false;document.getElementById('hk').value=name;
  document.getElementById('hk-disp').textContent=nice(name);
  document.getElementById('hk-sel').value=name;
});
document.addEventListener('DOMContentLoaded',()=>{show(0);refreshPerms();refreshLogin();
  const sel=document.getElementById('hk-sel');
  sel.addEventListener('change',()=>{document.getElementById('hk').value=sel.value;
    document.getElementById('hk-disp').textContent=nice(sel.value);});
});
</script>
"""


def _model_cards(current: str) -> str:
    cards = []
    for m in MODELS:
        checked = " checked" if m["repo"] == current else ""
        cards.append(
            '<label class="mcard">'
            f'<input type="radio" name="ob-model" value="{html.escape(m["repo"])}"{checked}>'
            '<div><div class="mtop">'
            f'<b>{html.escape(m["label"])}</b>'
            f'<span class="badge">{html.escape(m["size"])}</span></div>'
            f'<small>{html.escape(m["note"])}</small></div></label>'
        )
    return "".join(cards)


def _onboarding_html() -> str:
    s = get_settings()
    cur = s["hotkey"]
    hk_options = "".join(
        f'<option value="{k}"{" selected" if k==cur else ""}>{html.escape(l)}</option>'
        for k, l in HOTKEYS
    )
    nice_cur = dict(HOTKEYS).get(cur, cur)

    # Default to medium on a first run; respect a prior explicit choice otherwise.
    saved = load_state()
    cur_model = resolve_repo(saved["model"]) if "model" in saved else DEFAULT_ONBOARD_MODEL

    body = f"""
<div class="ob">
  <div class="logo">🎙️</div>
  <div class="steps-dots"><i></i><i></i><i></i><i></i><i></i><i></i><i></i></div>

  <form method="post" action="/onboarding">
  <!-- Step 1: model -->
  <div class="ob-step">
    <div class="ob-card">
      <span class="pill">Step 1 of 7</span>
      <div class="ic">🧠</div>
      <h2>Choose your transcription model</h2>
      <p>Bigger models are more accurate but larger to download and a touch slower.
      You can change this any time in Settings.</p>
      <div style="margin:18px 0 4px">{_model_cards(cur_model)}</div>
      <div class="ob-nav"><span></span>
        <button type="button" class="btn" onclick="chooseModel()">Download &amp; continue →</button></div>
    </div>
  </div>

  <!-- Step 2: menu bar -->
  <div class="ob-step hidden">
    <div class="ob-card">
      <span class="pill">Step 2 of 7</span>
      <div class="ic">🧭</div>
      <h2>Wisper Free lives in your menu bar</h2>
      <p>Look at the top-right of your screen for the <b>🎙️ icon</b>.
      Click it any time to open this dashboard, switch models, or change settings.</p>
      <p class="muted">The icon shows what's happening: 🎙️ idle · 🔴 recording · ✍️ transcribing.</p>
      <div class="ob-nav"><button type="button" class="btn ghost" onclick="back()">← Back</button>
        <button type="button" class="btn" onclick="next()">Got it →</button></div>
    </div>
  </div>

  <!-- Step 3: microphone -->
  <div class="ob-step hidden">
    <div class="ob-card">
      <span class="pill">Step 3 of 7</span>
      <div class="ic">🎤</div>
      <h2>Allow microphone access</h2>
      <p>Wisper Free needs your microphone to hear what you say. Audio is processed
      entirely on-device — it never leaves your Mac.</p>
      <button type="button" class="btn" id="mic-btn" onclick="grantMic()">Allow microphone</button>
      <div class="ob-status" id="mic-status">Not granted yet</div>
      <div class="ob-nav"><button type="button" class="btn ghost" onclick="back()">← Back</button>
        <button type="button" class="btn" onclick="next()">Continue →</button></div>
    </div>
  </div>

  <!-- Step 4: accessibility -->
  <div class="ob-step hidden">
    <div class="ob-card">
      <span class="pill">Step 4 of 7</span>
      <div class="ic">🔑</div>
      <h2>Enable Accessibility</h2>
      <p>This lets Wisper Free use the global hotkey and paste text into any app.
      We'll open the right Settings pane — flip <b>Wisper Free</b> on, then return here.</p>
      <button type="button" class="btn" id="ax-btn" onclick="grantAx()">Enable accessibility</button>
      <div class="ob-status" id="ax-status">Not granted yet</div>
      <p class="muted" style="margin-top:12px;font-size:12.5px">After enabling, you may need
      to quit &amp; reopen Wisper Free for it to take effect.</p>
      <div class="ob-nav"><button type="button" class="btn ghost" onclick="back()">← Back</button>
        <button type="button" class="btn" onclick="next()">Continue →</button></div>
    </div>
  </div>

  <!-- Step 5: hotkey -->
  <div class="ob-step hidden">
    <div class="ob-card">
      <span class="pill">Step 5 of 7</span>
      <div class="ic">⌨️</div>
      <h2>Choose your hold-to-talk key</h2>
      <p>Hold this key, speak, release. Pick something you won't press by accident —
      Right Option is a great default.</p>
      <div class="hk-display" id="hk-disp">{html.escape(nice_cur)}</div>
      <input type="hidden" name="hotkey" id="hk" value="{html.escape(cur)}">
      <button type="button" class="btn secondary" onclick="startCapture()">Press a key to set it</button>
      <p class="muted" style="margin-top:14px">…or choose from the list:</p>
      <select id="hk-sel" style="margin-top:6px">{hk_options}</select>
      <div class="ob-nav"><button type="button" class="btn ghost" onclick="back()">← Back</button>
        <button type="button" class="btn" onclick="next()">Continue →</button></div>
    </div>
  </div>

  <!-- Step 6: login item -->
  <div class="ob-step hidden">
    <div class="ob-card">
      <span class="pill">Step 6 of 7</span>
      <div class="ic">🚀</div>
      <h2>Start Wisper Free at login</h2>
      <p>Have Wisper Free launch automatically when you log in, so it's always
      ready in the menu bar. You can change this any time in Settings.</p>
      <button type="button" class="btn" id="li-btn" onclick="enableLogin()">Add to Login Items</button>
      <div class="ob-status" id="li-status"></div>
      <div class="ob-nav"><button type="button" class="btn ghost" onclick="back()">← Back</button>
        <button type="button" class="btn" onclick="next()">Continue →</button></div>
    </div>
  </div>

  <!-- Step 7: download progress -> success (final) -->
  <div class="ob-step hidden">
    <div class="ob-card">
      <span class="pill">Step 7 of 7</span>
      <!-- shown while the model is still downloading -->
      <div id="dl-view">
        <div class="ic">⬇️</div>
        <h2>Setting up your model</h2>
        <p>Downloading the Whisper model you chose. This only happens once.</p>
        <div class="prog"><div class="prog-bar" id="dl-bar"></div></div>
        <div class="ob-status" id="dl-status">Starting…</div>
        <p class="muted" style="margin-top:10px;font-size:12.5px">Please keep this
        window open until it finishes.</p>
      </div>
      <!-- shown once the download is complete -->
      <div id="done-view" class="hidden">
        <div class="ic">🎉</div>
        <h2>You're all set!</h2>
        <p>Wisper Free is ready. Hold your hotkey anywhere and start talking — your
        words appear in the focused app.</p>
        <p class="muted" id="ax-note" style="margin-top:6px;font-size:12.5px"></p>
        <div class="ob-nav" style="margin-top:18px;justify-content:center">
          <button type="submit" class="btn">Start using Wisper Free ✓</button></div>
      </div>
    </div>
  </div>
  </form>
</div>
{_OB_JS}
"""
    return _page("Welcome", "onboarding", body, nav=False)


# -------------------------------------------------------------------- server
class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, body, code=200, ctype="text/html"):
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", f"{ctype}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _json(self, obj, code=200):
        self._send(json.dumps(obj), code=code, ctype="application/json")

    def _redirect(self, location):
        self.send_response(303)
        self.send_header("Location", location)
        self.end_headers()

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        if path in ("/", "/dashboard"):
            self._send(_dashboard_html())
        elif path == "/settings":
            self._send(_settings_html(saved=qs.get("saved", ["0"])[0] == "1"))
        elif path == "/onboarding":
            self._send(_onboarding_html())
        elif path == "/help/models":
            self._send(_help_models_html())
        elif path == "/api/login-item":
            self._json(loginitem.status())
        elif path == "/api/permissions":
            self._json(permissions.status())
        elif path == "/api/download":
            self._json(downloader.status())
        elif path == "/clear-history":
            history.clear()
            self._redirect("/dashboard")
        elif path == "/api/history":
            self._json(history.all_entries())
        else:
            self._send(_page("Not found", "dashboard",
                             '<div class="wrap"><div class="empty">Not found</div></div>'),
                       code=404)

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length).decode("utf-8") if length else ""
        form = urllib.parse.parse_qs(raw)

        if path == "/api/login-item":
            ok = loginitem.enable()
            self._json({"ok": ok, **loginitem.status()})
            return

        if path == "/api/download":
            try:
                body = json.loads(raw) if raw else {}
            except ValueError:
                body = {}
            repo = resolve_repo(str(body.get("repo", "")).strip())
            if repo:
                # Persist the choice so the engine picks it up on start (first
                # run) or on apply_settings (re-run from Settings); both read
                # the model from saved settings, so don't poke the engine here.
                update_settings(model=repo)
                downloader.start(repo)
            self._json(downloader.status())
            return

        if path == "/api/uninstall":
            try:
                opts = json.loads(raw) if raw else {}
            except ValueError:
                opts = {}
            result = uninstall.perform(include_models=bool(opts.get("models")))
            self._json(result)
            return

        if path == "/api/permissions/mic":
            # {"open": true} (from the Settings "Open Settings" button) just
            # deep-links to the pane; otherwise trigger the request prompt.
            try:
                opts = json.loads(raw) if raw else {}
            except ValueError:
                opts = {}
            resp = dict(permissions.status())
            if opts.get("open"):
                permissions.open_mic_settings()
            elif permissions.mic_status() == "denied":
                # Two macOS facts make a denied mic un-fixable in place:
                #  1. the consent dialog is never re-presented once denied, and
                #  2. AVFoundation caches that "denied" for the life of THIS
                #     process — so even after we clear the record, this running
                #     instance keeps reporting denied.
                # So clear the bundle's TCC record and tell the UI the app must
                # be quit & reopened; the fresh process starts "undetermined" and
                # can prompt again. (Un-bundled dev: just open Settings.)
                if permissions.is_bundled() and permissions.reset_mic():
                    resp["needs_restart"] = True
                else:
                    permissions.open_mic_settings()
            elif permissions.mic_status() != "granted":
                permissions.request_mic()
                # If it flipped to denied, the prompt won't reappear — surface the
                # quit & reopen path (reset on the next click).
                if permissions.mic_status() == "denied":
                    resp["mic"] = "denied"
            self._json(resp)
            return

        if path == "/api/permissions/accessibility":
            try:
                opts = json.loads(raw) if raw else {}
            except ValueError:
                opts = {}
            if opts.get("open"):
                permissions.open_accessibility_settings()
            elif not permissions.accessibility_status():
                permissions.prompt_accessibility()
                permissions.open_accessibility_settings()
            self._json(permissions.status())
            return

        if path == "/api/play-sound":
            try:
                opts = json.loads(raw) if raw else {}
            except ValueError:
                opts = {}
            vol = opts.get("volume")
            try:
                import sounds

                sounds.play("start.mp3", volume=None if vol is None else float(vol))
            except Exception:
                pass
            self._json({"ok": True})
            return

        if path == "/onboarding":
            hotkey = form.get("hotkey", ["alt_r"])[0]
            update_settings(hotkey=hotkey)
            save_state(onboarded=True)
            # First run defers engine startup to here (so it loads the model the
            # user just picked); a re-run from Settings just applies changes.
            if _Ctx.engine is not None:
                try:
                    if not getattr(_Ctx.engine, "started", False):
                        _Ctx.engine.start()
                    else:
                        _Ctx.engine.apply_settings()
                except Exception:
                    pass
            self._redirect("/dashboard")
            return

        if path == "/settings":
            # "Custom Hugging Face repo…" picks the free-text repo entered
            # alongside the dropdown; fall back to the saved model if blank.
            model_val = form.get("model", [get_settings()["model"]])[0]
            if model_val == CUSTOM_MODEL_OPT:
                model_val = (form.get("model_custom", [""])[0].strip()
                             or get_settings()["model"])
            payload = {
                "model": model_val,
                "ollama_model": form.get("ollama_model", [""])[0],
                "hotkey": form.get("hotkey", ["alt_r"])[0],
                "language": form.get("language", [""])[0],
                "partial_interval": form.get("partial_interval", ["1.2"])[0],
                "sound_volume": form.get("sound_volume", [get_settings()["sound_volume"]])[0],
                "cleanup": "cleanup" in form,
                "inject_text": "inject_text" in form,
                "play_sounds": "play_sounds" in form,
                "pause_media": "pause_media" in form,
            }
            update_settings(**payload)
            # Login item toggle (separate from persisted settings).
            if loginitem.is_available():
                if "__login" in form:
                    loginitem.enable()
                else:
                    loginitem.disable()
            self._apply_engine()
            self._redirect("/settings?saved=1")
            return

        self._send("", code=404)

    @staticmethod
    def _apply_engine():
        if _Ctx.engine is not None:
            try:
                _Ctx.engine.apply_settings()
            except Exception:
                pass


def start(engine=None) -> str:
    _Ctx.engine = engine
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{port}"
