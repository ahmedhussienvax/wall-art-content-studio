"""Interruptible writes to a native ACP peer's input pipe."""
import threading


class PacketWrite:
    def __init__(self, stream, content):
        self.stream, self.content = stream, content
        self.completed, self.failure = threading.Event(), None
        self.thread = threading.Thread(target=self.write, daemon=True)

    def write(self):
        try:
            self.stream.write(self.content)
            self.stream.flush()
        except OSError as error:
            self.failure = error
        finally:
            self.completed.set()
