"""HTTPS trust for AURON's own urllib calls.

Python's ssl module only trusts the roots already sitting in the Windows
certificate store. Windows downloads missing roots lazily (for browsers), so a
fresh or locked-down PC can be missing the root a weather or news API uses, and
urllib then fails with CERTIFICATE_VERIFY_FAILED while requests/httpx work fine
because they ship certifi.

AURON builds one SSL context that trusts both lists and installs it as urllib's
default opener. Verification is unchanged: certificates and host names are
still checked. Code that passes its own `context=` keeps it.
"""
from __future__ import annotations

import ssl
import threading
import urllib.request
from functools import lru_cache

_install_lock = threading.Lock()
_installed = False


def _certifi_bundle() -> str | None:
    try:
        import certifi
    except ImportError:
        return None
    return certifi.where()


@lru_cache(maxsize=1)
def context() -> ssl.SSLContext:
    """Shared client context: Windows' roots plus certifi's roots."""
    ctx = ssl.create_default_context(purpose=ssl.Purpose.SERVER_AUTH)
    bundle = _certifi_bundle()
    if bundle:
        try:
            ctx.load_verify_locations(cafile=bundle)
        except (OSError, ssl.SSLError) as exc:
            print(f"[tls] could not add certifi roots: {exc.__class__.__name__}")
    return ctx


def https_handler() -> urllib.request.HTTPSHandler:
    """For code that builds its own urllib opener."""
    return urllib.request.HTTPSHandler(context=context())


def install() -> None:
    """Make the shared context urllib's default (safe to call more than once)."""
    global _installed
    with _install_lock:
        if _installed:
            return
        urllib.request.install_opener(urllib.request.build_opener(https_handler()))
        _installed = True
