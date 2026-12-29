"""Player-Oberflaeche im Stil von Amiga Forever / C64 Forever (Skin 'Color Tiles')."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from PyQt6.QtCore import (Qt, QAbstractTableModel, QModelIndex, QSortFilterProxyModel, QSize,
                          QThread, pyqtSignal, QProcess, QUrl, QTimer, QRect, QPoint)
from PyQt6.QtGui import (QAction, QColor, QIcon, QPainter, QPixmap, QImage, QDesktopServices,
                         QKeySequence, QPalette, QFont)
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QSplitter, QTreeWidget,
    QTreeWidgetItem, QTableView, QHeaderView, QLineEdit, QLabel, QToolButton, QPushButton,
    QTextBrowser, QDialog, QTabWidget, QFormLayout, QComboBox, QSpinBox, QCheckBox, QListWidget,
    QListWidgetItem, QFileDialog, QMessageBox, QDialogButtonBox, QPlainTextEdit, QGroupBox,
    QRadioButton, QButtonGroup, QStyledItemDelegate, QStyle, QMenu, QAbstractItemView,
    QColorDialog, QProgressBar, QGridLayout, QSizePolicy, QFrame, QStackedWidget,
)

from . import core, rp9tool, imagebuilder, native
from .core import BASE, DATA, Title

SKIN = DATA / "skin"
CLI = BASE / "bin" / "forever.py"
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "forever-linux"

PLATFORMS = {
    "amiga": {"name": "Amiga Forever", "accent": "#326799", "logo": "logo-af.png", "icon": "icon-af.png",
              "categories": [("Games", "Spiele"), ("Demoscene", "Demoszene"), ("Systems", "Systeme"),
                             ("User", "Eigene Titel")]},
    "c64": {"name": "C64 Forever", "accent": "#5a4fb0", "logo": "logo-c64f.png", "icon": "icon-c64f.png",
            "categories": [("Games", "Spiele"), ("Demoscene", "Demoszene"), ("Systems", "Systeme"),
                           ("Applications", "Anwendungen"), ("User", "Eigene Titel")]},
}
THEMES = {
    "light": {"window": "#EDEDED", "pane": "#FFFFFF", "fg": "#326799", "cue": "#81B8E6",
              "search": "#FFFFFF", "text": "#1f3d5c", "grid": "#C3D6E7", "rating": "Light"},
    "dark": {"window": "#202020", "pane": "#202020", "fg": "#E6E6E6", "cue": "#A0A0A0",
             "search": "#383838", "text": "#E6E6E6", "grid": "#383838", "rating": "Dark"},
}
TYPE_NAMES = {"game": "Spiel", "demo": "Demo", "application": "Anwendung", "system": "System"}
MEDIUM_ICON = {"floppy": "medium-floppy", "harddrive": "medium-hd", "cdrom": "medium-cd",
               "optical": "medium-cd", "tape": "medium-tape", "cartridge": "medium-cartridge",
               "file": "medium-tape"}


# --------------------------------------------------------------------------
# Einstellungen
# --------------------------------------------------------------------------

class Settings:
    def __init__(self):
        self.path = CONFIG / "settings.json"
        try:
            self.data = json.loads(self.path.read_text())
        except (OSError, ValueError):
            self.data = {}

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, indent=2, ensure_ascii=False))

    def key(self, path):
        try:
            return str(Path(path).resolve().relative_to(DATA))
        except ValueError:
            return str(Path(path).resolve())

    def favorites(self):
        return set(self.get("favorites", []))

    def toggle_favorite(self, path):
        fav = self.favorites()
        k = self.key(path)
        fav.symmetric_difference_update({k})
        self.set("favorites", sorted(fav))

    def rating(self, path):
        return self.get("ratings", {}).get(self.key(path))

    def set_rating(self, path, value):
        r = self.get("ratings", {})
        r[self.key(path)] = value
        self.set("ratings", r)

    def played(self, path):
        recent = [p for p in self.get("recent", []) if p != self.key(path)]
        self.set("recent", [self.key(path)] + recent[:29])


# --------------------------------------------------------------------------
# Skin-Grafiken
# --------------------------------------------------------------------------

def skin_pixmap(rel, size=None):
    p = QPixmap(str(SKIN / rel))
    if size and not p.isNull():
        p = p.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    return p


def stencil(rel, color, size):
    """Skin-Stencil (Alphamaske) in einer Farbe einfaerben."""
    src = skin_pixmap(rel)
    if src.isNull():
        return QPixmap()
    src = src.scaledToHeight(size, Qt.TransformationMode.SmoothTransformation)
    out = QPixmap(src.size())
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.drawPixmap(0, 0, src)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    p.fillRect(out.rect(), QColor(color))
    p.end()
    return out


def tile_icon(tile, icon, accent, size=54, fg="#FFFFFF"):
    base = stencil(f"MainWindow/Toolbar/{tile}-960.png", accent, size)
    if icon:
        sym = stencil(f"MainWindow/Toolbar/{icon}-960.png", fg, size)
        p = QPainter(base)
        p.drawPixmap((base.width() - sym.width()) // 2, 0, sym)
        p.end()
    return base


BUTTON_DE = {"Save": "Speichern", "Cancel": "Abbrechen", "Close": "Schliessen", "Ok": "OK"}


def german_buttons(bb):
    for std, text in BUTTON_DE.items():
        b = bb.button(getattr(QDialogButtonBox.StandardButton, std))
        if b:
            b.setText(text)
    return bb


def pixmap_from_bytes(data):
    img = QImage()
    img.loadFromData(data)
    return QPixmap.fromImage(img)


# --------------------------------------------------------------------------
# Titelliste
# --------------------------------------------------------------------------

COLS = ["", "Titel", "Jahr", "Herausgeber", "Genre", "System", "Bewertung"]


class TitleModel(QAbstractTableModel):
    def __init__(self, settings):
        super().__init__()
        self.settings = settings
        self.titles = []
        self.theme = "light"
        self.accent = "#326799"

    def load(self, titles):
        self.beginResetModel()
        self.titles = titles
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.titles)

    def columnCount(self, parent=QModelIndex()):
        return len(COLS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return COLS[section]
        return None

    def rating(self, t):
        user = self.settings.rating(t.path)
        if user is not None:
            return int(user), True
        try:
            return int(t.rating or 0), False
        except ValueError:
            return 0, False

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        t = self.titles[index.row()]
        c = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            return [None, t.title, t.year, t.publisher, t.genre.replace("-", " "),
                    (core.AMIGA_SYSTEM_NAMES | core.C64_SYSTEM_NAMES).get(t.system, t.system), None][c]
        if role == Qt.ItemDataRole.DecorationRole and c == 0:
            kinds = t.medium_kinds()
            for k in ("harddrive", "cdrom", "floppy", "tape", "cartridge", "file"):
                if k in kinds:
                    return skin_pixmap(f"MainWindow/Listview/{THEMES[self.theme]['rating']}/{MEDIUM_ICON[k]}-96.png")
        if role == Qt.ItemDataRole.UserRole:
            return t
        if role == Qt.ItemDataRole.UserRole + 1:      # Sortierschluessel
            return [t.medium_kinds() and sorted(t.medium_kinds())[0], t.title.lower(), t.year,
                    t.publisher.lower(), t.genre, t.system, self.rating(t)[0]][c]
        if role == Qt.ItemDataRole.ToolTipRole and c == 1:
            return str(t.path.name)
        return None


class TitleFilter(QSortFilterProxyModel):
    def __init__(self, settings):
        super().__init__()
        self.settings = settings
        self.category = None      # Ordnername | "favorites" | "recent" | None
        self.text = ""
        self.setSortRole(Qt.ItemDataRole.UserRole + 1)

    def set_filter(self, category=None, text=None):
        if category is not None:
            self.category = category
        if text is not None:
            self.text = text.lower()
        self.invalidateFilter()

    def filterAcceptsRow(self, row, parent):
        t = self.sourceModel().titles[row]
        if self.category == "favorites":
            if self.settings.key(t.path) not in self.settings.favorites():
                return False
        elif self.category == "recent":
            if self.settings.key(t.path) not in self.settings.get("recent", []):
                return False
        elif self.category and self.category != "all" and t.category != self.category:
            return False
        if self.text:
            hay = f"{t.title} {t.year} {t.publisher} {t.genre} {t.system}".lower()
            return all(w in hay for w in self.text.split())
        return True

    def lessThan(self, a, b):
        va, vb = a.data(self.sortRole()), b.data(self.sortRole())
        try:
            return (va or "") < (vb or "")
        except TypeError:
            return str(va) < str(vb)


class RatingDelegate(QStyledItemDelegate):
    """Fuenf Sterne aus dem Skin; Klick setzt die eigene Bewertung."""
    def __init__(self, model, settings, parent):
        super().__init__(parent)
        self.model, self.settings = model, settings

    def paint(self, painter, option, index):
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(option.rect, QColor(self.model.accent))
        t = index.data(Qt.ItemDataRole.UserRole)
        value, user = self.model.rating(t)
        theme = THEMES[self.model.theme]["rating"]
        kind = "user" if user else "default"
        x = option.rect.x() + 4
        y = option.rect.y() + (option.rect.height() - 15) // 2
        for i in range(5):
            pm = skin_pixmap(f"MainWindow/Listview/{theme}/{kind}-rating-{1 if i < value else 0}-96.png")
            painter.drawPixmap(x + i * 14, y, pm)

    def editorEvent(self, event, model, option, index):
        if event.type() == event.Type.MouseButtonRelease:
            i = (event.position().x() - option.rect.x() - 4) // 14
            if 0 <= i < 5:
                t = index.data(Qt.ItemDataRole.UserRole)
                cur, _ = self.model.rating(t)
                self.settings.set_rating(t.path, 0 if cur == i + 1 else int(i + 1))
                return True
        return False

    def sizeHint(self, option, index):
        return QSize(80, 22)


# --------------------------------------------------------------------------
# Vorschau
# --------------------------------------------------------------------------

class PreviewPane(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("preview")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.image = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.image.setMinimumSize(320, 240)
        self.image.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        lay.addWidget(self.image)
        nav = QHBoxLayout()
        self.prev = QToolButton(text="<")
        self.prev.setIcon(QIcon(skin_pixmap("MainWindow/Preview/previous-96.png")))
        self.next = QToolButton(text=">")
        self.next.setIcon(QIcon(skin_pixmap("MainWindow/Preview/next-96.png")))
        self.counter = QLabel()
        self.counter.setObjectName("cue")
        nav.addStretch()
        nav.addWidget(self.prev)
        nav.addWidget(self.counter)
        nav.addWidget(self.next)
        nav.addStretch()
        lay.addLayout(nav)
        self.info = QTextBrowser()
        self.info.setOpenExternalLinks(True)
        self.info.setObjectName("infobox")
        lay.addWidget(self.info, 1)
        self.prev.clicked.connect(lambda: self.step(-1))
        self.next.clicked.connect(lambda: self.step(1))
        self.title, self.pics, self.idx = None, [], 0

    def show_title(self, t):
        self.title = t
        self.pics = t.previews() if t else []
        self.idx = 0
        self.render_pic()
        if not t:
            self.info.clear()
            return
        sysname = (core.AMIGA_SYSTEM_NAMES | core.C64_SYSTEM_NAMES).get(t.system, t.system)
        rows = [("Typ", TYPE_NAMES.get(t.kind, t.kind)), ("Jahr", t.year), ("Herausgeber", t.publisher),
                ("Genre", t.genre.replace("-", " ")), ("System", sysname)]
        if t.platform == "amiga":
            _, rom, ext = core.amiga_roms(t)
            have = core.rom_path(t.env, rom)
            rows.append(("Kickstart", rom + ("" if have else " (fehlt - AROS)")))
        media = [f"{m.tag}: {m.text}" for m in t.media if m.text]
        if t.boot is not None:
            media.insert(0, f"Boot: {t.boot.get('type')} {t.boot.text}")
        rows.append(("Medien", "<br>".join(media) or "-"))
        html = f"<h3>{t.title}</h3><table cellspacing=3>"
        html += "".join(f"<tr><td><b>{k}</b></td><td>{v}</td></tr>" for k, v in rows if v)
        html += "</table>"
        help_ = t.help_text().strip()
        if help_:
            html += "<hr><pre style='white-space:pre-wrap'>" + help_.replace("<", "&lt;") + "</pre>"
        self.info.setHtml(html)

    def step(self, d):
        if self.pics:
            self.idx = (self.idx + d) % len(self.pics)
            self.render_pic()

    def render_pic(self):
        self.counter.setText(f"{self.idx + 1} / {len(self.pics)}" if len(self.pics) > 1 else "")
        self.prev.setVisible(len(self.pics) > 1)
        self.next.setVisible(len(self.pics) > 1)
        if not self.pics:
            self.image.setPixmap(QPixmap())
            self.image.setText("Keine Vorschau")
            return
        pm = pixmap_from_bytes(self.title.read_member(self.pics[self.idx]) or b"")
        w = max(self.image.width(), 320)
        self.image.setPixmap(pm.scaled(w, int(w * 0.75), Qt.AspectRatioMode.KeepAspectRatio,
                                       Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.pics:
            self.render_pic()


# --------------------------------------------------------------------------
# RP9-Editor ("Bearbeiten")
# --------------------------------------------------------------------------

AMIGA_ROM_CHOICES = [("", "Automatisch (nach System)"), ("100", "1.0"), ("110", "1.1"), ("120", "1.2"),
                     ("130", "1.3"), ("204", "2.04"), ("205", "2.05"), ("300", "3.0"), ("310", "3.1"),
                     ("3x0", "3.X (Amiga Forever)"), ("aros", "AROS (frei)")]
WB_CHOICES = [("", "Nicht von Workbench booten"), ("adf:134", "Workbench 1.3 (Diskette)"),
              ("hdf:135", "Workbench 1.3 (Festplatte)"), ("adf:204", "Workbench 2.04 (Diskette)"),
              ("hdf:211", "Workbench 2.1 (Festplatte)"), ("adf:310", "Workbench 3.1 (Diskette)"),
              ("hdf:311", "Workbench 3.1 (Festplatte)"), ("dir:3x0", "Workbench 3.X (Verzeichnis)")]
CPUS = ["", "68000", "68010", "68020", "68030", "68040", "68060"]
RAM_KB = [0, 256, 512, 1024, 1536, 2048, 4096, 8192, 16384, 32768, 65536, 131072, 262144]


def ram_combo(values, current):
    c = QComboBox()
    for kb in values:
        c.addItem("keins" if kb == 0 else (f"{kb // 1024} MB" if kb >= 1024 else f"{kb} KB"), kb)
    i = c.findData(current)
    if i < 0 and current:
        c.addItem(f"{current} KB", current)
        i = c.count() - 1
    c.setCurrentIndex(max(i, 0))
    return c


class EditDialog(QDialog):
    """Titel bearbeiten oder neu anlegen."""

    def __init__(self, parent, platform, path=None):
        super().__init__(parent)
        self.platform = platform
        self.path = Path(path) if path else None
        self.m = rp9tool.Manifest.from_rp9(path) if path else rp9tool.Manifest.new(platform)
        if path:
            self.platform = self.m.platform
        self.files = rp9tool.read_files(path) if path else {}
        self.new_files = {}
        self.setWindowTitle(("Bearbeiten - " + self.m.get("title")) if path else "Neuer Titel")
        self.resize(720, 560)
        lay = QVBoxLayout(self)
        tabs = QTabWidget()
        lay.addWidget(tabs)

        # Allgemein
        g = QWidget()
        f = QFormLayout(g)
        self.e_title = QLineEdit(self.m.get("title"))
        self.e_year = QLineEdit(self.m.get("year"))
        self.e_pub = QLineEdit(self.m.get("publisher"))
        self.e_genre = QLineEdit(self.m.get("genre"))
        self.e_type = QComboBox()
        for k, v in TYPE_NAMES.items():
            self.e_type.addItem(v, k)
        self.e_type.setCurrentIndex(max(self.e_type.findData(self.m.get("type") or "game"), 0))
        self.e_rating = QSpinBox(minimum=0, maximum=5)
        self.e_rating.setValue(int(self.m.get("rating") or 0))
        f.addRow("Titel", self.e_title)
        f.addRow("Jahr", self.e_year)
        f.addRow("Herausgeber", self.e_pub)
        f.addRow("Genre", self.e_genre)
        f.addRow("Typ", self.e_type)
        f.addRow("Bewertung", self.e_rating)
        tabs.addTab(g, "Allgemein")

        # System
        s = QWidget()
        f = QFormLayout(s)
        self.e_system = QComboBox()
        names = core.AMIGA_SYSTEM_NAMES if self.platform == "amiga" else core.C64_SYSTEM_NAMES
        for k, v in names.items():
            self.e_system.addItem(v, k)
        if self.m.system and self.e_system.findData(self.m.system) < 0:
            self.e_system.addItem(self.m.system, self.m.system)
        self.e_system.setCurrentIndex(max(self.e_system.findData(self.m.system), 0))
        f.addRow("System", self.e_system)
        if self.platform == "amiga":
            self.e_rom = QComboBox()
            for k, v in AMIGA_ROM_CHOICES:
                self.e_rom.addItem(v, k)
            for name in sorted(core.available_roms(core.desktop_env())):
                self.e_rom.addItem(f"Datei: {name}", name)
            cur = self.m.get("systemrom")
            if cur and self.e_rom.findData(cur) < 0:
                self.e_rom.addItem(cur, cur)
            self.e_rom.setCurrentIndex(max(self.e_rom.findData(cur or ""), 0))
            f.addRow("Kickstart", self.e_rom)
            self.e_wb = QComboBox()
            for k, v in WB_CHOICES:
                self.e_wb.addItem(v, k)
            b = self.m.boot()
            self.e_wb.setCurrentIndex(max(self.e_wb.findData(f"{b[0]}:{b[1]}" if b else ""), 0))
            f.addRow("Booten von", self.e_wb)
            self.e_cpu = QComboBox()
            for c in CPUS:
                self.e_cpu.addItem(c or "Standard des Modells", c)
            self.e_cpu.setCurrentIndex(max(self.e_cpu.findData(self.m.cpu()), 0))
            f.addRow("CPU", self.e_cpu)
            self.e_jit = QCheckBox("JIT-Compiler (schnell, fuer 68020+ Software)")
            self.e_jit.setChecked(self.m.jit())
            f.addRow("", self.e_jit)
            self.e_chip = ram_combo([0, 512, 1024, 2048], self.m.ram("chip"))
            self.e_fast = ram_combo([0, 1024, 2048, 4096, 8192], self.m.ram("fast"))
            self.e_z3 = ram_combo([0, 8192, 16384, 32768, 65536, 131072, 262144], self.m.ram("z3"))
            f.addRow("Chip-RAM", self.e_chip)
            f.addRow("Fast-RAM (Zorro II)", self.e_fast)
            f.addRow("Zorro-III-RAM", self.e_z3)
            self.e_turbo = QCheckBox("Turbo-Diskettenlaufwerk")
            self.e_turbo.setChecked("turbo-floppy" in self.m.compat())
            f.addRow("", self.e_turbo)
        else:
            self.e_auto = QCheckBox("Automatisch laden und starten")
            self.e_auto.setChecked(self.m.autostart())
            f.addRow("", self.e_auto)
        self.e_joy = QComboBox()
        for k, v in (("", "kein Joystick"), ("0", "Port 1 / 0"), ("1", "Port 1"), ("2", "Port 2")):
            self.e_joy.addItem(v, k)
        self.e_joy.setCurrentIndex(max(self.e_joy.findData(self.m.joystick_port()), 0))
        f.addRow("Joystick", self.e_joy)
        tabs.addTab(s, "System")

        # Medien
        md = QWidget()
        v = QVBoxLayout(md)
        self.media = QListWidget()
        self.media.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        for tag, name, attrs in self.m.media():
            self.add_media_item(tag, name, attrs)
        v.addWidget(QLabel("Reihenfolge = Laufwerksreihenfolge (erste Diskette in DF0:, erste HDF = DH0:)"))
        v.addWidget(self.media)
        row = QHBoxLayout()
        for label, slot in (("Hinzufuegen ...", self.add_media), ("Entfernen", self.remove_media)):
            b = QPushButton(label)
            b.clicked.connect(slot)
            row.addWidget(b)
        row.addStretch()
        v.addLayout(row)
        tabs.addTab(md, "Medien")

        # Vorschau
        pv = QWidget()
        v = QVBoxLayout(pv)
        self.pv_label = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.pv_label.setMinimumHeight(240)
        v.addWidget(self.pv_label)
        b = QPushButton("Vorschaubild waehlen ...")
        b.clicked.connect(self.choose_preview)
        v.addWidget(b)
        self.help_edit = QPlainTextEdit()
        self.help_edit.setPlaceholderText("Hilfetext / Anleitung (rp9-help-en.txt)")
        for n, data in self.files.items():
            if n.lower().startswith("rp9-help"):
                self.help_edit.setPlainText(data.decode("utf-8-sig", "replace"))
                break
        v.addWidget(self.help_edit)
        self.update_preview()
        tabs.addTab(pv, "Vorschau && Hilfe")

        # Manifest
        self.xml = QPlainTextEdit()
        self.xml.setReadOnly(True)
        self.xml.setFont(QFont("monospace"))
        tabs.addTab(self.xml, "Manifest (XML)")
        tabs.currentChanged.connect(lambda i: i == 4 and self.xml.setPlainText(self.apply().to_bytes().decode()))

        bb = german_buttons(QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel))
        bb.accepted.connect(self.save)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def add_media_item(self, tag, name, attrs):
        label = f"{tag}: {name}" if name else f"{tag}: ({attrs.get('volumename') or attrs.get('root', '')})"
        it = QListWidgetItem(label)
        it.setData(Qt.ItemDataRole.UserRole, (tag, name, attrs))
        self.media.addItem(it)

    def add_media(self):
        flt = ("Amiga (*.adf *.adz *.dms *.ipf *.hdf *.hdz *.iso *.cue)" if self.platform == "amiga"
               else "Commodore (*.d64 *.d71 *.d81 *.g64 *.t64 *.tap *.prg *.crt)")
        paths, _ = QFileDialog.getOpenFileNames(self, "Medien hinzufuegen", str(Path.home()), flt + ";;Alle (*)")
        for p in map(Path, paths):
            kind = rp9tool.media_kind(p)
            if not kind:
                QMessageBox.warning(self, "Medien", f"Unbekannter Dateityp: {p.name}")
                continue
            name = p.name
            taken = set(self.files) | set(self.new_files)
            i = 2
            while name in taken:
                name, i = f"{p.stem}-{i}{p.suffix}", i + 1
            self.new_files[name] = p
            self.add_media_item(kind[1], name, {})

    def remove_media(self):
        for it in self.media.selectedItems():
            self.media.takeItem(self.media.row(it))

    def choose_preview(self):
        p, _ = QFileDialog.getOpenFileName(self, "Vorschaubild", str(Path.home()), "Bilder (*.png *.jpg *.jpeg *.gif)")
        if p:
            img = QImage(p)
            buf = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
            img.save(buf.name, "PNG")
            self.new_files["rp9-preview.png"] = Path(buf.name)
            self.update_preview()

    def update_preview(self):
        src = self.new_files.get("rp9-preview.png")
        data = Path(src).read_bytes() if src else self.files.get("rp9-preview.png")
        if data:
            self.pv_label.setPixmap(pixmap_from_bytes(data).scaled(
                320, 240, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        else:
            self.pv_label.setText("Kein Vorschaubild")

    def apply(self):
        m = self.m
        m.set("title", self.e_title.text().strip())
        m.set("year", self.e_year.text().strip())
        m.set("publisher", self.e_pub.text().strip())
        m.set("genre", self.e_genre.text().strip())
        m.set("type", self.e_type.currentData())
        m.set("rating", self.e_rating.value() or "")
        m.system = self.e_system.currentData()
        if self.platform == "amiga":
            m.set("systemrom", self.e_rom.currentData())
            wb = self.e_wb.currentData()
            m.set_boot(*wb.split(":")) if wb else m.set_boot(None)
            if self.e_cpu.currentData() != m.cpu():
                m.set_cpu(self.e_cpu.currentData())
            if m.jit() != self.e_jit.isChecked():
                m.set_jit(self.e_jit.isChecked())
            m.set_ram("chip", self.e_chip.currentData())
            m.set_ram("fast", self.e_fast.currentData())
            m.set_ram("z3", self.e_z3.currentData())
            m.set_compat("turbo-floppy", self.e_turbo.isChecked())
        else:
            m.set_autostart(self.e_auto.isChecked())
        m.set_joystick_port(self.e_joy.currentData())
        m.set_media([self.media.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.media.count())])
        return m

    def save(self):
        m = self.apply()
        if not m.get("title"):
            QMessageBox.warning(self, "Speichern", "Bitte einen Titel angeben.")
            return
        used = {n for _, n, _ in m.media()}
        files = {n: d for n, d in self.files.items()
                 if n in used or n.lower().startswith(("rp9-preview", "rp9-help")) or not rp9tool.media_kind(n)}
        files.update(self.new_files)
        helptxt = self.help_edit.toPlainText().strip()
        for n in [n for n in files if n.lower().startswith("rp9-help")]:
            del files[n]
        if helptxt:
            files["rp9-help-en.txt"] = helptxt.encode("utf-8")
        out = self.path
        if out is None:
            safe = re.sub(r'[\\/:*?"<>|]', "_", m.get("title"))
            year = f", {m.get('year')}" if m.get("year") else ""
            out = rp9tool.library_dir(self.platform) / f"{safe} (Eigener Titel{year}).rp9"
        else:
            backup = core.desktop_env().state / "backup" / out.name
            if not backup.exists():
                backup.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(out, backup)
        try:
            rp9tool.write_rp9(out, m, files)
        except Exception as e:
            QMessageBox.critical(self, "Speichern", f"Fehler beim Schreiben:\n{e}")
            return
        self.saved_path = out
        self.accept()


# --------------------------------------------------------------------------
# RP9-Toolbox
# --------------------------------------------------------------------------

class ToolboxDialog(QDialog):
    def __init__(self, parent, platform):
        super().__init__(parent)
        self.platform = platform
        self.setWindowTitle("RP9-Toolbox")
        self.resize(760, 520)
        lay = QVBoxLayout(self)
        tabs = QTabWidget()
        lay.addWidget(tabs)

        # Konvertieren
        w = QWidget()
        v = QVBoxLayout(w)
        v.addWidget(QLabel("Disk-Images (ADF, HDF, D64, T64, PRG, CRT ...) als RP9-Titel in die Bibliothek "
                           "('Eigene Titel') uebernehmen. Ein Titel pro Datei - fuer mehrere Disketten "
                           "eines Spiels 'Neuer Titel' verwenden.", wordWrap=True))
        self.conv_list = QListWidget()
        v.addWidget(self.conv_list)
        row = QHBoxLayout()
        b = QPushButton("Dateien waehlen ...")
        b.clicked.connect(self.pick_convert)
        row.addWidget(b)
        b = QPushButton("Konvertieren")
        b.clicked.connect(self.do_convert)
        row.addWidget(b)
        row.addStretch()
        v.addLayout(row)
        tabs.addTab(w, "Konvertieren")

        # Pruefen
        w = QWidget()
        v = QVBoxLayout(w)
        self.check_out = QPlainTextEdit(readOnly=True)
        self.check_out.setFont(QFont("monospace"))
        row = QHBoxLayout()
        b = QPushButton("RP9-Dateien pruefen ...")
        b.clicked.connect(self.pick_check)
        row.addWidget(b)
        b = QPushButton("Ganze Bibliothek pruefen")
        b.clicked.connect(lambda: self.do_check(sorted((DATA / self.platform / "titles").rglob("*.rp9"))))
        row.addWidget(b)
        row.addStretch()
        v.addLayout(row)
        v.addWidget(self.check_out)
        tabs.addTab(w, "Pruefen")

        # Info / Entpacken
        w = QWidget()
        v = QVBoxLayout(w)
        row = QHBoxLayout()
        b = QPushButton("RP9 oeffnen ...")
        b.clicked.connect(self.pick_info)
        row.addWidget(b)
        self.extract_btn = QPushButton("Entpacken nach ...")
        self.extract_btn.setEnabled(False)
        self.extract_btn.clicked.connect(self.do_extract)
        row.addWidget(self.extract_btn)
        row.addStretch()
        v.addLayout(row)
        self.info_out = QPlainTextEdit(readOnly=True)
        self.info_out.setFont(QFont("monospace"))
        v.addWidget(self.info_out)
        tabs.addTab(w, "Info & Entpacken")

        bb = german_buttons(QDialogButtonBox(QDialogButtonBox.StandardButton.Close))
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.info_path = None
        self.changed = False

    def pick_convert(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Disk-Images", str(Path.home()),
            "Images (*.adf *.adz *.dms *.ipf *.hdf *.hdz *.iso *.d64 *.d71 *.d81 *.g64 *.t64 *.tap *.prg *.crt)")
        for p in paths:
            self.conv_list.addItem(p)

    def do_convert(self):
        out_dir = rp9tool.library_dir(self.platform)
        done = []
        for i in range(self.conv_list.count()):
            src = Path(self.conv_list.item(i).text())
            kind = rp9tool.media_kind(src)
            if not kind:
                continue
            target = rp9tool.library_dir(kind[0]) / (src.stem + ".rp9")
            try:
                rp9tool.convert(src, target)
                done.append(target.name)
            except Exception as e:
                QMessageBox.warning(self, "Konvertieren", f"{src.name}: {e}")
        self.conv_list.clear()
        if done:
            self.changed = True
            QMessageBox.information(self, "Konvertieren", f"{len(done)} Titel nach {out_dir.parent} geschrieben.\n"
                                    "Unter 'Eigene Titel' mit 'Bearbeiten' System/Kickstart anpassen.")

    def pick_check(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "RP9 pruefen", str(DATA / self.platform / "titles"), "RP9 (*.rp9)")
        if paths:
            self.do_check(paths)

    def do_check(self, paths):
        self.check_out.clear()
        n_err = 0
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        for p in paths:
            res = rp9tool.validate(p)
            bad = [r for r in res if r[0] != "ok"]
            n_err += any(r[0] == "fehler" for r in res)
            for level, msg in (bad or res):
                self.check_out.appendPlainText(f"{level.upper():8} {Path(p).name}: {msg}")
            QApplication.processEvents()
        QApplication.restoreOverrideCursor()
        self.check_out.appendPlainText(f"\n{len(paths)} Pakete geprueft, {n_err} mit Fehlern.")

    def pick_info(self):
        p, _ = QFileDialog.getOpenFileName(self, "RP9 oeffnen", str(DATA / self.platform / "titles"), "RP9 (*.rp9)")
        if not p:
            return
        self.info_path = Path(p)
        try:
            i = rp9tool.info(p)
        except Exception as e:
            self.info_out.setPlainText(f"Fehler: {e}")
            return
        lines = [f"{k}: {v}" for k, v in i.items() if k not in ("files", "media")]
        lines += ["", "Medien:"] + [f"  {t:10} {n} {a or ''}" for t, n, a in i["media"]]
        lines += ["", "Dateien:"] + [f"  {s:>12,}  {n}" for n, s in i["files"]]
        lines += ["", "Manifest:", rp9tool.Manifest.from_rp9(p).to_bytes().decode()]
        self.info_out.setPlainText("\n".join(lines))
        self.extract_btn.setEnabled(True)

    def do_extract(self):
        d = QFileDialog.getExistingDirectory(self, "Ziel", str(self.info_path.parent))
        if d:
            out = rp9tool.extract(self.info_path, Path(d) / self.info_path.stem)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(out)))


# --------------------------------------------------------------------------
# Image Builder
# --------------------------------------------------------------------------

class BuildWorker(QThread):
    line = pyqtSignal(str)
    done = pyqtSignal(str, str)      # pfad, fehler

    def __init__(self, spec, custom=None):
        super().__init__()
        self.spec, self.custom = spec, custom

    def run(self):
        try:
            with tempfile.TemporaryDirectory(dir=imagebuilder.WORK) as tmp:
                if self.custom:
                    self.line.emit("Eigene Medien als RP9 verpacken ...")
                    self.spec.titles = [imagebuilder.custom_title(self.spec.platform, tmp, **self.custom)]
                out = imagebuilder.build(self.spec, log=self.line.emit)
            self.done.emit(str(out), "")
        except Exception as e:
            self.done.emit("", str(e))


class ImageBuilderDialog(QDialog):
    def __init__(self, parent, platform, titles, preselect=()):
        super().__init__(parent)
        self.platform = platform
        self.setWindowTitle(f"Image Builder - {PLATFORMS[platform]['name']}")
        self.resize(900, 680)
        lay = QVBoxLayout(self)
        intro = QLabel("Erstellt eine bootfaehige ISO fuer USB-Stick oder DVD (BIOS und UEFI). Der PC startet "
                       "direkt in den gewaehlten Titel - ohne Betriebssystem auf der Festplatte. Bei mehreren "
                       "Titeln erscheint beim Start eine Auswahl.", wordWrap=True)
        lay.addWidget(intro)

        # Basissystem
        self.base_box = QGroupBox("Basissystem (Linux + FS-UAE + VICE)")
        bl = QHBoxLayout(self.base_box)
        self.base_label = QLabel()
        bl.addWidget(self.base_label, 1)
        self.base_btn = QPushButton()
        self.base_btn.clicked.connect(self.build_base)
        bl.addWidget(self.base_btn)
        lay.addWidget(self.base_box)

        # Quelle
        src = QGroupBox("Inhalt")
        sl = QVBoxLayout(src)
        self.r_lib = QRadioButton("Titel aus der Bibliothek")
        self.r_custom = QRadioButton("Eigene Medien (Festplatten-Image / Disketten)")
        grp = QButtonGroup(self)
        grp.addButton(self.r_lib)
        grp.addButton(self.r_custom)
        row = QHBoxLayout()
        row.addWidget(self.r_lib)
        row.addWidget(self.r_custom)
        row.addStretch()
        sl.addLayout(row)
        self.stack = QStackedWidget()
        sl.addWidget(self.stack, 1)

        lib = QWidget()
        ll = QVBoxLayout(lib)
        ll.setContentsMargins(0, 0, 0, 0)
        self.lib_search = QLineEdit(placeholderText="Suchen ...")
        ll.addWidget(self.lib_search)
        self.lib_list = QListWidget()
        pre = {str(Path(p).resolve()) for p in preselect}
        for t in titles:
            if not t.playable:
                continue
            it = QListWidgetItem(f"{t.title} ({t.year}) - {t.category}")
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if str(t.path.resolve()) in pre else Qt.CheckState.Unchecked)
            it.setData(Qt.ItemDataRole.UserRole, str(t.path))
            self.lib_list.addItem(it)
        for i in range(self.lib_list.count()):
            if self.lib_list.item(i).checkState() == Qt.CheckState.Checked:
                QTimer.singleShot(0, lambda it=self.lib_list.item(i): self.lib_list.scrollToItem(it))
                break
        self.lib_search.textChanged.connect(self.filter_lib)
        self.lib_list.itemChanged.connect(self.update_count)
        ll.addWidget(self.lib_list)
        self.count_label = QLabel()
        ll.addWidget(self.count_label)
        self.stack.addWidget(lib)

        cus = QWidget()
        cl = QFormLayout(cus)
        self.c_title = QLineEdit("Mein Amiga" if platform == "amiga" else "Mein C64")
        cl.addRow("Name", self.c_title)
        self.c_system = QComboBox()
        names = core.AMIGA_SYSTEM_NAMES if platform == "amiga" else core.C64_SYSTEM_NAMES
        for k, v in names.items():
            self.c_system.addItem(v, k)
        self.c_system.setCurrentIndex(max(self.c_system.findData("a-1200" if platform == "amiga" else "c-64"), 0))
        cl.addRow("System", self.c_system)
        if platform == "amiga":
            self.c_rom = QComboBox()
            for k, v in AMIGA_ROM_CHOICES:
                self.c_rom.addItem(v, k)
            for name in sorted(core.available_roms(core.desktop_env())):
                self.c_rom.addItem(f"Datei: {name}", name)
            cl.addRow("Kickstart", self.c_rom)
            self.c_wb = QComboBox()
            for k, v in WB_CHOICES:
                self.c_wb.addItem(v, k)
            cl.addRow("Zusaetzlich booten von", self.c_wb)
            self.c_fast = ram_combo([0, 1024, 2048, 4096, 8192], 8192)
            cl.addRow("Fast-RAM", self.c_fast)
            self.c_z3 = ram_combo([0, 16384, 32768, 65536, 131072, 262144], 0)
            cl.addRow("Zorro-III-RAM", self.c_z3)
            self.c_cpu = QComboBox()
            for c in CPUS:
                self.c_cpu.addItem(c or "Standard des Modells", c)
            cl.addRow("CPU", self.c_cpu)
            self.c_jit = QCheckBox("JIT-Compiler")
            cl.addRow("", self.c_jit)
        self.c_media = QListWidget()
        self.c_media.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        mrow = QHBoxLayout()
        b = QPushButton("HDF / ADF / D64 ... hinzufuegen")
        b.clicked.connect(self.add_custom_media)
        mrow.addWidget(b)
        b = QPushButton("Entfernen")
        b.clicked.connect(lambda: [self.c_media.takeItem(self.c_media.row(i)) for i in self.c_media.selectedItems()])
        mrow.addWidget(b)
        mrow.addStretch()
        mw = QWidget()
        mv = QVBoxLayout(mw)
        mv.setContentsMargins(0, 0, 0, 0)
        mv.addWidget(self.c_media)
        mv.addLayout(mrow)
        cl.addRow("Medien\n(Reihenfolge =\nDH0:/DF0: ...)", mw)
        self.stack.addWidget(cus)
        self.r_lib.toggled.connect(lambda on: self.stack.setCurrentIndex(0 if on else 1))
        (self.r_lib if pre or not preselect else self.r_lib).setChecked(True)
        lay.addWidget(src, 1)

        # Optionen
        opt = QGroupBox("Optionen")
        ol = QGridLayout(opt)
        self.o_name = QLineEdit(PLATFORMS[platform]["name"])
        self.o_label = QLineEdit("AMIGAFOREVER" if platform == "amiga" else "C64FOREVER")
        self.o_exit = QComboBox()
        for k, v in imagebuilder.ON_EXIT.items():
            self.o_exit.addItem(v, k)
        self.o_keymap = QComboBox()
        for k, v in (("de", "Deutsch"), ("us", "Englisch (US)"), ("gb", "Englisch (UK)"), ("fr", "Franzoesisch"),
                     ("it", "Italienisch"), ("es", "Spanisch"), ("ch", "Schweiz"), ("at", "Oesterreich")):
            self.o_keymap.addItem(v, k)
        self.o_timeout = QSpinBox(minimum=0, maximum=30, value=2, suffix=" s")
        self.o_kargs = QLineEdit(placeholderText="z.B. nomodeset")
        self.o_out = QLineEdit(str(Path.home() / f"{'AmigaForever' if platform == 'amiga' else 'C64Forever'}.iso"))
        b_out = QPushButton("...")
        b_out.clicked.connect(self.pick_output)
        ol.addWidget(QLabel("Name"), 0, 0)
        ol.addWidget(self.o_name, 0, 1)
        ol.addWidget(QLabel("Datentraegername"), 0, 2)
        ol.addWidget(self.o_label, 0, 3)
        ol.addWidget(QLabel("Nach dem Beenden"), 1, 0)
        ol.addWidget(self.o_exit, 1, 1)
        ol.addWidget(QLabel("Tastatur"), 1, 2)
        ol.addWidget(self.o_keymap, 1, 3)
        ol.addWidget(QLabel("Bootmenue-Wartezeit"), 2, 0)
        ol.addWidget(self.o_timeout, 2, 1)
        ol.addWidget(QLabel("Kernel-Parameter"), 2, 2)
        ol.addWidget(self.o_kargs, 2, 3)
        ol.addWidget(QLabel("Ausgabe"), 3, 0)
        orow = QHBoxLayout()
        orow.addWidget(self.o_out)
        orow.addWidget(b_out)
        ol.addLayout(orow, 3, 1, 1, 3)
        lay.addWidget(opt)

        self.progress = QProgressBar()
        self.progress.setVisible(False)
        lay.addWidget(self.progress)
        self.log = QPlainTextEdit(readOnly=True)
        self.log.setMaximumHeight(130)
        self.log.setFont(QFont("monospace"))
        lay.addWidget(self.log)

        bb = QHBoxLayout()
        self.b_test = QPushButton("In QEMU testen")
        self.b_test.setEnabled(False)
        self.b_test.setVisible(bool(shutil.which("qemu-system-x86_64")))
        self.b_test.clicked.connect(self.test_qemu)
        self.b_usb = QPushButton("Auf USB-Stick schreiben ...")
        self.b_usb.setEnabled(False)
        self.b_usb.clicked.connect(self.usb_help)
        self.b_build = QPushButton("Image erstellen")
        self.b_build.setDefault(True)
        self.b_build.clicked.connect(self.build)
        b_close = QPushButton("Schliessen")
        b_close.clicked.connect(self.reject)
        bb.addWidget(self.b_test)
        bb.addWidget(self.b_usb)
        bb.addStretch()
        bb.addWidget(self.b_build)
        bb.addWidget(b_close)
        lay.addLayout(bb)
        self.refresh_base()
        self.update_count()
        self.proc = None
        self.last_iso = None

    # -- Bibliothek
    def filter_lib(self, text):
        words = text.lower().split()
        for i in range(self.lib_list.count()):
            it = self.lib_list.item(i)
            it.setHidden(not all(w in it.text().lower() for w in words))

    def checked_titles(self):
        return [self.lib_list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.lib_list.count())
                if self.lib_list.item(i).checkState() == Qt.CheckState.Checked]

    def update_count(self, *_):
        n = len(self.checked_titles())
        self.count_label.setText("Kein Titel gewaehlt" if n == 0 else
                                 "1 Titel - startet direkt beim Booten" if n == 1 else
                                 f"{n} Titel - Auswahlmenue beim Booten")

    def add_custom_media(self):
        flt = ("Amiga (*.hdf *.hdz *.adf *.adz *.dms *.ipf *.iso)" if self.platform == "amiga"
               else "Commodore (*.d64 *.d71 *.d81 *.g64 *.t64 *.tap *.prg *.crt)")
        paths, _ = QFileDialog.getOpenFileNames(self, "Medien", str(Path.home()), flt)
        for p in paths:
            self.c_media.addItem(p)

    def pick_output(self):
        p, _ = QFileDialog.getSaveFileName(self, "ISO speichern", self.o_out.text(), "ISO (*.iso)")
        if p:
            self.o_out.setText(p if p.endswith(".iso") else p + ".iso")

    # -- Basissystem
    def refresh_base(self):
        info = imagebuilder.base_info()
        if info:
            self.base_label.setText(f"Bereit - {info['size'] / 2**20:.0f} MiB, gebaut {info['date'][:16].replace('T', ' ')}")
            self.base_btn.setText("Neu bauen (Updates)")
        else:
            self.base_label.setText("Noch nicht vorhanden. Wird einmalig gebaut (ca. 1 GB Download, 5-15 Minuten).")
            self.base_btn.setText("Basissystem bauen")
        self.b_build.setEnabled(bool(info))

    def build_base(self):
        if QMessageBox.question(self, "Basissystem", "Basissystem jetzt bauen? Das laedt ca. 1 GB Pakete aus "
                                "den Arch-Linux-Repositorien und dauert einige Minuten.") != QMessageBox.StandardButton.Yes:
            return
        self.log.clear()
        self.base_btn.setEnabled(False)
        self.b_build.setEnabled(False)
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        self.proc = QProcess(self)
        self.proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.proc.readyReadStandardOutput.connect(
            lambda: self.log.appendPlainText(bytes(self.proc.readAllStandardOutput()).decode(errors="replace").rstrip()))
        self.proc.finished.connect(self.base_finished)
        self.proc.start(str(BASE / "iso" / "build-base.sh"), [])

    def base_finished(self, code, _status):
        self.progress.setVisible(False)
        self.base_btn.setEnabled(True)
        self.refresh_base()
        if code != 0:
            QMessageBox.critical(self, "Basissystem", "Bau fehlgeschlagen - siehe Protokoll.")

    # -- Image
    def build(self):
        out = Path(self.o_out.text()).expanduser()
        spec = imagebuilder.ImageSpec(
            platform=self.platform, titles=[], output=out, label=self.o_label.text(),
            name=self.o_name.text() or PLATFORMS[self.platform]["name"], on_exit=self.o_exit.currentData(),
            keymap=self.o_keymap.currentData(), boot_timeout=self.o_timeout.value(),
            kernel_args=self.o_kargs.text().strip())
        custom = None
        if self.r_lib.isChecked():
            spec.titles = self.checked_titles()
            if not spec.titles:
                QMessageBox.warning(self, "Image Builder", "Bitte mindestens einen Titel auswaehlen.")
                return
            if len(spec.titles) == 1 and spec.name == PLATFORMS[self.platform]["name"]:
                spec.name = Title(spec.titles[0]).title
        else:
            media = [self.c_media.item(i).text() for i in range(self.c_media.count())]
            if not media and not (self.platform == "amiga" and self.c_wb.currentData()):
                QMessageBox.warning(self, "Image Builder", "Bitte Medien hinzufuegen oder eine Workbench waehlen.")
                return
            custom = {"title": self.c_title.text() or "Eigener Titel", "system": self.c_system.currentData(),
                      "media": media}
            if self.platform == "amiga":
                wb = self.c_wb.currentData()
                custom.update(systemrom=self.c_rom.currentData() or None,
                              boot=tuple(wb.split(":")) if wb else None,
                              fast=self.c_fast.currentData(), z3=self.c_z3.currentData(),
                              cpu=self.c_cpu.currentData() or None, jit=self.c_jit.isChecked())
            if spec.name == PLATFORMS[self.platform]["name"]:
                spec.name = custom["title"]
        if out.exists() and QMessageBox.question(self, "Image Builder", f"{out.name} ueberschreiben?") \
                != QMessageBox.StandardButton.Yes:
            return
        self.log.clear()
        self.b_build.setEnabled(False)
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        self.worker = BuildWorker(spec, custom)
        self.worker.line.connect(self.log.appendPlainText)
        self.worker.done.connect(self.build_done)
        self.worker.start()

    def build_done(self, path, err):
        self.progress.setVisible(False)
        self.b_build.setEnabled(True)
        if err:
            self.log.appendPlainText("FEHLER: " + err)
            QMessageBox.critical(self, "Image Builder", err)
            return
        self.last_iso = Path(path)
        self.b_test.setEnabled(True)
        self.b_usb.setEnabled(True)
        QMessageBox.information(self, "Image Builder", f"Image erstellt:\n{path}")

    def test_qemu(self):
        if not self.last_iso:
            return
        args = ["-enable-kvm", "-cpu", "host", "-m", "3072", "-smp", "4", "-cdrom", str(self.last_iso),
                "-boot", "d", "-vga", "virtio", "-display", "gtk", "-audiodev", "pipewire,id=snd",
                "-device", "intel-hda", "-device", "hda-duplex,audiodev=snd", "-usb", "-device", "usb-tablet"]
        QProcess.startDetached("qemu-system-x86_64", args)

    def usb_help(self):
        iso = self.last_iso
        msg = ("Die ISO ist ein Hybrid-Image und kann 1:1 auf einen USB-Stick geschrieben werden.\n"
               "ACHTUNG: Alle Daten auf dem Stick gehen verloren.\n\n"
               "Grafisch: z.B. 'Impression', 'Fedora Media Writer' oder 'balenaEtcher'.\n\n"
               "Terminal (sdX durch den Stick ersetzen, mit 'lsblk' pruefen):\n"
               f"sudo dd if='{iso}' of=/dev/sdX bs=4M status=progress oflag=sync\n\n"
               "Danach im BIOS/UEFI vom USB-Stick booten (Secure Boot ggf. abschalten).")
        box = QMessageBox(self)
        box.setWindowTitle("Auf USB-Stick schreiben")
        box.setText(msg)
        box.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.exec()


# --------------------------------------------------------------------------
# Optionen
# --------------------------------------------------------------------------

class OptionsDialog(QDialog):
    def __init__(self, parent, settings, platform):
        super().__init__(parent)
        self.settings, self.platform = settings, platform
        self.setWindowTitle("Optionen")
        f = QFormLayout(self)
        self.theme = QComboBox()
        self.theme.addItem("Hell", "light")
        self.theme.addItem("Dunkel", "dark")
        self.theme.setCurrentIndex(self.theme.findData(settings.get("theme", "light")))
        f.addRow("Darstellung", self.theme)
        self.color = settings.get(f"accent_{platform}", PLATFORMS[platform]["accent"])
        self.color_btn = QPushButton()
        self.color_btn.clicked.connect(self.pick_color)
        self.paint_btn()
        f.addRow("Farbe", self.color_btn)
        env = core.desktop_env()
        roms = core.available_roms(env)
        f.addRow("Kickstarts", QLabel(f"{len(roms)} nutzbare ROMs gefunden in:\n" +
                                      "\n".join(str(d) for d in env.rom_dirs if Path(d).is_dir())))
        b = QPushButton("rom.key importieren ...")
        b.clicked.connect(self.import_key)
        f.addRow("", b)
        bb = german_buttons(QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel))
        bb.accepted.connect(self.save)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    def paint_btn(self):
        pm = QPixmap(48, 16)
        pm.fill(QColor(self.color))
        self.color_btn.setIcon(QIcon(pm))
        self.color_btn.setText(self.color)

    def pick_color(self):
        c = QColorDialog.getColor(QColor(self.color), self)
        if c.isValid():
            self.color = c.name()
            self.paint_btn()

    def import_key(self):
        p, _ = QFileDialog.getOpenFileName(self, "rom.key", str(Path.home()), "rom.key (rom.key);;Alle (*)")
        if p:
            n = core.decrypt_roms(core.desktop_env(), p)
            QMessageBox.information(self, "Kickstarts", f"{n} ROMs entschluesselt.")

    def save(self):
        self.settings.set("theme", self.theme.currentData())
        self.settings.set(f"accent_{self.platform}", self.color)
        self.accept()


# --------------------------------------------------------------------------
# Hauptfenster
# --------------------------------------------------------------------------

class MainWindow(QMainWindow):
    def __init__(self, platform):
        super().__init__()
        self.settings = Settings()
        self.platform = platform
        self.model = TitleModel(self.settings)
        self.proxy = TitleFilter(self.settings)
        self.proxy.setSourceModel(self.model)
        self.resize(1360, 820)
        self.build_ui()
        self.switch_platform(platform)

    # -- Aufbau
    def build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        v = QVBoxLayout(central)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        # Toolbar mit Farbkacheln (wie Skin 'Color Tiles')
        self.toolbar = QWidget(objectName="toolbar")
        tl = QHBoxLayout(self.toolbar)
        tl.setContentsMargins(8, 6, 8, 6)
        tl.setSpacing(4)
        self.tool_btns = {}
        for key, tile, icon, tip, slot in (
                ("play", "tile1", "play", "Starten (Enter)", self.play_selected),
                ("edit", "tile1", "edit", "Bearbeiten", self.edit_selected),
                ("options", "tile1", "options", "Optionen", self.show_options),
                ("help", "tile2", "help", "Handbuch", self.open_manual),
                ("web", "tile2", "web", "Homepage", self.open_web),
                ("menu", "tile3", "button-menu", "Menue", None)):
            b = QToolButton()
            b.setToolTip(tip)
            b.setAutoRaise(True)
            if slot:
                b.clicked.connect(slot)
            self.tool_btns[key] = (b, tile, icon)
            tl.addWidget(b)
        self.tool_btns["menu"][0].setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        tl.addStretch()
        self.logo = QLabel()
        tl.addWidget(self.logo)
        v.addWidget(self.toolbar)

        split = QSplitter()
        v.addWidget(split, 1)

        self.tree = QTreeWidget(objectName="tree")
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(14)
        self.tree.itemSelectionChanged.connect(self.tree_changed)
        split.addWidget(self.tree)

        mid = QWidget()
        mv = QVBoxLayout(mid)
        mv.setContentsMargins(0, 4, 0, 0)
        mv.setSpacing(4)
        self.search = QLineEdit(objectName="search", placeholderText="Suchen")
        self.search.addAction(QIcon(skin_pixmap("MainWindow/Searchbar/search-96.png")),
                              QLineEdit.ActionPosition.LeadingPosition)
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda s: self.proxy.set_filter(text=s))
        mv.addWidget(self.search)
        self.table = QTableView(objectName="list")
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(1, Qt.SortOrder.AscendingOrder)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setShowGrid(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(24)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.context_menu)
        self.table.doubleClicked.connect(lambda _i: self.play_selected())
        self.table.setItemDelegateForColumn(6, RatingDelegate(self.model, self.settings, self.table))
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for c, w in ((0, 28), (2, 56), (3, 190), (4, 120), (5, 100), (6, 84)):
            self.table.setColumnWidth(c, w)
        self.table.selectionModel().currentRowChanged.connect(self.row_changed)
        mv.addWidget(self.table)
        split.addWidget(mid)

        self.preview = PreviewPane()
        split.addWidget(self.preview)
        split.setSizes([210, 760, 390])

        # Menue
        mb = self.menuBar()
        m = mb.addMenu("&Datei")
        self.act(m, "Amiga/C64 Forever &uebernehmen (.msi) ...", self.import_forever)
        m.addSeparator()
        self.act(m, "&Neuer Titel ...", self.new_title, "Ctrl+N")
        self.act(m, "Disk-Images &importieren ...", self.import_images, "Ctrl+I")
        m.addSeparator()
        self.act(m, "&Image Builder (bootfaehige ISO) ...", self.image_builder, "Ctrl+B")
        self.act(m, "&RP9-Toolbox ...", self.toolbox, "Ctrl+T")
        m.addSeparator()
        self.act(m, "Bibliothek neu &laden", self.reload, "F5")
        self.act(m, "&Beenden", self.close, "Ctrl+Q")
        m = mb.addMenu("&Titel")
        self.act(m, "&Starten", self.play_selected, "Return")
        self.act(m, "&Bearbeiten ...", self.edit_selected, "Ctrl+E")
        self.act(m, "Zu &Favoriten", self.toggle_fav, "Ctrl+D")
        self.act(m, "&Pruefen", self.check_selected)
        self.act(m, "&Entpacken nach ...", self.extract_selected)
        self.act(m, "Im &Dateimanager zeigen", self.reveal_selected)
        self.act(m, "Als bootfaehiges &Image ...", lambda: self.image_builder(self.selected_paths()))
        self.act(m, "Als &natives Programm bauen ...", self.build_native)
        m.addSeparator()
        self.act(m, "Eigenen Titel &loeschen", self.delete_selected, "Delete")
        m = mb.addMenu("&Ansicht")
        self.act(m, "Zu &Amiga Forever wechseln", lambda: self.switch_platform("amiga"), "Ctrl+1")
        self.act(m, "Zu &C64 Forever wechseln", lambda: self.switch_platform("c64"), "Ctrl+2")
        m.addSeparator()
        self.act(m, "&Hell", lambda: self.set_theme("light"))
        self.act(m, "&Dunkel", lambda: self.set_theme("dark"))
        m = mb.addMenu("E&xtras")
        self.act(m, "&Optionen ...", self.show_options)
        self.act(m, "&Galerie oeffnen", self.open_gallery)
        self.act(m, "Arbeitsdaten (Spielstaende) oeffnen", lambda: self.open_path(core.desktop_env().state))
        m = mb.addMenu("&Hilfe")
        self.act(m, "&Handbuch", self.open_manual, "F1")
        self.act(m, "&Ueber", self.about)
        tm = QMenu(self)
        for a in mb.actions():
            tm.addMenu(a.menu())
        self.tool_btns["menu"][0].setMenu(tm)

        self.status = self.statusBar()

    def act(self, menu, text, slot, shortcut=None):
        a = QAction(text, self)
        a.triggered.connect(slot)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
            if shortcut in ("Return", "Delete"):
                a.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
                self.table.addAction(a)
        menu.addAction(a)
        return a

    # -- Plattform / Theme
    @property
    def accent(self):
        return self.settings.get(f"accent_{self.platform}", PLATFORMS[self.platform]["accent"])

    def switch_platform(self, platform):
        self.platform = platform
        p = PLATFORMS[platform]
        self.setWindowTitle(p["name"])
        icon = QIcon(str(SKIN / "brand" / p["icon"]))
        self.setWindowIcon(icon if not icon.isNull() else QIcon.fromTheme("applications-games"))
        logo = skin_pixmap(f"brand/{p['logo']}")
        if logo.isNull():
            self.logo.setText(f"<b style='font-size:18px'>{p['name']}</b>")
        else:
            self.logo.setPixmap(logo.scaledToHeight(48, Qt.TransformationMode.SmoothTransformation))
        self.fill_tree()
        self.reload()
        self.apply_theme()

    def set_theme(self, theme):
        self.settings.set("theme", theme)
        self.apply_theme()

    def apply_theme(self):
        theme = self.settings.get("theme", "light")
        th, acc = THEMES[theme], self.accent
        self.model.theme = theme
        self.model.accent = acc
        for b, tile, icon in self.tool_btns.values():
            pm = tile_icon(tile, icon, acc, 54)
            if pm.isNull():     # Skin noch nicht importiert
                b.setText(b.toolTip().split(" (")[0])
                b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
                continue
            b.setIcon(QIcon(pm))
            b.setIconSize(pm.size())
        self.setStyleSheet(f"""
            QMainWindow, QWidget#toolbar {{ background: {th['window']}; }}
            QMenuBar {{ background: {acc}; color: white; }}
            QMenuBar::item:selected {{ background: rgba(255,255,255,50); }}
            QTreeWidget#tree, QTableView#list, QWidget#preview, QTextBrowser#infobox {{
                background: {th['pane']}; color: {th['fg']}; border: none; }}
            QTreeWidget#tree::item {{ padding: 3px; }}
            QTreeWidget#tree::item:selected, QTableView#list::item:selected {{ background: {acc}; color: white; }}
            QTableView#list {{ gridline-color: {th['grid']}; }}
            QHeaderView::section {{ background: {th['pane']}; color: {th['fg']}; border: none;
                border-bottom: 1px solid {th['grid']}; padding: 4px; }}
            QLineEdit#search {{ background: {th['search']}; color: {th['fg']}; border: none; padding: 6px; }}
            QLabel#cue {{ color: {th['cue']}; }}
            QTextBrowser#infobox {{ color: {th['text']}; padding: 8px; }}
            QStatusBar {{ background: {th['window']}; color: {th['fg']}; }}
            QSplitter::handle {{ background: {th['window']}; }}
        """)
        self.table.viewport().update()

    def fill_tree(self):
        self.tree.clear()
        p = PLATFORMS[self.platform]
        lib = QTreeWidgetItem([p["name"]])
        lib.setIcon(0, QIcon(skin_pixmap("MainWindow/Treeview/folder-96.png")))
        lib.setData(0, Qt.ItemDataRole.UserRole, "all")
        self.tree.addTopLevelItem(lib)
        for folder, label in p["categories"]:
            it = QTreeWidgetItem([label])
            it.setIcon(0, QIcon(skin_pixmap(f"MainWindow/Treeview/{'user-folder' if folder == 'User' else 'folder'}-96.png")))
            it.setData(0, Qt.ItemDataRole.UserRole, folder)
            lib.addChild(it)
        pl = QTreeWidgetItem(["Wiedergabelisten"])
        pl.setIcon(0, QIcon(skin_pixmap("MainWindow/Treeview/playlists-96.png")))
        pl.setFlags(pl.flags() & ~Qt.ItemFlag.ItemIsSelectable)
        self.tree.addTopLevelItem(pl)
        for key, label in (("favorites", "Favoriten"), ("recent", "Zuletzt gespielt")):
            it = QTreeWidgetItem([label])
            it.setIcon(0, QIcon(skin_pixmap("MainWindow/Treeview/user-playlist-96.png")))
            it.setData(0, Qt.ItemDataRole.UserRole, key)
            pl.addChild(it)
        g = QTreeWidgetItem(["Galerie"])
        g.setIcon(0, QIcon(skin_pixmap("MainWindow/Treeview/folder-shortcut-96.png")))
        g.setData(0, Qt.ItemDataRole.UserRole, "gallery")
        self.tree.addTopLevelItem(g)
        self.tree.expandAll()
        lib.child(0).setSelected(True)

    def reload(self):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            titles = [t for t in core.scan(self.platform) if t.playable]
        finally:
            QApplication.restoreOverrideCursor()
        self.model.load(titles)
        self.proxy.invalidate()
        self.update_status()

    def update_status(self):
        if not (DATA / self.platform / "titles").is_dir():
            self.status.showMessage("Keine Inhalte - Datei > Amiga/C64 Forever uebernehmen (.msi) ...")
            return
        self.status.showMessage(f"{self.proxy.rowCount()} von {self.model.rowCount()} Titeln")

    def import_forever(self):
        """Titel, ROMs, Skin usw. aus der eigenen .msi von Cloanto uebernehmen."""
        files, _ = QFileDialog.getOpenFileNames(self, "Installer von Amiga Forever / C64 Forever", str(Path.home()),
                                                "Windows-Installer (*.msi)")
        if not files:
            return
        if self.run_logged("Inhalte uebernehmen", ["import", *files], "Import fehlgeschlagen."):
            self.switch_platform(self.platform)

    def run_logged(self, title, args, failed):
        """forever.py in einem Fenster mit Protokoll ausfuehren; True bei Erfolg."""
        dlg = QDialog(self)
        dlg.setWindowTitle(title)
        dlg.resize(640, 320)
        v = QVBoxLayout(dlg)
        log = QPlainTextEdit(readOnly=True)
        v.addWidget(log)
        bar = QProgressBar()
        bar.setRange(0, 0)
        v.addWidget(bar)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        german_buttons(bb)
        bb.rejected.connect(dlg.reject)
        bb.setEnabled(False)
        v.addWidget(bb)
        proc = QProcess(dlg)
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        proc.readyReadStandardOutput.connect(
            lambda: log.appendPlainText(bytes(proc.readAllStandardOutput()).decode(errors="replace").rstrip()))
        result = []

        def done(code, _status):
            result.append(code)
            bar.setVisible(False)
            bb.setEnabled(True)
            log.appendPlainText("\nFertig." if code == 0 else f"\n{failed}")

        proc.finished.connect(done)
        proc.start(sys.executable, ["-u", str(CLI), *args])
        dlg.exec()
        return result == [0]

    def tree_changed(self):
        items = self.tree.selectedItems()
        if not items:
            return
        key = items[0].data(0, Qt.ItemDataRole.UserRole)
        if key == "gallery":
            self.open_gallery()
            return
        self.proxy.set_filter(category=key)
        self.update_status()
        if self.proxy.rowCount():
            self.table.selectRow(0)

    def row_changed(self, cur, _prev):
        t = cur.data(Qt.ItemDataRole.UserRole) if cur.isValid() else None
        if t is None and cur.isValid():
            t = self.proxy.index(cur.row(), 0).data(Qt.ItemDataRole.UserRole)
        self.preview.show_title(t)

    # -- Auswahl
    def selected_titles(self):
        rows = {i.row() for i in self.table.selectionModel().selectedRows()}
        return [self.proxy.index(r, 0).data(Qt.ItemDataRole.UserRole) for r in sorted(rows)]

    def selected_paths(self):
        return [t.path for t in self.selected_titles()]

    def current(self):
        sel = self.selected_titles()
        return sel[0] if sel else None

    def context_menu(self, pos):
        if not self.current():
            return
        m = QMenu(self)
        m.addAction("Starten", self.play_selected)
        m.addAction("Bearbeiten ...", self.edit_selected)
        fav = self.settings.key(self.current().path) in self.settings.favorites()
        m.addAction("Aus Favoriten entfernen" if fav else "Zu Favoriten", self.toggle_fav)
        m.addSeparator()
        m.addAction("Als bootfaehiges Image ...", lambda: self.image_builder(self.selected_paths()))
        if self.platform == "amiga":
            m.addAction("Als natives Programm bauen ...", self.build_native)
        m.addAction("Pruefen", self.check_selected)
        m.addAction("Entpacken nach ...", self.extract_selected)
        m.addAction("Im Dateimanager zeigen", self.reveal_selected)
        if self.current().category == "User":
            m.addSeparator()
            m.addAction("Loeschen", self.delete_selected)
        m.exec(self.table.viewport().mapToGlobal(pos))

    # -- Aktionen
    def play_selected(self):
        t = self.current()
        if not t:
            return
        self.settings.played(t.path)
        if t.platform == "amiga":
            _, rom, _ = core.amiga_roms(t)
            if not core.rom_path(t.env, rom):
                self.status.showMessage(f"Kickstart {rom} fehlt - starte mit AROS", 8000)
        ok = QProcess.startDetached(sys.executable, [str(CLI), "run", str(t.path)])
        self.status.showMessage(f"Starte {t.title} ..." if ok else "Start fehlgeschlagen", 5000)

    def edit_selected(self):
        t = self.current()
        if not t:
            return
        d = EditDialog(self, self.platform, t.path)
        if d.exec():
            self.reload_keep(d.saved_path)

    def new_title(self):
        d = EditDialog(self, self.platform)
        if d.exec():
            self.reload_keep(d.saved_path)

    def reload_keep(self, path):
        self.reload()
        for r in range(self.proxy.rowCount()):
            t = self.proxy.index(r, 0).data(Qt.ItemDataRole.UserRole)
            if t.path.resolve() == Path(path).resolve():
                self.table.selectRow(r)
                self.table.scrollTo(self.proxy.index(r, 0))
                return

    def import_images(self):
        d = ToolboxDialog(self, self.platform)
        d.pick_convert()
        if d.conv_list.count():
            d.do_convert()
        if d.changed:
            self.reload()

    def toolbox(self):
        d = ToolboxDialog(self, self.platform)
        d.exec()
        if d.changed:
            self.reload()

    def image_builder(self, preselect=()):
        ImageBuilderDialog(self, self.platform, self.model.titles, preselect).exec()

    def build_native(self):
        """Spiel mit amidecomp uebersetzen und als eigenstaendiges Linux-Programm bauen."""
        t = self.current()
        if not t:
            return
        try:
            name, _, aga = native.sources([t.path])
        except (native.NativeError, OSError) as e:
            QMessageBox.information(self, "Natives Programm", str(e))
            return
        if not native.find_tool():
            QMessageBox.information(self, "Natives Programm",
                                    f"Dafuer wird amidecomp gebraucht:\n{native.URL}\n\n"
                                    "Ist es schon installiert, waehle im naechsten Fenster das Programm aus.")
            tool, _ = QFileDialog.getOpenFileName(self, "amidecomp auswaehlen", str(Path.home()))
            if not tool:
                return
            native.remember_tool(tool)
            if not native.find_tool():
                QMessageBox.warning(self, "Natives Programm", "Diese Datei ist nicht ausfuehrbar.")
                return
        text = ("Die AGA-Fassung wird ohne Probelauf gebaut." if aga else
                "Das Spiel startet jetzt in einem Fenster. Spiele moeglichst viel davon und schliesse es dann: "
                "Was dabei laeuft, wird uebersetzt.")
        if QMessageBox.question(self, "Natives Programm", f"{t.title}\n\n{text}\n\nNicht jedes Spiel laeuft: "
                                "AmigaDOS ist nur teilweise nachgebaut, manche Spiele bleiben haengen.",
                                QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel) \
                != QMessageBox.StandardButton.Ok:
            return
        out, _ = QFileDialog.getSaveFileName(self, "Programm speichern als", str(Path.home() / name))
        if out:
            self.run_logged("Natives Programm bauen", ["native", str(t.path), "-o", out], "Bauen fehlgeschlagen.")

    def toggle_fav(self):
        for p in self.selected_paths():
            self.settings.toggle_favorite(p)
        self.proxy.invalidateFilter()
        self.update_status()

    def check_selected(self):
        lines = []
        for p in self.selected_paths():
            for level, msg in rp9tool.validate(p):
                lines.append(f"{level.upper()}: {Path(p).name}: {msg}")
        QMessageBox.information(self, "Pruefen", "\n".join(lines) or "Nichts ausgewaehlt")

    def extract_selected(self):
        paths = self.selected_paths()
        if not paths:
            return
        d = QFileDialog.getExistingDirectory(self, "Entpacken nach", str(Path.home()))
        if d:
            for p in paths:
                rp9tool.extract(p, Path(d) / Path(p).stem)
            self.open_path(d)

    def reveal_selected(self):
        t = self.current()
        if t:
            self.open_path(t.path.parent)

    def delete_selected(self):
        own = [t for t in self.selected_titles() if t.category == "User"]
        if not own:
            QMessageBox.information(self, "Loeschen", "Nur eigene Titel koennen geloescht werden.")
            return
        names = "\n".join(t.title for t in own)
        if QMessageBox.question(self, "Loeschen", f"Diese Titel loeschen?\n\n{names}") == QMessageBox.StandardButton.Yes:
            for t in own:
                t.path.unlink()
            self.reload()

    def show_options(self):
        if OptionsDialog(self, self.settings, self.platform).exec():
            self.apply_theme()

    def open_path(self, p):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))

    def open_gallery(self):
        self.open_path(DATA / self.platform / "gallery")

    def open_manual(self):
        docs = sorted((DATA / self.platform / "docs").glob("*.chm"))
        if docs and (shutil.which("xchm") or shutil.which("kchmviewer")):
            QProcess.startDetached(shutil.which("xchm") or shutil.which("kchmviewer"), [str(docs[0])])
        else:
            readme = BASE / "README.md"
            QMessageBox.information(self, "Handbuch",
                                    "Das Original-Handbuch liegt als CHM-Datei vor:\n"
                                    f"{docs[0] if docs else '-'}\n\nZum Lesen z.B. 'xchm' installieren "
                                    f"(pacman -S xchm).\n\nLinux-Anleitung: {readme}")

    def open_web(self):
        QDesktopServices.openUrl(QUrl("https://www.amigaforever.com" if self.platform == "amiga"
                                      else "https://www.c64forever.com"))

    def about(self):
        QMessageBox.about(self, "Ueber", f"<b>{PLATFORMS[self.platform]['name']} fuer Linux</b><br>"
                          "Inoffizielles Projekt, nicht mit Cloanto verbunden.<br>"
                          "Inhalte: eigene Lizenz von Amiga Forever / C64 Forever (importiert)<br>"
                          "Emulation: FS-UAE, VICE<br>Oberflaeche nach dem Skin 'Color Tiles'.")


def main(platform="amiga"):
    app = QApplication.instance() or QApplication(sys.argv[:1])
    from PyQt6.QtCore import QTranslator, QLibraryInfo, QLocale
    tr = QTranslator(app)
    if tr.load(QLocale.system(), "qtbase", "_", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(tr)
    app.setApplicationName("forever-linux")
    app.setDesktopFileName("amiga-forever-linux" if platform == "amiga" else "c64-forever-linux")
    w = MainWindow(platform)
    w.show()
    return app.exec()
