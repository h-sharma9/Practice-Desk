"""Start the web server and a supervised worker together."""

import os
import signal
import subprocess
import sys
import threading

import uvicorn

from desk.store import DATA, init

if __name__ == "__main__":
    os.umask(0o077)
    init()
    (DATA / "worker.alive").unlink(missing_ok=True)
    stop = threading.Event()

    def monitor():
        while not stop.is_set():
            p = subprocess.Popen(
                [sys.executable, "-m", "desk.worker", str(os.getpid())], start_new_session=True
            )
            while p.poll() is None and not stop.wait(0.5):
                pass
            if p.poll() is None:
                p.terminate()
                p.wait()
            stop.wait(1)

    # Uvicorn re-raises SIGTERM after its graceful shutdown. Unwind the
    # finally block here too so the monitor reaps the worker on service stop.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    worker = threading.Thread(target=monitor)
    worker.start()
    try:
        uvicorn.run(
            "desk.web:app",
            host=os.getenv("HOST", "127.0.0.1"),
            port=int(os.getenv("PORT", "3000")),
            access_log=False,
        )
    finally:
        stop.set()
        worker.join()
