#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
cloudflared_tunnel.py

Helper to create a Cloudflare Quick Tunnel (cloudflared, no account needed)
that exposes a local TCP port, and to read the generated public URL.

AndroRAT's protocol is a raw TCP protocol, so the tunnel origin must be
`tcp://127.0.0.1:<port>` (plain `cloudflared tunnel --url http://...`
would only proxy HTTP and break the framed END123 protocol).

Usage:
    from cloudflared_tunnel import QuickTunnel
    t = QuickTunnel(port=8000, protocol="tcp")
    t.start()
    host = t.wait()          # blocks until the trycloudflare.com URL is ready
    print(t.url)            # e.g. https://xxxx.trycloudflare.com
    t.stop()
"""

import os
import re
import shutil
import subprocess
import sys
import threading
import time

# Matches lines like:  "  │ URL: https://xxxx.trycloudflare.com  │"
URL_REGEX = re.compile(r'https?://([\w.-]+\.trycloudflare\.com)')


def find_cloudflared(explicit=None):
    """Locate the cloudflared binary. Raises RuntimeError if not found."""
    candidates = []
    if explicit:
        candidates.append(explicit)
    path = shutil.which("cloudflared")
    if path:
        candidates.append(path)
    candidates += [
        "/usr/local/bin/cloudflared",
        "/usr/bin/cloudflared",
        os.path.expanduser("~/.cloudflared/cloudflared"),
    ]
    for c in candidates:
        if not c:
            continue
        found = shutil.which(c) if os.path.dirname(c) == "" else (c if os.path.isfile(c) else None)
        if found:
            return found
    raise RuntimeError(
        "cloudflared not found. Install it from https://developers.cloudflare.com/tunnel/downloads/"
    )


class QuickTunnel:
    """A Cloudflare Quick Tunnel for a local TCP (or HTTP) port."""

    def __init__(self, port, protocol="tcp", host="127.0.0.1", binary=None):
        self.port = port
        self.protocol = protocol
        self.host = host
        self.binary = binary
        self.proc = None
        self.url = None          # public hostname, e.g. "xxxx.trycloudflare.com"
        self.full_url = None     # e.g. "https://xxxx.trycloudflare.com"
        self._lines = []
        self._reader = None

    def start(self):
        self.binary = find_cloudflared(self.binary)
        origin = "{}://{}:{}".format(self.protocol, self.host, self.port)
        cmd = [self.binary, "tunnel", "--url", origin]
        self.proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            universal_newlines=True,
        )
        self._reader = threading.Thread(target=self._read_output, daemon=True)
        self._reader.start()
        return self

    def _read_output(self):
        for line in self.proc.stdout:
            self._lines.append(line)
            m = URL_REGEX.search(line)
            if m and not self.url:
                self.url = m.group(1)
                self.full_url = "https://" + self.url

    def wait(self, timeout=30):
        """Block until the public URL appears. Returns the hostname."""
        deadline = time.time() + timeout
        while self.url is None:
            if self.proc.poll() is not None:
                raise RuntimeError(
                    "cloudflared exited:\n" + "".join(self._lines[-10:])
                )
            if time.time() > deadline:
                raise TimeoutError(
                    "Timed out waiting for a trycloudflare.com URL ({}s)".format(timeout)
                )
            time.sleep(0.2)
        return self.url

    def stop(self):
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
            except Exception:
                pass


def start_tcp_tunnel(port, protocol="tcp", host="127.0.0.1", binary=None, timeout=30):
    """One-shot helper: start a tunnel, wait for the URL, return (QuickTunnel, hostname)."""
    t = QuickTunnel(port=port, protocol=protocol, host=host, binary=binary).start()
    hostname = t.wait(timeout=timeout)
    return t, hostname
