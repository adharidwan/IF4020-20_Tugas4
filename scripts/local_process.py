import os
import socket
import subprocess
import sys
from contextlib import contextmanager
from tempfile import TemporaryFile
from time import monotonic, sleep

import httpx


@contextmanager
def uvicorn_process(application: str, ready_path: str, **settings):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    with TemporaryFile() as logs:
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", application, "--host", "127.0.0.1", "--port", str(port)],
            env={**os.environ, **{key: str(value) for key, value in settings.items()}},
            stdout=logs,
            stderr=subprocess.STDOUT,
            creationflags=flags,
        )
        try:
            deadline = monotonic() + 20
            with httpx.Client(base_url=url, timeout=1, trust_env=False) as http:
                while monotonic() < deadline and process.poll() is None:
                    try:
                        if http.get(ready_path).is_success:
                            break
                    except httpx.RequestError:
                        pass
                    sleep(0.1)
                else:
                    logs.seek(0)
                    raise RuntimeError(f"{application} tidak siap: {logs.read().decode(errors='replace')}")
            yield url
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
