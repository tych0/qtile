#!/usr/bin/env python3
"""
This creates a minimal system tray icon using GTK.

GTK sets the systray class via `--name <class>` like:

    python systray.py --name <class>

The window will close itself when clicked.

If QTILE_TEST_READY_FIFO is set, "ready" is written to that fifo once the icon has been
embedded in a system tray.
"""
# flake8: noqa

import os

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gtk

systray = Gtk.StatusIcon()
systray.connect("activate", Gtk.main_quit)

ready_fifo = os.environ.get("QTILE_TEST_READY_FIFO")


def on_embedded(icon, _):
    global ready_fifo
    if ready_fifo is None or not icon.is_embedded():
        return
    # Make sure the X server has processed everything we sent while being embedded
    Gdk.Display.get_default().sync()
    with open(ready_fifo, "w") as f:
        f.write("ready\n")
    ready_fifo = None


systray.connect("notify::embedded", on_embedded)

Gtk.main()
