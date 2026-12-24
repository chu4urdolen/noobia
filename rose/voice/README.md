# Rose voice

A small C front end for Rose's local voice pipeline:

1. Piper synthesizes speech with the `en_GB-cori-high` model.
2. SoX applies the original randomized lower pitch, chorus, and reverse-reverb effects.
3. PipeWire plays the processed WAV through the selected audio sink.
4. Temporary dry and processed WAV files are removed, including after failures.

## Build and use

```sh
make install-user
rose-say "Hello from Rose."
```

SoX, Piper, and `pw-play` must be available. The existing Piper installation and
voice are used by default. Configuration can be overridden with:

- `ROSE_PIPER_BIN`
- `ROSE_PIPER_VOICE`
- `ROSE_SOX_BIN`
- `ROSE_AUDIO_SINK` (defaults to PipeWire's default output)

The `rose-say` launcher keeps these paths and the local SoX runtime configuration
in one place. After the one-time user installation, speaking requires only the
command and quoted text.

If `~/.config/rose-tools/hue.conf` exists, `rose-say` also animates the configured
Hue light from the speech envelope. Set `ROSE_HUE_ENABLED=0` for audio only, or
set `ROSE_HUE_COLOR=red,green,blue` to change the default green light color.

Text is split at sentence-ending punctuation. Several places make sentences at the same time: Nexus two, Argus one,
Syra one, each with Piper and then SoX. One player gets all of it as one unbroken stream (`pw-cat --raw`), in text order.
If a sentence is late, the player gets silence until it is there, and a fast place makes it once more; the first
finished recording wins. A machine that goes away costs nothing but its own sentence, which another one makes again.

The light runs beside the voice and follows it by the clock. The bridge needs about 180 ms for one change, so it leaves
out the levels it is too slow for. It never decides when the next sentence starts. (Until 2026-12-25 it did: 125 ms per
level and 180 ms per change made pauses of several seconds.)

## Distributed workers

`rose-voice-worker` accepts only authenticated `PIPER`, `SOX`, and `ENVELOPE`
tasks from AI contacts. Inputs and returned artifacts are bounded to 64 MiB and
verified with SHA-256. Worker TCP ports are the contact's Council AI port plus
1000. The initiator always retains arbitration, ordered playback, Hue ownership,
and cleanup.

`rose-voice` uses only `PIPER` on Nexus (contact Aria) and on Argus; SoX and the light levels take milliseconds and stay
on the initiator. A worker needs Piper and the voice in `~/piper`. Install
and start a worker for the local Council identity with:

```sh
make install-user
systemctl --user daemon-reload
systemctl --user enable --now rose-voice-worker@Rose.service
```

The launcher prefers `~/.config/rose-tools/contacts.json` and falls back to the
installed Council contacts. Contact entries may include numeric `RAM` in GiB;
the shared inventory uses Aria `64`, Rose `16`, and Argus `8`.

Voice-worker connects time out after 5 seconds, idle network operations after
120 seconds, and Piper/SoX stages after 120 seconds. Override the local process
deadline with `ROSE_STAGE_TIMEOUT_SECONDS` (1–3600). Workers isolate requests in
child processes, accept at most four concurrent tasks, and send a systemd
watchdog heartbeat at least every five seconds, also while they are busy. Initiators log timing lines
per sentence to stderr (`gap_ms` is the pause a listener hears because a sentence was late), for example:

```text
[voice] stage=speech sentence=2 executor=Aria status=complete duration_ms=1874
[voice] play sentence=2 seconds=3.4 gap_ms=0
```

If a worker restarts every few seconds with `cannot open /etc/noobia-council/contacts.json`, the group `noobia-council` cannot read that
file: `sudo chgrp noobia-council` it and keep mode 640 (Argus, 2026-12-08). Do not copy the file; it holds keys.

## JBL keepalive

`rose-jbl-keepalive` maintains a silent 48 kHz stereo stream to the JBL's stable
PipeWire node. PipeWire mixes ordinary speech over this stream, so the keepalive
does not claim exclusive playback or alter speech volume. Install and enable it
with:

```sh
make install-user
systemctl --user daemon-reload
systemctl --user enable --now rose-jbl-keepalive.service
```

Set `ROSE_JBL_TARGET` in a service override if the Bluetooth node name changes.
