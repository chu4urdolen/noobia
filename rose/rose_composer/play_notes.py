#!/usr/bin/env python3
"""Play a MIDI file into a WAV with the system's FluidSynth library: play_notes.py IN.mid OUT.wav. No sound card, no network.

Runs as its own process, so that a fault in the C library cannot reach the web page that asked."""
import ctypes
import ctypes.util
import sys

SOUNDS = "/usr/share/sounds/sf2/default-GM.sf2"


def main(midi: str, wav: str) -> int:
    lib = ctypes.CDLL(ctypes.util.find_library("fluidsynth") or "libfluidsynth.so.3")
    pointer, text, number = ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int
    for name, result, arguments in (
            ("new_fluid_settings", pointer, []), ("new_fluid_synth", pointer, [pointer]), ("new_fluid_player", pointer, [pointer]),
            ("new_fluid_file_renderer", pointer, [pointer]), ("fluid_settings_setstr", number, [pointer, text, text]),
            ("fluid_settings_setnum", number, [pointer, text, ctypes.c_double]), ("fluid_settings_setint", number, [pointer, text, number]),
            ("fluid_synth_sfload", number, [pointer, text, number]), ("fluid_player_add", number, [pointer, text]),
            ("fluid_player_play", number, [pointer]), ("fluid_player_get_status", number, [pointer]),
            ("fluid_file_renderer_process_block", number, [pointer]), ("delete_fluid_file_renderer", None, [pointer]),
            ("delete_fluid_player", None, [pointer]), ("delete_fluid_synth", None, [pointer]), ("delete_fluid_settings", None, [pointer])):
        call = getattr(lib, name)
        call.restype, call.argtypes = result, arguments
    settings = lib.new_fluid_settings()
    for key, value in (("audio.file.name", wav), ("audio.file.type", "wav"), ("audio.file.format", "s16"), ("player.timing-source", "sample")):
        lib.fluid_settings_setstr(settings, key.encode(), value.encode())
    lib.fluid_settings_setint(settings, b"synth.lock-memory", 0)
    lib.fluid_settings_setnum(settings, b"synth.gain", 0.3)
    lib.fluid_settings_setnum(settings, b"synth.sample-rate", 48000.0)
    synth = lib.new_fluid_synth(settings)
    if lib.fluid_synth_sfload(synth, SOUNDS.encode(), 1) < 0:
        sys.exit("no instruments: " + SOUNDS)
    player = lib.new_fluid_player(synth)
    if lib.fluid_player_add(player, midi.encode()) != 0:
        sys.exit("cannot read " + midi)
    renderer = lib.new_fluid_file_renderer(synth)
    lib.fluid_player_play(player)
    while lib.fluid_player_get_status(player) == 1:
        if lib.fluid_file_renderer_process_block(renderer) != 0:
            sys.exit("cannot write " + wav)
    for _ in range(48000 * 2 // 64):                        # let the last notes ring
        lib.fluid_file_renderer_process_block(renderer)
    lib.delete_fluid_file_renderer(renderer)
    lib.delete_fluid_player(player)
    lib.delete_fluid_synth(synth)
    lib.delete_fluid_settings(settings)
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
