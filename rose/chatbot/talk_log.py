"""Rose's conversations, kept whole (Tom, 24 December 2026: they HAVE to be logged, also the noise that was understood as words).

One file a day, ~/.local/state/rose-chat/log/YYYY-MM-DD.jsonl (folder 0700, files 0600), only ever added to; the nightly rose-backup copies it.
Each line is a JSON object with `at` (local time) and `type`:
    heard   everything the microphone understood: `began`, `ended`, and `own_voice` when it was Rose herself, coming back from the speaker
    input   what reached Rose, whole, with its source and kind (human, sense, ...)
    reply   her answer, whole        tool    what she used, with arguments and results
    microphone, error                switched on and off; what went wrong
Nothing here deletes a line."""
import json
import os
from pathlib import Path
import threading
import time

KEPT = ('heard', 'input', 'reply', 'tool', 'microphone', 'error')


def local(at):
    return time.strftime('%Y-%m-%dT%H:%M:%S%z', time.localtime(at))


class TalkLog:
    def __init__(self, folder, clock=time.time):
        self.folder, self.clock, self.lock = Path(folder), clock, threading.Lock()

    def write(self, event):
        """None, or in words why the line could not be kept."""
        if event.get('type') not in KEPT:
            return None
        now = self.clock()
        line = {'at': local(now), **event}
        for key in ('began', 'ended'):
            if isinstance(line.get(key), (int, float)):
                line[key] = local(line[key])
        try:
            data = (json.dumps(line, ensure_ascii=False, default=str) + '\n').encode('utf-8', 'replace')
            with self.lock:
                self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
                file = os.open(self.folder / (time.strftime('%Y-%m-%d', time.localtime(now)) + '.jsonl'), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
                with os.fdopen(file, 'wb') as stream:
                    stream.write(data)
        except (OSError, ValueError, TypeError) as exc:
            return f'{type(exc).__name__}: {exc}'
