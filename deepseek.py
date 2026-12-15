#!/usr/bin/env python3
import base64, contextlib, shlex, datetime, glob, random, html, json, queue, shutil, mimetypes, math, os, platform, re, signal, subprocess, sys, threading, time
import urllib.parse
import requests
from prompt_toolkit.application import Application, get_app
from prompt_toolkit.buffer import Buffer
from prompt_toolkit.filters import Condition
from prompt_toolkit.history import FileHistory
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.keys import Keys
from prompt_toolkit.layout import ConditionalContainer, HSplit, Layout, VSplit, Window
from prompt_toolkit.layout.controls import BufferControl, FormattedTextControl, UIContent, UIControl
from prompt_toolkit.layout.dimension import D
from prompt_toolkit.layout.processors import Processor, Transformation
from prompt_toolkit.output import ColorDepth
from prompt_toolkit.mouse_events import MouseButton, MouseEventType
from prompt_toolkit.styles import Style
from prompt_toolkit.utils import get_cwidth

VERSION = "0.1.0"
HOME = os.path.expanduser("~/.config/deepseek")
CONF = f"{HOME}/config.json"
INSTRUCTIONS = os.path.expanduser("~/.md's/DeepSeek.md")
BLUE, LBLUE, GREEN, RED, AMBER, PURPLE = "#4d6bfe", "#a9b8ff", "#4caf50", "#ff6b80", "#f0a030", "#af87ff"
DIM, HINT = "fg:#8a8a8a", "fg:#666666 italic"
MODES = [("⏵⏵ ", "bypass permissions on", f"fg:{RED}"), ("⏸ ", "plan mode on", f"fg:{LBLUE}")]
CMDS = [("/model", "Switch DeepSeek model"), ("/mcp", "MCP servers · add <name> <cmd|url> · remove <name> · import"),
        ("/plugin", "Plugins · install <git-url|path> · remove <name> · import"), ("/clear", "Delete this chat for good and start fresh"), ("/rename", "Rename this chat · /rename <name>"),
        ("/compact", "Summarize the conversation to free context"),
        ("/new", "Start a new chat (the current one is saved for /resume)"),
        ("/resume", "Resume a previous chat with its cost and tokens"),
        ("/commit", "Commit current changes with a message written from the diff · /commit <hint>"), ("/cost", "Show token usage"), ("/usage", "Lifetime tokens, cost and how much ran in peak hours"),
        ("/pet", "Toggle the whale · /pet <holiday|season> to preview, /pet today"), ("/cua", "Computer use (desktop control) · /cua on|off"),
        ("/help", "Show commands and shortcuts"), ("/exit", "Quit")]
VERB = {"ExitPlanMode": ("presented", "plan"), "Agent": ("launched", "agent"), "WebSearch": ("ran", "web search"), "WebFetch": ("fetched", "page"), "Bash": ("ran", "shell command"), "BashOutput": ("checked", "background job"), "KillShell": ("stopped", "background job"), "Read": ("read", "file"), "Write": ("wrote", "file"), "Edit": ("edited", "file"), "Computer": ("used", "computer")}
CUA_ACTIONS = {
    "get_desktop_state": "full-display screenshot; desktop coordinates are in these pixels",
    "get_screen_size": "display size in points + scale (prefer get_desktop_state screenshot pixels for coordinates)",
    "list_windows": "top-level windows: pid, window_id, title, bounds",
    "list_apps": "running and installed apps with pid/launch_path",
    "get_window_state": "args pid, window_id — AT-SPI tree with element_index/element_token + screenshot",
    "launch_app": "args name or launch_path or urls",
    "click": "args pid + element_token (preferred) or window_id + x + y; optional button, delivery_mode",
    "double_click": "same targets as click",
    "right_click": "same targets as click",
    "type_text": "args pid + text; optional element_token, delivery_mode, scope",
    "press_key": "args pid + key; optional modifiers",
    "hotkey": "args pid + keys list e.g. ['ctrl','c']",
    "scroll": "args pid, direction up/down/left/right; optional amount, by",
    "drag": "args from_x, from_y, to_x, to_y; optional pid, window_id, button",
    "move_cursor": "args x, y or target; scope desktop moves the real pointer",
    "zoom": "args window_id, x1, y1, x2, y2, pid — cropped screenshot",
    "set_value": "args pid, value, element_token or snapshot_id + element_index + window_id",
    "clipboard_read": "args include_text",
    "clipboard_write": "args text or image_path or file_path",
}
SHOWN = lambda n: f"{n.split('__')[1]} - {n.split('__', 2)[2]} (MCP)" if n.startswith("mcp__") and n.count("__") >= 2 else n
PRUNE_MARKER = "\n\n[... tool result middle pruned ...]\n\n"
COMPACT_INSTRUCTION = """You are performing a CONTEXT CHECKPOINT COMPACTION. Create a handoff summary for another LLM that will resume the task.

Include:
- Current progress and key decisions made
- Important context, constraints, or user preferences
- What remains to be done (clear next steps)
- Any critical data, examples, or references needed to continue

Be concise, structured, and focused on helping the next LLM seamlessly continue the work.

- Output only the checkpoint text: do not call any tool.
- If the conversation contains an earlier <compacted-summary> block, preserve facts that are still true and merge newer information into this summary instead of copying it forward.
"""
CHECKPOINT = ("This is an automatically generated checkpoint condensing an earlier span of the conversation to free up context. "
              "Treat the captured context as established background and build on it without restating it. "
              "Continue the task directly from the messages that follow, without acknowledging this checkpoint.")
EFFORT = [("Low", "low"), ("Medium", ""), ("High", "high"), ("Ultra", "ultra")]
EFFORT_ICON = "◔◑◕●"
UA = "Mozilla/5.0 (X11; Linux x86_64; rv:130.0) Gecko/20100101 Firefox/130.0"


def strip(h, blocks=False):
    if blocks:
        h = re.sub(r"(?i)<(br|/p|/div|/li|/h\d|/tr)[^>]*>", "\n", h)
    t = html.unescape(re.sub(r"<[^>]+>", "", h))
    return re.sub(r"\n\s*\n+", "\n\n", re.sub(r"[ \t]+", " ", t)).strip()


ANSI = re.compile(r"\x1b\[[0-9;?]*[a-zA-Z]|\r")


def save_conf(c):
    os.makedirs(HOME, exist_ok=True)
    with open(os.open(CONF, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump({k: v for k, v in c.items() if k != "key"}, f, indent=1)


ALIASES = os.path.join(HOME, "aliases.sh")
SUDO = False


SESSIONS = os.path.join(HOME, "sessions")
SAVED = ("ctx", "img_n", "out_total", "turns", "tot_tokens", "prompt_total", "cache_total", "cost", "last_cost", "agent")


ACTS = [(r"\b(pytest|unittest|test|jest|vitest|cargo test|go test|--selftest|check)\b", "Testing"),
        (r"\b(pip|npm|pnpm|yarn|apt|pacman|emerge|dnf|brew|cargo) (install|add|-S)\b|\bpip install", "Installing"),
        (r"\bgit (commit|add|push)\b", "Committing"), (r"\bgit\b", "Gitting"),
        (r"\b(make|cmake|cargo build|gcc|g\+\+|clang|tsc|npm run build|ninja)\b", "Building"),
        (r"\b(python3?|node|bash|sh|\./)\S*", "Running"), (r"\b(grep|rg|find|ls|cat|head|tail|tree|wc)\b", "Exploring")]
TOOL_ACT = {"Write": "Coding", "Edit": "Coding", "Read": "Reading", "WebSearch": "Searching", "WebFetch": "Browsing",
            "Agent": "Delegating", "ExitPlanMode": "Planning", "Skill": "Learning", "Computer": "Controlling"}


def action(name, args=""):
    if name == "Bash":
        return next((v for p, v in ACTS if re.search(p, str(args))), "Running")
    return TOOL_ACT.get(name) or ("Reversing" if "rea" in name.lower() else "Working")


def num(n):
    return f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.1f}k"


def ask_sudo():
    global SUDO
    if input("Give DeepSeek sudo for this session? [y/N] ").strip().lower() not in ("y", "yes"):
        return
    SUDO = subprocess.run(["sudo", "-v"]).returncode == 0
    print("sudo granted" if SUDO else "sudo failed, continuing without it")

    def keep():
        while True:
            time.sleep(60)
            subprocess.run(["sudo", "-n", "-v"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if SUDO:
        threading.Thread(target=keep, daemon=True).start()


def export_key(key):
    env = os.path.join(HOME, "key.env")
    os.makedirs(HOME, exist_ok=True)
    with open(os.open(env, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        f.write(f"export DEEPSEEK_API_KEY={shlex.quote(key)}\n")
    line = f'[ -f "{env}" ] && . "{env}"\n'
    for rc in ("~/.bashrc", "~/.zshrc"):
        rc = os.path.expanduser(rc)
        if os.path.exists(rc) and line not in open(rc).read():
            open(rc, "a").write(line)
    os.environ["DEEPSEEK_API_KEY"] = key


def read_instructions():
    try:
        t = open(INSTRUCTIONS, encoding="utf-8").read().strip()
    except OSError:
        return ""
    t = re.sub(r"\A---\n.*?\n---\n", "", t, flags=re.S).strip()
    return t


def load_conf():
    c = json.load(open(CONF)) if os.path.exists(CONF) else {}
    env = os.path.join(HOME, "key.env")
    if not os.environ.get("DEEPSEEK_API_KEY") and os.path.exists(env):
        got = shlex.split(open(env).read().partition("=")[2])
        if got:
            os.environ["DEEPSEEK_API_KEY"] = got[0]
    if c.get("key") and not os.environ.get("DEEPSEEK_API_KEY"):
        export_key(c["key"])
    if not os.environ.get("DEEPSEEK_API_KEY"):
        from getpass import getpass
        print("DeepSeek setup · get a key at https://platform.deepseek.com/api_keys")
        export_key(getpass("API key (hidden): ").strip() or sys.exit("no key given"))
    c = {"base": "https://api.deepseek.com", "model": "deepseek-flash", **c, "key": os.environ["DEEPSEEK_API_KEY"]}
    save_conf(c)
    if c.get("effort") == "max":
        c["effort"] = "ultra"
    if "api.deepseek.com" in c.get("base", "") and c.get("model") in ("deepseek-chat", "deepseek-reasoner", "deepseek-v4-flash"):
        c["model"] = "deepseek-flash"
    return c


def mtok(m):
    c = m.get("content")
    n = sum(len(p.get("text", "")) + 3000 * (p.get("type") == "image_url") for p in c) if isinstance(c, list) else len(str(c or ""))
    return (n + len(json.dumps(m.get("tool_calls") or "")) + 16) // 4


IMG_SIG = [(b"\x89PNG", "image/png"), (b"\xff\xd8\xff", "image/jpeg"), (b"GIF8", "image/gif"), (b"RIFF", "image/webp"), (b"BM", "image/bmp")]


def agent_cap(msgs):
    u = next((m["content"] for m in reversed(msgs) if m.get("role") == "user"), "")
    u = u if isinstance(u, str) else " ".join(c.get("text", "") for c in u)
    asked = [int(n) for n in re.findall(r"\b(\d+)\s*(?:sub-?\s*)?agents?\b", u.lower())]
    return min(10, max([5] + asked))


EVENTS = {"scientists": ("Field study", ["scientists are studying the whale", "notes: 'it thinks in tokens'", "sample size: 1 whale"]),
          "seagull": ("A visitor", ["a seagull is using the whale as a chair", "it pays no rent", "the whale allows it"]),
          "bottle": ("Message in a bottle", ["'pls lower the prices' — a user", "'off-peak is half price. be patient.' — the whale",
                                             "'who keeps asking it to refactor everything'", "'it remembers 1M tokens. it remembers you.'"]),
          "song": ("Whale song", ["~ la la 1,048,576 tokens ~", "~ cache hit, cache hit ~", "~ off-peak, off-peak ~"]),
          "duck": ("A rubber duck", ["it is here to debug the whale", "the whale explains its code to it", "the duck understood"]),
          "fisher": ("Fishing boat overhead", ["the whale is not on the menu", "stay very still", "it is gone. phew."]),
          "dive": ("Deep dive", ["going down to read the docs", "pressure: 1M tokens", "back up with answers"]),
          "census": ("Leviathan census", ["1... 2... 3...", "wait, where did the other 97 go?", "sonar says they're fine"]),
          "vacuum": ("Compaction vacuum", ["216k → 68k", "slurp", "the water is clearer now"]),
          "tide": ("Peak tide warning", ["▲ 2× tide", "the whale holds its breath", "▲ 2× tide"]),
          "weekend": ("Weekend holiday", ["NO PEAK FISHING", "63 hours of off-peak", "the whale is on vacation"]),
          "squid": ("The rival squid", ["8 arms, 8x the code", "and 8x the bugs", "the whale is unbothered"])}


def glide(f, far, near):
    k = max(0, 12 - f) / 12 if f < 36 else (f - 36) / 12
    return round(near + (far - near) * k)


def heal(msgs):
    out, need = [], []
    for m in msgs:
        if need and not (m.get("role") == "tool" and m.get("tool_call_id") in need):
            out += [{"role": "tool", "tool_call_id": i, "content": "error: no result (interrupted)"} for i in need]
            need = []
        if m.get("role") == "tool":
            if m.get("tool_call_id") not in need:
                continue
            need.remove(m["tool_call_id"])
        out.append(m)
        if m.get("role") == "assistant" and m.get("tool_calls"):
            need = [tc["id"] for tc in m["tool_calls"]]
    return out + [{"role": "tool", "tool_call_id": i, "content": "error: no result (interrupted)"} for i in need]


def tool_content(x):
    if not isinstance(x, dict):
        return x
    return [{"type": "text", "text": x["text"]}] + [{"type": "image_url", "image_url": {"url": u}} for u in x.get("images", [])]


def pretty(m):
    if m in ("deepseek-flash", "deepseek-v4-pro"):
        return {"deepseek-flash": "DeepSeek V4.1 Flash", "deepseek-v4-pro": "DeepSeek V4 Pro"}[m]
    m, _, mode = m.split("/")[-1].partition(":")
    words = [w for w in re.split(r"[-_]", m) if w.lower() != "deepseek" and not (w.isdigit() and len(w) >= 4)]
    name = " ".join(w.upper() if re.fullmatch(r"v[\d.]+|r\d+", w, re.I) else w.capitalize() for w in words)
    return " ".join(x for x in ("DeepSeek", name, mode.capitalize()) if x)


def spec(name, desc, req, **props):
    return {"type": "function", "function": {"name": name, "description": desc, "parameters": {
        "type": "object", "required": req, "properties": {k: {"type": t, "description": d} for k, (t, d) in props.items()}}}}


SPECS = [
    spec("Bash", "Run a bash command. The working directory persists between calls. Set run_in_background for servers, watchers, "
         "long builds or anything that does not exit; you can start many at once and are told when each exits.", ["command"],
         command=("string", "the command"), timeout=("integer", "seconds, default 120"),
         run_in_background=("boolean", "start it as a background job and return at once")),
    spec("BashOutput", "Show a background job's status and output so far.", ["id"], id=("string", "job id")),
    spec("KillShell", "Stop a background job.", ["id"], id=("string", "job id")),
    spec("WebSearch", "Search the web. Use for anything recent or unknown.", ["query"],
         query=("string", "search query"), max_results=("integer", "default 8")),
    spec("WebFetch", "Fetch a URL and return its readable text.", ["url"],
         url=("string", "http(s) URL"), max_chars=("integer", "default 20000")),
    spec("Read", "Read a text file with line numbers.", ["file_path"],
         file_path=("string", "path"), offset=("integer", "first line, 1-based"), limit=("integer", "max lines")),
    spec("Write", "Create or overwrite a file.", ["file_path", "content"],
         file_path=("string", "path"), content=("string", "full file content")),
    spec("Edit", "Replace an exact unique string in a file.", ["file_path", "old_string", "new_string"],
         file_path=("string", "path"), old_string=("string", "exact text to replace"),
         new_string=("string", "replacement"), replace_all=("boolean", "replace every occurrence")),
]


class Tools:
    def __init__(s):
        s.cwd, s.proc, s.procs, s.ds, s.jobs, s.detach, s.on_done = os.getcwd(), None, set(), "", {}, False, None

    def path(s, p):
        return os.path.normpath(os.path.join(s.cwd, os.path.expanduser(p)))

    def kill(s):
        for p in list(s.procs):
            with contextlib.suppress(OSError):
                os.killpg(p.pid, signal.SIGKILL)

    def bg(s, p, command, log):
        n = str(len(s.jobs) + 1)
        s.jobs[n] = (p, command, log)
        threading.Thread(target=lambda: (p.wait(), s.on_done and s.on_done(n)), daemon=True).start()
        return f"Running in background as job {n} (pid {p.pid}), output in {log}. Check it with BashOutput id {n}, stop it with KillShell id {n}. You are told automatically when it exits: do not poll it or sleep waiting for it; do other work or end your turn now."

    def job(s, id):
        if str(id) not in s.jobs:
            raise ValueError(f"no background job {id}; jobs: {', '.join(s.jobs) or 'none'}")
        return s.jobs[str(id)]

    @staticmethod
    def log(path):
        out = open(path, errors="replace").read()
        out = out.rpartition("\x1f")[0] if "\x1f" in out else out
        return out if len(out) < 30000 else "…" + out[-30000:]

    def BashOutput(s, id):
        p, command, log = s.job(id)
        st = "running" if p.poll() is None else f"exited {p.returncode}"
        return f"job {id} [{st}] {command}\n{s.log(log).rstrip() or '(no output yet)'}"

    def KillShell(s, id):
        p = s.job(id)[0]
        if p.poll() is None:
            os.killpg(p.pid, signal.SIGKILL)
        return f"job {id} killed"

    def Bash(s, command, timeout=120, run_in_background=False):
        if not os.path.exists(ALIASES) or re.search(r"\balias\b|bashrc|zshrc", command):
            subprocess.run(["bash", "-ic", f"alias > {shlex.quote(ALIASES)}"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
        pre = f"shopt -s expand_aliases; . {shlex.quote(ALIASES)} 2>/dev/null\n"
        os.makedirs(f"{HOME}/jobs", exist_ok=True)
        log = f"{HOME}/jobs/{os.getpid()}-{time.time_ns()}.log"
        with open(log, "w") as f:
            p = subprocess.Popen(["bash", "-c", pre + command + "\n__c=$?; printf '\\037%s' \"$PWD\"; exit $__c"], cwd=s.cwd,
                                 stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, process_group=0)
        if run_in_background:
            return s.bg(p, command, log)
        s.proc, s.detach, end, late = p, False, time.time() + timeout, ""
        s.procs.add(p)
        try:
            while p.poll() is None:
                if s.detach and s.proc is p:
                    return s.bg(p, command, log) + " (the user moved it to the background with ctrl+b)"
                if time.time() > end:
                    os.killpg(p.pid, signal.SIGKILL)
                    p.wait()
                    late = f"\n[timed out after {timeout}s]"
                time.sleep(0.03)
        finally:
            s.procs.discard(p)
            if s.proc is p:
                s.proc = None
        out = open(log, errors="replace").read() + late
        os.remove(log)
        out, sep, cwd = out.rpartition("\x1f")
        if sep and os.path.isdir(cwd):
            s.cwd = cwd
        else:
            out += sep + cwd
        code = p.returncode
        out = out.rstrip() or "(no output)"
        if code:
            raise RuntimeError(f"{out}\n[exit {code}]")
        return out

    def WebSearch(s, query, max_results=8):
        if s.ds:
            r = requests.post("https://api.deepseek.com/v1/tools/search", json={"query": query[:128], "count": max(1, min(50, max_results))},
                              headers={"Authorization": f"Bearer {s.ds}"}, timeout=60)
            r.raise_for_status()
            return "\n\n".join(f"{x.get('title', '')}\n{x.get('url', '')}\n{x.get('summary') or x.get('snippet', '')}"
                                for x in r.json().get("results", [])) or "no results"
        r = requests.post("https://html.duckduckgo.com/html/", data={"q": query}, headers={"User-Agent": UA}, timeout=20)
        r.raise_for_status()
        out = []
        for m in re.finditer(r'(?s)class="result__a" href="([^"]+)"[^>]*>(.*?)</a>.*?class="result__snippet"[^>]*>(.*?)</a>', r.text):
            url = m.group(1)
            if "uddg=" in url:
                url = urllib.parse.unquote(url.split("uddg=")[1].split("&")[0])
            out.append(f"{strip(m.group(2))}\n{url}\n{strip(m.group(3))}")
            if len(out) >= max_results:
                break
        return "\n\n".join(out) or "no results"

    def WebFetch(s, url, max_chars=20000):
        if s.ds:
            r = requests.post("https://api.deepseek.com/v1/tools/fetch", json={"url": url}, headers={"Authorization": f"Bearer {s.ds}"}, timeout=60)
            r.raise_for_status()
            j = r.json()
            t = f"# {j.get('title', '')}\n\n{j.get('content', '')}"
            return t[:max_chars] + ("\n…[truncated]" if len(t) > max_chars else "")
        r = requests.get(url, headers={"User-Agent": UA}, timeout=30)
        r.raise_for_status()
        t = r.text if "html" not in r.headers.get("Content-Type", "") else strip(re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", "", r.text), True)
        return t[:max_chars] + ("\n…[truncated]" if len(t) > max_chars else "")

    def Read(s, file_path, offset=1, limit=2000):
        p = s.path(file_path)
        head = open(p, "rb").read(16)
        mt = next((m for sig, m in IMG_SIG if head.startswith(sig)), None)
        if mt:
            if os.path.getsize(p) > 15_000_000:
                raise ValueError("image over 15 MB")
            return {"text": f"Image {p} ({os.path.getsize(p) // 1024} KB) attached", "images": [f"data:{mt};base64,{base64.b64encode(open(p, 'rb').read()).decode()}"]}
        if b"\0" in open(p, "rb").read(8192):
            raise ValueError(f"{p} is binary; inspect it with Bash (file, xxd, strings) or the rea tool")
        lines = open(p, errors="replace").read().splitlines()
        return "\n".join(f"{i:6}\t{l}" for i, l in enumerate(lines[offset - 1:offset - 1 + limit], offset)) or "(empty file)"

    def Write(s, file_path, content):
        p = s.path(file_path)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w").write(content)
        return f"Wrote {content.count(chr(10)) + 1} lines to {p}"

    def Edit(s, file_path, old_string, new_string, replace_all=False):
        p = s.path(file_path)
        t = open(p).read()
        n = t.count(old_string)
        if n == 0 or (n > 1 and not replace_all):
            raise ValueError("old_string not found" if n == 0 else f"old_string matches {n} times; add context or set replace_all")
        open(p, "w").write(t.replace(old_string, new_string))
        return f"Updated {p} ({n if replace_all else 1} replacement{'s' if replace_all and n > 1 else ''})"


# ---------------------------------------------------------------- MCP + plugins
PLUGINS = f"{HOME}/plugins"


class Mcp:
    def __init__(s, name, cfg, root=""):
        s.name, s.root, s.tools, s.id, s.err, s.proc, s.sid, s.guide = name, root, [], 0, "", None, None, {}
        sub = lambda v: os.path.expandvars(str(v).replace("${CLAUDE_PLUGIN_ROOT}", root))
        s.cfg = {k: ([sub(x) for x in v] if isinstance(v, list) else {a: sub(b) for a, b in v.items()} if isinstance(v, dict) else sub(v))
                 for k, v in cfg.items()}
        s.lock, s.q = threading.Lock(), queue.Queue()

    def start(s):
        try:
            if not s.cfg.get("url"):
                s.proc = subprocess.Popen([s.cfg["command"]] + s.cfg.get("args", []), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                          stderr=subprocess.DEVNULL, text=True, bufsize=1, cwd=s.root or None,
                                          env={**os.environ, **s.cfg.get("env", {})}, start_new_session=True)
                threading.Thread(target=s.read, daemon=True).start()
            s.guide = s.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "deepseek-cli", "version": VERSION}})
            s.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
            cursor, tools = None, []
            while True:
                res = s.rpc("tools/list", {"cursor": cursor} if cursor else {})
                tools += res.get("tools", [])
                cursor = res.get("nextCursor")
                if not cursor:
                    break
            s.tools = tools
        except Exception as e:
            s.err = f"{type(e).__name__}: {e}"
            s.stop()

    def read(s):
        for line in s.proc.stdout:
            try:
                m = json.loads(line)
            except ValueError:
                continue
            if "method" in m and "id" in m:
                s.send({"jsonrpc": "2.0", "id": m["id"], "result": {}})
            elif "id" in m:
                s.q.put(m)
        s.q.put(None)

    def send(s, msg):
        if s.proc:
            s.proc.stdin.write(json.dumps(msg) + "\n")
            s.proc.stdin.flush()
            return None
        h = {"Accept": "application/json, text/event-stream", **s.cfg.get("headers", {})}
        if s.sid:
            h["Mcp-Session-Id"] = s.sid
        r = requests.post(s.cfg["url"], json=msg, headers=h, timeout=600)
        r.raise_for_status()
        s.sid = r.headers.get("Mcp-Session-Id") or s.sid
        if "id" not in msg:
            return None
        if "event-stream" in r.headers.get("Content-Type", ""):
            r.encoding = "utf-8"
            for line in r.text.splitlines():
                if line.startswith("data:"):
                    m = json.loads(line[5:])
                    if m.get("id") == msg["id"]:
                        return m
            raise RuntimeError("no response in event stream")
        return r.json()

    def rpc(s, method, params, timeout=60):
        with s.lock:
            s.id += 1
            m = s.send({"jsonrpc": "2.0", "id": s.id, "method": method, "params": params})
            while m is None:
                m = s.q.get(timeout=timeout)
                if m is None:
                    raise RuntimeError("server exited")
                if m.get("id") != s.id:
                    m = None
        if "error" in m:
            raise RuntimeError(m["error"].get("message", m["error"]))
        return m.get("result") or {}

    def call(s, tool, args):
        res = s.rpc("tools/call", {"name": tool, "arguments": args}, timeout=900)
        out = "\n".join(c.get("text", "") if c.get("type") == "text" else f"[{c.get('type')}]" for c in res.get("content", []))
        if res.get("isError"):
            raise RuntimeError(out)
        return out or json.dumps(res.get("structuredContent", "(no output)"))

    def call_raw(s, tool, args):
        res = s.rpc("tools/call", {"name": tool, "arguments": args}, timeout=900)
        content = res.get("content", [])
        out = "\n".join(c.get("text", "") for c in content if c.get("type") == "text" and c.get("text"))
        imgs = [f"data:{c.get('mimeType') or 'image/png'};base64,{c.get('data')}" for c in content if c.get("type") == "image" and c.get("data")]
        if res.get("isError"):
            raise RuntimeError(out or "computer use action failed")
        return out or json.dumps(res.get("structuredContent", "(no output)")), imgs

    def stop(s):
        if s.proc and s.proc.poll() is None:
            os.killpg(s.proc.pid, signal.SIGKILL)


def front(path):
    t = open(path, errors="replace").read()
    m = re.match(r"(?s)^---\n(.*?)\n---\n?(.*)", t)
    meta = {k: v.strip().strip("'\"") for k, v in re.findall(r"(?m)^([\w-]+):[ \t]*(.*)$", m.group(1))} if m else {}
    return meta, m.group(2) if m else t


def plugin_roots():
    for d in sorted(glob.glob(f"{PLUGINS}/*")):
        for c in [d] + sorted(glob.glob(f"{d}/*/"), key=os.path.getmtime, reverse=True):
            if any(os.path.exists(os.path.join(c, x)) for x in ("skills", "commands", ".mcp.json", ".claude-plugin")):
                yield os.path.basename(d), c.rstrip("/")
                break


def mcp_name(server, tool):
    return re.sub(r"[^A-Za-z0-9_-]", "_", f"mcp__{server}__{tool}")[:64]


# ---------------------------------------------------------------- whale
PAL = {"B": BLUE, "b": LBLUE, "D": "#0b1023", "W": "#f2f2f2", "R": "#e04848", "r": "#9e2a2a", "Y": "#f2c94c",
       "G": GREEN, "g": "#9a9a9a", "K": "#2b2b2b", "A": AMBER, "V": "#7a4fc0", "P": "#ff8fa3",
       "N": "#8b5a2b", "L": "#5cb85c", "v": "#b39ddb", "O": "#f08c30", "M": "#fff3b0",
       "C": "#7fd6ef", "I": "#dff6ff", "T": "#2e7d32", "S": "#e8c872", "c": "#3a8dde"}
PW, PH, OX, OY = 36, 20, 4, 6
WHALE = ["", "",
         ".......BBBBBBBB.......BB",
         ".....BBBBBBBBBBBB.....BB",
         "....BBBBBBBBBBBBBBB..BBB",
         "...BBBBBBBBBBBBBBBBBBBB.",
         "...BBBBBBBBBBBBBBBBBBBB.",
         "...bbbbbbbBBBBBBBBBBBB..",
         "....bbbbbbbbbbBBBBBB....",
         "......bbbbbbbbbb........",
         ".........BB............."]
TAIL = [["BB.BB", ".BBB."], [".....", "BB.BB"]]
LOGO = ['  ⢀⣠⣤⣴⣶⣶⣤⣶⣶⣞   ⢸⣧⣤⡀ ⣀⣀⣤',
        '⢠⣾⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣷⣦⣀⠘⠿⣿⣿⣿⣿⠿⠋',
        '⣿⡏⠉⠉⠉⠙⠛⠿⣿⣿⣿⣿⣛⠛⢿⣿⣶⣿⣿⠃',
        '⢻⣿⣄     ⠈⠙⢿⣿⣿⣦⣤⣿⣿⣿⠏',
        ' ⠻⣿⣶⣄⡀ ⠰⣤⣄⡀⠙⢿⣿⣿⣿⡟⠁',
        '   ⠙⠛⠿⢿⣿⣿⣿⣿⣷⠶⠞⠛⠛⠛⠛']
HATS = {"santa": (4, ["..........WW", ".........RR.", ".......RRR..", "....RRRRR...", "..RRRRRRRR..", "WWWWWWWWWWWW"]),
        "beanie": (4, [".....WW.....", "...RRRRRR...", "..RRRRRRRR..", ".rrrrrrrrrr."]),
        "witch": (4, [".......VV...", "......VV....", ".....VVV....", "....VVVVV...", "...VAAAAV...", "VVVVVVVVVVVV"]),
        "party": (6, ["....Y....", "...PYP...", "...YPY...", "..PYPYP..", ".YPYPYPY.", "PYPYPYPYP"]),
        "cny": (5, ["....YY....", "..RRRRRR..", ".RRYRRYRR.", "YYYYYYYYYY"]),
        "flowers": (5, [".P.Y.W.P.Y.", "LLLLLLLLLLL"]),
        "bunny": (7, [".W....W.", ".WP..WP.", ".WP..WP.", ".WW..WW."]),
        "sunhat": (4, ["....SSSS....", "...SSSSSS...", "...RRRRRR...", "SSSSSSSSSSSS"]),
        "nightcap": (4, ["......vvvvW.", "....vvVVvvvW", "..VVvvVVvvV.", "WWWWWWWWWWWW"])}
SKY = {"sun": (28, 0, [["Y.Y.Y", ".YYY.", "YYAYY", ".YYY.", "Y.Y.Y"], ["..Y..", ".YYY.", "YYAYY", ".YYY.", "..Y.."]]),
       "moon": (27, 0, [[".MMMMM.", "MMMMMMM", "MMgMMMM", "MMggMMM", "MMMgMMM", "MMMMMMM", ".MMMMM."]]),
       "tree": (30, 10, [["..Y..", "..T..", ".TRT.", ".TTT.", "TTYTT", "TRTTT", "..N.."], ["..W..", "..T..", ".TYT.", ".TTT.", "TTRTT", "TYTTT", "..N.."]]),
       "mooncake": (30, 15, [[".AAA.", "ANANA", "AAAAA"]]),
       "basket": (29, 14, [[".N.N.", "NPYBN", "NNNNN"]]),
       "lanterns": (0, 0, [["..g.....g..", ".RRR...RRR.", "RYRYR.RYRYR", "RRRRR.RRRRR", ".RRR...RRR.", "..Y.....Y.."]]),
       "flag": (28, 1, [["gRRRRRR", "gRYRRRR", "gRRRRRR", "gRRRRRR", "g......", "g......"]]),
       "gift": (24, 15, [["..Y..", "RRYRR", "RRYRR", "RRYRR"]]),
       "pumpkin": (29, 14, [["..N..", ".OOO.", "OKOKO", "OOOOO", ".OOO."]]),
       "zongzi": (0, 0, [["..L..", ".LNL.", "LLNLL", "LLLLL"]]),
       "egg": (25, 15, [[".P.", "PYP", "PBP", ".P."]])}
def half(rows, need=1):
    rows = [r.ljust(max(map(len, rows)), ".") for r in rows + ([""] if len(rows) % 2 else [])]
    rows[-1] = rows[-1].ljust(len(rows[0]), ".")
    out = []
    for y in range(0, len(rows), 2):
        line = ""
        for x in range(0, len(rows[0]), 2):
            px = [rows[y + j][x + i] for j in (0, 1) for i in (0, 1) if x + i < len(rows[0]) and rows[y + j][x + i] != "."]
            line += max(set(px), key=px.count) if len(px) >= need else "."
        out.append(line)
    return out
HELD = {"icecream": [[".R.", "PWP", "PPP", "SSS", ".S."]],
        "sparkler": [["Y.Y", ".W.", "Y.Y", ".g.", ".g.", ".g."], [".Y.", "YWY", ".Y.", ".g.", ".g.", ".g."]],
        "candycane": [["RWR", "R.W", "R..", "W..", "R..", "W.."]],
        "candybag": [[".gg.", "g..g", "OOOO", "OKOO", "OOOO"]],
        "mug": [[".g..", "g...", "WWW.", "WNWW", "WWW."], ["g...", ".g..", "WWW.", "WNWW", "WWW."]],
        "rose": [["RR.", "RRL", ".L.", "LL.", ".L."]],
        "hongbao": [["RRR", "RYR", "RYR", "RRR"]],
        "wateringcan": [["...b", "ggg.", "gggg", "ggg."], ["..b.", "ggg.", "gggg", "ggg."]],
        "handlantern": [[".g.", ".g.", "RRR", "RYR", "RRR", ".Y."]]}
DIGITS = {"0": ["YYY", "Y.Y", "Y.Y", "Y.Y", "YYY"], "1": [".Y.", "YY.", ".Y.", ".Y.", "YYY"], "2": ["YYY", "..Y", "YYY", "Y..", "YYY"],
          "3": ["YYY", "..Y", ".YY", "..Y", "YYY"], "4": ["Y.Y", "Y.Y", "YYY", "..Y", "..Y"], "5": ["YYY", "Y..", "YYY", "..Y", "YYY"],
          "6": ["YYY", "Y..", "YYY", "Y.Y", "YYY"], "7": ["YYY", "..Y", ".Y.", ".Y.", ".Y."], "8": ["YYY", "Y.Y", "YYY", "Y.Y", "YYY"],
          "9": ["YYY", "Y.Y", "YYY", "..Y", "YYY"]}
ICONS = {"terminal": [["ggggg", "gKKKg", "gWKKg", "gKWWg", "ggggg"]], "pencil": [["....P", "...Y.", "..Y..", ".Y...", "K...."]],
         "magnifier": [[".ggg.", "gb..g", "g...g", ".ggg.", "....g"]], "bang": [[".R.", ".R.", ".R.", "...", ".R."]],
         "spinner": [["..B..", "..B..", "BBBBB", "..B..", "..B.."], ["B...B", ".B.B.", "..B..", ".B.B.", "B...B"]],
         "cross": [["R...R", ".R.R.", "..R..", ".R.R.", "R...R"]], "check": [[".....", "....G", "...G.", "G.G..", ".G..."]]}
TOOL_ICON = {"WebSearch": "magnifier", "WebFetch": "magnifier", "Bash": "terminal", "Read": "magnifier", "Write": "pencil", "Edit": "pencil"}
HOP = [0, -1, -2, -1]


def rand(i):
    v = math.sin(i * 12.9898) * 43758.5453
    return v - math.floor(v)


class Canvas:
    def __init__(s, w, h):
        s.w, s.h, s.px = w, h, {}

    def set(s, x, y, c):
        if 0 <= x < s.w and 0 <= y < s.h:
            s.px[x, y] = c

    def rect(s, x, y, w, h, c):
        for j in range(h):
            for i in range(w):
                s.set(x + i, y + j, c)

    def sprite(s, rows, x, y):
        for j, row in enumerate(rows):
            for i, ch in enumerate(row):
                if ch in PAL:
                    s.set(x + i, y + j, PAL[ch])

    def rows(s, dim=1.0):
        f = lambda c: c if dim == 1 or not c else "#" + "".join(f"{int(int(c[i:i + 2], 16) * dim):02x}" for i in (1, 3, 5))
        out = []
        for y in range(0, s.h, 2):
            line = []
            for x in range(s.w):
                t, b = f(s.px.get((x, y))), f(s.px.get((x, y + 1)))
                line.append((f"fg:{t} bg:{b}", "▀") if t and b else (f"fg:{t}", "▀") if t else (f"fg:{b}", "▄") if b else ("", " "))
            out.append(merge(line))
        return out


PEAK = ((1, 4), (6, 10))
OFFICIAL = {"deepseek-flash": {"prompt": 0.15, "completion": 0.6, "cacheReadInputPer1kTokens": 0.000003},
            "deepseek-v4-pro": {"prompt": 0.66, "completion": 1.98, "cacheReadInputPer1kTokens": 0.000022}}


def peak_state(u=None):
    # shortcut: ignores Chinese public holidays (off-peak all day per DeepSeek pricing docs)
    u = u or datetime.datetime.now(datetime.timezone.utc)
    at = lambda x: x.weekday() < 5 and any(a <= x.hour < b for a, b in PEAK)
    t = u.replace(minute=0, second=0, microsecond=0)
    while True:
        t += datetime.timedelta(hours=1)
        if at(t) != at(u):
            return at(u), t


def peak_line():
    on, change = peak_state()
    left = change - datetime.datetime.now(datetime.timezone.utc)
    h, m = divmod(int(left.total_seconds()) // 60, 60)
    when = f"{change.astimezone().strftime('%a %H:%M' if left.days else '%H:%M')} (in {f'{h}h ' if h else ''}{m}m)"
    return on, f"⚠ PEAK · API prices 2× · calms {when}" if on else f"off-peak · 2× peak starts {when}"


CNY = {2026: (2, 17), 2027: (2, 6), 2028: (1, 26), 2029: (2, 13), 2030: (2, 3)}
DRAGON = {2026: (6, 19), 2027: (6, 9), 2028: (5, 28), 2029: (6, 16), 2030: (6, 5)}
MIDAUTUMN = {2026: (9, 25), 2027: (9, 15), 2028: (10, 3), 2029: (9, 22), 2030: (9, 12)}
ZODIAC = "Monkey Rooster Dog Pig Rat Ox Tiger Rabbit Dragon Snake Horse Goat".split()


def easter(y):
    a, (b, c) = y % 19, divmod(y, 100)
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    l = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    m = (a + 11 * h + 22 * l) // 451
    mo, da = divmod(h + l - 7 * m + 114, 31)
    return datetime.date(y, mo, da + 1)


def mood(d, hour=None):
    # shortcut: lunar holiday tables cover 2026-2030; extend CNY/DRAGON/MIDAUTUMN after that
    y = d.year
    hour = time.localtime().tm_hour if hour is None else hour
    off = lambda tab: (d - datetime.date(y, *tab[y])).days if y in tab else 99
    key = {12: "winter", 1: "winter", 2: "winter", 3: "spring", 4: "spring", 5: "spring", 6: "summer", 7: "summer", 8: "summer"}.get(d.month, "autumn")
    hat, weather, props = {"winter": ("beanie", ["snow"], ["ice", "shiver"]), "spring": ("flowers", ["petals"], ["grass", "butterfly", "hold:wateringcan"]),
                           "summer": (None, [], ["sun", "glasses", "floatie", "water", "hold:icecream"]), "autumn": (None, ["leaves"], ["leafpile", "hold:mug"])}[key]
    parts, text = weather + props, None
    if (d.month, d.day) >= (12, 30) or (d.month == 1 and d.day <= 4):
        key, hat, parts = "newyear", "party", ["fireworks", "confetti", "hold:sparkler", f"year:{y + 1 if d.month == 12 else y}"]
        if d.month == 12:
            left = datetime.datetime(y + 1, 1, 1) - datetime.datetime.now()
            h = max(0, int(left.total_seconds()) // 3600)
            text = ("New Year's Eve!" if d.day == 31 else "New Year soon!", f"{y + 1} in {h // 24}d {h % 24}h" if h >= 24 else f"{y + 1} in {h}h", AMBER)
        else:
            text = ("Happy New Year!", f"welcome to {y}", AMBER)
    elif d.month == 12:
        key, hat, parts = "christmas", "santa", ["snow", "tree", "hold:candycane"] + (["gift"] if 24 <= d.day <= 26 else [])
        text = ("Merry Christmas!", "ho ho ho", RED) if 24 <= d.day <= 26 else (f"{25 - d.day} days to Christmas", "", RED) if d.day < 24 else None
    elif -1 <= off(CNY) <= 6:
        key, hat, parts, text = "cny", "cny", weather + ["lanterns", "firecrackers", "fireworks", "hold:hongbao"], ("新年快乐!", f"Year of the {ZODIAC[y % 12]}", RED)
    elif off(CNY) == 14:
        key, hat, parts, text = "lantern", None, ["rising"], ("Lantern Festival", "元宵节快乐", RED)
    elif (d.month, d.day) == (2, 14):
        key, hat, parts, text = "valentine", None, weather + ["hearts", "balloon", "blush", "hold:rose"], ("Happy Valentine's!", "♥", "#ff8fa3")
    elif -2 <= (d - easter(y)).days <= 1:
        key, hat, parts, text = "easter", "bunny", ["grass", "basket", "butterfly"], ("Happy Easter!", "egg hunt time", "#ff8fa3")
    elif d.month == 4 and 4 <= d.day <= 6:
        key, hat, parts, text = "qingming", None, ["rain", "umbrella"], ("Qingming Festival", "清明", LBLUE)
    elif off(DRAGON) == 0:
        key, hat, parts, text = "dragonboat", None, ["sun", "boat", "water", "zongzi"], ("Dragon Boat Festival", "端午安康", GREEN)
    elif -1 <= off(MIDAUTUMN) <= 1:
        key, hat, parts, text = "midautumn", None, ["moon", "mooncake", "rising", "hold:handlantern"], ("Mid-Autumn Festival", "中秋快乐", AMBER)
    elif d.month == 10 and d.day <= 7:
        key, hat, parts, text = "national", None, ["flag", "fireworks"], ("National Day", "国庆快乐", RED)
    elif d.month == 10 and d.day >= 25:
        key, hat, parts, text = "halloween", "witch", ["pumpkin", "bat", "ghost", "hold:candybag"], ("Happy Halloween!", "boo", AMBER)
    if hat is None and "umbrella" not in parts:
        hat = "sunhat" if 6 <= hour < 20 else "nightcap"
    return hat, parts, text, key


MASCOTS = {"newyear": ("New Year", "Dec 30 – Jan 4"), "christmas": ("Christmas", "Dec 1 – 29 · greeting Dec 24–26"),
           "cny": ("Chinese New Year", "lunar New Year's Eve to day 6"), "lantern": ("Lantern Festival", "15th day of Chinese New Year"),
           "valentine": ("Valentine's Day", "Feb 14"), "easter": ("Easter", "Good Friday – Easter Monday"),
           "qingming": ("Qingming", "Apr 4 – 6"), "dragonboat": ("Dragon Boat Festival", "5th day of the 5th lunar month"),
           "midautumn": ("Mid-Autumn Festival", "15th of the 8th lunar month ±1 day"), "national": ("National Day", "Oct 1 – 7"),
           "halloween": ("Halloween", "Oct 25 – 31"), "winter": ("Winter", "Dec – Feb"), "spring": ("Spring", "Mar – May"),
           "summer": ("Summer", "Jun – Aug"), "autumn": ("Autumn", "Sep – Nov"),
           "night": ("Night look", "20:00 – 06:00, any hatless look")}


def ansi(frags):
    rgb = lambda h: ";".join(str(int(h[i:i + 2], 16)) for i in (0, 2, 4))
    out = ""
    for st, tx in frags:
        code = ";".join(f"{n};2;{rgb(m.group(1))}" for n, k in ((38, "fg"), (48, "bg")) for m in [re.search(k + r":#(\w{6})", st)] if m)
        out += f"\x1b[{code}m{tx}\x1b[0m" if code else tx
    return out


def mascots(args=()):
    keys = [a[2:] for a in args if a[2:] in MASCOTS]
    baby = [int(a[7:]) for a in args if re.fullmatch(r"--baby-\d+", a)]
    ev = next((a[8:] for a in args if a.startswith("--scene-") and a[8:] in EVENTS), None)
    bad = [a for a in args if a not in ("--anim",) and a[2:] not in MASCOTS and not re.fullmatch(r"--baby-\d+", a) and a[8:] not in EVENTS]
    if bad:
        sys.exit(f"unknown: {' '.join(bad)}\nlooks: " + " ".join(f"--{k}" for k in MASCOTS) + "\nadd --anim to animate, --baby-N for N sub-agent babies, --scene-X to play a scene (" + ", ".join(EVENTS) + ")")
    keys = keys or list(MASCOTS)
    today = datetime.date.today()
    nxt = {}
    for n in range(800):
        nxt.setdefault(mood(today + datetime.timedelta(days=n))[3], today + datetime.timedelta(days=n))

    def frame(t):
        cells = []
        for key in keys:
            name, when = MASCOTS[key]
            day = nxt.get(key, datetime.date(*PET_DEMO.get(key, (2027, 9, 10))))
            L, hat, *_ = scene({"kind": "idle", "since": 1e18, "line": "", "detail": "", "event": ev}, 1e18, t, 0, False, day, 23 if key == "night" else 12)
            L["babies"] = min(baby[0], 10) if baby else 0
            if L["babies"] > 4:
                L["dive"] = min(1.0, t / 5)
            d = today if key == "night" else nxt.get(key)
            date = "every night" if key == "night" else "now" if d == today else d.strftime("%a %b %d %Y") if d else "after 2030 (extend lunar tables)"
            cells.append([ansi(r) for r in draw_pet(L, hat, t)] +
                         [f"\x1b[1;38;2;77;107;254m{name}\x1b[0m", f"\x1b[2m{when}\x1b[0m", ("\x1b[32m" if date == "now" else "") + f"next: {date}\x1b[0m", ""])
        per = max(1, shutil.get_terminal_size().columns // 40)
        vis = lambda x: len(re.sub(r"\x1b\[[\d;]*m", "", x))
        return "\n".join("".join(c + " " * (40 - vis(c)) for c in line).rstrip()
                         for i in range(0, len(cells), per) for line in zip(*cells[i:i + per]))

    if "--anim" not in args and not baby and not ev:
        return print(frame(17))
    sys.stdout.write("\x1b[?1049h\x1b[?25l")
    try:
        t = 0
        while True:
            sys.stdout.write("\x1b[H\x1b[J" + frame(t) + "\n\x1b[2mctrl+c to quit\x1b[0m")
            sys.stdout.flush()
            time.sleep(0.25)
            t += 1
    except KeyboardInterrupt:
        pass
    finally:
        sys.stdout.write("\x1b[?25h\x1b[?1049l")


PET_DEMO = {"newyear": (2026, 12, 31), "christmas": (2026, 12, 25), "cny": (2027, 2, 6), "lantern": (2027, 2, 20),
            "valentine": (2027, 2, 14), "easter": (2027, 3, 28), "qingming": (2027, 4, 5), "dragonboat": (2027, 6, 9),
            "midautumn": (2027, 9, 15), "national": (2027, 10, 2), "halloween": (2027, 10, 31), "winter": (2027, 1, 20),
            "spring": (2027, 4, 20), "summer": (2027, 7, 15), "autumn": (2027, 11, 10)}


def scene(p, now, t, tools_today, peak=False, day=None, hour=None):
    L = dict(dx=0, dy=0, eyes="open", edx=0, swim=False, spout=False, icon=None, blink=False, parts=[], dim=1.0)
    k, age = p["kind"], now - p["since"]
    idle_from = p["since"] + {"hi": 4, "done": 300, "oops": 300, "sad": 10}.get(k, 0)
    if k in ("hi", "done", "oops", "sad") and now > idle_from:
        k = "idle"
    if k == "idle" and now - idle_from > 600:
        k = "sleep"
    main, sub, color, mdim = "", "", BLUE, False
    if k == "hi":
        L.update(eyes="happy", swim=True, spout=True, dy=[0, -1, 0, 0][t % 4])
        main, sub = "Hi!", "new session"
    elif k == "thinking":
        L.update(icon="spinner", edx=[-1, -1, 0, 1, 1, 0][t // 2 % 6], dy=-(t // 3 % 2))
        main, sub = p["line"] or "Thinking…", "thinking"
    elif k == "working":
        L.update(swim=True, icon=TOOL_ICON.get(p["detail"], "terminal"), dy=-(t // 2 % 2))
        main, sub, color = p["line"][:40], p["detail"], None
    elif k == "needs":
        L.update(eyes="wide", icon="bang", blink=True, dy=HOP[t % 4] if t % 8 < 4 else 0)
        color = RED if t % 4 < 2 else LBLUE
        main, sub = "Needs you!", p["line"][:40]
    elif k == "done":
        L.update(eyes="happy")
        if age < 6:
            L.update(dy=HOP[t % 4], spout=True, swim=True)
        if age < 20:
            L["parts"].append("sparkles")
        main, sub, color = "Done!", p["line"], GREEN
    elif k == "oops":
        L.update(eyes="x", icon="cross", dx=[0, -1, 1, 0][t % 4] if age < 2 else 0)
        main, sub, color = "Oops", p["line"][:40], RED
    elif k == "sad":
        L.update(eyes="closed", dy=1)
        L["parts"].append("tears")
        main, sub, color = "*sniff*", p["line"], LBLUE
    elif k == "compacting":
        L.update(swim=True, dy=-(t % 2))
        main, sub = "Compacting", "squeezing context"
    elif k == "idle":
        L.update(eyes="closed" if t % 16 == 0 else "open", edx=[0, 0, -1, -1, 0, 0, 1, 1][t // 4 % 8], spout=t // 8 % 6 == 0)
        main, sub, mdim = time.strftime("%H:%M"), f"{tools_today} tools today", True
    else:
        L.update(eyes="closed", dim=0.5)
        L["parts"].append("zzz")
        main, sub, mdim = time.strftime("%H:%M"), "zzz…", True
    if peak and k != "sleep":
        L["parts"].append("sweat")
        L["swim"] = True
        if k in ("idle", "done", "hi"):
            L["eyes"] = "wide" if t % 12 else "closed"
        if t % 6 < 2:
            L["dx"] = [-1, 1][t % 2]
    hat, parts, text, _ = mood(day or datetime.date.today(), hour)
    L["parts"] += parts
    if k == "sleep" and (time.localtime().tm_hour >= 22 or time.localtime().tm_hour < 6) and hat in ("sunhat", "beanie", "flowers"):
        hat = "nightcap"
    if "shiver" in parts and t % 8 < 2:
        L["dx"] += [-1, 1][t % 2]
    if "floatie" in parts or "boat" in parts:
        L["dy"] += t // 4 % 2
    if text and k == "idle" and t // 16 % 2:
        main, sub, color, mdim = text[0], text[1], text[2], False
    elif text and k == "hi":
        sub = text[0]
    ev, f = p.get("event"), t % 48
    slot = int(now // 75)
    if not ev and k == "idle" and rand(slot * 3.1) < 0.45:
        start = slot * 75 + 10 + rand(slot + 0.5) * 40
        if start <= now < start + 12:
            ok = [e for e in EVENTS if (e != "tide" or peak) and (e != "weekend" or (day or datetime.date.today()).weekday() >= 5)]
            ev, f = ok[int(rand(slot * 1.7) * len(ok))], int((now - start) * 4)
    if ev:
        L["event"] = (ev, f)
        m, subs = EVENTS[ev]
        main, sub, color, mdim = m, subs[int(rand(slot) * len(subs)) if ev == "bottle" else f // 16 % len(subs)], LBLUE, False
        if ev in ("song", "tide"):
            L["eyes"] = "closed"
        elif ev == "duck":
            L["edx"] = -1 if f > 24 else 1
        elif ev == "dive":
            L["dive"] = min(1.0, f / 8, (48 - f) / 8)
            L["dy"] += max(0, min(18, f - 10)) if f < 30 else max(0, 18 - (f - 30))
            L["edx"] = 0
        elif ev in ("fisher", "squid"):
            L["eyes"], L["dy"] = "wide", L["dy"] + (ev == "fisher")
    return L, hat, main, sub, color, mdim


def draw_pet(L, hat, t):
    c = Canvas(PW, PH)
    dive = L.get("dive")
    if dive is not None:
        L["parts"], L["dy"] = [], L["dy"] + round(3 * dive)
        surf = round(PH - dive * (PH - 2))
        for y in range(surf, PH):
            k = (y - surf) / PH
            for x in range(PW):
                c.set(x, y, "#%02x%02x%02x" % (int(14 - 8 * k), int(52 - 30 * k), int(92 - 44 * k)))
        for x in range(PW):
            c.set(x, surf + (x + t // 2) // 3 % 2, PAL["C"])
        for i in range(9):
            c.set(int(rand(i) * PW), PH - 1 - (t + int(rand(i + 9) * PH)) % max(1, PH - surf), "#9fd8ff")
        tiny = ["......B.B", "..BBBB.B.", ".BDBBBBB.", "..bbbbb.."]
        for i in range(L.get("babies", 0)):
            bx = (int(rand(i + 30) * 60) - t // (1 + i % 3)) % (PW + 8) - 6
            by = 3 + (i * 7 + 2) % (PH - 6) + (t // 3 + i) % 2
            c.sprite(tiny, bx, by)
            if (t + i) % 4 < 2:
                c.sprite(["......BB", "........"], bx, by)
    P = L["parts"]
    for k, (x, y, fr) in SKY.items():
        if k in P:
            c.sprite(fr[t // 4 % len(fr)], x, y)
    drift = {"snow": ("W", 1, 0), "petals": ("PW", 1, 1), "leaves": ("ANO", 1, 1), "rain": ("b", 3, 0), "confetti": ("RYPbG", 1, 0)}
    for k, (cols, dy, dx) in drift.items():
        if k in P:
            for i in range(12 if k != "snow" else 10):
                x, y = int(rand(i) * PW) + dx * t // 2, int(rand(i + 50) * PH) + dy * t // 2
                c.set(x % PW, y % PH, PAL[cols[i % len(cols)]])
                if k == "rain":
                    c.set(x % PW, (y + 1) % PH, PAL["b"])
    if "fireworks" in P:
        for i, (cx, cy) in enumerate([(3, 3), (14, 2), (30, 9)]):
            rr = (t + 2 * i) % 6
            col = PAL["RYPbG"[(t // 6 + i) % 5]]
            for ddx, ddy in ((1, 0), (-1, 0), (0, 1), (0, -1), (.7, .7), (-.7, .7), (.7, -.7), (-.7, -.7)):
                if rr:
                    c.set(round(cx + ddx * rr), round(cy + ddy * rr), col)
    if "hearts" in P:
        for i, hx in enumerate((1, 27)):
            c.sprite(["PP.PP", "PPPPP", ".PPP.", "..P.."], hx, PH - 4 - (t + 9 * i) % PH)
    x0, y0 = OX + L["dx"], OY + L["dy"]
    for p in P:
        if p.startswith("year:"):
            for i, ch in enumerate(p[5:]):
                c.sprite(DIGITS[ch], 20 + 4 * i, 0)
    if "ice" in P:
        for yy in range(y0 - 3, y0 + 12):
            for xx in range(x0 + 1, x0 + 27):
                c.set(xx, yy, PAL["I"])
    if "rising" in P:
        for i, lx in enumerate((1, 14, 31)):
            c.sprite([".R.", "RYR", ".R.", ".Y."], lx, PH - 1 - (t // 2 + 7 * i) % (PH + 4))
    if "firecrackers" in P:
        for yy in range(0, 12, 2):
            c.set(34, yy, PAL["g"])
            c.set(34, yy + 1, PAL["R"])
        if t % 2:
            c.sprite(["Y.Y", ".R.", "Y.Y"], 33, 12)
    if "butterfly" in P:
        c.sprite([["P.P", ".g.", "P.P"], [".P.", ".g.", ".P."]][t % 2], 22 + round(6 * math.sin(t / 5)), 2 + round(2 * math.sin(t / 3)))
    if "bat" in P:
        c.sprite([["V...V", "VVgVV", ".V.V."], ["..g..", "VVVVV", "V...V"]][t % 2], 18 + round(8 * math.sin(t / 6)), 1 + t // 3 % 2)
    if "ghost" in P:
        c.sprite([".WWW.", "WKWKW", "WWWWW", "W.W.W"], 31, 7 + [0, -1, 0, 1][t // 3 % 4])
    if "balloon" in P:
        by = [0, -1, 0, 1][t // 3 % 4] + 1
        c.sprite(["PP.PP", "PPPPP", ".PPP.", "..P.."], 29, by)
        for yy in range(by + 4, y0 + 1):
            c.set(31, yy, PAL["g"])
    c.sprite(WHALE, x0, y0)
    c.sprite(TAIL[t % 2 if L["swim"] else 0], x0 + 21, y0)
    if L["spout"]:
        h = [1, 2, 3, 2][t % 4]
        for j in range(h):
            c.set(x0 + 16, y0 + 1 - j, PAL["b"])
        c.set(x0 + 15, y0 + 1 - h, PAL["b"])
        c.set(x0 + 17, y0 + 1 - h, PAL["b"])
    ex, ey, d = x0 + 6 + L["edx"], y0 + 4, PAL["D"]
    pts = {"open": [(0, 0), (0, 1)], "closed": [(-1, 1), (0, 1)], "happy": [(-1, 1), (0, 0), (1, 1)],
           "x": [(-1, 0), (1, 0), (0, 1), (-1, 2), (1, 2)], "wide": [(0, 0), (0, 1)]}[L["eyes"]]
    for i, j in pts:
        c.set(ex + i, ey + j, d)
    if L["eyes"] == "wide":
        c.set(ex, ey - 1, PAL["W"])
    if hat:
        dx, rows = HATS[hat]
        c.sprite(rows, x0 + dx, y0 + 2 - len(rows))
    if L["icon"] and not (L["blink"] and t % 2):
        fr = ICONS[L["icon"]]
        c.sprite(fr[t // 2 % len(fr)], 31, 0)
    if "sparkles" in L["parts"]:
        for i, (x, y) in enumerate([(1, 3), (30, 10), (26, 1)]):
            if (t + i) % 3:
                for dx, dy in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)):
                    c.set(x + dx, y + dy, PAL["Y"])
    if "blush" in P:
        c.set(ex + 2, ey + 2, PAL["P"])
        c.set(ex + 3, ey + 2, PAL["P"])
    if "floatie" in P:
        for xx in range(x0 + 2, x0 + 22):
            col = PAL["R"] if (xx // 2) % 2 else PAL["W"]
            c.set(xx, y0 + 9, col)
            if x0 + 3 <= xx <= x0 + 20:
                c.set(xx, y0 + 10, col)
        for xx in (x0 + 2, x0 + 3, x0 + 20, x0 + 21):
            c.set(xx, y0 + 8, PAL["R"] if (xx // 2) % 2 else PAL["W"])
    if "boat" in P:
        c.rect(x0 - 1, y0 + 9, 26, 1, PAL["R"])
        c.rect(x0, y0 + 10, 24, 1, PAL["N"])
        c.rect(x0 + 2, y0 + 11, 20, 1, PAL["N"])
        c.sprite(["RR..", "RYR.", ".RR.", ".RRR"], x0 - 4, y0 + 5)
        if t % 4 < 2:
            c.sprite(["N", "N", "N", "S"], x0 + 12, y0 + 8)
    if "water" in P:
        for xx in range(PW):
            c.set(xx, y0 + 11 + ((xx + t) // 3) % 2, PAL["c"])
            c.set(xx, y0 + 13, PAL["c"])
    if "grass" in P:
        for xx in range(PW):
            c.set(xx, y0 + 11, PAL["G"])
            if xx % 3:
                c.set(xx, y0 + 10, PAL["L"])
        for i, xx in enumerate((1, 7, 15, 22, 28, 33)):
            c.set(xx, y0 + 9, PAL["PYW"[i % 3]])
    if "leafpile" in P:
        for j, (a, b) in enumerate(((x0 + 3, x0 + 19), (x0 + 1, x0 + 22), (x0 - 1, x0 + 24))):
            for xx in range(a, b):
                c.set(xx, y0 + 9 + j, PAL["AONR"[int(rand(xx * 7 + j) * 4)]])
    if "ice" in P:
        c.rect(x0 + 1, y0 - 3, 26, 1, PAL["C"])
        c.rect(x0 + 1, y0 + 11, 26, 1, PAL["C"])
        c.rect(x0 + 1, y0 - 3, 1, 15, PAL["C"])
        c.rect(x0 + 26, y0 - 3, 1, 15, PAL["C"])
        for i in range(3):
            c.set(x0 + 3 + i, y0 - 1 + i, PAL["W"])
        for xx in range(x0 + 3, x0 + 26, 4):
            c.set(xx, y0 + 12, PAL["C"])
    if "umbrella" in P:
        c.sprite(["......V......", "...VVVVVVV...", ".VVVVVVVVVVV.", "VVVVVVVVVVVVV", "V..V..g..V..V"], x0 + 1, y0 - 4)
        c.set(x0 + 7, y0 + 1, PAL["g"])
    for p in P:
        if p.startswith("hold:"):
            fr = HELD[p[5:]]
            rows = fr[t % len(fr)]
            c.sprite(rows, x0 + 1 - len(rows[0]), y0 + 9 - len(rows))
            c.rect(x0 + 1, y0 + 7, 2, 1, PAL["B"])
    if ev_ := (L.get("event") or ("", 0)):
        if ev_[0] == "dive" and 10 < ev_[1] < 30:
            for k in range(5):
                c.set(x0 + 9 + (k + t) % 2 * 2, y0 - 2 - 3 * k - (t % 3), PAL["I"])
    if dive is not None:
        blow = t % 24
        if dive >= 1 and blow < 10:
            for k in range(4):
                by = y0 - 2 - blow - 3 * k
                if surf < by:
                    c.sprite([".I.", "I.I", ".I."] if k % 2 else ["II", "II"], x0 + 7 + (k % 2) * 2, by)
    for i in range(0 if dive is not None else L.get("babies", 0)):
        bx = round(12 + 12 * math.sin(t / (5 + i) + i * 1.7))
        by = [3, 15, 3, 15][i] + (t // 2 + i) % 2 * (1 if i % 2 == 0 else -1)
        c.sprite(half(WHALE[2:], 2), bx, by)
        c.sprite(half(TAIL[(t + i) % 2]), bx + 10, by - 1)
        c.set(bx + 3, by + 1, PAL["D"])
        if hat:
            dx, rows = HATS[hat]
            mini = half(rows)
            c.sprite(mini, bx + dx // 2, by - len(mini))
    ev, f = L.get("event") or (None, 0)
    if ev == "scientists":
        for j, (tx, ty) in enumerate(((27, y0 + 2), (31, y0 + 7))):
            dx_ = glide(f + 3 * j, 40, tx)
            dy_ = ty + (f // 3 + j) % 2
            c.sprite([".WW..", "WCCW.", ".YYYN", ".Y.Y."] if j else [".WW.", "WCCW", ".YYY", ".Y.Y"], dx_, dy_)
            if f % 8 < 4:
                c.set(dx_ + 1, dy_ - 2 - f % 4, PAL["I"])
    elif ev == "seagull":
        gx, gy = glide(f, 40, x0 + 21), glide(f, -4, y0 - 1)
        c.sprite([".W.", "WWW", ".Y."] if 12 <= f < 36 else (["W.W", ".W.", ".Y."] if f % 2 else ["...", "WWW", ".Y."]), gx, gy)
    elif ev == "bottle":
        c.sprite(["..N..", ".gIg.", ".gIg.", ".ggg."] if f < 12 or f >= 36 else ["..N..", ".gIg.", "MMMMM", ".ggg."], glide(f, 40, 29), y0 + 5 + f // 4 % 2)
    elif ev == "song":
        for j in range(3):
            ny = y0 - (f + 6 * j) % 12
            if ny > -2:
                c.sprite(["Y.", "Y.", "YY"] if j % 2 else [".YY", ".Y.", "YY."], x0 + 4 + 5 * j + (f // 3 + j) % 2, ny)
    elif ev == "duck":
        c.sprite([".YY.", "YYYO", "YYY.", ".YY."], 40 - f, y0 + 7 + f // 3 % 2)
    elif ev == "fisher":
        bx = 40 - f
        c.sprite(["...N...", "NNNNNNN", ".NNNNN."], bx, 0)
        for yy in range(3, y0 + 1):
            c.set(bx + 3, yy, PAL["g"])
        c.sprite(["g.", ".g"], bx + 3, y0 + 1)
    elif ev == "census":
        c.sprite([".WW..", "WCCW.", ".YYYN", ".Y.Y."], glide(f, 40, 30), y0 + 1 + f // 4 % 2)
        for j, wx in enumerate((1, 12, 22)):
            if 8 + 8 * j <= f < 44:
                c.sprite(["....B.B", ".BBBB.B", "BDBBBB.", ".bbbb.."], wx, (f // 3 + j) % 2)
    elif ev == "vacuum":
        nx, ny = glide(f, 40, 30), y0 + 4
        c.sprite([".WW.", "WCCW", "WWWW", ".W.W"], nx + 1, ny - 1)
        c.rect(nx - 3, ny, 4, 1, PAL["g"])
        for j in range(6):
            a = max(0.0, min(1.0, (f - 10 - 4 * j) / 6))
            if a < 1:
                bx, by = 2 + 5 * j, 1 + j % 3 * 2
                c.sprite([".I.", "I.I", ".I."], round(bx + (nx - 4 - bx) * a), round(by + (ny - 1 - by) * a))
    elif ev == "tide":
        c.sprite(["R..", "RR.", "N..", "RRR", "WWW", "RRR", ".N."], 31, glide(f, PH + 2, y0 + 1) + f // 4 % 2)
    elif ev == "weekend":
        c.sprite(["NNNNN", "NWWWN", "NWRWN", "NNNNN", "..N..", "..N.."], glide(f, 40, 30), y0 + 4)
        bx = 2 + (f * 2) % 24
        c.sprite([".RY.", "RYbW", "YbWR", ".WR."], bx, 1 + round(abs(math.sin(f / 3)) * -3) + 3)
    elif ev == "squid":
        sx, sy = 30, glide(f, PH + 2, y0 + 3)
        c.sprite([".VVV.", "VVVVV", "VWVWV", "VVVVV", ["V.V.V", ".V.V."][f % 2], ["V.V.V", "V...V"][f % 2]], sx, sy)
    if "glasses" in P and L["eyes"] != "closed":
        c.sprite(["KKKKKKK", ".KW...."], ex - 2, ey)
    if "tears" in P:
        for i in range(2):
            c.set(ex - i, ey + 2 + (t + 2 * i) % 5, PAL["b"])
    if "sweat" in L["parts"]:
        for i, (sx, sy) in enumerate([(x0 + 2, y0 + 3), (x0 + 11, y0 + 1)]):
            c.set(sx, sy + (t + 2 * i) % 4, PAL["b"])
            c.set(sx, sy + (t + 2 * i) % 4 + 1, PAL["W"])
    if "zzz" in L["parts"]:
        c.sprite(["gggg", "..g.", ".g..", "gggg"], 28, 6 - t // 4 % 4)
    return c.rows(L["dim"])


# ---------------------------------------------------------------- text layout
def merge(chars):
    out = []
    for st, tx in chars:
        if out and out[-1][0] == st:
            out[-1] = (st, out[-1][1] + tx)
        else:
            out.append((st, tx))
    return out


def wrap(frags, width, ind):
    out, cur, w = [], [], 0
    for st, tx in frags:
        for ch in tx:
            cw = get_cwidth(ch)
            if w + cw > width and len(cur) > ind:
                sp = max((i for i, (_, c) in enumerate(cur) if c == " " and i >= ind), default=-1)
                cut = sp + 1 if sp > ind else len(cur)
                out.append(cur[:cut])
                cur = [("", " ")] * ind + cur[cut:]
                w = sum(get_cwidth(c) for _, c in cur)
            cur.append((st, ch))
            w += cw
    out.append(cur)
    return [merge(l) for l in out]


def md(line):
    if re.match(r"#+ ", line):
        return [("bold", line.lstrip("#").strip())]
    out = []
    for part in re.split(r"(\*\*[^*]+\*\*|`[^`]+`)", line):
        if len(part) > 4 and part[:2] == part[-2:] == "**":
            out.append(("bold", part[2:-2]))
        elif len(part) > 2 and part[0] == part[-1] == "`":
            out.append((f"fg:{LBLUE}", part[1:-1]))
        elif part:
            out.append(("", part))
    return out


def clean(s):
    return ANSI.sub("", str(s)).replace("\t", "    ")


def tool_label(b):
    a = b["args"]
    v = (f"{a.get('action', '')} {json.dumps(a.get('args') or {})}" if b["name"] == "Computer" else
         str(a.get("description") or a.get("command") or a.get("file_path") or a.get("query") or a.get("url") or a.get("skill") or (json.dumps(a) if a else ""))).replace("\n", " ")
    return v[:300] + ("…" if len(v) > 300 else "")


def group_summary(kids):
    counts = {}
    for k in kids:
        if k["k"] == "tool":
            counts[k["name"]] = counts.get(k["name"], 0) + 1
    parts = [f"{VERB.get(n, ('called', ''))[0]} {c} {VERB.get(n, ('', 'MCP tool' if n.startswith('mcp__') else 'skill'))[1]}{'s' if c > 1 else ''}" for n, c in counts.items()]
    s = ", ".join(parts)
    return s[:1].upper() + s[1:]


class Transcript(UIControl):
    def __init__(s, ui):
        s.ui, s.offset, s.rows, s.start, s.total, s.sel, s.drag = ui, 0, [], 0, 0, None, False

    def is_focusable(s):
        return False

    def create_content(s, width, height):
        rows = []
        for i, b in enumerate(list(s.ui.blocks)):
            if i:
                rows.append(([], None))
            rows.extend((l, b) for l in s.ui.render_cached(b, max(10, width - 1)))
        if s.offset and len(rows) > s.total:
            s.offset += len(rows) - s.total
            s.ui.unseen = True
        s.total = len(rows)
        s.offset = max(0, min(s.offset, len(rows) - height))
        if not s.offset:
            s.ui.unseen = False
        end = len(rows) - s.offset
        s.start = max(0, end - height)
        s.rows = rows
        vis = rows[s.start:end]
        return UIContent(get_line=lambda i: s.highlight(s.start + i, vis[i][0]), line_count=len(vis))

    def span(s, i, n):
        if not (s.sel and s.drag):
            return None
        (r0, c0), (r1, c1) = sorted(s.sel)
        return None if not r0 <= i <= r1 else (c0 if i == r0 else 0, c1 if i == r1 else n)

    def highlight(s, i, frags):
        sp = s.span(i, sum(len(t) for _, t, *_ in frags))
        if not sp:
            return frags
        out, x = [], 0
        for st, t, *_ in frags:
            for k, ch in enumerate(t):
                out.append((st + " bg:#1e4a7a" if sp[0] <= x + k < sp[1] else st, ch))
            x += len(t)
        return out

    def copy(s):
        lines = []
        for i in range(sorted(s.sel)[0][0], sorted(s.sel)[1][0] + 1):
            t = "".join(t for _, t, *_ in s.rows[i][0]) if i < len(s.rows) else ""
            a, b = s.span(i, len(t))
            lines.append(t[a:b].rstrip())
        text = "\n".join(lines).strip("\n")
        for cmd in (["wl-copy"], ["xclip", "-selection", "clipboard"], ["pbcopy"]):
            try:
                subprocess.run(cmd, input=text, text=True, timeout=3, check=True, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return s.ui.toast(f"copied {len(text)} chars to clipboard")
            except (OSError, subprocess.SubprocessError):
                pass
        s.ui.toast("no clipboard tool (install wl-clipboard or xclip)")

    def mouse_handler(s, e):
        if e.event_type == MouseEventType.SCROLL_UP:
            s.offset += 3
        elif e.event_type == MouseEventType.SCROLL_DOWN:
            s.offset = max(0, s.offset - 3)
        elif e.event_type == MouseEventType.MOUSE_DOWN and e.button == MouseButton.LEFT:
            s.sel, s.drag = [(s.start + e.position.y, e.position.x)] * 2, False
        elif e.event_type == MouseEventType.MOUSE_MOVE and s.sel and e.button == MouseButton.LEFT:
            s.sel[1], s.drag = (s.start + e.position.y, e.position.x), s.drag or (s.start + e.position.y, e.position.x) != s.sel[0]
        elif e.event_type == MouseEventType.MOUSE_UP:
            if s.drag:
                s.sel[1] = (s.start + e.position.y, e.position.x)
                s.copy()
                s.sel, s.drag = None, False
            else:
                s.sel = None
                i = s.start + e.position.y
                b = s.rows[i][1] if i < len(s.rows) else None
                if b and b["k"] in ("tool", "think", "group"):
                    b["open"] = not b.get("open")
        else:
            return NotImplemented
        get_app().invalidate()


TIPS = ["fix typecheck errors", "refactor my codebase", "write tests for the parser", "explain how this repo is structured",
        "find and fix the memory leak", "add a --verbose flag", "why is this test failing?", "speed up the slow endpoint",
        "clean up unused imports", "review my last commit", "add error handling to the API client", "migrate this to async",
        "write a README for this project", "find security issues in auth", "turn this script into a CLI", "profile the startup time",
        "split this file into modules", "add type hints everywhere", "set up a GitHub Actions CI", "search the web for the latest docs", "why is the whale sad?"]


class Placeholder(Processor):
    tip = random.choice(TIPS)

    def apply_transformation(s, ti):
        if not ti.document.text and ti.lineno == 0:
            return Transformation(ti.fragments + [(HINT, f'Try "{Placeholder.tip}"')])
        return Transformation(ti.fragments)


# ---------------------------------------------------------------- app
TURN = threading.local()


class UI:
    cancel = property(lambda s: s.cur()["cancel"], lambda s, v: s.cur().update(cancel=v))

    def cur(s):
        return getattr(TURN, "t", None) or s.turn

    def __init__(s):
        s.conf, s.tools = load_conf(), Tools()
        s.tools.ds = s.conf["key"] if "api.deepseek.com" in s.conf["base"] else ""
        s.tools.on_done = s.job_done
        s.launch_cwd = s.tools.cwd
        s.blocks, s.msgs, s.models, s.queue = [{"k": "header"}], [], [], []
        s.turn = {"cancel": False, "done": True}
        s.mode, s.busy, s.cancel, s.ask, s.unseen, s.show_pet, s.send_reasoning = 0, False, False, None, False, True, False
        s.ctx = s.out_total = s.tok = s.ntools = s.menu_i = s.turns = s.tot_tokens = s.prompt_total = s.cache_total = 0
        s.cost = s.live = s.turn_cost0 = s.last_cost = s.agent = 0.0
        s.sid, s.name = time.strftime("%Y%m%d-%H%M%S"), ""
        s.prices, s.picker, s.no_effort, s.agents, s.pet_day = {}, None, False, 0, None
        s.cua_mcp, s.cua_lock, s.path_locks, s.lock_mu = None, threading.Lock(), {}, threading.Lock()
        s.descs = {"deepseek-flash": "V4.1-Flash-1214 · fast, vision, 1M context", "deepseek-v4-pro": "V4-Pro-0813 · strongest, for hard tasks"}
        s.t0, s.phase, s.images, s.img_n, s.req0 = 0.0, "", {}, 0, 0
        s.pet = {"kind": "hi", "since": time.time(), "line": "", "detail": ""}
        s.stats_path = f"{HOME}/stats.json"
        try:
            st = json.load(open(s.stats_path))
        except (OSError, ValueError):
            st = {}
        s.today = st.get("tools", 0) if st.get("date") == str(datetime.date.today()) else 0
        s.life = {"since": str(datetime.date.today()), "tokens": 0, "cost": 0.0, "peak_tokens": 0, "peak_cost": 0.0, "turns": 0, **st.get("life", {})}
        s.banked = (0.0, 0)
        os.makedirs(HOME, exist_ok=True)
        s.input = Buffer(multiline=True, history=FileHistory(f"{HOME}/history"))
        s.input.on_text_changed += lambda _: setattr(s, "menu_i", 0)
        s.view = Transcript(s)
        s.app = s.build()
        threading.Thread(target=s.load_models, daemon=True).start()
        s.servers, s.ext, s.mcp_tools = {}, {}, {}
        s.load_ext()
        if s.conf.get("cua"):
            threading.Thread(target=s.warm_cua, daemon=True).start()

    # ----- state helpers
    def set_pet(s, kind, line="", detail=""):
        s.pet = {"kind": kind, "since": time.time(), "line": line, "detail": detail}

    def add(s, b):
        s.blocks.append(b)
        s.app.invalidate()
        return b

    def note(s, text, style=DIM):
        s.add({"k": "note", "text": text, "style": style})

    def load_models(s):
        try:
            r = requests.get(s.conf["base"].rstrip("/") + "/models?detailed=true", headers={"Authorization": f"Bearer {s.conf['key']}"}, timeout=20)
            data = r.json().get("data", [])
            s.models = sorted(m["id"] for m in data if "deepseek" in m["id"].lower())
            s.prices = {m["id"]: m["pricing"] for m in data if isinstance(m.get("pricing"), dict)}
            s.descs.update({m["id"]: m["description"] for m in data if m.get("description")})
            for m in data:
                badge = (((m.get("client_metadata") or {}).get("deepseek-harness") or {}).get("badge") or {}).get("text")
                if badge and m["id"] in s.descs:
                    s.descs[m["id"]] = re.sub(r"(?<=-)\d{4}\b", badge, s.descs[m["id"]], count=1)
        except (requests.RequestException, ValueError):
            pass

    def official(s):
        return "api.deepseek.com" in s.conf["base"]

    def ensure_cua(s):
        with s.cua_lock:
            if s.cua_mcp and not s.cua_mcp.err:
                return s.cua_mcp
            if s.cua_mcp:
                s.cua_mcp.stop()
                s.cua_mcp = None
            exe = shutil.which("cua-driver") or next((p for p in sorted(glob.glob(os.path.expanduser("~/.hermes/tools/cua-driver-*/cua-driver")), reverse=True)
                                                      if os.access(p, os.X_OK)), "")
            if not exe:
                raise RuntimeError("cua-driver not found (install cua-driver or set PATH)")
            m = Mcp("cua", {"command": exe, "args": ["mcp"], "env": {"CUA_DRIVER_RS_TELEMETRY_ENABLED": "0", "CUA_DRIVER_RS_ENABLE_WAYLAND": "1"}})
            m.start()
            if m.err:
                raise RuntimeError(f"cua-driver failed to start: {m.err}")
            s.cua_mcp = m
            return m

    def warm_cua(s):
        try:
            s.ensure_cua()
        except Exception:
            pass

    def computer(s, args):
        act = str(args.get("action") or "")
        if act not in CUA_ACTIONS:
            raise ValueError(f"unknown Computer action {act!r}; valid: {', '.join(CUA_ACTIONS)}")
        a = args.get("args") or {}
        if isinstance(a, str):
            a = json.loads(a)
        if not isinstance(a, dict):
            raise ValueError("args must be a JSON object")
        m = s.ensure_cua()
        if act not in {t["name"] for t in m.tools}:
            raise ValueError(f"Computer action {act} is not provided by this cua-driver")
        text, imgs = m.call_raw(act, a)
        if len(text) > 40000:
            text = text[:20000] + "\n…[truncated]…\n" + text[-15000:]
        return text, imgs[:2]

    def path_lock(s, p):
        with s.lock_mu:
            return s.path_locks.setdefault(p, threading.Lock())

    def model_price(s):
        p = s.prices.get(s.conf["model"])
        if p or not s.official():
            return p
        o = OFFICIAL.get(s.conf["model"])
        return o and {k: v * (2 if peak_state()[0] else 1) for k, v in o.items()}

    def price(s, prompt, comp, cache=0):
        p = s.model_price()
        if not p:
            return 0.0
        return ((prompt - cache) * p.get("prompt", 0) + comp * p.get("completion", 0)) / 1e6 + cache * p.get("cacheReadInputPer1kTokens", 0) / 1e3

    def stats(s):
        cols = s.app.output.get_size().columns
        w = max(18, cols // 4)
        money = lambda c: "—" if not s.model_price() else f"${c:.4f}" if c < 1 else f"${c:.2f}"
        dur = lambda x: f"{int(x // 60)}m {int(x % 60)}s" if x >= 60 else f"{int(x)}s"
        agent = s.agent + (time.time() - s.t0 if s.busy else 0)
        cost = s.cost + s.live
        last = cost - s.turn_cost0 if s.busy else s.last_cost
        tok = s.tot_tokens + (int(s.tok - s.req0) if s.busy else 0)
        cells = [("cost", money(cost), f"last {money(last)} · ⌀ {money(cost / max(1, s.turns))}"),
                 ("tokens", f"{tok / 1000:.1f}k", f"{s.turns} turn{'s' * (s.turns != 1)}"),
                 ("agent time", dur(agent), f"⌀ {dur(agent / max(1, s.turns))} / turn"),
                 ("reuse", f"{100 * s.cache_total // max(1, s.prompt_total)}%", "")]
        rows = [[(DIM, f"  {a:<{w - 2}}") for a, _, _ in cells], [("bold", f"  {b:<{w - 2}}") for _, b, _ in cells],
                [(DIM, f"  {c:<{w - 2}}") for _, _, c in cells]]
        return s.join(rows)

    # ----- rendering
    def render_cached(s, b, w):
        key = (w, b.get("open"), b.get("status"), len(b.get("text", "")), len(b.get("out", "")), b.get("t1"),
               int(time.time() * 2) % 2 if b.get("status") == "run" or (b["k"] == "think" and not b.get("t1")) else 0,
               s.conf["model"] if b["k"] == "header" else 0)
        if b.get("_key") != key:
            b["_key"], b["_rows"] = key, [r for f, ind in s.render(b) for r in wrap(f, w, ind)]
        return b["_rows"]

    def render(s, b):
        k, L = b["k"], []
        if k == "header":
            text = [[]] + [[("bold", "DeepSeek"), (DIM, f" v{VERSION}")], [(DIM, f"{pretty(s.conf['model'])} · API")], [(DIM, s.launch_cwd)]] + [[]] * 2
            return [([(f"fg:{BLUE}", f"{r:<25}")] + tx, 25) for r, tx in zip(LOGO, text)]
        if k == "user":
            for i, ln in enumerate(b["text"].split("\n")):
                L.append(([("bg:#303030 #ffffff", ("❯ " if i == 0 else "  ") + ln + " ")], 2))
        elif k == "text":
            fence = False
            for i, ln in enumerate(b["text"].strip("\n").split("\n")):
                if ln.lstrip().startswith("```"):
                    fence = not fence
                    continue
                body = [(f"fg:{LBLUE}", ln)] if fence else md(ln)
                L.append(([("#ffffff", "● " if not L else "  ")] + body, 2))
        elif k == "think":
            run = not b.get("t1")
            head = "✻ Thinking…" if run else f"✻ Thought for {max(1, round(b['t1'] - b['t0']))}s"
            L.append(([(f"{DIM} italic", head), (HINT, " (click to collapse)" if b.get("open") else " (click to expand)")], 2))
            if b.get("open"):
                for i, ln in enumerate(b["text"].strip().split("\n")):
                    L.append(([(DIM, "  ⎿  " if i == 0 else "     "), (f"{DIM} italic", clean(ln))], 5))
        elif k == "tool":
            st = b["status"]
            dot = (f"fg:{GREEN}", "● ") if st == "ok" else (f"fg:{RED}", "● ") if st == "err" else \
                ("#ffffff", "● " if int(time.time() * 2) % 2 else "  ")
            L.append(([dot, ("bold", SHOWN(b["name"])), ("", f"({tool_label(b)})")], 2))
            if st == "run":
                prog = b["out"].strip().split("\n")[-3:] if b["out"].strip() else []
                for i, ln in enumerate(prog + ["Running…"]):
                    L.append(([(DIM, "  ⎿  " if i == 0 else "     "), (DIM, ln)], 5))
            else:
                lines = clean(b["out"]).split("\n")
                show = lines if b.get("open") else lines[:4]
                sty = f"fg:{RED}" if st == "err" else DIM
                for i, ln in enumerate(show[:3000]):
                    L.append(([(DIM, "  ⎿  " if i == 0 else "     "), (sty, ln)], 5))
                if len(lines) > 4:
                    L.append(([(HINT, f"     … +{len(lines) - 4} lines (click to expand)" if not b.get("open") else "     (click to collapse)")], 5))
        elif k == "group":
            L.append(([("fg:#b0b0b0", group_summary(b["kids"])), (HINT, " (click to collapse)" if b.get("open") else " (click to expand)")], 2))
            if b.get("open"):
                for kid in b["kids"]:
                    L.append(([], 0))
                    L.extend(s.render(kid))
        elif k == "note":
            for i, ln in enumerate(b["text"].split("\n")):
                L.append(([(DIM, "  ⎿  " if i == 0 else "     "), (b["style"], ln)], 5))
        return L

    def spinner(s):
        t = int(time.time() * 6)
        g = "·✢✳✶✻✽✻✶✳✢"[t % 10]
        q = f" · {len(s.queue)} queued" if s.queue else ""
        verb = {"compacting": "Compacting", "responding": "Writing"}.get(s.phase) or getattr(s, "verb", "") if s.phase != "thinking" else "Planning" if s.mode == 1 else "Thinking"
        return [(f"fg:{BLUE}", f"{g} {verb or 'Thinking'}… "), (f"fg:{LBLUE}", "(ctrl+b to run in background) " if s.tools.proc else ""),
                (DIM, f"({int(time.time() - s.t0)}s · ↓ {int(s.tok)} tokens · {s.phase}{q}) "), (HINT, "esc to interrupt")]

    def menu(s):
        t = s.input.text
        if not t.startswith("/") or "\n" in t:
            return []
        cmd, sp, arg = t.partition(" ")
        if cmd == "/model" and sp:
            return [("/model " + m, m, pretty(m)) for m in s.models if arg.strip().lower() in m.lower()]
        cmds = CMDS + [(c, f"({v[2]}) {v[0]}") for c, v in s.ext.items()]
        return [] if sp else [(c, c, d[:90]) for c, d in cmds if c.startswith(cmd) or c.split(":")[-1].startswith(cmd[1:])]

    def panel(s):
        cols = s.app.output.get_size().columns
        if s.ask:
            a = s.ask
            out = [[(f"fg:{BLUE}", "─" * cols)], [("bold", f" {a['title']}")], []]
            for i, o in enumerate(a["opts"]):
                o, meta = o if isinstance(o, tuple) else (o, "")
                w = cols - len(meta) - 10
                o = o if len(o) <= w else o[:w - 1] + "…"
                out.append([(f"fg:{LBLUE} bold" if i == a["i"] else "", (" ❯ " if i == a["i"] else "   ") + f"{i + 1}. {o:<{w}}", s.ask_click(i)),
                            (DIM, meta, s.ask_click(i))])
            return s.join(out)
        if s.picker:
            return s.join(s.picker_rows(cols))
        items = s.menu()
        if items:
            i0 = s.menu_i % len(items)
            top = max(0, i0 - 7)
            w = max(len(x[1]) for x in items) + 4
            return s.join([[(f"fg:{LBLUE} bold" if i == i0 else "", f"  {left:<{w}}"), (f"fg:{LBLUE}" if i == i0 else DIM, right)]
                           for i, (_, left, right) in enumerate(items) if top <= i < top + 8])
        if not s.show_pet:
            return []
        now, t = time.time(), int(time.time() * 4)
        on, pline = peak_line()
        L, hat, main, sub, color, mdim = scene(s.pet, now, t, s.today, on, s.pet_day)
        L["babies"] = min(s.agents, 10)
        s.dive_t = (getattr(s, "dive_t", 0) or now) if s.agents > 4 else 0
        if s.dive_t:
            L["dive"] = min(1.0, (now - s.dive_t) / 1.2)
            main, sub, color, mdim = "Deep dive", f"{s.agents} agents in the pod", LBLUE, False
        rows = draw_pet(L, hat, t)
        rows[6] = rows[6] + [("", "  "), (f"bold fg:{RED if t % 4 < 2 else AMBER}" if on else f"fg:{GREEN}", pline)]
        rows[4] = rows[4] + [("", "  "), (DIM if mdim else f"bold fg:{color}" if color else "bold", main)]
        rows[5] = rows[5] + [("", "  "), (DIM, sub)]
        return s.join(rows)

    @staticmethod
    def join(rows):
        out = []
        for i, r in enumerate(rows):
            out += ([("", "\n")] if i else []) + r
        return out

    def toast(s, text):
        s.toast_msg = (text, time.time() + 2.5)

    def footer(s):
        if getattr(s, "toast_msg", None) and time.time() < s.toast_msg[1]:
            return [(f"fg:{LBLUE} bold", f"  {s.toast_msg[0]}")]
        icon, txt, sty = MODES[s.mode]
        return [(sty, f"  {icon}"), (sty + " bold", txt), (DIM, " (shift+tab to cycle)"),
                (f"fg:{LBLUE}", f" · ← {s.agents} agent{'s' * (s.agents != 1)}" if s.agents else ""),
                (f"fg:{LBLUE}", (lambda n: f" · {n} background job{'s' * (n != 1)}" if n else "")(sum(p.poll() is None for p, _, _ in s.tools.jobs.values())))]

    def picker_entries(s):
        cur = s.conf["model"]
        if s.picker["more"]:
            return s.models or [cur]
        main = [m for m in s.models if ":" not in m and not re.search(r"-\d{4}", m) and m != cur]
        return [cur] + main[:4] + ["more"]

    def picker_rows(s, cols):
        P, ents = s.picker, s.picker_entries()
        P["i"] %= len(ents)
        top = max(0, P["i"] - 9)
        out = [[("bold", " Select model")], [(DIM, " Your pick is the default for new sessions.")], []]
        w = max(len(pretty(m)) for m in ents if m != "more") + 3
        for i, m in enumerate(ents[top:top + 10], top):
            sel = i == P["i"]
            cur = (f"fg:{LBLUE} bold", " ❯ ") if sel else ("", "   ")
            if m == "more":
                out.append([cur, ("bold" if sel else "", "▸ More models")])
                continue
            name_st = f"fg:{GREEN}" if m == s.conf["model"] else "bold" if sel else ""
            d = (s.descs.get(m) or m).split(". ")[0][:max(10, cols - w - 12)]
            out.append([cur, (DIM, f"{i + 1}. "), (name_st, f"{pretty(m):<{w}}"), (DIM, d)])
        e = P["effort"]
        out += [[], [(f"fg:{BLUE}", f" {EFFORT_ICON[e]} "), ("bold", f"{EFFORT[e][0]} effort"), (DIM, " (default)" if e == 1 else " · medium thinking + parallel sub-agents" if e == 3 else ""),
                     (DIM, "  ←/→ to adjust")],
                [(DIM, "   " + "".join(f"{x[0][0]:<8}" for x in EFFORT))],
                [("", "   ")] + [x for j in range(4) for x in ([(f"fg:{BLUE} bold", "●")] if j == e else [(DIM, "○")]) +
                                ([(f"fg:{BLUE}" if j < e else DIM, "───────")] if j < 3 else [])],
                [], [(DIM, " ↑/↓ to navigate · ←/→ effort · enter to save · esc to cancel")]]
        return out

    def pick(s):
        ents = s.picker_entries()
        m = ents[s.picker["i"] % len(ents)]
        if m == "more":
            s.picker.update(more=True, i=0)
            return
        label, s.conf["effort"] = EFFORT[s.picker["effort"]]
        s.conf["model"], s.picker = m, None
        save_conf(s.conf)
        s.note(f"Set model to {pretty(m)} · {label.lower()} effort")

    def footer_right(s):
        e = [x[1] for x in EFFORT].index(s.conf.get("effort", ""))
        lvl = "max (plan)" if s.mode == 1 else EFFORT[e][0].lower()
        return [(f"fg:{BLUE}", f"{'●' if s.mode == 1 else EFFORT_ICON[e]} "), (DIM, f"{lvl} · {s.ctx / 1000:.1f}k tokens · ctrl+p: pet [{'-' if s.show_pet else '+'}] ")]

    def build(s):
        kb = KeyBindings()
        asking = Condition(lambda: s.ask is not None)
        has_menu = Condition(lambda: s.ask is None and not s.picker and bool(s.menu()))
        picking = Condition(lambda: s.ask is None and s.picker is not None)

        @kb.add("up", filter=picking)
        def _(e):
            s.picker["i"] -= 1

        @kb.add("down", filter=picking)
        def _(e):
            s.picker["i"] += 1

        @kb.add("left", filter=picking)
        def _(e):
            s.picker["effort"] = max(0, s.picker["effort"] - 1)

        @kb.add("right", filter=picking)
        def _(e):
            s.picker["effort"] = min(3, s.picker["effort"] + 1)

        @kb.add("enter", filter=picking)
        def _(e):
            s.pick()

        for n in "123456789":
            kb.add(n, filter=picking)(lambda e, n=n: s.picker.update(i=int(n) - 1))

        @kb.add("enter", filter=asking)
        def _(e):
            s.answer(s.ask["i"])

        for n in "123":
            kb.add(n, filter=asking)(lambda e, n=n: s.answer(int(n) - 1))

        @kb.add("up", filter=asking)
        def _(e):
            s.ask["i"] = (s.ask["i"] - 1) % len(s.ask["opts"])

        @kb.add("down", filter=asking)
        def _(e):
            s.ask["i"] = (s.ask["i"] + 1) % len(s.ask["opts"])

        @kb.add("up", filter=has_menu)
        def _(e):
            s.menu_i -= 1

        @kb.add("down", filter=has_menu)
        def _(e):
            s.menu_i += 1

        @kb.add("tab", filter=has_menu)
        def _(e):
            items = s.menu()
            fill = items[s.menu_i % len(items)][0]
            s.input.text = fill + (" " if fill == "/model" else "")
            s.input.cursor_position = len(s.input.text)

        @kb.add("enter", filter=~asking & ~picking)
        def _(e):
            items = s.menu()
            text = items[s.menu_i % len(items)][0] if items else s.input.text
            if s.input.text.strip():
                s.input.append_to_history()
            s.input.reset()
            s.submit(text.strip())

        @kb.add("escape", "enter")
        @kb.add("c-j")
        def _(e):
            s.input.insert_text("\n")

        @kb.add("escape")
        def _(e):
            if s.picker:
                s.picker = None
            elif s.ask:
                s.answer(2)
            elif s.busy:
                s.interrupt()
            else:
                s.input.reset()

        @kb.add("c-v")
        @kb.add("escape", "v")
        def _(e):
            s.paste()

        @kb.add(Keys.BracketedPaste)
        def _(e):
            p = e.data.strip().strip("'\"").removeprefix("file://")
            mt = mimetypes.guess_type(p)[0] or ""
            if mt.startswith("image/") and os.path.isfile(os.path.expanduser(p)):
                s.attach(open(os.path.expanduser(p), "rb").read(), mt)
            else:
                s.input.insert_text(e.data.replace("\r\n", "\n").replace("\r", "\n"))

        @kb.add("s-tab")
        def _(e):
            s.mode = (s.mode + 1) % 2

        @kb.add("c-b", filter=Condition(lambda: s.tools.proc is not None))
        def _(e):
            s.tools.detach = True

        @kb.add("c-p")
        def _(e):
            s.show_pet = not s.show_pet

        @kb.add("c-c")
        def _(e):
            if s.picker:
                s.picker = None
            elif s.ask:
                s.answer(2)
            elif s.busy:
                s.interrupt()
            elif s.input.text:
                s.input.reset()
            else:
                e.app.exit()

        @kb.add("c-d")
        def _(e):
            if not s.input.text:
                e.app.exit()

        @kb.add("c-end")
        def _(e):
            s.view.offset = 0

        @kb.add("pageup")
        def _(e):
            s.view.offset += 15

        @kb.add("pagedown")
        def _(e):
            s.view.offset = max(0, s.view.offset - 15)

        rule = lambda: Window(char="─", height=1, style="fg:#555555")
        inp = Window(BufferControl(s.input, input_processors=[Placeholder()]), height=D(min=1, max=8), wrap_lines=True, dont_extend_height=True)
        root = HSplit([
            Window(s.view),
            ConditionalContainer(Window(FormattedTextControl(lambda: [("bg:#303030 #ffffff", " 1 new message (ctrl+end) ↓ ")]), height=1, align="center"),
                                 Condition(lambda: s.unseen)),
            ConditionalContainer(Window(FormattedTextControl(s.spinner), height=1), Condition(lambda: s.busy)),
            ConditionalContainer(Window(FormattedTextControl(s.panel), dont_extend_height=True),
                                 Condition(lambda: s.show_pet or s.ask is not None or s.picker is not None or bool(s.menu()))),
            rule(),
            VSplit([Window(FormattedTextControl([("bold", "❯ ")]), width=2), inp]),
            rule(),
            VSplit([Window(FormattedTextControl(s.footer)), Window(FormattedTextControl(s.footer_right), align="right")], height=1),
            Window(char="─", height=1, style="fg:#333333"),
            Window(FormattedTextControl(s.stats), height=3),
        ])
        app = Application(Layout(root, focused_element=inp), key_bindings=kb, full_screen=True, mouse_support=True,
                          color_depth=ColorDepth.TRUE_COLOR if os.environ.get("COLORTERM") in ("truecolor", "24bit") else None,
                          refresh_interval=0.25, style=Style([]))
        app.ttimeoutlen = app.timeoutlen = 0.05
        return app

    def paste(s):
        # shortcut: Wayland clipboard only (wl-paste); add xclip for X11 sessions
        try:
            types = subprocess.run(["wl-paste", "--list-types"], capture_output=True, text=True, timeout=3).stdout.split()
            mt = next((t for t in types if t.startswith("image/")), None)
            data = subprocess.run(["wl-paste", "-n"] + (["-t", mt] if mt else []), capture_output=True, timeout=5).stdout
        except (OSError, subprocess.TimeoutExpired):
            return
        if mt:
            s.attach(data, mt)
        else:
            s.input.insert_text(data.decode(errors="replace"))

    def attach(s, data, mt):
        s.img_n += 1
        s.images[str(s.img_n)] = f"data:{mt};base64,{base64.b64encode(data).decode()}"
        s.input.insert_text(f"[Image #{s.img_n}]")

    # ----- commands
    def submit(s, text):
        if not text:
            return
        if text.startswith("/"):
            return s.command(text)
        if re.sub(r"[^a-z ]", "", text.lower()).strip() == "why is the whale sad":
            on, line = peak_line()
            s.add({"k": "user", "text": text})
            s.add({"k": "text", "text": "Peak hours. API prices are **2×** right now and the whale can feel every token. " + line.split(" · ")[-1].replace("calms", "It calms down at")
                   if on else "It isn't sad right now, it's off-peak and everything is half price. But it knows. " + line.split(" · ")[-1].replace("2× peak starts", "Peak comes back")})
            return s.set_pet("sad", "peak hours" if on else "peak is coming")
        if s.busy:
            s.queue.append(text)
        else:
            s.start(text)

    def command(s, text):
        cmd, _, arg = text.partition(" ")
        arg = arg.strip()
        if cmd == "/model":
            if not arg:
                s.picker = {"i": 0, "more": False, "effort": [x[1] for x in EFFORT].index(s.conf.get("effort", ""))}
                if not s.models:
                    threading.Thread(target=s.load_models, daemon=True).start()
                return
            s.conf["model"] = arg
            save_conf(s.conf)
            s.note(f"Set model to {pretty(arg)} ({arg})")
        elif cmd in ("/new", "/resume", "/clear"):
            if s.busy:
                return s.note("Busy; try again when the turn ends")
            if cmd == "/clear":
                with contextlib.suppress(OSError):
                    os.remove(f"{SESSIONS}/{s.sid}.json")
                s.msgs = []
            s.save_session()
            if cmd != "/resume":
                return s.load_session({})
            threading.Thread(target=s.resume_menu, daemon=True).start()
        elif cmd == "/rename":
            if not arg.strip():
                return s.note("Usage: /rename <name>")
            s.name = arg.strip()
            s.save_session()
            s.note(f"Renamed to {s.name}")
        elif cmd == "/compact":
            if s.busy or not s.msgs:
                return s.note("Nothing to compact" if not s.msgs else "Busy; try again when the turn ends")
            s.busy, s.t0, s.tok, s.phase = True, time.time(), 0, "compacting"
            s.set_pet("compacting")
            threading.Thread(target=s.compact, daemon=True).start()
        elif cmd == "/commit":
            prompt = ("Create a git commit for the current changes. Run git status, git diff (staged and unstaged) and git log -5 --oneline to match "
                      "the repo's message style. Stage only the files that belong to this change; never stage secrets (.env, keys, credentials). "
                      "Write a concise message: a short summary line, then a body only if it adds the why. Commit with a heredoc so formatting is kept. "
                      "Do not push, amend, or use --no-verify. If there is nothing to commit, say so. Report the commit hash and summary."
                      + (f"\n\nUser hint for the message: {arg}" if arg else ""))
            s.queue.append((text, prompt)) if s.busy else s.start(text, prompt)
        elif cmd == "/usage":
            s.usage()
        elif cmd == "/cost":
            s.note(f"Context: {s.ctx:,} tokens · Output this session: {s.out_total:,} tokens · Cost: ${s.cost:.4f} · Model: {s.conf['model']}")
        elif cmd == "/pet":
            if arg in PET_DEMO:
                s.pet_day, s.show_pet = datetime.date(*PET_DEMO[arg]), True
                s.set_pet("idle")
            elif arg in EVENTS:
                s.set_pet("idle")
                s.pet["event"], s.show_pet = arg, True
                threading.Timer(12, lambda: s.pet.pop("event", None)).start()
            elif arg in ("off", "today"):
                s.pet_day = None
            elif arg:
                s.note("usage: /pet [" + "|".join(list(PET_DEMO) + list(EVENTS)) + "|today]")
            else:
                s.show_pet = not s.show_pet
        elif cmd == "/cua":
            if arg in ("on", "off"):
                s.conf["cua"] = arg == "on"
                save_conf(s.conf)
                if arg == "on":
                    try:
                        n = len(s.ensure_cua().tools)
                        s.note(f"Computer use on · cua-driver · {len(CUA_ACTIONS)} actions")
                    except Exception as e:
                        s.conf["cua"] = False
                        save_conf(s.conf)
                        s.note(f"Computer use failed: {e}", f"fg:{RED}")
                else:
                    if s.cua_mcp:
                        s.cua_mcp.stop()
                        s.cua_mcp = None
                    s.note("Computer use off")
            else:
                s.note(f"Computer use is {'on' if s.conf.get('cua') else 'off'} · /cua on|off")
        elif cmd == "/help":
            s.note("\n".join(f"{c:<10} {d}" for c, d in CMDS) +
                   "\n\nenter send · alt+enter / ctrl+j newline · shift+tab permission mode · esc interrupt · ctrl+b background a running command"
                   "\nclick a tool call or thinking to expand · wheel / pgup / pgdn scroll · ctrl+end bottom · ctrl+p pet")
        elif cmd in ("/exit", "/quit"):
            s.app.exit()
        elif cmd == "/mcp":
            s.mcp_cmd(arg)
        elif cmd == "/plugin":
            s.plugin_cmd(arg)
        elif cmd in s.ext:
            desc, body, src, root, kind = s.ext[cmd]
            body = body.replace("$ARGUMENTS", arg) if "$ARGUMENTS" in body else body + (f"\n\nARGUMENTS: {arg}" if arg else "")
            if root:
                body += f"\n\nBase directory for this {kind}: {root}"
            prompt = f"<command-name>{cmd}</command-name>\n{body}"
            s.queue.append((text, prompt)) if s.busy else s.start(text, prompt)
        else:
            s.note(f"Unknown command {cmd}", f"fg:{RED}")

    def load_ext(s):
        s.ext, servers = {}, dict(s.conf.get("mcp", {}))
        for plug, root in [("", HOME)] + list(plugin_roots()):
            pre = f"/{plug}:" if plug else "/"
            for f in glob.glob(f"{root}/skills/*/SKILL.md"):
                meta, body = front(f)
                s.ext[pre + meta.get("name", os.path.basename(os.path.dirname(f)))] = (meta.get("description", ""), body, plug or "user", os.path.dirname(f), "skill")
            for f in glob.glob(f"{root}/commands/*.md"):
                meta, body = front(f)
                s.ext[pre + os.path.basename(f)[:-3]] = (meta.get("description", body.strip().split("\n")[0][:80]), body, plug or "user", "", "command")
            if plug and os.path.exists(f"{root}/.mcp.json"):
                try:
                    cfg = json.load(open(f"{root}/.mcp.json"))
                    for n, c in cfg.get("mcpServers", cfg).items():
                        if isinstance(c, dict) and (c.get("command") or c.get("url")):
                            servers.setdefault(n, {**c, "_root": root})
                except (OSError, ValueError):
                    pass
        for n in [n for n in s.servers if n not in servers]:
            s.servers.pop(n).stop()
        for n, c in servers.items():
            if n not in s.servers:
                m = s.servers[n] = Mcp(n, {k: v for k, v in c.items() if k not in ("_root", "type")}, c.get("_root", ""))
                threading.Thread(target=lambda m=m: (m.start(), s.app.invalidate()), daemon=True).start()

    def specs(s):
        s.mcp_tools = {mcp_name(n, t["name"]): (m, t) for n, m in list(s.servers.items()) for t in m.tools}
        extra = [{"type": "function", "function": {"name": k, "description": (t.get("description") or "")[:1024],
                  "parameters": t.get("inputSchema") or {"type": "object", "properties": {}}}} for k, (m, t) in s.mcp_tools.items()]
        s.mcp_tools = {k: (m, t["name"]) for k, (m, t) in s.mcp_tools.items()}
        skills = {c[1:]: v[0] for c, v in s.ext.items() if v[4] == "skill"}
        if skills:
            extra.append(spec("Skill", "Load a skill's instructions before doing a task it covers. Available skills:\n" +
                              "\n".join(f"- {k}: {d[:200]}" for k, d in skills.items()), ["skill"], skill=("string", "skill name"), args=("string", "optional arguments")))
        if s.conf.get("effort") == "ultra":
            extra.append(spec("Agent", "Launch a sub-agent that works on its own with the same tools and returns one final report. "
                              "Put several Agent calls in one step to run them in parallel: at most 5 at once, more (hard max 10) only "
                              "when the user explicitly asks for that many. Use for independent research, "
                              "exploration, or side tasks; give each a complete, self-contained prompt.", ["description", "prompt"],
                              description=("string", "3-5 word label"), prompt=("string", "the full task")))
        if s.mode == 1:
            extra.append(spec("ExitPlanMode", "Present your finished plan to the user for approval. Call only after investigating thoroughly.",
                              ["plan"], plan=("string", "the complete step-by-step plan in markdown")))
        if s.conf.get("cua"):
            extra.append(spec("Computer", "Control the user's desktop (vision-based Computer Use via cua-driver). Call with action and an args object. "
                              "Screenshots return as images you can see. Actions:\n" + "\n".join(f"- {k}: {v}" for k, v in CUA_ACTIONS.items()) +
                              "\nStart with get_desktop_state or get_window_state, then act. Prefer element_token from get_window_state; "
                              "if background input fails, retry with delivery_mode foreground.", ["action"],
                              action=("string", "action name"), args=("object", "arguments object for the action")))
        return SPECS + extra

    def mcp_cmd(s, arg):
        sub, _, rest = arg.partition(" ")
        conf = s.conf.setdefault("mcp", {})
        if sub == "add":
            parts = rest.split()
            if len(parts) < 2:
                return s.note("usage: /mcp add <name> <command args…|url>")
            conf[parts[0]] = {"url": parts[1]} if parts[1].startswith("http") else {"command": parts[1], "args": parts[2:]}
        elif sub == "remove":
            if conf.pop(rest.strip(), None) is None:
                return s.note(f"no MCP server {rest.strip()} in config")
        elif sub == "import":
            got = json.load(open(os.path.expanduser("~/.claude.json"))).get("mcpServers", {})
            conf.update({n: {k: v for k, v in c.items() if k != "type"} for n, c in got.items()})
            s.note(f"Imported {len(got)} MCP servers from Claude Code: {', '.join(got)}")
        elif sub:
            return s.note("usage: /mcp [add <name> <cmd|url> | remove <name> | import]")
        if sub:
            save_conf(s.conf)
            s.load_ext()
            return s.note("Connecting… run /mcp to see status")
        rows = [f"{'✔' if m.tools else '✘' if m.err else '…'} {n}  {len(m.tools)} tools" + (f"  {m.err[:80]}" if m.err else "")
                for n, m in s.servers.items()]
        s.note("\n".join(rows) or "No MCP servers · /mcp add <name> <cmd|url> or /mcp import")

    def plugin_cmd(s, arg):
        sub, _, rest = arg.partition(" ")
        rest = rest.strip()
        os.makedirs(PLUGINS, exist_ok=True)
        if sub == "install" and rest:
            dst = f"{PLUGINS}/{os.path.basename(rest.rstrip('/')).removesuffix('.git')}"
            if os.path.isdir(os.path.expanduser(rest)):
                os.symlink(os.path.abspath(os.path.expanduser(rest)), dst)
            else:
                r = subprocess.run(["git", "clone", "--depth", "1", rest, dst], capture_output=True, text=True)
                if r.returncode:
                    return s.note(f"git clone failed: {r.stderr.strip()[-300:]}", f"fg:{RED}")
        elif sub == "remove" and rest:
            p = f"{PLUGINS}/{rest}"
            if os.path.islink(p):
                os.unlink(p)
            elif os.path.isdir(p):
                shutil.rmtree(p)
            else:
                return s.note(f"no plugin {rest}")
        elif sub == "import":
            n = 0
            for d in glob.glob(os.path.expanduser("~/.claude/plugins/cache/*/*")):
                dst = f"{PLUGINS}/{os.path.basename(d)}"
                if not os.path.lexists(dst):
                    os.symlink(d, dst)
                    n += 1
            s.note(f"Linked {n} Claude Code plugins (skills, commands and MCP servers; hooks and LSPs are not supported)")
        elif sub:
            return s.note("usage: /plugin [install <git-url|path> | remove <name> | import]")
        if sub:
            s.load_ext()
        rows = []
        for plug, root in plugin_roots():
            k = [v[4] for v in s.ext.values() if v[2] == plug]
            rows.append(f"{plug}  {k.count('skill')} skills · {k.count('command')} commands")
        s.note("\n".join(rows) or "No plugins · /plugin install <git-url|path> or /plugin import")

    def resume_menu(s):
        ago = lambda t: f"{int((time.time() - t) // 86400)}d" if time.time() - t > 86400 else f"{int((time.time() - t) // 3600)}h" if time.time() - t > 3600 else f"{int((time.time() - t) // 60)}m"
        while True:
            got = sorted(glob.glob(f"{SESSIONS}/*.json"), key=os.path.getmtime, reverse=True)
            got = [json.load(open(f)) for f in got if os.path.basename(f) != f"{s.sid}.json"][:9]
            if not got:
                return s.note("No previous chats")
            title = lambda g: re.sub(r"\s+", " ", g["title"]).lstrip("# ").strip() or "chat"
            opts = [(title(g), f"{ago(g['t']) + ' ago':>8}  {num(g['tot_tokens']):>7} tok  {'$' + format(g['cost'], '.4f'):>9}") for g in got] + ["Cancel"]
            i = s.request("Resume which chat? (right-click to delete)", opts, rclick=True)
            if not isinstance(i, tuple):
                return i < len(got) and s.load_session(got[i])
            if i[1] < len(got) and s.request(f"Delete “{title(got[i[1]])[:60]}” for good?", ["Delete", "Cancel"]) == 0:
                with contextlib.suppress(OSError):
                    os.remove(f"{SESSIONS}/{got[i[1]]['id']}.json")

    def save_session(s):
        if not s.msgs:
            return
        title = s.name or next((b["text"] for b in s.blocks if b["k"] == "user"), "chat")
        os.makedirs(SESSIONS, exist_ok=True)
        with open(os.open(f"{SESSIONS}/{s.sid}.json", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            json.dump({"id": s.sid, "title": title, "name": s.name, "t": time.time(), "cwd": s.tools.cwd, "blocks": s.blocks, "msgs": s.msgs,
                       **{k: getattr(s, k) for k in SAVED}}, f, default=str)

    def load_session(s, g):
        s.sid, s.name = g.get("id") or time.strftime("%Y%m%d-%H%M%S"), g.get("name", "")
        s.blocks, s.msgs = g.get("blocks") or [{"k": "header"}], g.get("msgs", [])
        for k in SAVED:
            setattr(s, k, g.get(k, 0))
        s.images, s.banked = {}, (s.cost, s.tot_tokens)
        if g.get("cwd") and os.path.isdir(g["cwd"]):
            s.tools.cwd = g["cwd"]
        s.set_pet("hi")
        if g:
            s.note(f"Resumed · ${s.cost:.4f} · {s.tot_tokens / 1000:.1f}k tokens · {s.turns} turn{'s' * (s.turns != 1)}")
        s.app.invalidate()

    def bank(s):
        dc, dt = s.cost - s.banked[0], s.tot_tokens - s.banked[1]
        s.banked = (s.cost, s.tot_tokens)
        s.life["tokens"] += dt
        s.life["cost"] += dc
        if peak_state()[0]:
            s.life["peak_tokens"] += dt
            s.life["peak_cost"] += dc
        try:
            json.dump({"date": str(datetime.date.today()), "tools": s.today, "life": s.life}, open(s.stats_path, "w"), indent=1)
        except OSError:
            pass

    def usage(s):
        L = s.life
        k = lambda n: f"{n / 1e6:.2f}M" if n >= 1e6 else f"{n / 1e3:.1f}k"
        pct = lambda a, b: f"{100 * a / b:.0f}%" if b else "0%"
        on, line = peak_line()
        s.note(f"Lifetime usage since {L['since']}\n"
               f"  tokens   {k(L['tokens']):>9}   in peak {k(L['peak_tokens'])} ({pct(L['peak_tokens'], L['tokens'])})\n"
               f"  cost     {'$%.4f' % L['cost']:>9}   in peak ${L['peak_cost']:.4f} ({pct(L['peak_cost'], L['cost'])})"
               f"   · off-peak saved you ${L['cost'] - L['peak_cost']:.4f}\n"
               f"  turns    {L['turns']:>9}\n"
               f"  session  {k(s.tot_tokens):>9}   ${s.cost:.4f}\n"
               f"  now      {line}", f"fg:{RED}" if on else DIM)

    def compact(s):
        try:
            s.compact_now(manual=True)
            s.set_pet("done", "context compacted")
        except Exception as e:
            s.note(f"Compact failed: {e}", f"fg:{RED}")
            s.set_pet("oops", "compact failed")
        s.busy = False
        s.bank()
        s.app.invalidate()

    def compact_now(s, manual=False):
        limit = s.conf.get("compact_at", 400_000)
        before = sum(map(mtok, s.msgs))
        for m in s.msgs:
            c = m.get("content")
            if m["role"] == "tool" and isinstance(c, str) and len(c) > 8192:
                m["content"] = c[:4096] + PRUNE_MARKER + c[-1024:]
        cut = before - sum(map(mtok, s.msgs))
        if not manual and s.ctx - cut < limit * 0.9:
            s.ctx -= cut
            return s.note(f"✻ Pruned old tool output · {(s.ctx + cut) // 1000}k → {s.ctx // 1000}k tokens", f"fg:{BLUE}")
        acc, keep = 0, len(s.msgs)
        for i in range(len(s.msgs) - 1, -1, -1):
            acc += mtok(s.msgs[i])
            keep = i
            if acc >= limit * 0.16:
                break
        while keep > 0 and s.msgs[keep]["role"] == "tool":
            keep -= 1
        if keep <= 0:
            if not manual:
                return
            keep = len(s.msgs)
        phase, s.phase = s.phase, "compacting"
        s.set_pet("compacting")
        body = {"model": s.conf["model"], "tools": s.specs(), "max_tokens": 65536,
                "messages": [{"role": "system", "content": s.system()}] + s.msgs[:keep] + [{"role": "user", "content": COMPACT_INSTRUCTION}]}
        r = requests.post(s.conf["base"].rstrip("/") + "/chat/completions", json=body,
                          headers={"Authorization": f"Bearer {s.conf['key']}"}, timeout=600)
        if r.status_code != 200:
            raise RuntimeError(f"{r.status_code} {r.text[:400]}")
        j = r.json()
        u = j.get("usage") or {}
        s.cost += float(u.get("cost") or (j.get("x_nanogpt_pricing") or {}).get("costUsd") or s.price(u.get("prompt_tokens", 0), u.get("completion_tokens", 0)))
        summary = re.sub(r"(?s)<think>.*?</think>", "", j["choices"][0]["message"].get("content") or "").strip()
        if not summary:
            raise RuntimeError("summarization produced no text summary content")
        tail = s.msgs[keep:]
        s.msgs = [{"role": "user", "content": f"{CHECKPOINT}\n\n<compacted-summary>\n{summary}\n</compacted-summary>"}] + \
                 ([{"role": "assistant", "content": "Continuing."}] if tail and tail[0]["role"] == "user" else []) + tail
        s.ctx = sum(map(mtok, s.msgs))
        s.phase = phase
        s.note(f"✻ Conversation compacted · {before // 1000}k → {s.ctx // 1000}k tokens", f"fg:{BLUE}")

    # ----- agent loop
    def system(s):
        return (f"You are DeepSeek, an agentic coding assistant running in a terminal on the user's machine. "
                f"Tools: Bash (persistent working directory), Read, Write, Edit, WebSearch, WebFetch, plus MCP tools and skills. Use WebSearch for anything recent or unknown. Inspect before changing, verify by running code, "
                f"prefer Edit over rewriting files, and be concise. "
                f"Code style: the smallest code with the same functionality is best; never write code comments, no matter what. "
                f"You run directly on the user's real PC, not a sandbox: you may install packages, edit dotfiles, and add shell aliases "
                f"(put them in ~/.bashrc or ~/.zshrc; the user's aliases are loaded into Bash). "
                + ("The user granted sudo for this session: use `sudo -n <cmd>` (never interactive sudo). " if SUDO else
                   "The user did NOT grant sudo: never run sudo; if root is needed, give the user the exact command to run. ") +
                f"Git: commit only when asked; never push, force-push, reset --hard, rebase, amend, delete branches or skip hooks unless the user "
                f"explicitly asks; never commit secrets; if on the default branch and asked to commit work, that is fine, but ask before pushing.\nWorking directory: {s.tools.cwd}\nOS: {platform.platform()}\n"
                f"Date: {datetime.date.today()}" + (" Computer use is ON: the Computer tool can see and control the user's desktop (screenshots come back as images). "
                "Use it when the user asks to operate GUI apps or the screen; inspect first, verify after acting." if s.conf.get("cua") else "") +
                (lambda t: f"\n\nUser instructions ({INSTRUCTIONS}) — follow these:\n{t}" if t else "")(read_instructions()) +
                "".join(f"\n\nMCP {n}: {m.guide.get('instructions')}" for n, m in s.servers.items() if m.tools and m.guide.get("instructions")) + ("\n\nPLAN MODE IS ON. Think thoroughly and do not modify anything: no Write or Edit, "
                "and Bash only for read-only inspection. Investigate the problem completely (code, docs, web), work out the root cause or "
                "the full design, then call ExitPlanMode with a detailed step-by-step plan." if s.mode == 1 else ""))

    def start(s, text, prompt=None):
        Placeholder.tip = random.choice([x for x in TIPS if x != Placeholder.tip])
        if isinstance(text, tuple):
            text, prompt = text
        s.user_msg(text, prompt)
        s.turn = {"cancel": False, "done": False}
        s.busy, s.t0, s.tok, s.ntools, s.phase, s.req0 = True, time.time(), 0, 0, "thinking", 0
        s.turns, s.turn_cost0 = s.turns + 1, s.cost
        s.turn_start = len(s.blocks)
        s.view.offset = 0
        s.set_pet("thinking")
        threading.Thread(target=s.run, args=(s.turn,), daemon=True).start()

    def user_msg(s, text, prompt=None, pre=""):
        s.add({"k": "user", "text": text})
        imgs = [s.images[n] for n in re.findall(r"\[Image #(\d+)\]", text) if n in s.images]
        text = pre + (prompt or text)
        s.msgs.append({"role": "user", "content": [{"type": "text", "text": text}] +
                       [{"type": "image_url", "image_url": {"url": u}} for u in imgs] if imgs else text})

    def job_done(s, n):
        p, command, log = s.tools.jobs[n]
        if not s.app.is_running:
            return
        msg = (f"⏺ background job {n} exited {p.returncode}: {command[:80]}",
               f"[Background job {n} exited with code {p.returncode}: {command}]\n{s.tools.log(log)[-4000:].rstrip() or '(no output)'}")
        with s.lock_mu:
            s.queue.append(msg) if s.busy else s.start(msg)
        s.app.invalidate()

    def interrupt(s):
        s.cancel = True
        s.tools.kill()
        s.input.text = "\n".join([s.input.text] * bool(s.input.text) + [q for q in s.queue if isinstance(q, str)])
        s.queue.clear()
        s.finish(False)

    def run(s, turn):
        TURN.t = turn
        failed = False
        try:
            for _ in range(200):
                if s.ctx >= s.conf.get("compact_at", 400_000):
                    s.compact_now()
                    s.set_pet("thinking")
                content, reasoning, calls = s.stream()
                if s.cancel:
                    break
                msg = {"role": "assistant", "content": content}
                if s.send_reasoning and reasoning:
                    msg["reasoning_content"] = reasoning
                if calls and not s.cancel:
                    msg["tool_calls"] = [{"id": c["id"] or f"call_{i}", "type": "function",
                                          "function": {"name": c["name"], "arguments": c["args"] or "{}"}} for i, c in enumerate(calls)]
                if content or msg.get("tool_calls"):
                    s.msgs.append(msg)
                if s.cancel or not msg.get("tool_calls"):
                    break
                res = s.execute_calls(msg["tool_calls"])
                if s.cancel:
                    break
                for tc in msg["tool_calls"]:
                    s.msgs.append({"role": "tool", "tool_call_id": tc["id"], "content": tool_content(res.get(tc["id"], "error: tool produced no result"))})
                while s.queue and not s.cancel and isinstance(s.queue[0], str):
                    s.user_msg(s.queue.pop(0), pre="[Sent by the user while you were working. Take it into account from here on: "
                               "adjust the current task if it changes it, otherwise finish what you are doing and then handle it.]\n")
                if s.cancel:
                    break
        except Exception as e:
            if s.cancel:
                return
            failed = True
            s.note(f"API Error: {e}", f"fg:{RED}")
            s.set_pet("oops", str(e)[:40])
        s.finish(failed)

    def stream(s):
        s.msgs[:] = heal(s.msgs)
        body = {"model": s.conf["model"], "messages": [{"role": "system", "content": s.system()}] + s.msgs,
                "tools": s.specs(), "stream": True, "stream_options": {"include_usage": True}}
        eff = "max" if s.mode == 1 else s.conf.get("effort")
        if eff not in ("", None, "ultra") and not s.no_effort:
            body["reasoning_effort"] = eff
        est = sum(map(mtok, body["messages"])) + 600
        s.req0, s.live = s.tok, s.price(est, 0)
        r = requests.post(s.conf["base"].rstrip("/") + "/chat/completions", json=body, stream=True, timeout=(20, 600),
                          headers={"Authorization": f"Bearer {s.conf['key']}"})
        if r.status_code != 200:
            err = r.text[:600]
            if r.status_code == 400 and "reasoning_effort" in err and not s.no_effort:
                s.no_effort = True
                return s.stream()
            if r.status_code == 400 and "reasoning_content" in err and not s.send_reasoning:
                s.send_reasoning = True
                return s.stream()
            raise RuntimeError(f"{r.status_code} {err}")
        r.encoding = "utf-8"
        st = {"text": None, "think": None, "content": "", "reasoning": "", "in_think": False}
        calls = {}

        def think(t):
            if not st["think"] or st["think"].get("t1"):
                st["think"] = s.add({"k": "think", "text": "", "t0": time.time()})
            st["think"]["text"] += t
            st["reasoning"] += t
            s.phase = "thinking"

        def text(t):
            if not t:
                return
            if st["think"] and not st["think"].get("t1"):
                st["think"]["t1"] = time.time()
            if not st["text"]:
                if not t.strip():
                    return
                st["text"] = s.add({"k": "text", "text": ""})
            st["text"]["text"] += t
            st["content"] += t
            s.phase = "responding"

        for raw in r.iter_lines(decode_unicode=True):
            if s.cancel:
                r.close()
                break
            if not raw or not raw.startswith("data:"):
                continue
            d = raw[5:].strip()
            if d == "[DONE]":
                break
            try:
                j = json.loads(d)
            except ValueError:
                continue
            if j.get("usage"):
                u = j["usage"]
                s.ctx = u.get("total_tokens") or (u.get("prompt_tokens", 0) + u.get("completion_tokens", 0))
                pt, ct = u.get("prompt_tokens", 0), u.get("completion_tokens", 0)
                cache = u.get("cache_read_input_tokens") or (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
                exact = u.get("cost") or (j.get("x_nanogpt_pricing") or {}).get("costUsd")
                s.cost += float(exact) if exact is not None else s.price(pt, ct, cache)
                s.out_total += ct
                s.tot_tokens += pt + ct
                s.prompt_total += pt
                s.cache_total += cache
                s.live, s.req0 = 0.0, s.tok
                continue
            for ch in j.get("choices") or []:
                dl = ch.get("delta") or {}
                rc = dl.get("reasoning_content") or dl.get("reasoning")
                if rc:
                    think(rc)
                    s.tok += len(rc) / 4
                buf = dl.get("content") or ""
                s.tok += len(buf) / 4
                while buf:
                    tag = "</think>" if st["in_think"] else "<think>"
                    i = buf.find(tag)
                    part, buf = (buf, "") if i < 0 else (buf[:i], buf[i + len(tag):])
                    (think if st["in_think"] else text)(part) if part else None
                    if i >= 0:
                        st["in_think"] = not st["in_think"]
                for tc in dl.get("tool_calls") or []:
                    c = calls.setdefault(tc.get("index", len(calls)), {"id": "", "name": "", "args": ""})
                    f = tc.get("function") or {}
                    c["id"] = tc.get("id") or c["id"]
                    n = f.get("name") or ""
                    c["name"] = n if (not c["name"] or c["name"] in VERB) and n else c["name"] + n
                    c["args"] += f.get("arguments") or ""
                    s.tok += len(f.get("arguments") or "") / 4
                    s.phase, s.verb = f"running {c['name']}", "Coding" if c["name"] in ("Write", "Edit") else action(c["name"], c["args"])
            if s.req0 != s.tok:
                s.live = s.price(est, s.tok - s.req0)
            s.app.invalidate()
        if st["think"] and not st["think"].get("t1"):
            st["think"]["t1"] = time.time()
        return st["content"], st["reasoning"], list(calls.values())

    def subagent(s, a, b):
        s.agents += 1
        msgs = [{"role": "system", "content": s.system() + "\nYou are a sub-agent. Do the task, then reply with a concise final report: "
                 "the parent sees only that report."}, {"role": "user", "content": a.get("prompt", "")}]
        try:
            for _ in range(60):
                if s.cancel:
                    return "interrupted by user"
                tools = [t for t in s.specs() if t["function"]["name"] != "Agent"]
                r = requests.post(s.conf["base"].rstrip("/") + "/chat/completions", json={"model": s.conf["model"], "messages": msgs, "tools": tools},
                                  headers={"Authorization": f"Bearer {s.conf['key']}"}, timeout=600)
                if r.status_code != 200:
                    raise RuntimeError(f"{r.status_code} {r.text[:300]}")
                j = r.json()
                u = j.get("usage") or {}
                pt, ct = u.get("prompt_tokens", 0), u.get("completion_tokens", 0)
                cache = u.get("cache_read_input_tokens") or (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
                s.cost += float(u.get("cost") or (j.get("x_nanogpt_pricing") or {}).get("costUsd") or s.price(pt, ct, cache))
                s.tot_tokens += pt + ct
                s.out_total += ct
                s.prompt_total += pt
                s.cache_total += cache
                m = j["choices"][0]["message"]
                msg = {"role": "assistant", "content": m.get("content") or ""}
                if m.get("reasoning_content"):
                    msg["reasoning_content"] = m["reasoning_content"]
                if m.get("tool_calls"):
                    msg["tool_calls"] = m["tool_calls"]
                msgs.append(msg)
                if not m.get("tool_calls"):
                    return re.sub(r"(?s)<think>.*?</think>", "", m.get("content") or "").strip() or "(no report)"
                for tc in m["tool_calls"]:
                    msgs.append({"role": "tool", "tool_call_id": tc["id"], "content": tool_content(s.execute(tc["function"], b))})
            return "sub-agent stopped after 60 steps"
        finally:
            s.agents -= 1

    def execute_calls(s, tcs):
        res = {}

        turn = s.cur()

        def work(tc):
            TURN.t = turn
            res[tc["id"]] = s.execute(tc["function"])

        seq = [tc for tc in tcs if tc["function"]["name"] == "Bash"]
        par = [tc for tc in tcs if tc["function"]["name"] not in ("Bash", "ExitPlanMode")]
        room = agent_cap(s.msgs) - s.agents
        for tc in [tc for tc in par if tc["function"]["name"] == "Agent"][max(0, room):]:
            par.remove(tc)
            res[tc["id"]] = f"not launched: at most {agent_cap(s.msgs)} sub-agents may run at once (5 by default; the user can allow up to 10 by asking)"
        last = [tc for tc in tcs if tc["function"]["name"] == "ExitPlanMode"]
        ts = [threading.Thread(target=work, args=(tc,)) for tc in par]
        for t in ts:
            t.start()
        for tc in seq:
            res[tc["id"]] = s.execute(tc["function"])
        while any(t.is_alive() for t in ts) and not s.cancel:
            time.sleep(0.05)
        for tc in last:
            res[tc["id"]] = s.execute(tc["function"])
        return res

    def execute(s, fn, parent=None):
        name = fn["name"]
        try:
            args = json.loads(fn["arguments"] or "{}")
        except ValueError as e:
            args, bad = {}, e
        else:
            bad = None
        b = {"k": "tool", "name": name, "args": args, "out": "", "status": "run"}
        if s.cancel:
            return "interrupted by user"
        with s.lock_mu:
            s.ntools += 1
            s.today += 1
        if parent:
            parent["out"] += f"{SHOWN(name)}({tool_label(b)[:90]})\n"
            s.app.invalidate()
        else:
            s.add(b)
            s.phase, s.verb = f"running {name}", action(name, args.get("command", ""))
            s.set_pet("working", tool_label(b) or name, name)
        if s.cancel:
            b.update(status="err", out="Interrupted")
            return "interrupted by user"
        if bad or (name not in VERB and name not in ("Skill", "ExitPlanMode") and name not in s.mcp_tools) or (name == "Agent" and parent):
            b.update(status="err", out=f"invalid arguments: {bad}" if bad else f"unknown tool {name}")
            return b["out"]
        if s.mode == 1 and name in ("Write", "Edit"):
            b.update(status="err", out="Blocked: plan mode is read-only")
            return "Plan mode is on: do not modify anything. Finish investigating, then call ExitPlanMode with your full plan."
        imgs = []
        try:
            if name == "ExitPlanMode":
                s.add({"k": "text", "text": "**Plan**\n\n" + args.get("plan", "")})
                if s.request("Ready to code?", ["Yes, switch to bypass permissions and build it", "No, keep planning (esc)"]) == 0:
                    s.mode = 0
                    out = "The user approved the plan. Plan mode is off: implement the whole plan now and verify it works."
                else:
                    s.cancel = True
                    out = "The user wants to keep planning. Stop and wait for their feedback."
            elif name == "Agent":
                out = s.subagent(args, b)
            elif name in s.mcp_tools:
                srv, tool = s.mcp_tools[name]
                out = srv.call(tool, args)
            elif name == "Skill":
                v = s.ext.get("/" + args.get("skill", "").lstrip("/"))
                if not v:
                    raise ValueError(f"unknown skill {args.get('skill')}")
                out = v[1] + (f"\n\nBase directory for this skill: {v[3]}" if v[3] else "") + (f"\n\nARGUMENTS: {args['args']}" if args.get("args") else "")
            elif name == "Computer":
                if not s.conf.get("cua"):
                    raise RuntimeError("Computer use is off; run /cua on first")
                out, imgs = s.computer(args)
                if imgs:
                    out += f"\n[{len(imgs)} screenshot image{'s' if len(imgs) != 1 else ''}]"
            else:
                fn = getattr(s.tools, name)
                if name in ("Read", "Write", "Edit") and args.get("file_path"):
                    with s.path_lock(s.tools.path(args["file_path"])):
                        out = fn(**args)
                else:
                    out = fn(**args)
                if isinstance(out, dict):
                    out, imgs = out["text"], out["images"]
                    if s.conf["model"] == "deepseek-v4-pro":
                        out, imgs = out.replace("attached", "not shown: DeepSeek V4 Pro has no vision; ask the user to /model deepseek-flash"), []
                if name in ("WebSearch", "WebFetch") and s.tools.ds:
                    s.cost += 0.00075
            b.update(status="ok", out=out)
        except Exception as e:
            out, imgs = f"Error: {e}", []
            b.update(status="err", out=str(e) if s.cancel is False else "Interrupted")
        s.app.invalidate()
        out = out if len(out) < 40000 else out[:20000] + "\n…[truncated]…\n" + out[-15000:]
        return {"text": out, "images": imgs} if imgs else out

    def request(s, title, opts, rclick=False):
        ev = threading.Event()
        s.ask = {"title": title, "opts": opts, "i": 0, "ev": ev, "ans": len(opts) - 1, "rclick": rclick}
        s.set_pet("needs", title)
        s.app.invalidate()
        while not ev.wait(0.2):
            if s.cancel:
                break
        ans, s.ask = s.ask["ans"], None
        s.app.invalidate()
        return ans

    def ask_click(s, i):
        def h(e):
            a = s.ask
            if not a or e.event_type != MouseEventType.MOUSE_UP:
                return NotImplemented
            if e.button == MouseButton.RIGHT and a.get("rclick") and i < len(a["opts"]) - 1:
                a["ans"] = ("del", i)
                a["ev"].set()
            elif e.button == MouseButton.LEFT:
                s.answer(i)
        return h

    def answer(s, i):
        if s.ask and i < len(s.ask["opts"]):
            s.ask["ans"] = i
            s.ask["ev"].set()

    def finish(s, failed):
        if s.cur()["done"]:
            return
        s.cur()["done"] = True
        threading.Timer(0.5, s.save_session).start()
        kids, out, i = [], s.blocks[:s.turn_start], s.turn_start
        for b in s.blocks[s.turn_start:] + [None]:
            if b and b["k"] in ("tool", "think"):
                kids.append(b)
                continue
            if sum(k["k"] == "tool" for k in kids) >= 2:
                out.append({"k": "group", "kids": kids})
            else:
                out.extend(kids)
            kids = []
            if b:
                out.append(b)
        s.blocks = out
        if s.cancel:
            s.note("Interrupted · What should DeepSeek do instead?", f"fg:{RED}")
            s.set_pet("oops", "interrupted")
        elif not failed:
            s.set_pet("done", f"{int(time.time() - s.t0)}s · {s.ntools} tools")
        s.cost += s.live
        s.tot_tokens += int(s.tok - s.req0)
        s.live, s.req0 = 0.0, s.tok
        s.life["turns"] += 1
        s.bank()
        s.agent += time.time() - s.t0
        s.last_cost = s.cost - s.turn_cost0
        s.busy = False
        s.app.invalidate()
        if s.queue:
            s.start(s.queue.pop(0))


def selftest():
    U = lambda *a: datetime.datetime(*a, tzinfo=datetime.timezone.utc)
    assert peak_state(U(2026, 12, 14, 2, 30)) == (True, U(2026, 12, 14, 4))
    assert peak_state(U(2026, 12, 14, 4, 30)) == (False, U(2026, 12, 14, 6))
    assert peak_state(U(2026, 12, 12, 2)) == (False, U(2026, 12, 14, 1))
    assert peak_state(U(2026, 12, 11, 9, 59)) == (True, U(2026, 12, 11, 10))
    D = datetime.date
    assert easter(2026) == D(2026, 4, 5) and easter(2027) == D(2027, 3, 28) and easter(2028) == D(2028, 4, 16)
    assert mood(D(2026, 12, 31))[0] == "party" and mood(D(2027, 1, 4))[0] == "party" and mood(D(2027, 1, 5))[0] == "beanie"
    assert mood(D(2026, 12, 25))[2][0] == "Merry Christmas!" and mood(D(2027, 2, 6))[0] == "cny"
    assert mood(D(2027, 2, 20))[3] == "lantern" and mood(D(2027, 6, 9))[3] == "dragonboat" and mood(D(2027, 3, 10))[3] == "spring"
    assert [action("Bash", c) for c in ("pytest -q", "pip install x", "git commit -m a", "make", "ls -la", "python3 a.py")] == \
        ["Testing", "Installing", "Committing", "Building", "Exploring", "Running"]
    assert action("Edit") == "Coding" and action("mcp__rea__rea") == "Reversing"
    a = {"role": "assistant", "content": "", "tool_calls": [{"id": "x"}, {"id": "y"}]}
    t = lambda i: {"role": "tool", "tool_call_id": i, "content": "ok"}
    u = {"role": "user", "content": "hi"}
    assert [m.get("tool_call_id") for m in heal([a, t("x"), u])] == [None, "x", "y", None]
    assert heal([a, t("x"), t("y"), u]) == [a, t("x"), t("y"), u] and heal([t("z"), u]) == [u] and len(heal([a])) == 3
    assert agent_cap([{"role": "user", "content": "fix it"}]) == 5 and agent_cap([{"role": "user", "content": "use 8 agents"}]) == 8
    assert agent_cap([{"role": "user", "content": "launch 50 sub-agents"}]) == 10 and agent_cap([{"role": "user", "content": "2 agents"}]) == 5
    assert ZODIAC[2026 % 12] == "Horse" and mood(D(2027, 10, 31))[0] == "witch" and "sun" in mood(D(2027, 7, 1))[1]
    assert pretty("deepseek/deepseek-v4.1-flash-1214-uncensored") == "DeepSeek V4.1 Flash Uncensored"
    bar = threading.Barrier(2, timeout=2)

    class X:
        cancel, cur, msgs, agents = False, lambda self: {}, [], 0
        execute = lambda self, fn: (bar.wait(), fn["name"])[1]
    tcs = [{"id": "a", "function": {"name": "Read", "arguments": "{}"}},
           {"id": "b", "function": {"name": "WebFetch", "arguments": "{}"}}]
    assert UI.execute_calls(X(), tcs) == {"a": "Read", "b": "WebFetch"}
    bar = threading.Barrier(5, timeout=2)
    got = UI.execute_calls(X(), [{"id": str(i), "function": {"name": "Agent", "arguments": "{}"}} for i in range(7)])
    assert [got[str(i)] for i in range(5)] == ["Agent"] * 5 and got["6"].startswith("not launched")
    seen = []

    class Y:
        cancel, cur, msgs, agents = False, lambda self: {}, [], 0

        def execute(self, fn):
            if fn["name"] == "Bash":
                seen.append(fn["arguments"])
            return fn["name"]
    tcs = [{"id": "1", "function": {"name": "Bash", "arguments": "1"}},
           {"id": "2", "function": {"name": "Read", "arguments": "{}"}},
           {"id": "3", "function": {"name": "Bash", "arguments": "3"}}]
    assert UI.execute_calls(Y(), tcs) == {"1": "Bash", "2": "Read", "3": "Bash"} and seen == ["1", "3"]
    png = f"/tmp/ds-selftest-{os.getpid()}.png"
    open(png, "wb").write(b"\x89PNG\r\n\x1a\n" + b"\0" * 8)
    assert Tools().Read(png)["images"][0].startswith("data:image/png;base64,")
    os.remove(png)
    assert tool_content({"text": "x", "images": ["data:image/png;base64,a"]})[1]["type"] == "image_url"
    assert pretty("deepseek-ai/DeepSeek-R1-0528") == "DeepSeek R1"
    assert pretty("deepseek/deepseek-v4-flash:thinking") == "DeepSeek V4 Flash Thinking"
    assert [len("".join(t for _, t in l)) for l in wrap([("", "aaaa bbbb cccc")], 10, 2)] == [10, 6]
    assert group_summary([{"k": "tool", "name": "Bash"}] * 2 + [{"k": "tool", "name": "Read"}]) == "Ran 2 shell commands, read 1 file"
    t = Tools()
    done = threading.Event()
    t.on_done = lambda n: done.set()
    assert "job 1" in t.Bash("sleep 0.3; echo bg1", run_in_background=True) and "job 2" in t.Bash("sleep 30", run_in_background=True)
    assert "[running]" in t.BashOutput("1") and done.wait(3) and t.BashOutput("1").endswith("bg1") and "exited 0" in t.BashOutput("1")
    t.KillShell("2")
    assert t.jobs["2"][0].wait(2) == -9
    threading.Timer(0.3, lambda: setattr(t, "detach", True)).start()
    assert "job 3" in t.Bash("sleep 1; echo late") and t.proc is None and t.jobs["3"][0].wait(3) == 0 and t.BashOutput("3").endswith("late")
    t0, errs = time.time(), []

    def safe():
        try:
            t.Bash("sleep 20")
        except RuntimeError as e:
            errs.append(e)
    threading.Timer(0.3, t.kill).start()
    threading.Timer(0.3, t.kill).start()
    with contextlib.suppress(RuntimeError):
        threading.Thread(target=safe).start()
        t.Bash("sleep 20")
    time.sleep(0.2)
    assert time.time() - t0 < 3 and not t.procs and len(errs) == 1
    assert t.Bash("cd /tmp && echo hi") == "hi" and t.cwd == "/tmp"
    try:
        t.Bash("false")
        raise AssertionError
    except RuntimeError as e:
        assert "[exit 1]" in str(e)
    print("ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--selftest"]:
        selftest()
    elif sys.argv[1:2] == ["--mascot"]:
        mascots(sys.argv[2:])
    else:
        load_conf()
        ask_sudo()
        ui = UI()
        try:
            ui.app.run()
        finally:
            ui.save_session()
            for m in ui.servers.values():
                m.stop()
            for p, _, _ in ui.tools.jobs.values():
                with contextlib.suppress(OSError):
                    os.killpg(p.pid, signal.SIGKILL)
            if ui.cua_mcp:
                ui.cua_mcp.stop()
