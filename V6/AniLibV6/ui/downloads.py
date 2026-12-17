"""Interactive ani-cli downloads into the active library."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QComboBox,
    QCompleter,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from AniLibV6.config import VIDEO_EXT
from AniLibV6.theme import ui_font


def find_git_bash() -> Path | None:
    """Resolve Git for Windows, including Scoop and PATH installations."""
    scoop_roots = [
        Path(os.environ.get("SCOOP") or Path.home() / "scoop"),
        Path(os.environ.get("SCOOP_GLOBAL") or Path(os.environ.get("ProgramData", "C:/ProgramData")) / "scoop"),
    ]
    roots = [
        *(root / "apps/git/current" for root in scoop_roots),
        Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Git",
        Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)")) / "Git",
        Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "Programs/Git",
    ]
    git = shutil.which("git")
    if git:
        roots.extend([Path(git).parent.parent, Path(git).parent])
    bash = shutil.which("bash.exe") or shutil.which("bash")
    if bash:
        roots.extend([Path(bash).parent.parent, Path(bash).parent.parent.parent])
    # Prefer real Git installations over WSL's bash.exe or Scoop shims.
    for root in roots:
        candidate = root / "bin/bash.exe"
        if candidate.is_file() and (root / "usr/bin").is_dir():
            return candidate
    return None


def find_cli() -> list[str]:
    # Scoop's cmd shim reparses the query as shell code. Pass it as one
    # argument to the installed script instead, using Git Bash on Windows.
    exe = shutil.which("ani-cli")
    if os.name != "nt":
        terminal = shutil.which("x-terminal-emulator") or shutil.which("xterm")
        if not exe or not terminal:
            raise ValueError("Install ani-cli and xterm or x-terminal-emulator.")
        return [terminal, "-e", exe]
    if exe and exe.lower().endswith(".exe"):
        return [exe]
    scripts = [
        Path(os.environ.get("SCOOP") or Path.home() / "scoop")
        / "apps/ani-cli/current/ani-cli",
        Path(os.environ.get("ProgramFiles", "C:/Program Files"))
        / "Git/usr/bin/ani-cli",
    ]
    if exe:
        scripts.append(Path(exe).parent.parent / "apps/ani-cli/current/ani-cli")
        scripts.append(Path(exe).with_suffix(""))
    script = next((p for p in scripts if p.is_file()), None)
    if not script:
        raise ValueError("ani-cli not found. Install it with Scoop and try again.")
    bash = find_git_bash()
    if not bash:
        raise ValueError("Git Bash is required to run the ani-cli script.")
    return [str(bash), script.as_posix()]


def destination(root: Path, title: str) -> Path:
    if not title or title.startswith((".", "-")):
        raise ValueError("Enter the anime title without a leading dot or dash.")
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", title).rstrip(". ")
    if re.fullmatch(r"(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?", name):
        raise ValueError("This folder name is reserved. Choose another title.")
    folder = root / name
    if folder.resolve() != root.resolve() / name or (
        folder.exists() and not folder.is_dir()
    ):
        raise ValueError("Choose a regular folder inside your library.")
    return folder


def arguments(title: str, episodes: str, quality: str, dub: bool) -> list[str]:
    args = ["-d", "-q", quality]
    if dub:
        args.append("--dub")
    if episodes:
        match = re.fullmatch(r"(\d{1,5})(?:\s*-\s*(\d{1,5}))?", episodes, re.ASCII)
        if not match:
            raise ValueError("Enter one episode (5) or a range (1-12).")
        first = int(match[1])
        last = int(match[2] or first)
        if first < 1 or last < first:
            raise ValueError("Start at 1 or higher and use an ascending range.")
        args.extend(["-e", str(first) if first == last else f"{first}-{last}"])
    return [*args, title]


def watch_download(win, process, folder: Path) -> None:
    timer = QTimer(win)

    def check():
        result = process.poll()
        if result is None:
            return
        timer.stop()
        timer.deleteLater()
        if Path(win.cfg.get("root") or "") != folder.parent:
            return
        if folder.is_dir() and any(
            p.suffix.lower() in VIDEO_EXT for p in folder.glob("*")
        ):
            win.start_scan()
            if win.cur and win.cur.path in win.by_path:
                win.cur = win.by_path[win.cur.path]
                win.populate_episodes()
            win.toast(
                "Library refreshed"
                if not result
                else "Download interrupted · Library refreshed"
            )
        else:
            win.toast("No episodes found after ani-cli closed")

    timer.timeout.connect(check)
    timer.start(1000)


class DownloadDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.root = Path(win.cfg["root"])
        self.setWindowTitle("Download anime")
        self.setMinimumWidth(510)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 22, 26, 22)
        layout.setSpacing(14)
        header = QLabel("Download anime")
        header.setFont(ui_font(22, True, display=True))
        layout.addWidget(header)
        layout.addWidget(QLabel("Confirm the matching series in the ani-cli terminal."))
        form = QFormLayout()
        form.setSpacing(12)
        layout.addLayout(form)
        self.title = QLineEdit()
        self.title.setPlaceholderText("Search by title or reuse a library folder")
        names = [Path(entry.path).name for entry in win.entries]
        completer = QCompleter(names, self)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.title.setCompleter(completer)
        if win.cur:
            self.title.setText(Path(win.cur.path).name)
        self.episodes = QLineEdit()
        self.episodes.setPlaceholderText("5, 1-12 or leave blank to select in terminal")
        self.quality = QComboBox()
        self.quality.addItems(["best", "1080p", "720p", "480p", "360p", "worst"])
        self.audio = QComboBox()
        self.audio.addItems(["Sub", "Dub"])
        for label, field in (
            ("Anime", self.title),
            ("Episodes", self.episodes),
            ("Quality", self.quality),
            ("Audio", self.audio),
        ):
            form.addRow(label, field)
        self.path = QLineEdit()
        self.preview = QLineEdit()
        for label, field in (("Save to", self.path), ("Command", self.preview)):
            field.setReadOnly(True)
            field.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
            form.addRow(label, field)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        buttons = QHBoxLayout()
        layout.addLayout(buttons)
        cancel = QPushButton("Cancel")
        cancel.setObjectName("ghost")
        cancel.clicked.connect(self.reject)
        self.start = QPushButton("Open terminal")
        self.start.setDefault(True)
        self.start.setObjectName("primary")
        self.start.setStyleSheet(
            "QPushButton:disabled {background: #393940; color: #aaa;}"
        )
        self.start.clicked.connect(self.launch)
        buttons.addStretch()
        buttons.addWidget(cancel)
        buttons.addWidget(self.start)
        for signal in (
            self.title.textChanged,
            self.episodes.textChanged,
            self.audio.currentIndexChanged,
            self.quality.currentIndexChanged,
        ):
            signal.connect(self.refresh)
        self.refresh()

    def refresh(self):
        self.start.setEnabled(False)
        self.preview.clear()
        self.path.clear()
        try:
            self.cli = find_cli()
            title = self.title.text().strip()
            self.folder = destination(self.root, title)
            self.path.setText(str(self.folder))
            self.path.setToolTip(str(self.folder))
            self.args = arguments(
                title,
                self.episodes.text().strip(),
                self.quality.currentText(),
                self.audio.currentIndex() == 1,
            )
        except (ValueError, OSError) as exc:
            self.status.setText(str(exc))
            return
        self.preview.setText(subprocess.list2cmdline(["ani-cli", *self.args]))
        self.preview.setCursorPosition(0)
        self.status.setText(
            "ani-cli detected · "
            + ("Existing folder" if self.folder.exists() else "New folder")
        )
        self.start.setEnabled(True)

    def launch(self):
        self.refresh()
        if not self.start.isEnabled():
            return
        created = False
        try:
            if not self.folder.exists():
                self.folder.mkdir()
                created = True
            env = dict(os.environ, ANI_CLI_DOWNLOAD_DIR=".", ANI_CLI_MODE="sub")
            if os.name == "nt" and len(self.cli) == 2:
                git_bin = Path(self.cli[0]).parent.parent / "usr/bin"
                env["PATH"] = str(git_bin) + os.pathsep + env.get("PATH", "")
            process = subprocess.Popen(
                [*self.cli, *self.args],
                cwd=self.folder,
                env=env,
                creationflags=subprocess.CREATE_NEW_CONSOLE if os.name == "nt" else 0,
            )
        except OSError as exc:
            if created:
                try:
                    self.folder.rmdir()
                except OSError:
                    pass
            self.status.setText(str(exc))
            return
        watch_download(self.win, process, self.folder)
        self.accept()
