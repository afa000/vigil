"""Reuse a local voice model between turns. Never cache a reply."""
import atexit
import subprocess
from threading import Lock, Timer


class PiperWorker:
    def __init__(self):
        self.lock = Lock()
        self.process = None
        self.idle = None
        atexit.register(self.close)

    def _discard(self):
        if self.idle:
            self.idle.cancel()
            self.idle = None
        proc, self.process = self.process, None
        if proc:
            with proc:
                if proc.poll() is None:
                    proc.kill()

    def close(self):
        with self.lock:
            self._discard()

    def speak(self, command, data):
        with self.lock:
            if self.idle:
                self.idle.cancel()
                self.idle = None
            if self.process is None or self.process.poll() is not None or self.process.args != command:
                self._discard()
                self.process = subprocess.Popen(
                    command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
            proc = self.process
            # Killing a stalled child unblocks the pipe read even on Windows.
            deadline = Timer(12, proc.kill)
            deadline.daemon = True
            deadline.start()
            try:
                proc.stdin.write(len(data).to_bytes(4, "little") + data)
                proc.stdin.flush()
                header = proc.stdout.read(4)
                size = int.from_bytes(header, "little")
                if len(header) != 4 or not 2 <= size <= 10_000_000 or size % 2:
                    raise OSError("Invalid audio frame")
                pcm = proc.stdout.read(size)
                if len(pcm) != size or not any(pcm):
                    raise OSError("Incomplete or silent audio")
            except (OSError, subprocess.SubprocessError):
                self._discard()
                raise
            finally:
                deadline.cancel()

            def expire():
                with self.lock:
                    if self.idle is timer:
                        self._discard()

            self.idle = timer = Timer(60, expire)
            timer.daemon = True
            timer.start()
            return pcm
