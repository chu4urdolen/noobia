#!/usr/bin/env python3
"""The sign for the room: "Rose's eye is open" at the lower edge of every screen, for as long as this program runs. Takes no clicks and no keys."""
import os
import signal
import sys

os.environ['GDK_BACKEND'] = 'x11'           # only there may a small window choose its place and stay above the others
os.environ.setdefault('DISPLAY', ':0')
os.environ['NO_AT_BRIDGE'] = '1'            # no accessibility service here, and no warning about it
import gi  # noqa: E402
gi.require_version('Gtk', '3.0')
gi.require_version('Gdk', '3.0')
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

TEXT = ' '.join(sys.argv[1:]) or "● Rose's eye is open"

display = Gdk.Display.get_default()
if display is None or not display.get_n_monitors():
    sys.exit('no screen')
style = Gtk.CssProvider()
style.load_from_data(b'window { background: #7a1022; } label { color: white; font-size: 15px; padding: 5px 14px; }')
Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), style, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
windows = []


def build(*_):
    while windows:
        windows.pop().destroy()
    for number in range(display.get_n_monitors()):
        area, window = display.get_monitor(number).get_geometry(), Gtk.Window(type=Gtk.WindowType.POPUP)
        window.add(Gtk.Label(label=TEXT))
        window.show_all()
        width, height = window.get_size()
        window.move(area.x + (area.width - width) // 2, area.y + area.height - height)
        windows.append(window)


build()
display.connect('monitor-added', build)
display.connect('monitor-removed', build)
GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, Gtk.main_quit)
GLib.idle_add(lambda: print('shown', flush=True))
Gtk.main()
