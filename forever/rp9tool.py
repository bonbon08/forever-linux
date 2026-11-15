"""RP9-Toolbox: RetroPlatform-Pakete erstellen, bearbeiten, pruefen und entpacken."""
import io
import shutil
import tempfile
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

from .core import Title, strip_ns, AMIGA_SYSTEMS, vice_systems, DATA

RP_NS = "http://www.retroplatform.com"
XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"

# Dateiendung -> (Plattform, Medientyp im Manifest)
MEDIA_TYPES = {
    ".adf": ("amiga", "floppy"), ".adz": ("amiga", "floppy"), ".dms": ("amiga", "floppy"),
    ".ipf": ("amiga", "floppy"), ".hdf": ("amiga", "harddrive"), ".hdz": ("amiga", "harddrive"),
    ".iso": ("amiga", "cdrom"), ".cue": ("amiga", "cdrom"),
    ".d64": ("c64", "floppy"), ".d71": ("c64", "floppy"), ".d81": ("c64", "floppy"),
    ".g64": ("c64", "floppy"), ".t64": ("c64", "tape"), ".tap": ("c64", "tape"),
    ".prg": ("c64", "file"), ".crt": ("c64", "cartridge"),
}
DESC_FIELDS = ("title", "year", "type", "genre", "language", "rating", "systemrom")
TYPES = ("game", "demo", "application", "system")


def media_kind(path):
    return MEDIA_TYPES.get(Path(path).suffix.lower())


class Manifest:
    """Duenne Huelle um rp9-manifest.xml (Namespaces entfernt, unbekannte Elemente bleiben erhalten)."""

    def __init__(self, root):
        self.root = root
        self.app = root.find("application")
        if self.app is None:
            self.app = ET.SubElement(root, "application")

    # -- Erzeugen / Laden / Schreiben ---------------------------------------
    @classmethod
    def new(cls, platform="amiga"):
        root = ET.Element("rp9")
        req = ET.SubElement(root, "requirements")
        ET.SubElement(req, "host").text = "Cloanto(R) RetroPlatform Player(TM)"
        ET.SubElement(req, "playerversion").text = "2.2.0.0"
        app = ET.SubElement(root, "application")
        d = ET.SubElement(app, "description")
        ET.SubElement(d, "type").text = "game"
        ET.SubElement(app, "configuration")
        ET.SubElement(app, "media")
        m = cls(root)
        m.system = "a-500" if platform == "amiga" else "c-64"
        return m

    @classmethod
    def from_bytes(cls, data):
        return cls(strip_ns(ET.fromstring(data.decode("utf-8-sig"))))

    @classmethod
    def from_rp9(cls, path):
        with zipfile.ZipFile(path) as z:
            return cls.from_bytes(z.read("rp9-manifest.xml"))

    def to_bytes(self):
        root = self.root
        root.attrib.clear()
        root.set("xmlns", RP_NS)
        root.set("xmlns:xsi", XSI_NS)
        root.set("xsi:schemaLocation", f"{RP_NS} {RP_NS}/xsd/rp9.xsd")
        ET.indent(root, space="\t")
        buf = io.BytesIO()
        ET.ElementTree(root).write(buf, encoding="UTF-8", xml_declaration=True)
        return buf.getvalue()

    # -- Hilfen ---------------------------------------------------------------
    def _sect(self, name):
        e = self.app.find(name)
        if e is None:
            e = ET.SubElement(self.app, name)
        return e

    @property
    def desc(self):
        return self._sect("description")

    @property
    def config(self):
        return self._sect("configuration")

    @property
    def media_el(self):
        return self._sect("media")

    def get(self, field):
        if field == "publisher":
            e = self.desc.find("entity")
            return e.text if e is not None and e.text else ""
        if field in ("joystick", "mouse"):
            return self.desc.findtext(field) == "true"
        return self.desc.findtext(field, "") or ""

    def set(self, field, value):
        d = self.desc
        if field == "publisher":
            e = d.find("entity")
            if not value:
                if e is not None:
                    d.remove(e)
                return
            if e is None:
                e = ET.SubElement(d, "entity", {"priority": "1", "type": "publisher"})
            e.text = value
            return
        if field in ("joystick", "mouse"):
            value = "true" if value else ""
        e = d.find(field)
        if value in (None, ""):
            if e is not None:
                d.remove(e)
            return
        if e is None:
            e = ET.SubElement(d, field)
        e.text = str(value)

    # -- Konfiguration --------------------------------------------------------
    @property
    def system(self):
        return self.config.findtext("system", "")

    @system.setter
    def system(self, value):
        e = self.config.find("system")
        if e is None:
            e = ET.Element("system")
            self.config.insert(0, e)
        e.text = value

    @property
    def platform(self):
        return "amiga" if self.system.startswith("a-") else "c64"

    def boot(self):
        b = self.config.find("boot")
        return None if b is None else (b.get("type"), b.text, b.get("readonly") == "true")

    def set_boot(self, btype=None, version=None, readonly=True):
        b = self.config.find("boot")
        if b is not None:
            self.config.remove(b)
        if btype:
            attrs = {"type": btype}
            if readonly and btype != "dir":
                attrs["readonly"] = "true"
            e = ET.Element("boot", attrs)
            e.text = version
            self.config.insert(1, e)

    def compat(self):
        return [e.text for e in self.config.findall("compatibility")]

    def set_compat(self, name, on):
        have = [e for e in self.config.findall("compatibility") if e.text == name]
        if on and not have:
            ET.SubElement(self.config, "compatibility").text = name
        elif not on:
            for e in have:
                self.config.remove(e)

    def peripherals(self, name):
        return [e for e in self.config.findall("peripheral") if e.text == name]

    def set_peripheral(self, name, attrs=None, on=True):
        for e in self.peripherals(name):
            self.config.remove(e)
        if on:
            ET.SubElement(self.config, "peripheral", {k: str(v) for k, v in (attrs or {}).items() if v}).text = name

    def cpu(self):
        p = self.peripherals("cpu")
        return p[0].get("type", "") if p else ""

    def set_cpu(self, cpu_type, max_speed=True):
        self.set_peripheral("cpu", {"type": cpu_type, "speed": "max" if max_speed else ""}, bool(cpu_type))

    def jit(self):
        return "jit" in self.compat() or bool(self.peripherals("jit"))

    def set_jit(self, on):
        self.set_compat("jit", on)
        self.set_peripheral("jit", {"memory": 8388608}, on)

    def ram(self, kind):
        for r in self.config.findall("ram"):
            if r.get("type") == kind:
                return int(r.text or 0) // 1024
        return 0

    def set_ram(self, kind, kb):
        for r in [r for r in self.config.findall("ram") if r.get("type") == kind]:
            self.config.remove(r)
        if kb:
            ET.SubElement(self.config, "ram", {"type": kind}).text = str(int(kb) * 1024)

    def joystick_port(self):
        p = self.peripherals("input-joystick")
        return p[0].get("unit", "") if p else ""

    def set_joystick_port(self, unit):
        self.set_peripheral("input-joystick", {"unit": unit}, bool(unit))
        self.set("joystick", bool(unit))

    def autostart(self):
        st = self.app.find("startup")
        return st is None or st.find("run") is None or st.find("run").get("auto") == "true"

    def set_autostart(self, on):
        if self.platform != "c64":
            return
        st = self.app.find("startup")
        if st is None:
            st = ET.Element("startup")
            self.app.insert(1, st)
        for c in list(st):
            st.remove(c)
        if on:
            ET.SubElement(st, "load", {"auto": "true"})
            ET.SubElement(st, "run", {"auto": "true"})

    # -- Medien ---------------------------------------------------------------
    def media(self):
        """[(tag, dateiname, attrs)] nach Prioritaet sortiert."""
        items = sorted(self.media_el, key=lambda e: int(e.get("priority", "99")))
        return [(e.tag, e.text or "", dict(e.attrib)) for e in items]

    def set_media(self, items):
        m = self.media_el
        for e in list(m):
            m.remove(e)
        prio = {}
        for tag, name, attrs in items:
            prio[tag] = prio.get(tag, 0) + 1
            a = {k: v for k, v in (attrs or {}).items() if k != "priority" and v not in (None, "")}
            a["priority"] = str(prio[tag])
            ET.SubElement(m, tag, a).text = name or None

    def set_extras(self, previews, help_files):
        ex = self.app.find("extras")
        if ex is not None:
            self.app.remove(ex)
        if not previews and not help_files:
            return
        ex = ET.SubElement(self.app, "extras")
        for i, name in enumerate(previews, 1):
            ET.SubElement(ex, "image", {"root": "embedded", "type": "screen-running", "priority": str(i)}).text = name
        for name in help_files:
            ET.SubElement(ex, "document", {"root": "embedded", "type": "help", "priority": "1"}).text = name


# --------------------------------------------------------------------------
# Pakete schreiben
# --------------------------------------------------------------------------

def _compress_type(name, size):
    return zipfile.ZIP_STORED if size > 64 * 1024 * 1024 else zipfile.ZIP_DEFLATED


def write_rp9(out, manifest, files):
    """files: {arcname: Path | bytes}. Schreibt atomar (auch wenn out == Quelle)."""
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    previews = sorted(n for n in files if n.lower().startswith("rp9-preview"))
    helps = sorted(n for n in files if n.lower().startswith("rp9-help"))
    if previews or helps or manifest.app.find("extras") is not None:
        manifest.set_extras(previews, helps)
    fd, tmp = tempfile.mkstemp(suffix=".rp9", dir=out.parent)
    try:
        with open(fd, "wb") as fh, zipfile.ZipFile(fh, "w") as z:
            z.writestr("rp9-manifest.xml", manifest.to_bytes(), zipfile.ZIP_DEFLATED)
            for name, src in files.items():
                if name == "rp9-manifest.xml":
                    continue
                if isinstance(src, (bytes, bytearray)):
                    z.writestr(name, src, zipfile.ZIP_DEFLATED)
                else:
                    z.write(src, name, _compress_type(name, Path(src).stat().st_size))
        shutil.move(tmp, out)
    finally:
        if Path(tmp).exists():
            Path(tmp).unlink()
    return out


def read_files(rp9):
    """Alle Dateien eines RP9 ausser dem Manifest als {name: bytes}."""
    with zipfile.ZipFile(rp9) as z:
        return {n: z.read(n) for n in z.namelist() if n != "rp9-manifest.xml" and not n.endswith("/")}


def _unique(name, taken):
    stem, suf = Path(name).stem, Path(name).suffix
    n, i = name, 2
    while n.lower() in {t.lower() for t in taken}:
        n, i = f"{stem}-{i}{suf}", i + 1
    return n


def create(out, *, title, system, media=(), boot=None, systemrom=None, year="", publisher="",
           genre="", kind="game", cpu=None, jit=False, chip=0, fast=0, z3=0, joystick_port=None,
           mouse=False, autostart=True, preview=None, help_text=None, turbo_floppy=True,
           extra_files=None):
    """Neues RP9. media: Liste von Dateipfaden (Typ ergibt sich aus der Endung)
    oder (pfad, medientyp, attrs)-Tupeln. boot: ("hdf"|"adf"|"dir", version)."""
    platform = "amiga" if system.startswith("a-") else "c64"
    m = Manifest.new(platform)
    m.system = system
    m.set("type", kind)
    m.set("title", title)
    m.set("year", year)
    m.set("publisher", publisher)
    m.set("genre", genre)
    if systemrom:
        m.set("systemrom", systemrom)
    m.set("mouse", mouse)
    if boot:
        m.set_boot(*boot)
    if cpu:
        m.set_cpu(cpu)
    if jit:
        m.set_jit(True)
    m.set_ram("chip", chip)
    m.set_ram("fast", fast)
    m.set_ram("z3", z3)
    if joystick_port is None:
        joystick_port = "1" if platform == "amiga" else "2"
    if joystick_port:
        m.set_joystick_port(joystick_port)
    if platform == "amiga" and turbo_floppy:
        m.set_compat("turbo-floppy", True)
    if platform == "c64":
        m.set_compat("turbo-start", True)
        m.set_autostart(autostart)

    files, items = {}, []
    for entry in media:
        if isinstance(entry, (tuple, list)):
            src, tag, attrs = Path(entry[0]), entry[1], (entry[2] if len(entry) > 2 else {})
        else:
            src, attrs = Path(entry), {}
            kind_info = media_kind(src)
            if not kind_info:
                raise ValueError(f"Unbekannter Medientyp: {src.name}")
            tag = kind_info[1]
        name = _unique(src.name, files)
        files[name] = src
        items.append((tag, name, attrs))
    m.set_media(items)
    if preview:
        files["rp9-preview.png"] = Path(preview) if not isinstance(preview, bytes) else preview
    if help_text:
        files["rp9-help-en.txt"] = help_text.encode("utf-8")
    for name, src in (extra_files or {}).items():
        files[name] = src
    return write_rp9(out, m, files)


def edit(rp9, out=None, *, manifest=None, add=None, remove=()):
    """Manifest ersetzen und/oder Dateien hinzufuegen/entfernen."""
    files = read_files(rp9)
    for n in remove:
        files.pop(n, None)
    for name, src in (add or {}).items():
        files[name] = src
    return write_rp9(out or rp9, manifest or Manifest.from_rp9(rp9), files)


def extract(rp9, dest):
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(rp9) as z:
        for n in z.namelist():
            target = (dest / n).resolve()
            if not str(target).startswith(str(dest.resolve())):
                raise ValueError(f"Unsicherer Pfad im Archiv: {n}")
        z.extractall(dest)
    return dest


def validate(rp9):
    """Liste von (stufe, meldung); stufe = 'fehler' | 'warnung' | 'ok'."""
    out = []
    try:
        z = zipfile.ZipFile(rp9)
    except zipfile.BadZipFile:
        return [("fehler", "Keine gueltige ZIP-Datei")]
    names = {n.lower() for n in z.namelist()}
    if "rp9-manifest.xml" not in names:
        return [("fehler", "rp9-manifest.xml fehlt")]
    bad = z.testzip()
    if bad:
        out.append(("fehler", f"Beschaedigte Datei im Archiv: {bad}"))
    try:
        m = Manifest.from_bytes(z.read("rp9-manifest.xml"))
    except ET.ParseError as e:
        return out + [("fehler", f"Manifest ist kein gueltiges XML: {e}")]
    kind = m.get("type")
    if kind in ("video", "gallery"):
        return out + [("ok", f"{kind}-Eintrag (nicht startbar)")]
    if not m.get("title"):
        out.append(("warnung", "Kein Titel gesetzt"))
    sysname = m.system
    if not sysname:
        out.append(("fehler", "Kein <system> in der Konfiguration"))
    elif sysname.startswith("a-") and sysname not in AMIGA_SYSTEMS:
        out.append(("warnung", f"Unbekanntes Amiga-System: {sysname}"))
    elif sysname.startswith("c-") and sysname not in vice_systems(Path(".")):
        out.append(("warnung", f"Unbekanntes Commodore-System: {sysname}"))
    for tag, name, attrs in m.media():
        if attrs.get("root") in ("shared", "data") or attrs.get("type") == "tag":
            continue
        if not name:
            if tag != "video":
                out.append(("warnung", f"<{tag}> ohne Dateiname"))
            continue
        if name.replace("\\", "/").lower() not in names:
            out.append(("fehler", f"Medium fehlt im Archiv: {name}"))
    if not m.media() and not m.boot() and sysname not in ("a-cd32", "a-cdtv") and not sysname.startswith("c-"):
        out.append(("warnung", "Keine Medien und keine Bootdisk - Amiga startet nur bis zum Kickstart-Bild"))
    if not any(n.startswith("rp9-preview") for n in names):
        out.append(("warnung", "Kein Vorschaubild (rp9-preview.png)"))
    if not [o for o in out if o[0] == "fehler"]:
        out.append(("ok", "Paket ist gueltig"))
    return out


def info(rp9):
    t = Title(rp9)
    m = Manifest.from_rp9(rp9)
    with zipfile.ZipFile(rp9) as z:
        files = [(i.filename, i.file_size) for i in z.infolist()]
    return {
        "title": t.title, "year": t.year, "publisher": t.publisher, "type": t.kind, "genre": t.genre,
        "system": t.system, "systemrom": t.systemrom or "", "boot": m.boot(), "cpu": m.cpu(),
        "jit": m.jit(), "ram": {k: m.ram(k) for k in ("chip", "fast", "z3")},
        "compat": m.compat(), "media": m.media(), "files": files,
    }


def convert(path, out=None, system=None, title=None):
    """Einzelnes Disk-Image schnell in ein RP9 verpacken (wie 'Convert to RP9')."""
    path = Path(path)
    kind = media_kind(path)
    if not kind:
        raise ValueError(f"Nicht unterstuetzter Dateityp: {path.suffix}")
    platform, tag = kind
    if system is None:
        system = "a-500" if platform == "amiga" else "c-64"
        if tag == "harddrive":
            system = "a-1200"
        elif tag == "cdrom":
            system = "a-cd32"
    kw = {}
    if tag == "harddrive":
        kw.update(fast=8192, cpu="68020")
    return create(out or path.with_suffix(".rp9"), title=title or path.stem, system=system,
                  media=[path], **kw)


def library_dir(platform):
    return DATA / platform / "titles" / "User"
