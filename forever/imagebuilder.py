"""Image Builder: bootfaehige ISO (USB/DVD, BIOS + UEFI), die direkt in einen Titel startet.

Nachbau des Amiga-Forever-"Image Builder" (Vorlage 'Amiga Forever DVD.rp-image', dort
Knoppix 2008 + E-UAE). Hier: aktuelles Arch-Livesystem + cage-Kiosk + FS-UAE/VICE.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from .core import BASE, DATA, Title, amiga_roms, rom_path, desktop_env

ISO_DIR = BASE / "iso"
WORK = Path(os.environ.get("FOREVER_ISO_WORK", ISO_DIR / "work"))
BASE_SYS = WORK / "base"
TOOLS = WORK / "tools"
PKG = Path(__file__).resolve().parent

ON_EXIT = {
    "restart": "Titel neu starten",
    "menu": "Zurueck zur Titelauswahl",
    "poweroff": "PC ausschalten",
    "reboot": "PC neu starten",
}


@dataclass
class ImageSpec:
    platform: str                    # "amiga" | "c64"
    titles: list                     # RP9-Pfade; 1 Titel = Direktstart, mehrere = Auswahlmenue
    output: Path
    label: str = "FOREVER"
    name: str = "Amiga Forever"
    on_exit: str = "restart"
    keymap: str = "de"
    boot_timeout: int = 2
    include_shared: bool = True      # Workbench-ADFs/HDFs/System fuer Systemtitel
    extra_fsuae: dict = field(default_factory=dict)
    kernel_args: str = ""            # z.B. "nomodeset" fuer problematische Grafikkarten
    debug: bool = False              # Journal + Emulatorausgabe auf die serielle Konsole


def base_ready():
    return all((BASE_SYS / f).is_file() for f in ("vmlinuz-linux", "initramfs-linux.img", "airootfs.sfs"))


def base_info():
    if not base_ready():
        return None
    size = sum((BASE_SYS / f).stat().st_size for f in ("vmlinuz-linux", "initramfs-linux.img", "airootfs.sfs"))
    date = (BASE_SYS / "build-date").read_text().strip() if (BASE_SYS / "build-date").exists() else "?"
    return {"size": size, "date": date}


def sanitize_label(label):
    label = re.sub(r"[^A-Z0-9_]", "_", label.upper())[:32]
    return label or "FOREVER"


def _link_or_copy(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def _needed_roms(titles):
    env = desktop_env()
    roms = {"aros-20250422", "aros-20250422-ext"}
    missing = []
    for t in titles:
        if t.platform != "amiga":
            continue
        _, rom, ext = amiga_roms(Title(t.path, env))
        for r in (rom, ext):
            if not r:
                continue
            if rom_path(env, r):
                roms.add(r)
            else:
                missing.append(r)
    return roms, missing


GRUB_CFG = """\
set default=0
set timeout={timeout}
set timeout_style=menu
insmod all_video
insmod iso9660
search --no-floppy --set=root --label {label}

menuentry "{name} starten" {{
    linux /arch/boot/x86_64/vmlinuz-linux archisobasedir=arch archisolabel={label} {quiet}
    initrd /arch/boot/x86_64/initramfs-linux.img
}}
menuentry "{name} (Grafik-Kompatibilitaetsmodus)" {{
    linux /arch/boot/x86_64/vmlinuz-linux archisobasedir=arch archisolabel={label} nomodeset {quiet}
    initrd /arch/boot/x86_64/initramfs-linux.img
}}
menuentry "{name} (komplett in den RAM laden)" {{
    linux /arch/boot/x86_64/vmlinuz-linux archisobasedir=arch archisolabel={label} copytoram {quiet}
    initrd /arch/boot/x86_64/initramfs-linux.img
}}
menuentry "PC neu starten" {{ reboot }}
menuentry "PC ausschalten" {{ halt }}
"""
QUIET = "quiet loglevel=3 rd.udev.log_level=3 systemd.show_status=false vt.global_cursor_default=0"


def stage(spec, log=print):
    """Stellt den ISO-Inhalt in einem Arbeitsverzeichnis zusammen."""
    if not base_ready():
        raise RuntimeError("Basissystem fehlt - zuerst iso/build-base.sh ausfuehren.")
    label = sanitize_label(spec.label)
    st = WORK / f"stage-{label}"
    if st.exists():
        shutil.rmtree(st)
    data = st / "forever"

    log("Basissystem verlinken ...")
    _link_or_copy(BASE_SYS / "airootfs.sfs", st / "arch/x86_64/airootfs.sfs")
    for f in ("vmlinuz-linux", "initramfs-linux.img"):
        _link_or_copy(BASE_SYS / f, st / "arch/boot/x86_64" / f)

    log("Programmcode kopieren ...")
    lib = data / "lib"
    shutil.copytree(PKG, lib / "forever", ignore=shutil.ignore_patterns("__pycache__", "gui*", "importer*"))
    shutil.copy2(PKG / "live" / "forever-boot.py", lib / "forever-boot.py")

    titles = [Title(p) for p in spec.titles]
    if not titles:
        raise ValueError("Keine Titel ausgewaehlt.")
    log(f"{len(titles)} Titel kopieren ...")
    rel = []
    for t in titles:
        dst = data / "titles" / t.path.name
        _link_or_copy(t.path, dst)
        rel.append(f"titles/{t.path.name}")

    if spec.platform == "amiga":
        roms, missing = _needed_roms(titles)
        if missing:
            log("WARNUNG: Kickstart nicht gefunden, AROS wird verwendet: " + ", ".join(sorted(set(missing))))
        env = desktop_env()
        for r in sorted(roms):
            p = rom_path(env, r)
            if p:
                _link_or_copy(p, data / "roms" / p.name)
        needs_shared = spec.include_shared and any(t.boot is not None or t.system == "a-aros" or
                                                   any(m.get("root") for m in t.media) for t in titles)
        if needs_shared:
            log("Workbench-Dateien kopieren ...")
            for sub in ("adf", "hdf", "dir"):
                src = DATA / "amiga" / "shared" / sub
                if src.is_dir():
                    shutil.copytree(src, data / "amiga-shared" / sub, copy_function=_copy_link)
    else:
        shutil.copytree(DATA / "c64" / "shared" / "rom", data / "c64-rom", copy_function=_copy_link)

    cfg = {
        "name": spec.name,
        "platform": spec.platform,
        "titles": rel,
        "mode": "autostart" if len(rel) == 1 else "menu",
        "on_exit": spec.on_exit,
        "extra_fsuae": spec.extra_fsuae,
        "debug": spec.debug,
    }
    (data / "boot.json").write_text(json.dumps(cfg, indent=2, ensure_ascii=False))
    (data / "session.env").write_text(f"FOREVER_KEYMAP={spec.keymap}\n")

    grub = st / "boot" / "grub"
    grub.mkdir(parents=True)
    args = QUIET + (" " + spec.kernel_args if spec.kernel_args else "")
    if spec.debug:
        args += " console=tty1 console=ttyS0,115200 systemd.journald.forward_to_console=1"
    (grub / "grub.cfg").write_text(GRUB_CFG.format(timeout=spec.boot_timeout, label=label,
                                                   name=spec.name, quiet=args))
    return st, label


def _copy_link(src, dst):
    _link_or_copy(Path(src), Path(dst))
    return dst


def build(spec, log=print):
    st, label = stage(spec, log)
    out = Path(spec.output).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    log("ISO erzeugen (grub-mkrescue) ...")
    script = (
        'set -e; T="$1"; mkdir -p "$T/stage" "$T/out" "$T/dev";'
        'mount --rbind /dev "$T/dev"; mount --bind "$2" "$T/stage"; mount --bind "$3" "$T/out";'
        'chroot "$T" grub-mkrescue -o "/out/$4" /stage -- -volid "$5" 2>&1'
    )
    with tempfile.TemporaryDirectory(dir=out.parent) as tmpout:
        name = out.name
        p = subprocess.run(["unshare", "--map-root-user", "--mount", "--", "sh", "-c", script, "sh",
                            str(TOOLS), str(st), tmpout, name, label],
                           capture_output=True, text=True)
        for line in p.stdout.splitlines():
            if line.strip():
                log("  " + line)
        if p.returncode != 0:
            raise RuntimeError(f"grub-mkrescue fehlgeschlagen ({p.returncode}): {p.stderr.strip()}")
        shutil.move(Path(tmpout) / name, out)
    shutil.rmtree(st, ignore_errors=True)
    log(f"Fertig: {out} ({out.stat().st_size / 2**20:.0f} MiB)")
    return out


def custom_title(platform, out_dir, *, title, system, media, systemrom=None, boot=None, **kw):
    """Eigene HDF/ADFs/D64 als temporaeres RP9 fuer das Image verpacken."""
    from .rp9tool import create
    safe = re.sub(r"[^\w\- ]", "_", title).strip() or "Eigener Titel"
    return create(Path(out_dir) / f"{safe}.rp9", title=title, system=system, media=media,
                  systemrom=systemrom, boot=boot, **kw)
