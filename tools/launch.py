"""Open or serve this workspace's local review app without starting model work."""
import argparse
import errno
import json
import signal
import socket
import sys
import threading
import webbrowser
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from framzia.v2.app_identity import application_identity
from framzia.v2.automation_server import LocalReviewServer


def response_identity(response):
    document = response.read(4097)
    if len(document) > 4096 or response.status != 200:
        raise ValueError("The readiness response is invalid or too large.")
    return json.loads(document)


def port_available(port):
    with socket.socket() as probe:
        try:
            probe.bind(("127.0.0.1", port))
        except OSError as error:
            if error.errno in (errno.EADDRINUSE, 10048):
                return False
            raise
    return True


def listener_identity(origin):
    opener = build_opener(ProxyHandler({}))
    try:
        with opener.open(origin + "/health", timeout=2) as response:
            return response_identity(response)
    except HTTPError as error:
        raise RuntimeError("The port belongs to a listener without Framzia workspace identity. Choose another --port.") from error
    except URLError as error:
        reason = error.reason
        if isinstance(reason, OSError) and (reason.errno in (errno.ECONNREFUSED, 10061) or getattr(reason, "winerror", None) == 10061):
            return None
        raise RuntimeError("The port's listener could not be identified. Choose another --port.") from error
    except (HTTPException, OSError, ValueError) as error:
        raise RuntimeError("The port's listener returned no valid workspace identity. Choose another --port.") from error


def wait_for_stop(listener):
    try:
        while listener.is_alive():
            listener.join(timeout=0.2)
    except KeyboardInterrupt:
        print("Stopping Framzia.", flush=True)


def serve_workspace(port, open_page):
    with LocalReviewServer(ROOT, port) as server:
        listener = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True)
        listener.start()
        try:
            if listener_identity(server.origin) != application_identity(ROOT):
                raise RuntimeError("The new listener did not report this workspace's identity.")
            print("Framzia is running at " + server.origin + "/", flush=True)
            print("Keep this window open. Press Ctrl+C to stop Framzia.", flush=True)
            if open_page:
                open_page(server.origin + "/")
            wait_for_stop(listener)
        finally:
            server.shutdown()
            listener.join()


def main():
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, signal.default_int_handler)
    arguments = argparse.ArgumentParser(description=__doc__)
    arguments.add_argument("--port", type=int, default=8765, help="Loopback port (default: 8765).")
    arguments.add_argument("--no-browser", action="store_true", help="Run or reuse the server without opening a tab.")
    request = arguments.parse_args()
    if not 1 <= request.port <= 65535:
        arguments.error("--port must be between 1 and 65535.")
    origin = "http://127.0.0.1:" + str(request.port)
    open_page = None if request.no_browser else webbrowser.open
    try:
        existing = None if port_available(request.port) else listener_identity(origin)
        if existing is not None:
            if existing != application_identity(ROOT):
                raise RuntimeError("The port belongs to another app or Framzia workspace. Choose another --port.")
            print("Reusing Framzia at " + origin + "/", flush=True)
            if open_page:
                open_page(origin + "/")
        else:
            serve_workspace(request.port, open_page)
    except (OSError, RuntimeError, ValueError) as error:
        print("Framzia could not start: " + str(error), file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
