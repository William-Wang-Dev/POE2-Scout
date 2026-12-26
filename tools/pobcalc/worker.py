"""One fixed PoB target per process. Piece indices are one-based occurrences."""
from contextlib import contextmanager
import json
from queue import Empty, Queue
from threading import Thread
import subprocess
import time


class Channel:
    def __init__(self, process, timeout):
        self.process = process
        self.timeout = timeout
        # Windows select() cannot wait on subprocess pipes.
        self.lines = Queue()
        Thread(target=self._read, daemon=True).start()

    def _read(self):
        try:
            for line in self.process.stdout:
                if line.startswith(b"POBCALC "):
                    self.lines.put(line[8:])
        finally:
            self.lines.put(None)

    def __call__(self, **request):
        proc = self.process
        deadline = time.monotonic() + self.timeout
        proc.stdin.write((json.dumps(request, ensure_ascii=False) + "\n").encode())
        proc.stdin.flush()
        try:
            line = self.lines.get(timeout=max(0, deadline - time.monotonic()))
        except Empty:
            raise TimeoutError("PoB request timed out") from None
        if line is None:
            raise RuntimeError("PoB exited before replying")
        return json.loads(line)


@contextmanager
def worker(runtime, xml, build_id, mode, entities, catalog=None, *, allow_zero=False):
    """Return metadata separately so evaluators need only the request channel."""
    with subprocess.Popen(runtime.command(persistent=True), cwd=runtime.directory / "src",
                          env=runtime.environment(), stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE) as proc:
        try:
            ask = Channel(proc, runtime.timeout)
            info = ask(worker=True, xml=xml, id=build_id, mode=mode,
                       by=entities.match(xml), catalog=catalog, allow_zero=allow_zero)
            if "error" in info:
                raise ValueError(info["error"])
            yield info, ask
            if ask(recheck=True) != info["base"]:
                raise ValueError("untouched build changed after interventions")
            proc.stdin.close()
            if proc.wait(timeout=runtime.timeout):
                raise RuntimeError("PoB exited abnormally")
        finally:
            if proc.poll() is None:
                proc.kill()
