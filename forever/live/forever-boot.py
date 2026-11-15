#!/usr/bin/env python3
"""Startprogramm auf der bootfaehigen ISO (laeuft im cage-Kiosk nach dem Autologin)."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

DATA = Path(os.environ.get("FOREVER_DATA", "/run/archiso/bootmnt/forever"))
sys.path.insert(0, str(DATA / "lib"))

from forever.core import Env, Title, command_for  # noqa: E402

CFG = json.loads((DATA / "boot.json").read_text())
STATE = Path.home() / ".forever"
LOG = STATE / "boot.log"


def log(msg):
    STATE.mkdir(parents=True, exist_ok=True)
    with open(LOG, "a") as fh:
        fh.write(time.strftime("%H:%M:%S ") + msg + "\n")
    subprocess.run(["logger", "-t", "forever", msg], check=False)


def make_env():
    return Env(
        amiga_shared=DATA / "amiga-shared",
        c64_rom=DATA / "c64-rom",
        rom_dirs=[DATA / "roms"],
        state=STATE / "titles",
        fullscreen=True,
        readonly_shared=True,
        extra_fsuae={"keep_aspect": "1", "zoom": "auto", **CFG.get("extra_fsuae", {})},
    )


def power(action):
    log(f"power {action}")
    subprocess.run(["systemctl", action])
    time.sleep(30)


def wait_audio(timeout=10):
    """PipeWire/WirePlumber starten parallel - ohne Ausgabegeraet hat der Emulator keinen Ton."""
    t0 = time.time()
    while time.time() - t0 < timeout:
        r = subprocess.run(["wpctl", "inspect", "@DEFAULT_AUDIO_SINK@"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if r.returncode == 0:
            subprocess.run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "0.9"], check=False)
            subprocess.run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "0"], check=False)
            log(f"audio bereit nach {time.time() - t0:.1f}s")
            return True
        time.sleep(0.3)
    log("kein Audioausgang gefunden")
    return False


def play(path):
    t = Title(DATA / path, make_env())
    cmd, warn = command_for(t)
    if warn:
        log(warn)
    log("start: " + " ".join(cmd))
    t0 = time.time()
    if CFG.get("debug"):
        cmd = ["systemd-cat", "-t", Path(cmd[0]).name] + cmd
    with open(STATE / "emulator.log", "a") as out:
        rc = subprocess.run(cmd, cwd=t.workdir(), stdout=out, stderr=subprocess.STDOUT).returncode
    log(f"ende rc={rc} nach {time.time() - t0:.0f}s")
    return rc, time.time() - t0


# --------------------------------------------------------------------------
# Titelauswahl (GTK3, Vollbild)
# --------------------------------------------------------------------------

def choose():
    """Gibt den gewaehlten Titelpfad oder 'poweroff'/'reboot' zurueck."""
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import Gtk, GdkPixbuf, Gdk, GLib

    result = {"value": None}
    titles = []
    for rel in CFG["titles"]:
        try:
            titles.append((rel, Title(DATA / rel, make_env())))
        except Exception as e:  # defekte Pakete ueberspringen
            log(f"{rel}: {e}")

    css = Gtk.CssProvider()
    css.load_from_data(b"""
        window { background: #1b2a3a; }
        .head { color: #ffffff; font-size: 30px; font-weight: bold; padding: 24px 32px 8px 32px; }
        .hint { color: #a9c3dc; font-size: 14px; padding: 0 32px 16px 32px; }
        flowboxchild { padding: 10px; border-radius: 10px; }
        flowboxchild:selected, flowboxchild:hover { background: #326799; }
        .tile-title { color: #ffffff; font-size: 15px; font-weight: bold; }
        .tile-sub { color: #a9c3dc; font-size: 12px; }
        button.power { font-size: 14px; padding: 8px 18px; }
    """)
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css,
                                             Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    win = Gtk.Window(title=CFG.get("name", "Forever"))
    win.fullscreen()
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    win.add(box)
    top = Gtk.Box()
    head = Gtk.Label(label=CFG.get("name", "Forever"), xalign=0)
    head.get_style_context().add_class("head")
    top.pack_start(head, True, True, 0)
    for label, action in (("Neu starten", "reboot"), ("Ausschalten", "poweroff")):
        b = Gtk.Button(label=label)
        b.get_style_context().add_class("power")
        b.set_valign(Gtk.Align.CENTER)
        b.set_margin_end(16)
        b.connect("clicked", lambda _b, a=action: (result.update(value=a), Gtk.main_quit()))
        top.pack_end(b, False, False, 0)
    box.pack_start(top, False, False, 0)
    hint = Gtk.Label(label="Pfeiltasten + Enter oder Doppelklick zum Starten", xalign=0)
    hint.get_style_context().add_class("hint")
    box.pack_start(hint, False, False, 0)

    flow = Gtk.FlowBox(valign=Gtk.Align.START, max_children_per_line=8,
                       selection_mode=Gtk.SelectionMode.SINGLE, homogeneous=True)
    flow.set_activate_on_single_click(False)
    for rel, t in titles:
        tile = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        img = Gtk.Image()
        for name in t.previews():
            data = t.read_member(name)
            if data:
                try:
                    loader = GdkPixbuf.PixbufLoader()
                    loader.write(data)
                    loader.close()
                    pb = loader.get_pixbuf().scale_simple(240, 180, GdkPixbuf.InterpType.BILINEAR)
                    img.set_from_pixbuf(pb)
                    break
                except GLib.Error:
                    continue
        img.set_size_request(240, 180)
        tile.pack_start(img, False, False, 0)
        lt = Gtk.Label(label=t.title, max_width_chars=26, ellipsize=3)
        lt.get_style_context().add_class("tile-title")
        tile.pack_start(lt, False, False, 0)
        ls = Gtk.Label(label=" · ".join(x for x in (t.year, t.publisher) if x), max_width_chars=30, ellipsize=3)
        ls.get_style_context().add_class("tile-sub")
        tile.pack_start(ls, False, False, 0)
        tile.rel = rel
        flow.add(tile)
    flow.connect("child-activated",
                 lambda _f, child: (result.update(value=child.get_child().rel), Gtk.main_quit()))
    sc = Gtk.ScrolledWindow()
    sc.add(flow)
    box.pack_start(sc, True, True, 0)
    win.connect("destroy", Gtk.main_quit)
    win.show_all()
    first = flow.get_child_at_index(0)
    if first:
        flow.select_child(first)
        first.grab_focus()
    Gtk.main()
    win.destroy()
    while Gtk.events_pending():
        Gtk.main_iteration()
    return result["value"]


def main():
    log(f"boot: {CFG.get('name')} ({CFG.get('mode')})")
    wait_audio()
    mode, on_exit = CFG.get("mode", "autostart"), CFG.get("on_exit", "restart")
    quick_fails = 0
    while True:
        if mode == "menu":
            sel = choose()
            if sel in ("poweroff", "reboot"):
                power(sel)
                continue
            if not sel:
                continue
        else:
            sel = CFG["titles"][0]
        try:
            rc, secs = play(sel)
        except Exception as e:
            log(f"Fehler: {e!r}")
            rc, secs = 1, 0
        # Absturzschleife vermeiden: dreimal sofort beendet -> zur Auswahl / ausschalten
        quick_fails = quick_fails + 1 if secs < 5 else 0
        if quick_fails >= 3:
            log("Emulator startet nicht - siehe ~/.forever/emulator.log")
            if mode != "menu":
                power("poweroff")
            quick_fails = 0
            continue
        if on_exit in ("poweroff", "reboot"):
            power(on_exit)


if __name__ == "__main__":
    main()
