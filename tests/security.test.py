#!/usr/bin/env python3
"""Runtime resource guards: `python3 tests/security.test.py`.

No outbound network. Local servers cover destination refusal and slow-trickle
deadlines; temporary files/processes cover the filesystem and image decoder.
"""
import http.server
import base64
import contextlib
import importlib.machinery
import importlib.util
import ipaddress
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
loader = importlib.machinery.SourceFileLoader("hodl", os.path.join(ROOT, "bin", "hodl"))
spec = importlib.util.spec_from_loader("hodl", loader)
hodl = importlib.util.module_from_spec(spec)
loader.exec_module(hodl)

failures = []

TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")


def png_chunk(kind, payload):
    body = kind + payload
    return (len(payload).to_bytes(4, "big") + body
            + (zlib.crc32(body) & 0xffffffff).to_bytes(4, "big"))


def grayscale_png(width, height):
    ihdr = (width.to_bytes(4, "big") + height.to_bytes(4, "big")
            + bytes((8, 0, 0, 0, 0)))
    pixels = b"".join(b"\0" + b"\0" * width for _ in range(height))
    return (b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", ihdr)
            + png_chunk(b"IDAT", zlib.compress(pixels)) + png_chunk(b"IEND", b""))


def rgba_png(width, height):
    ihdr = (width.to_bytes(4, "big") + height.to_bytes(4, "big")
            + bytes((8, 6, 0, 0, 0)))
    pixels = b"".join(b"\0" + b"\0\0\0\xff" * width for _ in range(height))
    return (b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", ihdr)
            + png_chunk(b"IDAT", zlib.compress(pixels)) + png_chunk(b"IEND", b""))


NORMALIZED_PNG = rgba_png(1, 1)


def check(label, condition):
    print(("ok   " if condition else "FAIL ") + label)
    if not condition:
        failures.append(label)


def raises(label, exc_type, fn, *args):
    try:
        fn(*args)
    except exc_type:
        check(label, True)
        return
    except Exception as other:  # noqa: BLE001 - the wrong error is still a failure
        check(label + " (raised %s instead)" % type(other).__name__, False)
        return
    check(label + " (did not raise)", False)


def process_state(pid):
    try:
        return open("/proc/%d/stat" % pid).read().split()[2]
    except (OSError, IndexError):
        return "gone"


# ---- addresses the fetcher must refuse -------------------------------------
private = ["127.0.0.1", "10.1.2.3", "192.168.1.1", "172.16.0.1", "169.254.169.254",
           "100.64.0.1", "0.0.0.0", "224.0.0.1", "::1", "fd00::1", "fe80::1", "fec0::1"]
for address in private:
    check("rejects %s" % address, not hodl._is_public(ipaddress.ip_address(address)))

for address in ["8.8.8.8", "1.1.1.1", "104.16.0.1", "2606:4700::1111"]:
    check("allows %s" % address, hodl._is_public(ipaddress.ip_address(address)))

# ---- URL vetting ------------------------------------------------------------
raises("blocks file://", hodl.BlockedAddress, hodl.resolve_public, "file:///etc/passwd")
raises("blocks gopher://", hodl.BlockedAddress, hodl.resolve_public, "gopher://example.com/")
raises("blocks a URL with no host", hodl.BlockedAddress, hodl.resolve_public, "http:///nowhere")
raises("blocks localhost", hodl.BlockedAddress, hodl.resolve_public, "http://localhost:8080/x")
raises("blocks a loopback literal", hodl.BlockedAddress, hodl.resolve_public, "http://127.0.0.1/x")
raises("blocks the metadata address", hodl.BlockedAddress, hodl.resolve_public,
       "http://169.254.169.254/latest/meta-data/")
raises("blocks a LAN address", hodl.BlockedAddress, hodl.resolve_public, "http://192.168.1.1/")
raises("blocks IPv6 loopback", hodl.BlockedAddress, hodl.resolve_public, "http://[::1]:9000/")
raises("blocks HTTPS shared address space", hodl.BlockedAddress,
       hodl.resolve_public, "https://100.64.0.1/")
raises("blocks HTTPS IPv6 site-local space", hodl.BlockedAddress,
       hodl.resolve_public, "https://[fec0::1]/")
raises("blocks URL credentials", hodl.BlockedAddress, hodl.resolve_public,
       "https://user@example.com/image.png")
check("allows a public literal", hodl.resolve_public("https://1.1.1.1/")[0] == "1.1.1.1")
check("thumbnail URLs reject credentials",
      hodl.safe_web_url("https://user@example.com/image.png", https_only=True) == "")

real_getaddrinfo = hodl.socket.getaddrinfo
dns_lookups = []
try:
    def recording_getaddrinfo(node, service, *args, **kwargs):
        dns_lookups.append(node)
        return [(hodl.socket.AF_INET, hodl.socket.SOCK_STREAM, hodl.socket.IPPROTO_TCP,
                 "", ("8.8.8.8", service))]

    hodl.socket.getaddrinfo = recording_getaddrinfo
    pinned_host, pinned_ip = hodl.resolve_public("https://EXAMPLE.com/image.png")
    with hodl.pinned_dns(pinned_host, pinned_ip):
        pinned_result = hodl.socket.getaddrinfo("EXAMPLE.com", 443,
                                                type=hodl.socket.SOCK_STREAM)
        raises("DNS pinning rejects an unexpected hostname", hodl.socket.gaierror,
               hodl.socket.getaddrinfo, "other.example", 443)
    check("DNS pinning ignores hostname case",
          dns_lookups == ["example.com"] and pinned_result[0][4][0] == "8.8.8.8")
finally:
    hodl.socket.getaddrinfo = real_getaddrinfo

# ---- a real local server, which must still be refused -----------------------
class Quiet(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"should never be read")

    def log_message(self, *args):
        pass


server = http.server.HTTPServer(("127.0.0.1", 0), Quiet)
threading.Thread(target=server.serve_forever, daemon=True).start()
local_url = "http://127.0.0.1:%d/" % server.server_address[1]
raises("http_get refuses a live loopback server", hodl.BlockedAddress, hodl.http_get, local_url)
server.shutdown()

# ---- https only -------------------------------------------------------------
raises("blocks plain http", hodl.BlockedAddress, hodl.resolve_public, "http://example.com/x")
check("allows https", hodl.resolve_public("https://1.1.1.1/")[0] == "1.1.1.1")
check("cache_thumb refuses http", hodl.cache_thumb("http://example.com/a.jpg") == "")

# ---- image sniffing ---------------------------------------------------------
check("sniffs jpeg", hodl.sniff_image(b"\xff\xd8\xff\xe0rest") == ".jpg")
check("sniffs png", hodl.sniff_image(b"\x89PNG\r\n\x1a\nrest") == ".png")
check("sniffs gif", hodl.sniff_image(b"GIF89a....") == ".gif")
check("sniffs webp", hodl.sniff_image(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == ".webp")
check("refuses a script pretending to be a jpeg", hodl.sniff_image(b"#!/bin/sh\nrm -rf ~") == "")
check("refuses an svg", hodl.sniff_image(b"<svg xmlns=...>") == "")
check("refuses empty bytes", hodl.sniff_image(b"") == "")
check("accepts a complete bounded normalized png", hodl.normalized_png_info(NORMALIZED_PNG) == (1, 1))
image_bomb = grayscale_png(hodl.MAX_INPUT_IMAGE_DIMENSION + 1, 1)
check("rejects huge normalized png dimensions", hodl.normalized_png_info(image_bomb) is None)
check("rejects a truncated normalized png", hodl.normalized_png_info(NORMALIZED_PNG[:-12]) is None)
animated_png = (NORMALIZED_PNG[:33] + png_chunk(b"acTL", (1).to_bytes(4, "big") + b"\0" * 4)
                + NORMALIZED_PNG[33:])
check("rejects animated normalized png", hodl.normalized_png_info(animated_png) is None)
check("rejects a png with no image data",
      hodl.normalized_png_info(NORMALIZED_PNG[:33] + NORMALIZED_PNG[-12:]) is None)
invalid_pixels = NORMALIZED_PNG[:33] + png_chunk(b"IDAT", b"not-zlib") + NORMALIZED_PNG[-12:]
check("rejects invalid normalized png pixels", hodl.normalized_png_info(invalid_pixels) is None)

# ---- response caps ----------------------------------------------------------
class FakeResponse:
    def __init__(self, body, declared=None):
        self._body = body
        self.headers = {"Content-Length": str(declared)} if declared is not None else {}

    def read(self, size=-1):
        return self._body[:size] if size and size > 0 else self._body


check("cap allows a small body", hodl._read_capped(FakeResponse(b"x" * 10), 1000) == b"x" * 10)
raises("cap catches an oversized body", ValueError, hodl._read_capped, FakeResponse(b"x" * 2000), 1000)
raises("cap catches a lying Content-Length", ValueError, hodl._read_capped,
       FakeResponse(b"x" * 10, declared=999999), 1000)
check("every request is capped by default", hodl.MAX_RESPONSE_BYTES > 0)
check("producer allows bounded output", hodl.output_bytes("x" * 100, 100) == b"x" * 100)
raises("producer refuses oversized output", hodl.OutputTooLarge,
       hodl.output_bytes, "x" * 101, 100)

# ---- private files ----------------------------------------------------------
with tempfile.TemporaryDirectory() as tmp:
    os.environ["HODL_DATA_DIR"] = os.path.join(tmp, "share")
    os.environ["HODL_STATE_DIR"] = os.path.join(tmp, "state")
    hodl.DATA_DIR = os.environ["HODL_DATA_DIR"]
    hodl.STATE_DIR = os.environ["HODL_STATE_DIR"]
    target = os.path.join(hodl.DATA_DIR, "positions.json")
    hodl.atomic_write(target, "{}")
    check("directory is 0700", (os.stat(hodl.DATA_DIR).st_mode & 0o777) == 0o700)
    check("file is 0600", (os.stat(target).st_mode & 0o777) == 0o600)
    os.chmod(target, 0o644)
    hodl.atomic_write(target, "{}")
    check("a rewrite re-tightens the file", (os.stat(target).st_mode & 0o777) == 0o600)

    with open(target, "w") as fh:
        fh.write("x" * 1025)
    raises("refuses an oversized local file", ValueError, hodl.read_text_nofollow, target, 1024)

    fifo = os.path.join(hodl.DATA_DIR, "waiting.json")
    os.mkfifo(fifo, mode=0o600)
    started = time.monotonic()
    raises("rejects a fifo without blocking", hodl.UnsafePath,
           hodl.read_text_nofollow, fifo, 1024)
    check("fifo rejection is immediate", time.monotonic() - started < 1)

    regular = os.path.join(hodl.DATA_DIR, "regular.json")
    linked = os.path.join(hodl.DATA_DIR, "linked.json")
    with open(regular, "w") as fh:
        fh.write("{}")
    os.link(regular, linked)
    raises("rejects a multiply-linked file", hodl.UnsafePath,
           hodl.read_text_nofollow, linked, 1024)

# ---- symlink traps ----------------------------------------------------------
with tempfile.TemporaryDirectory() as tmp:
    hodl.DATA_DIR = os.path.join(tmp, "share")
    hodl.STATE_DIR = os.path.join(tmp, "state")
    os.makedirs(hodl.STATE_DIR, mode=0o700)
    hodl.POSITIONS_FILE = os.path.join(hodl.DATA_DIR, "positions.json")

    # A symlink waiting where the book goes must not be written through.
    os.makedirs(hodl.DATA_DIR, mode=0o700)
    victim = os.path.join(tmp, "victim.txt")
    with open(victim, "w") as fh:
        fh.write("do not touch")
    os.symlink(victim, hodl.POSITIONS_FILE)
    hodl.atomic_write(hodl.POSITIONS_FILE, '{"version": 1}')
    check("a symlink at the target is replaced, not followed",
          open(victim).read() == "do not touch")
    check("the book is a real file afterwards", not os.path.islink(hodl.POSITIONS_FILE))
    check("and it is 0600", (os.stat(hodl.POSITIONS_FILE).st_mode & 0o777) == 0o600)

    # A symlinked state directory must be refused outright.
    elsewhere = os.path.join(tmp, "elsewhere")
    os.makedirs(elsewhere, mode=0o755)
    linked = os.path.join(tmp, "linked-state")
    os.symlink(elsewhere, linked)
    hodl.STATE_DIR = linked
    raises("refuses a symlinked state directory", hodl.UnsafePath, hodl.ensure_dirs)
    check("and leaves its target's mode alone", (os.stat(elsewhere).st_mode & 0o777) == 0o755)

    # Reading is no different: a link where one of our files should be is not read.
    hodl.STATE_DIR = os.path.join(tmp, "state")
    secret = os.path.join(tmp, "secret.json")
    with open(secret, "w") as fh:
        fh.write('{"stolen": true}')
    link = os.path.join(hodl.STATE_DIR, "market-usd.json")
    os.symlink(secret, link)
    check("does not read through a symlink", hodl.read_json(link, "refused") == "refused")

    # No temporary file is left behind, and none of them are guessable.
    hodl.atomic_write(os.path.join(hodl.DATA_DIR, "x.json"), "{}")
    leftovers = [f for f in os.listdir(hodl.DATA_DIR) if ".tmp" in f]
    check("no temporary files left behind", leftovers == [])

# ---- bounded schemas -------------------------------------------------------
rows = [[index, 1, 2, 1, 2] for index in range(hodl.MAX_CANDLES + 20)]
check("candle cardinality is capped", len(hodl.normalize_candles(rows)) == hodl.MAX_CANDLES)
headline = {"source": "publisher", "title": "x" * (hodl.MAX_TITLE_CHARS + 20),
            "link": "https://example.com/story", "image": "https://example.com/image.png",
            "published": "now", "ts": 1}
normalized_headlines = hodl.normalize_headlines([headline] * (hodl.MAX_HEADLINES + 10))
check("headline cardinality is capped", len(normalized_headlines) == hodl.MAX_HEADLINES)
check("headline strings are capped", len(normalized_headlines[0]["title"]) == hodl.MAX_TITLE_CHARS)
unicode_headline = dict(headline, title="\U0001f680" * hodl.MAX_TITLE_CHARS,
                        link="https://example.com/" + "\U0001f680" * hodl.MAX_URL_CHARS)
unicode_headlines = hodl.normalize_headlines([unicode_headline] * hodl.MAX_HEADLINES)
unicode_news_json = json.dumps({"headlines": unicode_headlines}, ensure_ascii=True,
                               separators=(",", ":"))
check("unicode headlines stay within stdout budget",
      len(unicode_news_json.encode("utf-8")) <= hodl.MAX_STDOUT_BYTES)
unicode_position = {"id": "p", "date": "2026-01-01", "amount": 0.01,
                    "price": 50000, "currency": "usd", "fee": 0,
                    "note": "\U0001f680" * hodl.MAX_NOTE_CHARS}
unicode_positions = {"version": 1, "positions": [
    hodl.normalize_position(unicode_position) for _ in range(hodl.MAX_POSITIONS)
]}
unicode_positions_json = json.dumps(unicode_positions, ensure_ascii=True,
                                    separators=(",", ":"))
check("unicode positions stay within stdout budget",
      len(unicode_positions_json.encode("utf-8")) <= hodl.MAX_STDOUT_BYTES)
raises("cache names cannot traverse", ValueError, hodl.cache_path, "../outside")
state = hodl.normalize_shell_state({"lastAlertDirection": "sideways",
                                    "lastNewsletterDate": "x" * 100})
check("shell state has a fixed schema", state == hodl.default_shell_state())

# ---- end-to-end deadline ---------------------------------------------------
class Slow(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", "1000")
        self.end_headers()
        for _ in range(100):
            try:
                self.wfile.write(b"x")
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                break
            time.sleep(0.05)

    def log_message(self, *args):
        pass


@contextlib.contextmanager
def no_pin(_host, _ip):
    yield


slow_server = http.server.HTTPServer(("127.0.0.1", 0), Slow)
threading.Thread(target=slow_server.serve_forever, daemon=True).start()
slow_url = "http://127.0.0.1:%d/" % slow_server.server_address[1]
real_resolve = hodl.resolve_public
real_pin = hodl.pinned_dns
real_check_cooldown = hodl.check_cooldown
real_note_success = hodl.note_success
hodl.resolve_public = lambda _url: ("127.0.0.1", ipaddress.ip_address("127.0.0.1"))
hodl.pinned_dns = no_pin
hodl.check_cooldown = lambda _url: None
hodl.note_success = lambda _url: None
deadline_started = time.monotonic()
try:
    hodl.start_deadline(0.2)
    raises("slow trickle hits the command deadline", hodl.DeadlineExceeded,
           hodl.http_get, slow_url, "text/plain", 1000)
finally:
    hodl.clear_deadline()
    hodl.resolve_public = real_resolve
    hodl.pinned_dns = real_pin
    hodl.check_cooldown = real_check_cooldown
    hodl.note_success = real_note_success
    slow_server.shutdown()
check("the deadline is end-to-end", time.monotonic() - deadline_started < 2)

# ---- converter normalization and cleanup ----------------------------------
with tempfile.TemporaryDirectory() as tmp:
    old_thumb_dir = hodl.THUMB_DIR
    old_magick = hodl.MAGICK_BIN
    hodl.THUMB_DIR = os.path.join(tmp, "thumbs")
    thumb_fd = hodl._private_dir(hodl.THUMB_DIR)
    try:
        if shutil.which("magick"):
            check("normalizes a real image to bounded png",
                  hodl._normalize_thumb_at(TINY_PNG, ".png", thumb_fd, "good.png"))
            check("normalized png is safe to reuse",
                  hodl._valid_cached_thumb_at(thumb_fd, "good.png"))
            check("image bomb is never published",
                  not hodl._normalize_thumb_at(bytes(image_bomb), ".png", thumb_fd, "bomb.png"))
        else:
            check("normalizer test skipped without ImageMagick", True)

        hodl.MAGICK_BIN = os.path.join(tmp, "missing-magick")
        check("missing ImageMagick fails closed",
              not hodl._normalize_thumb_at(TINY_PNG, ".png", thumb_fd, "missing.png"))
        check("failed normalization leaves no published image",
              not os.path.exists(os.path.join(hodl.THUMB_DIR, "missing.png")))

        slow_magick = os.path.join(tmp, "slow-magick")
        with open(slow_magick, "w") as handle:
            handle.write("#!/usr/bin/env python3\nimport time\ntime.sleep(30)\n")
        os.chmod(slow_magick, 0o700)
        old_image_timeout = hodl.IMAGE_TIMEOUT
        old_guarded = hodl._guarded_process
        hodl.MAGICK_BIN = slow_magick
        hodl.IMAGE_TIMEOUT = 0.1
        hodl._guarded_process = True
        try:
            check("guarded image timeout omits only the image",
                  not hodl._normalize_thumb_at(TINY_PNG, ".png", thumb_fd, "slow.png"))
        finally:
            hodl.IMAGE_TIMEOUT = old_image_timeout
            hodl._guarded_process = old_guarded
    finally:
        os.close(thumb_fd)
        hodl.THUMB_DIR = old_thumb_dir
        hodl.MAGICK_BIN = old_magick

with tempfile.TemporaryDirectory() as tmp:
    pid_file = os.path.join(tmp, "child.pid")
    script = ("import subprocess,time; "
              "p=subprocess.Popen(['sleep','30']); "
              "open(%r,'w').write(str(p.pid)); time.sleep(30)" % pid_file)
    code = hodl.run_limited_process([sys.executable, "-c", script], 0.2)
    check("converter timeout has a distinct exit", code == 124)
    child_pid = int(open(pid_file).read())
    time.sleep(0.05)
    check("converter timeout kills and reaps the whole process tree",
          process_state(child_pid) == "gone")

with tempfile.TemporaryDirectory() as tmp:
    pid_file = os.path.join(tmp, "alarm-child.pid")
    child_script = ("import os,signal,time; signal.signal(signal.SIGTERM,signal.SIG_IGN); "
                    "open(%r,'w').write(str(os.getpid())); time.sleep(30)" % pid_file)
    script = ("import os,subprocess,sys,time; "
              "subprocess.Popen([sys.executable,'-c',%r]); "
              "\nwhile not os.path.exists(%r): time.sleep(0.01); time.sleep(30)"
              % (child_script, pid_file))
    try:
        hodl.start_deadline(0.25)
        raises("command alarm waits for converter cleanup", hodl.DeadlineExceeded,
               hodl.run_limited_process, [sys.executable, "-c", script], 0.2)
    finally:
        hodl.clear_deadline()
    alarm_child_pid = int(open(pid_file).read())
    time.sleep(0.05)
    check("alarm-overlap cleanup kills and reaps descendants",
          process_state(alarm_child_pid) == "gone")

with tempfile.TemporaryDirectory() as tmp:
    pid_file = os.path.join(tmp, "detached-child.pid")
    child_script = ("import os,time; os.setsid(); "
                    "open(%r,'w').write(str(os.getpid())); time.sleep(30)" % pid_file)
    script = ("import os,subprocess,sys,time; "
              "subprocess.Popen([sys.executable,'-c',%r]); "
              "\nwhile not os.path.exists(%r): time.sleep(0.01)" % (child_script, pid_file))
    old_guarded = hodl._guarded_process
    hodl._guarded_process = True
    try:
        code = hodl.run_limited_process([sys.executable, "-c", script], 2)
    finally:
        hodl._guarded_process = old_guarded
    detached_pid = int(open(pid_file).read())
    time.sleep(0.05)
    check("successful guarded converter exits cleanly", code == 0)
    check("successful converter kills a detached descendant",
          process_state(detached_pid) == "gone")

with tempfile.TemporaryDirectory() as tmp:
    pid_file = os.path.join(tmp, "guarded-child.pid")
    script = """
import importlib.machinery, importlib.util, os, signal, subprocess, sys, time
loader = importlib.machinery.SourceFileLoader('guarded_hodl', %r)
spec = importlib.util.spec_from_loader('guarded_hodl', loader)
hodl = importlib.util.module_from_spec(spec)
loader.exec_module(hodl)
hodl._enter_guarded_process_group()
signal.signal(signal.SIGTERM, hodl._termination_requested)
child = subprocess.Popen(['sleep', '30'])
open(%r, 'w').write(str(child.pid))
try:
    time.sleep(30)
except hodl.Terminated as exc:
    raise SystemExit(128 + exc.signum)
""" % (os.path.join(ROOT, "bin", "hodl"), pid_file)
    guarded = subprocess.Popen([sys.executable, "-c", script], start_new_session=True,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(100):
        if os.path.exists(pid_file):
            break
        time.sleep(0.01)
    guarded_child_pid = int(open(pid_file).read())
    os.kill(guarded.pid, 15)
    check("guarded helper exits after TERM", guarded.wait(timeout=3) == 143)
    time.sleep(1.3)
    check("guarded TERM/KILL reaches descendants",
          process_state(guarded_child_pid) in ("gone", "Z"))

# ---- CLI state bridge ------------------------------------------------------
with tempfile.TemporaryDirectory() as tmp:
    env = os.environ.copy()
    env["HODL_DATA_DIR"] = os.path.join(tmp, "share")
    env["HODL_STATE_DIR"] = os.path.join(tmp, "state")
    cli = os.path.join(ROOT, "bin", "hodl")
    payload = json.dumps({"lastAlertAt": 123, "lastAlertDirection": "up",
                          "lastReminderAt": 456, "lastNewsletterDate": "2026-09-02"})
    written = subprocess.run([cli, "--guarded", "shell-state", "--write", payload],
                             env=env, capture_output=True, text=True, timeout=5)
    loaded = subprocess.run([cli, "--guarded", "shell-state"], env=env,
                            capture_output=True, text=True, timeout=5)
    check("guarded state write succeeds", written.returncode == 0)
    check("guarded state read succeeds", loaded.returncode == 0)
    check("state bridge round-trips bounded json", json.loads(loaded.stdout)["lastAlertAt"] == 123)
    state_file = os.path.join(env["HODL_STATE_DIR"], "shell-state.json")
    check("state bridge writes 0600", (os.stat(state_file).st_mode & 0o777) == 0o600)
    stale_payload = json.dumps({"lastAlertAt": 100, "lastAlertDirection": "down",
                                "lastReminderAt": 1, "lastNewsletterDate": "2026-09-01"})
    subprocess.run([cli, "--guarded", "shell-state", "--write", stale_payload],
                   env=env, capture_output=True, text=True, timeout=5, check=True)
    merged = subprocess.run([cli, "--guarded", "shell-state"], env=env,
                            capture_output=True, text=True, timeout=5, check=True)
    merged_state = json.loads(merged.stdout)
    check("stale state writes cannot roll back another instance",
          merged_state["lastAlertAt"] == 123
          and merged_state["lastAlertDirection"] == "up"
          and merged_state["lastReminderAt"] == 456
          and merged_state["lastNewsletterDate"] == "2026-09-02")
    claim = json.dumps({"kind": "alert", "now": 200, "direction": "down", "cooldown": 3600})
    first_claim = subprocess.run([cli, "--guarded", "shell-state", "--claim", claim], env=env,
                                 capture_output=True, text=True, timeout=5, check=True)
    second_claim = subprocess.run([cli, "--guarded", "shell-state", "--claim", claim], env=env,
                                  capture_output=True, text=True, timeout=5, check=True)
    check("notification claims are atomic and single-use",
          json.loads(first_claim.stdout)["claimed"]
          and not json.loads(second_claim.stdout)["claimed"])

    positions_file = os.path.join(env["HODL_DATA_DIR"], "positions.json")
    adds = [subprocess.Popen([cli, "--guarded", "add", "0.01", "50000", "2020-01-01"],
                             env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            for _ in range(24)]
    add_results = [proc.communicate(timeout=10) + (proc.returncode,) for proc in adds]
    concurrent_book = json.loads(open(positions_file).read())
    concurrent_ids = [position["id"] for position in concurrent_book["positions"]]
    check("concurrent additions all succeed", all(result[2] == 0 for result in add_results))
    check("concurrent additions lose no positions", len(concurrent_ids) == len(adds))
    check("concurrent additions have unique ids", len(set(concurrent_ids)) == len(adds))

    too_many = {"version": 1, "positions": [
        {"id": "p%d" % index, "date": "2026-01-01", "amount": 0.01,
         "price": 50000, "currency": "usd", "fee": 0, "note": ""}
        for index in range(hodl.MAX_POSITIONS + 1)
    ]}
    with open(positions_file, "w") as fh:
        json.dump(too_many, fh)
    before = open(positions_file, "rb").read()
    rejected = subprocess.run([cli, "--guarded", "rm", "p0"], env=env,
                              capture_output=True, text=True, timeout=5)
    check("mutation rejects a lossy oversized book", rejected.returncode == 2)
    check("rejected mutation leaves the book byte-for-byte intact",
          open(positions_file, "rb").read() == before)

    preserved = {"version": 1, "custom": "keep", "positions": [
        {"id": "legacy id", "date": "2026-01-01", "amount": 0.01,
         "price": 50000, "currency": "usd", "fee": 0, "note": ""},
        {"id": "keep", "date": "2026-01-02", "amount": 0.02,
         "price": 51000, "currency": "usd", "fee": 0, "note": "", "extra": 7},
    ]}
    with open(positions_file, "w") as fh:
        json.dump(preserved, fh)
    listed = subprocess.run([cli, "--guarded", "list", "--json"], env=env,
                            capture_output=True, text=True, timeout=5)
    legacy_alias = json.loads(listed.stdout)["positions"][0]["id"]
    removed = subprocess.run([cli, "--guarded", "rm", legacy_alias], env=env,
                              capture_output=True, text=True, timeout=5)
    after = json.loads(open(positions_file).read())
    check("legacy position id gets a stable removable alias",
          listed.returncode == 0 and legacy_alias.startswith("legacy-"))
    check("lossless mutation succeeds", removed.returncode == 0)
    check("mutation preserves unknown document fields",
          after.get("custom") == "keep" and after["positions"][0].get("extra") == 7)

print()
print("all green" if not failures else "%d failing: %s" % (len(failures), failures))
raise SystemExit(1 if failures else 0)
