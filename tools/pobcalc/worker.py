"""One fixed PoB target per process. Piece indices are one-based occurrences."""
from contextlib import contextmanager
import json
import select
import subprocess
import time


class Channel:
    def __init__(self, process, timeout):
        self.process = process
        self.timeout = timeout
        self.buffer = b""

    def __call__(self, **request):
        proc = self.process
        deadline = time.monotonic() + self.timeout
        proc.stdin.write((json.dumps(request, ensure_ascii=False) + "\n").encode())
        proc.stdin.flush()
        while True:
            while b"\n" not in self.buffer:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not select.select([proc.stdout], [], [], remaining)[0]:
                    raise TimeoutError("PoB request timed out")
                data = proc.stdout.read1(65536)
                if not data:
                    raise RuntimeError("PoB exited before replying")
                self.buffer += data
            line, self.buffer = self.buffer.split(b"\n", 1)
            if line.startswith(b"POBCALC "):
                return json.loads(line[8:])


@contextmanager
def worker(runtime, xml, build_id, mode, entities, catalog=None):
    """Return metadata separately so evaluators need only the request channel."""
    with subprocess.Popen(runtime.command(persistent=True), cwd=runtime.directory / "src",
                          env=runtime.environment(), stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE) as proc:
        try:
            ask = Channel(proc, runtime.timeout)
            info = ask(worker=True, xml=xml, id=build_id, mode=mode,
                       by=entities.match(xml), catalog=catalog)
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
