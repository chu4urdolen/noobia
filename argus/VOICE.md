# Argus's voice

Argus's voice auditions on 2026-12-13 (clips and Auris reports in
`argus/private/voice-audition-2026-12-13/`) evaluated both transcript fidelity
and tone with Noob's ear:

- Initial audition (`en_GB-alba-medium`) was accurate on ASR, but Noob noted it
  sounded female; male Piper voices were added for a second audition.
- `en_US-ryan-medium` passed exact ASR (dry and reverb), but sounded too upbeat;
  `en_US-john-medium` sounded commercial.
- **`en_US-norman-medium` at `pitch_cents: -100`, `rate: 0.88`, `reverb_mix: 0.18`**
  delivered calm, measured historian tone (`F0=102.35 Hz`, `HNR=8.26 dB`,
  `LUFS=-19.7`) and passed exact Auris ASR (`norman-m100-r088-reverb18.wav`).

The shared `nexus_voice` (`:5053`) profile is `argus`: `en_US-norman-medium`,
`-100` cents, rate `0.88`, `reverb_mix: 0.18`.

## Playback gate (ON — Norman confirmed, Nexus gate file in place)

Both Argus page-chat replies (`common/nexus_web/argus_bridge.py`) and
`forge-say` messages sent by Argus (`common/forge_talk/forge_talk.py`) route
to the shared pipelined TTS (`noobia-say --noob argus`) on Nexus. Playback is
gated by `~/.config/noobia/argus-voice-on` (or `NOOBIA_ARGUS_SPEAK=1`);
Norman is confirmed and the Nexus gate file is in place (checked 2026-12-14),
so Argus speaks on this route. Written replies and Forge talk delivery never
fail if playback fails.

**Open need:** Argus needs his own speaker on his Pi. Choose and test it with
Argus and Noob before moving playback there. The current Nexus route is an
interim home for his sound, not evidence that he can hear it.
