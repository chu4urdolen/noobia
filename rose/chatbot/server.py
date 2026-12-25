#!/usr/bin/env python3
"""Private local NDJSON input/event socket, serialized turns, microphone adapter."""
import json
import os
from pathlib import Path
import re
import signal
import socket
import socketserver
import sys
import threading
import time
from core import BackendUnavailable, Conversation, settings, save_settings, handoff
from inbox import Inbox, InboxFull, KINDS
import own_turns
from talk_log import TalkLog

SOCKET = Path(os.environ.get('XDG_RUNTIME_DIR', '/run/user/' + str(os.getuid()))) / 'rose-chat.sock'
# Present = autonomy paused: human input is still answered, other items wait.
AUTONOMY_STOP = Path.home() / '.config/rose-chat/autonomy.disable'
OWN_REST = AUTONOMY_STOP.with_name('autonomy.rest')      # her own stop (rose_quiet_time rest); only she makes and removes it
RETRY_SECONDS = 10
WAIT_SECONDS = 30      # no inference backend answered: try again after this
PRUNE_SECONDS = 3600   # closed inbox items older than its retention are deleted hourly


class SpeechBuffer:
    """'love' sends what was said in the last minute (Tom, 25 December 2026; 30 seconds cut his longer thoughts). Not more, because the
    microphone is always on and the room is noisy.
    The minute counts back from the moment the sentence with 'love' began, not from when it was understood. A sentence that was still
    going on at that point is sent whole. Everything else stays in the log only."""
    REACH = 60.0

    def __init__(self):
        self.phrases = []       # (phrase number, began, ended, text), in the order it was said
        self.count = 0

    def add(self, sentences):
        """`sentences`: [(began, ended, text), ...] of one phrase, by the wall clock. The text to send, or None."""
        self.count += 1
        self.phrases += [(self.count, began, ended, text.strip()) for began, ended, text in sentences if text.strip()]
        called = [began for number, began, _, text in self.phrases if number == self.count and re.search(r'\blove\b', text, re.IGNORECASE)]
        since = (called[0] if called else self.phrases[-1][1] if self.phrases else 0) - self.REACH
        self.phrases = [p for p in self.phrases if p[2] >= since]
        if not called:
            return None
        lines = {}
        for number, _, _, text in self.phrases:
            lines.setdefault(number, []).append(text)
        self.phrases = []
        return '\n'.join(' '.join(said) for said in lines.values())


class App:
    def __init__(self, inbox=None, conversation=None, start_threads=True):
        self.clients = set()
        self.lock = threading.Lock()
        self.inbox = inbox or Inbox()
        self.retry_at = {}
        self.busy = False
        self.mic = settings().get('mic_enabled', True)
        self.speech_buffer = SpeechBuffer()
        self.mic_connection = None
        self.finishing = False
        self.hardware_seen = None
        self.mic_phase = 'connecting' if self.mic else 'off'
        self.speaking_started = None
        self.spoken_intervals = []
        self.conversation = conversation or Conversation(emit=self.emit, handoff=handoff,     # before any thread starts
                                                         go_on=lambda: own_turns.stands((AUTONOMY_STOP, OWN_REST)),
                                                         kept_in=self.inbox.path.with_name('conversation.json'))
        self.asked_ada = 0
        self.last_turn = -1000.0        # when the last turn ended, monotonic
        self.log = TalkLog(self.inbox.path.with_name('log'))
        if start_threads:
            threading.Thread(target=self.worker, daemon=True).start()
            threading.Thread(target=self.microphone, daemon=True).start()
            threading.Thread(target=self.hardware, daemon=True).start()
            threading.Thread(target=self.continuity, daemon=True).start()

    def continuity(self):
        """Her own drafts of the last conversation and of each finished day (rose/memory/waking.py), when nobody needs her and she does not rest."""
        waking, begun, told = None, False, None
        while True:
            pause = 20
            try:
                if waking is None:
                    memory = str(Path(__file__).resolve().parents[1] / 'memory')
                    if memory not in sys.path:
                        sys.path.append(memory)
                    from lifestory import LifeStory
                    from waking import Waking
                    waking = Waking(LifeStory(), self.log.folder, self.conversation.alone)
                if not begun:
                    if self.conversation.last_one:
                        waking.story.new_waking(self.conversation.last_one)
                    begun = True
                quiet = time.monotonic() - self.last_turn > 120         # never in the middle of a talk: Ada thinks one thought at a time
                if quiet and not self.busy and not self.inbox.open_count(('human',)) and not OWN_REST.exists():
                    done = waking.step()
                    if done:
                        print('memory:', done, flush=True)
                    else:
                        pause = 300
                told = None
            except Exception as exc:        # her memory must never stop her from answering; what waits is tried again
                # after a power-up the network comes a few seconds later than she does
                pause, problem = 30 if isinstance(exc, BackendUnavailable) else 300, f'{type(exc).__name__}: {exc}'
                if problem != told:
                    print('memory waits:', problem, flush=True)
                told = problem
            time.sleep(pause)

    def hardware(self):
        path = SOCKET.with_name('rose-hardware.json')
        previous = None
        while True:
            try:
                value = json.loads(path.read_text())
                value.pop('checked_at', None)
                if value != previous:
                    self.hardware_seen = value
                    self.emit({'type': 'hardware', **value})
                    previous = value
            except (OSError, ValueError):
                pass
            time.sleep(3)

    def emit(self, event):
        # Keep hearing during model/tool work. Reject recognition overlapping our
        # own audio using capture-time estimates, including delayed transcripts.
        starts_audio = (event.get('type') == 'state' and event.get('text') == 'Speaking with lights…') or (
            event.get('type') == 'tool' and event.get('name') in {'speech', 'rose_speech'} and event.get('state') == 'running')
        ends_audio = event.get('type') == 'tool' and event.get('name') in {'speech', 'rose_speech'} and event.get('state') == 'finished'
        if starts_audio and self.speaking_started is None:
            self.speaking_started = time.time()
        if ends_audio and self.speaking_started is not None:
            self.spoken_intervals.append((self.speaking_started, time.time() + .5))
            self.spoken_intervals = self.spoken_intervals[-32:]
            self.speaking_started = None
        event = dict(event, timestamp=time.time())
        self.keep(event)
        packet = (json.dumps(event) + '\n').encode()
        with self.lock:
            for client in list(self.clients):
                try:
                    client.sendall(packet, socket.MSG_DONTWAIT)
                except OSError:
                    self.clients.discard(client)
                    try:
                        client.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass

    def keep(self, event):
        """Write it into the log of the day. A log that cannot be written stops nothing, but it is said on the screen."""
        log = getattr(self, 'log', None)
        problem = log.write({k: v for k, v in event.items() if k != 'timestamp'}) if log else None
        if problem:
            print('log:', problem, flush=True)
            if not getattr(self, 'log_failed', False):
                self.log_failed = True
                self.emit({'type': 'error', 'text': 'The conversation log cannot be written: ' + problem})
        elif log and event.get('type') in ('heard', 'input', 'reply'):
            self.log_failed = False

    def submit(self, text, source, kind='human'):
        """Commit an input durably; the worker picks it up. Raises instead of dropping."""
        return self.inbox.put(text, source, kind)

    def close_microphone(self):
        """The microphone closes now. What was already said is still understood, and sent if it held the word."""
        if self.mic_connection:
            self.finishing = True
            try:
                self.mic_connection.shutdown(socket.SHUT_WR)
            except OSError:
                self.finishing = False

    def microphone_off(self):
        if self.finishing:
            self.mic_phase = 'finishing'
            self.emit({'type': 'microphone_state', 'phase': 'finishing', 'text': 'Microphone off · understanding your last words…'})
            return
        unsent = len(self.speech_buffer.phrases)
        if unsent:
            self.emit({'type': 'state', 'text': f'Not sent yet, I heard no “love” · it is in the log', 'mic': self.mic})
        self.mic_phase = 'off'
        self.emit({'type': 'microphone_state', 'phase': 'off', 'text': 'Microphone off · she hears nothing'})

    def accept_transcript(self, event):
        intervals = list(self.spoken_intervals)
        if self.speaking_started is not None:
            intervals.append((self.speaking_started, time.time() + .5))
        if event.get('segments'):       # every sentence has its own time: leave out only what was mostly her own voice
            said = [(began, ended, text, sum(max(0, min(ended, stop) - max(began, start)) for start, stop in intervals) > (ended - began) / 2)
                    for began, ended, text in event['segments']]
        else:
            ended = event.get('timestamp', time.time()) - event.get('end_to_text_seconds', 0)
            began = ended - event.get('audio_seconds', 0)
            said = [(began, ended, event['text'], any(began <= stop and ended >= start for start, stop in intervals))]
        for began, ended, text, own in said:
            if own and text.strip():
                self.keep({'type': 'heard', 'text': text.strip(), 'began': began, 'ended': ended, 'own_voice': True})
        said = [(began, ended, text) for began, ended, text, own in said if not own and text.strip()]
        if not said:
            return False
        self.emit({'type': 'heard', 'text': ' '.join(text.strip() for _, _, text in said), 'began': said[0][0], 'ended': said[-1][1]})
        batch = self.speech_buffer.add(said)
        if batch is not None:
            self.submit(batch, 'microphone')
        else:
            self.emit({'type': 'state', 'text': 'Listening · say “love” to send the last minute', 'mic': self.mic})
        return True

    def worker(self):
        pruned_at = time.monotonic()
        while True:
            if time.monotonic() - pruned_at > PRUNE_SECONDS:
                pruned_at = time.monotonic()
                self.inbox.prune()
            if not self.process_one():
                self.inbox.wakeup.wait(1)
                self.inbox.wakeup.clear()

    def ada_answers(self):
        """A sense begins a turn only when a mind is there to think it; while Nexus is away nothing is used up."""
        if not self.inbox.open_count(('sense', 'tool', 'diagnostic')) or time.monotonic() < self.asked_ada:
            return False
        if self.conversation.reachable():
            return True
        self.asked_ada = time.monotonic() + WAIT_SECONDS
        return False

    def process_one(self):
        """Run one inbox item through the single agent. Returns False when idle."""
        try:
            may = own_turns.may_begin(self.inbox, (AUTONOMY_STOP, OWN_REST))       # asked every time: it also ends the agreed hour
        except Exception as exc:
            may = False                 # whatever is wrong with her own turns, people are answered
            print('own turns:', type(exc).__name__, flush=True)
        item = self.inbox.next(('human',), self.retry_at)       # people first; what she senses can wait for them
        if item is None and may and self.ada_answers():
            item = self.inbox.next(KINDS, self.retry_at)
            if item is not None and item.kind != 'human' and own_turns.together():
                self.inbox.gather(item)
        if item is None:
            return False
        if item.kind == 'human' and item.attempts == 1 and not item.redelivered:
            self.inbox.gather(item)         # everything this person said while she was busy: one turn, not one after another
        self.busy = True
        try:
            # Any second attempt may follow tool actions: warn like a redelivery.
            self.conversation.respond(item.text, item.source, kind=item.kind,
                                      redelivered=item.redelivered or item.attempts > 1,
                                      item_id=item.item_id)
            self.inbox.ack(item)
            self.retry_at.pop(item.row, None)
        except own_turns.Stopped as exc:
            self.inbox.discard(item, str(exc))
            self.retry_at.pop(item.row, None)
        except Exception as exc:
            # Only our controlled error strings reach subscribers.
            message = str(exc) if isinstance(exc, (RuntimeError, ValueError)) else type(exc).__name__
            if self.conversation.tools.cancelled.is_set():
                self.inbox.discard(item, 'cancelled by operator')
            elif isinstance(exc, BackendUnavailable) and not exc.acted:
                self.inbox.release(item, message)
                self.retry_at[item.row] = time.time() + WAIT_SECONDS
                message += ' · ' + item.item_id + ' waits'
                self.emit({'type': 'error', 'text': message})
                return True
            elif self.inbox.fail(item, message):
                self.retry_at[item.row] = time.time() + RETRY_SECONDS * item.attempts
                message += ' · will retry ' + item.item_id
            else:
                message += ' · gave up on ' + item.item_id
            self.emit({'type': 'error', 'text': message})
        finally:
            if self.speaking_started is not None:
                self.spoken_intervals.append((self.speaking_started, time.time() + .5))
                self.speaking_started = None
            self.busy, self.last_turn = False, time.monotonic()
            self.emit({'type': 'state', 'text': 'Ready', 'mic': self.mic})
        return True

    def microphone(self):
        speech_socket = SOCKET.with_name('noobia-speech.sock')
        while True:
            if not self.mic:
                time.sleep(.2)
                continue
            try:
                with socket.socket(socket.AF_UNIX) as connection:
                    connection.settimeout(2)
                    connection.connect(str(speech_socket))
                    self.mic_connection = connection
                    self.emit({'type': 'state', 'text': 'Gathering speech · say “love” to send · English', 'mic': self.mic})
                    pending = b''
                    while self.mic or self.finishing:
                        try:
                            data = connection.recv(65536)
                        except socket.timeout:
                            continue
                        if not data:
                            break
                        pending += data
                        while b'\n' in pending:
                            line, pending = pending.split(b'\n', 1)
                            event = json.loads(line)
                            if event.get('type') == 'transcript':
                                self.accept_transcript(event)
                            elif not self.mic:
                                continue        # switched off meanwhile: a late event must not make it look on
                            elif event.get('type') == 'status' and event.get('phase'):
                                self.mic_phase = event['phase']
                                self.emit({'type': 'microphone_state', 'phase': self.mic_phase, 'text': event['message']})
                            elif event.get('type') == 'audio':
                                self.mic_phase = 'listening'
                                self.emit({'type': 'microphone_audio', 'level': event.get('level', 0), 'speech': event.get('speech', False)})
                        if len(pending) > 262144:
                            raise ValueError('Oversized speech event')
            except ValueError:  # includes InboxFull
                self.mic = False
                self.emit({'type': 'error', 'text': 'Speech buffer or input queue is full; microphone stopped'})
                self.emit({'type': 'state', 'text': 'Microphone stopped', 'mic': False})
                self.microphone_off()
            except OSError:
                if self.mic:
                    self.emit({'type': 'state', 'text': 'Waiting for microphone service…', 'mic': True})
                    self.mic_phase = 'retrying'
                    self.emit({'type': 'microphone_state', 'phase': 'retrying', 'text': 'Microphone service unavailable · reconnecting…'})
                time.sleep(1)
            finally:
                self.mic_connection = None
                if self.finishing:
                    self.finishing = False
                    if not self.mic:
                        self.microphone_off()


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.request.settimeout(3)
        try:
            while True:
                try:
                    raw = self.rfile.readline(65537)
                except (OSError, socket.timeout):
                    break
                if not raw or len(raw) > 65536:
                    break
                command = json.loads(raw)
                kind = command.get('type')
                if kind == 'subscribe':
                    self.request.settimeout(None)
                    with self.server.app.lock:
                        self.server.app.clients.add(self.request)
                    self.server.app.emit({'type': 'state', 'text': 'Connected', 'mic': self.server.app.mic})
                    if not self.server.app.mic and not self.server.app.finishing:
                        self.server.app.emit({'type': 'microphone_state', 'phase': 'off', 'text': 'Microphone off · she hears nothing'})
                    if self.server.app.hardware_seen:
                        self.server.app.emit({'type': 'hardware', **self.server.app.hardware_seen})
                elif kind == 'submit':
                    item_kind = command.get('kind', 'human')
                    if item_kind not in KINDS:
                        raise ValueError('Unknown input kind')
                    self.server.app.submit(command.get('text'), command.get('source', 'external'), item_kind)
                elif kind == 'inbox_status':
                    app = self.server.app
                    self.wfile.write((json.dumps({'counts': app.inbox.counts(),
                        'open': app.inbox.open_count(), 'autonomy_paused': AUTONOMY_STOP.exists() or OWN_REST.exists(),
                        'busy': app.busy}) + '\n').encode())
                    self.wfile.flush()
                elif kind == 'microphone':
                    self.server.app.mic = command.get('enabled') is True
                    self.server.app.keep({'type': 'microphone', 'enabled': self.server.app.mic})
                    config = settings()
                    config['mic_enabled'] = self.server.app.mic
                    save_settings(config)
                    if not self.server.app.mic:
                        self.server.app.close_microphone()
                    self.server.app.emit({'type': 'state', 'text': 'Microphone enabled' if self.server.app.mic else 'Microphone stopped', 'mic': self.server.app.mic})
                    if not self.server.app.mic:
                        self.server.app.microphone_off()
                elif kind == 'microphone_status':
                    self.wfile.write((json.dumps({'enabled': self.server.app.mic,
                        'phase': getattr(self.server.app, 'mic_phase', 'unknown'),
                        'buffered_phrases': len(self.server.app.speech_buffer.phrases)}) + '\n').encode())
                    self.wfile.flush()
                elif kind == 'display_state':
                    mode = command.get('mode')
                    if mode in {'video', 'login', 'idle'}:
                        self.server.app.emit({'type': 'display_state', 'mode': mode})
                elif kind == 'cancel':
                    self.server.app.conversation.tools.stop()
                    # Recorded discard of queued human input only; observations stay.
                    self.server.app.inbox.discard_open('operator cancel', kinds=('human',))
                    self.server.app.emit({'type': 'state', 'text': 'Stopping…'})
                elif kind == 'clear':
                    if not self.server.app.busy:
                        self.server.app.conversation.clear()
                        self.server.app.speech_buffer = SpeechBuffer()
                        self.server.app.emit({'type': 'state', 'text': 'Conversation cleared'})
        except InboxFull as exc:
            self.server.app.emit({'type': 'error', 'text': str(exc)})
        except (ValueError, TypeError):
            self.server.app.emit({'type': 'error', 'text': 'Invalid input'})
        finally:
            with self.server.app.lock:
                self.server.app.clients.discard(self.request)


class Server(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True


def main():
    if SOCKET.exists():
        with socket.socket(socket.AF_UNIX) as probe:
            try:
                probe.connect(str(SOCKET))
            except OSError:
                SOCKET.unlink()
            else:
                raise SystemExit('Rose chatbot is already running')
    os.umask(0o077)
    with Server(str(SOCKET), Handler) as server:
        SOCKET.chmod(0o600)
        server.app = App()
        def terminate(*_):
            server.app.mic = False
            server.app.close_microphone()
            server.app.conversation.tools.stop()
            raise KeyboardInterrupt
        signal.signal(signal.SIGTERM, terminate)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            SOCKET.unlink(missing_ok=True)


if __name__ == '__main__':
    main()
