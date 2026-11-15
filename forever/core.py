"""RP9-Titel lesen und mit FS-UAE (Amiga) bzw. VICE (Commodore 8-Bit) starten."""
import os
import shutil
import subprocess
import sys
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
# Eigene Inhalte aus Amiga Forever / C64 Forever (forever.py import), nicht Teil des Projekts
DATA = Path(os.environ.get("FOREVER_DATA") or BASE / "data").expanduser()
NS = "{http://www.retroplatform.com}"
CLOANTO_MAGIC = b"AMIROMTYPE1"


# --------------------------------------------------------------------------
# Umgebung (Desktop oder bootfaehiges Livesystem)
# --------------------------------------------------------------------------

def fsuae_kickstarts_dirs():
    """Moegliche Kickstart-Ordner von FS-UAE (eigene Einstellung, XDG-Dokumente, Standardnamen)."""
    dirs = []
    cfg = Path.home() / ".config/fs-uae/kickstarts-dir"
    if cfg.is_file() and cfg.read_text().strip():
        dirs.append(Path(cfg.read_text().strip()).expanduser())
    try:
        docs = subprocess.run(["xdg-user-dir", "DOCUMENTS"], capture_output=True, text=True).stdout.strip()
    except FileNotFoundError:
        docs = ""
    for d in (docs, Path.home() / "Dokumente", Path.home() / "Documents"):
        if d and (Path(d) / "FS-UAE" / "Kickstarts") not in dirs:
            dirs.append(Path(d) / "FS-UAE" / "Kickstarts")
    return dirs


@dataclass
class Env:
    amiga_shared: Path          # enthaelt adf/ hdf/ dir/ rom/
    c64_rom: Path               # C64-Forever-ROMs (MAX, VIC 1001)
    rom_dirs: list              # Suchreihenfolge fuer unverschluesselte Kickstarts
    state: Path                 # beschreibbare Arbeitskopien der Titel
    kickstarts: Path = None     # Ziel fuer entschluesselte ROMs
    fullscreen: bool = False
    readonly_shared: bool = False   # Shared-Verzeichnisse vor Schreibzugriff in state kopieren
    extra_fsuae: dict = field(default_factory=dict)
    extra_vice: list = field(default_factory=list)


def desktop_env():
    state = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "forever-linux"
    kick = DATA / "amiga" / "kickstarts"
    return Env(
        amiga_shared=DATA / "amiga" / "shared",
        c64_rom=DATA / "c64" / "shared" / "rom",
        rom_dirs=[kick, *fsuae_kickstarts_dirs(), DATA / "amiga" / "shared" / "rom"],
        state=state,
        kickstarts=kick,
    )


# --------------------------------------------------------------------------
# RP9
# --------------------------------------------------------------------------

def strip_ns(root):
    for e in root.iter():
        if isinstance(e.tag, str) and e.tag.startswith(NS):
            e.tag = e.tag[len(NS):]
    return root


class Title:
    def __init__(self, path, env=None):
        self.path = Path(path)
        self.env = env or desktop_env()
        with zipfile.ZipFile(self.path) as z:
            data = z.read("rp9-manifest.xml")
            self.members = z.namelist()
        self.root = strip_ns(ET.fromstring(data.decode("utf-8-sig")))
        app = self.root.find("application")
        if app is None:
            raise ValueError("kein <application> im Manifest")
        self.app = app
        d = app.find("description")
        if d is None:
            d = ET.Element("description")
        self.title = d.findtext("title", self.path.stem)
        self.year = d.findtext("year", "")
        self.kind = d.findtext("type", "")
        self.genre = d.findtext("genre", "")
        self.rating = d.findtext("rating", "")
        self.language = d.findtext("language", "")
        pub = d.find("entity")
        self.publisher = pub.text if pub is not None and pub.text else ""
        self.systemrom = d.findtext("systemrom")
        self.joystick = d.findtext("joystick") == "true"
        self.mouse = d.findtext("mouse") == "true"
        cfg = app.find("configuration")
        self.cfg = cfg if cfg is not None else ET.Element("configuration")
        self.system = self.cfg.findtext("system", "")
        self.compat = {e.text for e in self.cfg.findall("compatibility")}
        self.peripherals = self.cfg.findall("peripheral")
        self.boot = self.cfg.find("boot")
        media = app.find("media")
        self.media = sorted(list(media) if media is not None else [],
                            key=lambda e: int(e.get("priority", "99")))
        st = app.find("startup")
        self.autorun = st is None or st.find("run") is None or st.find("run").get("auto") == "true"
        self.category = self.path.parent.name

    @property
    def platform(self):
        return "amiga" if self.system.startswith("a-") else "c64"

    @property
    def playable(self):
        return self.kind not in ("video", "gallery") and bool(self.system)

    def peripheral(self, name):
        return [p for p in self.peripherals if p.text == name]

    def medium_kinds(self):
        kinds = {m.tag for m in self.media}
        if self.boot is not None:
            kinds.add({"adf": "floppy", "hdf": "harddrive", "dir": "harddrive"}.get(self.boot.get("type"), "floppy"))
        return kinds

    def read_member(self, name):
        with zipfile.ZipFile(self.path) as z:
            for m in self.members:
                if m.lower() == name.lower():
                    return z.read(m)
        return None

    def previews(self):
        imgs = []
        extras = self.app.find("extras")
        if extras is not None:
            for i in extras.findall("image"):
                if i.text and i.get("root", "embedded") == "embedded":
                    imgs.append((int(i.get("priority", "99")), i.get("type", ""), i.text))
        imgs.sort(key=lambda x: (x[1] != "screen-running", x[0]))
        names = [n for _, _, n in imgs]
        for m in self.members:
            if m.lower().startswith("rp9-preview") and m not in names:
                names.append(m)
        return names

    def help_text(self):
        for m in self.members:
            if m.lower().startswith("rp9-help") and m.lower().endswith(".txt"):
                raw = self.read_member(m) or b""
                return raw.decode("utf-8-sig", "replace")
        return ""

    def workdir(self):
        """Entpackt das RP9 einmalig in ein beschreibbares Verzeichnis (Spielstaende, HDF-Schreibzugriffe)."""
        wd = self.env.state / self.platform / self.path.stem
        stamp = wd / ".rp9-extracted"
        if not stamp.exists() or stamp.stat().st_mtime < self.path.stat().st_mtime:
            wd.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(self.path) as z:
                z.extractall(wd)
            stamp.touch()
        return wd

    def embedded(self, name):
        """Pfad einer im RP9 enthaltenen Datei (Manifest nutzt Windows-Trenner)."""
        name = name.replace("\\", "/")
        for m in self.members:
            if m.lower() == name.lower():
                return self.workdir() / m
        return None

    def files_with_ext(self, *exts):
        return [self.workdir() / m for m in self.members if m.lower().endswith(exts)]


def scan(platform, env=None):
    titles = []
    root = DATA / platform / "titles"
    for f in sorted(root.rglob("*.rp9")):
        try:
            titles.append(Title(f, env))
        except Exception as e:
            print(f"Uebersprungen: {f.name}: {e}", file=sys.stderr)
    return titles


# --------------------------------------------------------------------------
# Amiga ROMs
# --------------------------------------------------------------------------

def find_rom_key(env, explicit=None):
    candidates = [explicit] if explicit else []
    candidates += [d / "rom.key" for d in env.rom_dirs] + [env.amiga_shared / "rom" / "rom.key"]
    for c in candidates:
        if c and Path(c).is_file():
            return Path(c)
    return None


def decrypt_roms(env, key_path):
    key = Path(key_path).read_bytes()
    env.kickstarts.mkdir(parents=True, exist_ok=True)
    n = 0
    for src in sorted((env.amiga_shared / "rom").glob("*.rom")):
        raw = src.read_bytes()
        if not raw:
            continue
        if raw.startswith(CLOANTO_MAGIC):
            body = raw[len(CLOANTO_MAGIC):]
            raw = bytes(b ^ key[i % len(key)] for i, b in enumerate(body))
        (env.kickstarts / src.name).write_bytes(raw)
        n += 1
    if Path(key_path).resolve() != (env.kickstarts / "rom.key").resolve():
        shutil.copy(key_path, env.kickstarts / "rom.key")
    return n


def is_plain_rom(p):
    p = Path(p)
    if not p.is_file() or p.stat().st_size == 0:
        return False
    with open(p, "rb") as fh:
        return fh.read(len(CLOANTO_MAGIC)) != CLOANTO_MAGIC


def rom_path(env, name):
    """Liefert eine nutzbare (unverschluesselte) ROM-Datei oder None."""
    if not name:
        return None
    fname = name if name.endswith(".rom") else f"{name}.rom"
    for d in env.rom_dirs:
        if is_plain_rom(Path(d) / fname):
            return Path(d) / fname
    key = find_rom_key(env)
    if key and env.kickstarts and not (env.kickstarts / fname).exists():
        decrypt_roms(env, key)
        return rom_path(env, name)
    return None


def available_roms(env):
    seen = {}
    for d in env.rom_dirs:
        for p in sorted(Path(d).glob("*.rom")) if Path(d).is_dir() else []:
            if p.name not in seen and is_plain_rom(p):
                seen[p.name] = p
    return seen


# system -> (FS-UAE model, ROM-Familie, Default-ROM-Version)
AMIGA_SYSTEMS = {
    "a-500":     ("A500",      "",      "130"),
    "a-2000":    ("A500",      "",      "130"),
    "a-500plus": ("A500+",     "",      "204"),
    "a-600":     ("A600",      "a600",  "205"),
    "a-1000":    ("A1000",     "",      "100"),
    "a-1200":    ("A1200",     "a1200", "310"),
    "a-3000":    ("A3000",     "a3000", "310"),
    "a-4000":    ("A4000/040", "a4000", "310"),
    "a-4xxx":    ("A4000/040", "a4000", "3x0"),
    "a-walker":  ("A4000/040", "a4000", "320"),
    "a-cd32":    ("CD32",      "cd32",  "310"),
    "a-cdtv":    ("CDTV",      "",      "130"),
    "a-aros":    ("A1200",     "",      "aros"),
}
AMIGA_SYSTEM_NAMES = {
    "a-500": "Amiga 500", "a-500plus": "Amiga 500+", "a-600": "Amiga 600", "a-1000": "Amiga 1000",
    "a-1200": "Amiga 1200", "a-2000": "Amiga 2000", "a-3000": "Amiga 3000", "a-4000": "Amiga 4000",
    "a-cd32": "CD32", "a-cdtv": "CDTV", "a-aros": "AROS",
}

# Workbench-Version der Bootmedien -> Kickstart-Version
BOOT_TO_ROM = {"100": "100", "134": "130", "135": "130", "204": "204", "310": "310", "311": "310", "3x0": "3x0"}


def amiga_roms(t):
    env = t.env
    model, family, default = AMIGA_SYSTEMS.get(t.system, ("A500", "", "130"))
    ver = t.systemrom or (BOOT_TO_ROM.get(t.boot.text) if t.boot is not None else None) or default
    if ver.endswith(".rom"):        # eigenes ROM per Dateiname (RP9-Toolbox / Image Builder)
        return model, ver[:-4], None
    if t.system == "a-600" and ver in ("204", "205"):
        ver = "205"
    ext = None
    if ver == "aros":
        return model, "aros-20250422", "aros-20250422-ext"
    if t.system == "a-cd32":
        ext = "amiga-os-310-cd32-ext"
    elif t.system == "a-cdtv":
        ext = "amiga-os-130-cdtv-ext"
    if ver == "320":
        return model, "amiga-os-320-walker", ext
    names = []
    if family:
        names.append(f"amiga-os-{ver}-{family}")
    names.append(f"amiga-os-{ver}")
    if ver == "110":
        names.insert(0, "amiga-os-110-pal")
    for n in names:
        if rom_path(env, n):
            return model, n, ext
    return model, names[0], ext


def _writable(env, path):
    """Im Livesystem liegen Shared-Daten auf der (schreibgeschuetzten) ISO -> Kopie im RAM."""
    path = Path(path)
    if not env.readonly_shared:
        return path
    dst = env.state / "shared-rw" / path.name
    if not dst.exists():
        dst.parent.mkdir(parents=True, exist_ok=True)
        if path.is_dir():
            shutil.copytree(path, dst, symlinks=True)
        else:
            shutil.copy2(path, dst)
            dst.chmod(0o644)
    return dst


def amiga_config(t):
    env = t.env
    model, rom, ext = amiga_roms(t)
    wd = t.workdir()
    cfg = {"amiga_model": model}
    warn = None

    kick = rom_path(env, rom)
    kick_ext = rom_path(env, ext) if ext else None
    if kick is None or (ext and kick_ext is None):
        # Kein rom.key vorhanden -> freies AROS-ROM als Ersatz
        kick, kick_ext = rom_path(env, "aros-20250422"), rom_path(env, "aros-20250422-ext")
        cfg["fast_memory"] = "8192"
        warn = (f"Original-Kickstart ({rom}) nicht verfuegbar - starte mit AROS-ROM.\n"
                f"Fuer volle Kompatibilitaet: forever.py roms /pfad/zu/rom.key")
    if kick:
        cfg["kickstart_file"] = str(kick)
    if kick_ext:
        cfg["kickstart_ext_file"] = str(kick_ext)

    # CPU / Speicher
    for p in t.peripheral("cpu"):
        if p.get("type"):
            cfg["cpu"] = p.get("type")
        if p.get("speed") == "max":
            cfg["uae_cpu_speed"] = "max"
    for p in t.peripheral("fpu"):
        cfg["fpu"] = p.get("type", "68881")
    if "jit" in t.compat or t.peripheral("jit"):
        cfg["jit_compiler"] = "1"
        cfg.setdefault("cpu", "68040" if model.startswith("A4000") else "68020")
        cfg["uae_cpu_speed"] = "max"
    for p in t.peripheral("jit"):
        cfg["uae_cachesize"] = str(int(p.get("memory", "8388608")) // 1024)
        if p.get("fpu") == "false":
            cfg["uae_compfpu"] = "false"
    for r in t.cfg.findall("ram"):
        kb = int(r.text or 0) // 1024
        if r.get("type") == "chip":
            cfg["chip_memory"] = str(kb)
        elif r.get("type") == "fast" and kb:
            cfg["fast_memory"] = str(min(kb, 8192))
        elif r.get("type") == "z3" and kb:
            cfg["zorro_iii_memory"] = str(kb)
            if cfg.get("cpu", "68020") in ("68000", "68010") or model == "A1200":
                cfg.setdefault("cpu", "68020")  # Z3 braucht 32-Bit-Adressraum
    if t.peripheral("a-501") or t.system == "a-2000":
        cfg["slow_memory"] = "512"
    for p in t.peripheral("rtg"):
        cfg["graphics_card"] = "picasso-iv" if "picasso" in p.get("type", "") else "uaegfx"
        cfg["graphics_memory"] = str(int(p.get("memory", "4194304")) // 1024)

    # Laufwerke
    if "turbo-floppy" in t.compat:
        cfg["floppy_drive_speed"] = "0"
    if t.peripheral("silent-drives"):
        cfg["floppy_drive_volume"] = "0"
    units = [int(p.get("unit", "0")) for p in t.peripheral("floppy")]

    sh = env.amiga_shared
    floppies, hds, readonly = [], [], set()
    if t.boot is not None:
        btype, bver = t.boot.get("type"), t.boot.text
        if btype == "adf":
            floppies.append(sh / "adf" / f"amiga-os-{bver}-workbench.adf")
            floppies += sorted((sh / "adf").glob(f"amiga-os-{bver}-[!w]*.adf"))
        elif btype == "hdf":
            hds.append((sh / "hdf" / f"workbench-{bver}.hdf", None))
            if t.boot.get("readonly") == "true":
                readonly.add(0)
        elif btype == "dir":
            hds.append((_writable(env, sh / "dir" / "System"), "System"))
    for m in t.media:
        if m.tag == "floppy":
            p = t.embedded(m.text or "")
            if p:
                floppies.append(p)
        elif m.tag == "harddrive":
            if m.get("root") == "shared":
                ex = env.state / "amiga" / "Shared"
                ex.mkdir(parents=True, exist_ok=True)
                hds.append((ex, m.get("volumename", "Shared")))
            elif m.get("root") == "data" and m.text:
                want = m.text.replace("\\", "/").split("/")[-1].lower()
                for d in sorted((sh / "dir").iterdir()) if (sh / "dir").is_dir() else []:
                    if d.is_dir() and d.name.lower() == want:
                        hds.append((_writable(env, d), m.get("volumename", d.name)))
            elif m.text:
                p = t.embedded(m.text)
                if p:
                    hds.append((p, m.get("volumename")))
                    if m.get("readonly") == "true":
                        readonly.add(len(hds) - 1)
        elif m.tag in ("cdrom", "optical"):
            p = t.embedded(m.text or "")
            if p:
                cfg["cdrom_drive_0"] = str(p)

    if t.system == "a-aros" and not floppies and not hds:
        floppies.append(sh / "adf" / "aros-20250422-boot.adf")

    drives = max([len(floppies) if not hds else 1] + [u + 1 for u in units] + [1])
    drives = min(drives, 4)
    if floppies:
        cfg["floppy_drive_count"] = str(drives)
        for i, f in enumerate(floppies[:drives]):
            cfg[f"floppy_drive_{i}"] = str(f)
        for i, f in enumerate(floppies):
            cfg[f"floppy_image_{i}"] = str(f)
    for i, (p, label) in enumerate(hds):
        cfg[f"hard_drive_{i}"] = str(p)
        if label and Path(p).is_dir():
            cfg[f"hard_drive_{i}_label"] = label
        if i in readonly:
            cfg[f"hard_drive_{i}_read_only"] = "1"

    if env.fullscreen:
        cfg["fullscreen"] = "1"
    cfg.update(env.extra_fsuae)
    path = wd / "fs-uae.fs-uae"
    path.write_text("[fs-uae]\n" + "".join(f"{k} = {v}\n" for k, v in cfg.items()))
    return path, warn


# --------------------------------------------------------------------------
# Commodore 8-Bit (VICE)
# --------------------------------------------------------------------------

def vice_systems(rom):
    """system -> (Emulator, Zusatzoptionen)"""
    return {
        "c-64":      ("x64sc", []),
        "c-max":     ("x64sc", ["-model", "ultimax"]),
        "c-128":     ("x128", []),
        "c-vic20":   ("xvic", []),
        "c-vic1001": ("xvic", ["-kernal", str(rom / "c-vic20-kernal-jp.rom"),
                               "-chargen", str(rom / "c-vic20-chargen-jp.rom")]),
        "c-16":      ("xplus4", ["-model", "c16"]),
        "c-plus4":   ("xplus4", ["-model", "plus4"]),
        "c-232":     ("xplus4", ["-model", "c232"]),
        "c-v364":    ("xplus4", ["-model", "v364"]),
        "c-2001":    ("xpet", ["-model", "2001"]),
        "c-3032":    ("xpet", ["-model", "3032"]),
        "c-4032":    ("xpet", ["-model", "4032"]),
        "c-8032":    ("xpet", ["-model", "8032"]),
        "c-510":     ("xcbm5x0", []),
        "c-610":     ("xcbm2", ["-model", "610"]),
        "c-720":     ("xcbm2", ["-model", "720"]),
    }


C64_SYSTEM_NAMES = {
    "c-64": "C64", "c-128": "C128", "c-vic20": "VIC-20", "c-vic1001": "VIC-1001", "c-16": "C16",
    "c-plus4": "Plus/4", "c-232": "CBM 232", "c-v364": "CBM V364", "c-2001": "PET 2001",
    "c-3032": "CBM 3032", "c-4032": "CBM 4032", "c-8032": "CBM 8032", "c-510": "CBM 510",
    "c-610": "CBM 610", "c-720": "CBM 720", "c-max": "MAX Machine",
}


VICE_FULLSCREEN = {
    "x64sc": ["-VICIIfull"], "x128": ["-VICIIfull", "-VDCfull"], "xvic": ["-VICfull"],
    "xplus4": ["-TEDfull"], "xpet": ["-CRTCfull"], "xcbm2": ["-CRTCfull"], "xcbm5x0": ["-VICIIfull"],
}


def joystick_device():
    if "FOREVER_JOY" in os.environ:
        return os.environ["FOREVER_JOY"]
    # 4 = erster echter Joystick/Gamepad, 1 = Ziffernblock
    return "4" if Path("/dev/input/js0").exists() else "1"


def vice_command(t):
    env = t.env
    emu, args = vice_systems(env.c64_rom).get(t.system, ("x64sc", []))
    cmd = [emu] + list(args)
    wd = t.workdir()

    if t.system == "c-max":
        cart = wd / "max-basic-ultimax.bin"
        if not cart.exists():
            cart.write_bytes((env.c64_rom / "c-max-cartridge-max-basic-basic.rom").read_bytes() +
                             (env.c64_rom / "c-max-cartridge-max-basic-kernal.rom").read_bytes())
        cmd += ["-cartultimax", str(cart)]

    for p in t.peripheral("floppy"):
        typ = p.get("type", "").replace("c-", "")
        if typ.isdigit():
            cmd += [f"-drive{p.get('unit', '8')}type", typ]
    for p in t.peripheral("input-joystick"):
        cmd += [f"-joydev{p.get('unit', '2')}", joystick_device()]
    if "turbo-cpu" in t.compat:
        cmd += ["-warp"]
    for c in t.cfg.findall("cartridge"):     # eigene Module (RP9-Toolbox)
        p = t.embedded(c.text or "")
        if p:
            cmd += ["-cartcrt", str(p)]
    for m in t.media:
        if m.tag == "cartridge" and m.get("type") != "tag":
            p = t.embedded(m.text or "")
            if p:
                cmd += ["-cartcrt", str(p)]

    disks = [t.embedded(m.text) for m in t.media if m.tag == "floppy" and m.text]
    tapes = [t.embedded(m.text) for m in t.media if m.tag in ("tape", "file") and m.text]
    disks = [d for d in disks if d]
    tapes = [d for d in tapes if d]
    if not disks and not tapes:
        disks = t.files_with_ext(".d64", ".d71", ".d81", ".g64")
        tapes = t.files_with_ext(".t64", ".tap", ".prg")

    if len(disks) > 1:
        fl = wd / "disks.vfl"
        fl.write_text("# Vice fliplist file\n\nUNIT 8\n" + "".join(f"{d}\n" for d in disks))
        cmd += ["-flipname", str(fl)]

    if env.fullscreen:
        cmd += VICE_FULLSCREEN.get(emu, ["-VICIIfull"])
    cmd += env.extra_vice

    first = (tapes or disks or [None])[0]
    if first is not None:
        cmd += ["-autostart" if t.autorun else ("-1" if first in tapes else "-8"), str(first)]
    return cmd


# --------------------------------------------------------------------------
# Start
# --------------------------------------------------------------------------

def command_for(t):
    """(Befehl, Warnung) fuer einen Titel."""
    if not t.playable:
        raise ValueError(f"{t.title}: Videos/Galerie-Eintraege werden nicht unterstuetzt.")
    if t.platform == "amiga":
        cfg, warn = amiga_config(t)
        return ["fs-uae", str(cfg)], warn
    return vice_command(t), None


def shell_join(cmd):
    return " ".join(f"'{c}'" if " " in c else c for c in cmd)
