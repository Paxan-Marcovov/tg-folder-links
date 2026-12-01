"""TG Folder Links — достаёт ссылки на все группы и каналы из папки Telegram (ссылка вида t.me/addlist/...).

Программа ТОЛЬКО смотрит состав папки — никуда не вступает и ничего не пишет.
Вход — в ваш собственный аккаунт Telegram (QR-код или номер телефона), ключи API — ваши (my.telegram.org).
Все данные (ключи и сессия) лежат только на вашем компьютере: %APPDATA%\\TG Folder Links.
"""
import asyncio
import csv
import json
import os
import re
import sys
import threading
import time
from io import BytesIO
from pathlib import Path

import qrcode
from PySide6.QtCore import QObject, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont, QGuiApplication, QIcon, QPixmap
from PySide6.QtWidgets import (QApplication, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit, QPushButton, QStackedWidget,
                               QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)
from telethon import TelegramClient, errors, functions, types

APP = "TG Folder Links"
VERSION = "1.0.0"
REPO = "https://github.com/Paxan-Marcovov/tg-folder-links"
DATA = Path(os.environ.get("APPDATA") or Path.home()) / APP
DATA.mkdir(parents=True, exist_ok=True)
CONFIG = DATA / "config.json"
SESSION = DATA / "account"          # Telethon допишет .session


def res(name: str) -> str:
    """Путь к файлу рядом с программой (и внутри exe от PyInstaller)."""
    return str(Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / name)


# ---------------- фоновый поток asyncio для Telethon ----------------
class Bridge(QObject):
    call = Signal(object, object)


bridge = Bridge()
bridge.call.connect(lambda fn, v: fn(v))
loop = asyncio.new_event_loop()
threading.Thread(target=loop.run_forever, daemon=True).start()


def ui(fn, v=None):
    """Выполнить fn(v) в главном (оконном) потоке."""
    bridge.call.emit(fn, v)


def run(coro, ok=None, err=None):
    fut = asyncio.run_coroutine_threadsafe(coro, loop)

    def fin(f):
        try:
            v = f.result()
        except Exception as e:  # noqa: BLE001
            if err:
                ui(err, e)
            return
        if ok:
            ui(ok, v)
    fut.add_done_callback(fin)


def human_error(e: Exception) -> str:
    if "INVITE_SLUG_EXPIRED" in str(e):
        return "Ссылка на папку устарела или неверная (её удалили или отозвали)."
    if "SLUG" in str(e).upper():
        return "Ссылка на папку неверная. Нужна ссылка вида https://t.me/addlist/XXXX"
    if isinstance(e, errors.FloodWaitError):
        return f"Telegram просит подождать {e.seconds} с — слишком много запросов подряд."
    if isinstance(e, errors.PhoneCodeInvalidError):
        return "Неверный код из Telegram."
    if isinstance(e, errors.PhoneCodeExpiredError):
        return "Код устарел — запросите новый."
    if isinstance(e, errors.PasswordHashInvalidError):
        return "Неверный облачный пароль."
    if isinstance(e, errors.PhoneNumberInvalidError):
        return "Неверный номер телефона (нужен в формате +79991234567)."
    if isinstance(e, (errors.ApiIdInvalidError,)):
        return "API ID / API HASH неверные — проверьте их на my.telegram.org."
    if isinstance(e, (ConnectionError, OSError)):
        return "Нет связи с Telegram. Проверьте интернет/VPN."
    return f"{type(e).__name__}: {e}"


# ---------------- работа с Telegram ----------------
class TG:
    client: TelegramClient | None = None

    @classmethod
    def config(cls) -> dict:
        try:
            return json.loads(CONFIG.read_text(encoding="utf-8"))
        except Exception:
            return {}

    @classmethod
    async def connect(cls):
        c = cls.config()
        if cls.client is None:
            cls.client = TelegramClient(str(SESSION), int(c["api_id"]), c["api_hash"], device_model=APP,
                                        system_version="Windows", app_version=VERSION)
        if not cls.client.is_connected():
            await cls.client.connect()
        return await cls.client.is_user_authorized()

    @classmethod
    async def reset(cls):
        if cls.client:
            await cls.client.disconnect()
        cls.client = None

    @classmethod
    async def me(cls) -> str:
        u = await cls.client.get_me()
        name = " ".join(x for x in (u.first_name, u.last_name) if x)
        return f"{name} (@{u.username})" if u.username else name

    @classmethod
    async def logout(cls):
        if cls.client:
            try:
                await cls.client.log_out()
            except Exception:
                pass
        await cls.reset()
        for p in DATA.glob("account.session*"):
            p.unlink(missing_ok=True)

    @staticmethod
    def slug_of(s: str) -> str | None:
        m = re.search(r"(?:addlist/|slug=)([\w-]+)", s.strip())
        return m.group(1) if m else None

    @classmethod
    async def folder(cls, slug: str) -> dict:
        r = await cls.client(functions.chatlists.CheckChatlistInviteRequest(slug=slug))
        title = getattr(r, "title", None)
        title = getattr(title, "text", title)
        if not isinstance(title, str) and getattr(r, "filter_id", None) is not None:
            # папка уже добавлена у вас — берём её название из ваших папок
            fs = await cls.client(functions.messages.GetDialogFiltersRequest())
            for f in getattr(fs, "filters", fs):
                if getattr(f, "id", None) == r.filter_id:
                    t = getattr(f, "title", "")
                    title = getattr(t, "text", t)
        title = title if isinstance(title, str) and title else f"папка {slug}"
        rows = []
        for ch in r.chats:
            if isinstance(ch, (types.ChatForbidden, types.ChannelForbidden)):
                continue
            kind = "канал" if isinstance(ch, types.Channel) and ch.broadcast else "группа"
            un = getattr(ch, "username", None) or next(
                (u.username for u in (getattr(ch, "usernames", None) or []) if u.active), None)
            rows.append({"folder": title, "title": getattr(ch, "title", "") or "", "kind": kind,
                         "link": f"https://t.me/{un}" if un else ""})
        return {"title": title, "slug": slug, "rows": rows}


# ---------------- окна ----------------
CSS = """
* { font-family: 'Segoe UI'; font-size: 10.5pt; color: #e6e9ef; }
QMainWindow, QDialog, QWidget#root { background: #14171f; }
QLabel#h1 { font-size: 17pt; font-weight: 600; }
QLabel#muted { color: #8a93a6; }
QLineEdit, QPlainTextEdit { background: #1d212c; border: 1px solid #2c3242; border-radius: 8px; padding: 7px; }
QLineEdit:focus, QPlainTextEdit:focus { border-color: #3d8bfd; }
QPushButton { background: #252b39; border: 1px solid #2f3748; border-radius: 8px; padding: 8px 14px; }
QPushButton:hover { background: #2d3546; }
QPushButton:disabled { color: #5c6478; }
QPushButton#primary { background: #2f7df6; border: none; font-weight: 600; }
QPushButton#primary:hover { background: #4a8ff8; }
QPushButton#link { background: transparent; border: none; color: #5fa2ff; padding: 0; text-align: left; }
QTableWidget { background: #1a1e28; alternate-background-color: #1e2330; border: 1px solid #2c3242; border-radius: 8px;
               gridline-color: #262c3a; selection-background-color: #2f4f86; }
QHeaderView::section { background: #20252f; border: none; border-bottom: 1px solid #2c3242; padding: 6px; color: #9aa3b5; }
QTabWidget::pane { border: 1px solid #2c3242; border-radius: 8px; top: -1px; }
QTabBar::tab { background: #1d212c; padding: 8px 16px; border-top-left-radius: 8px; border-top-right-radius: 8px; }
QTabBar::tab:selected { background: #2a3142; }
"""


def btn(text, slot=None, primary=False):
    b = QPushButton(text)
    if primary:
        b.setObjectName("primary")
    if slot:
        b.clicked.connect(slot)
    b.setCursor(Qt.PointingHandCursor)
    return b


def label(text, name=None, wrap=True):
    lb = QLabel(text)
    if name:
        lb.setObjectName(name)
    lb.setWordWrap(wrap)
    lb.setOpenExternalLinks(True)
    return lb


def warn(parent, text):
    QMessageBox.warning(parent, APP, text)


class ApiDialog(QDialog):
    """Ключи API: у каждого свои, бесплатно на my.telegram.org."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Ключи Telegram API")
        self.setMinimumWidth(520)
        c = TG.config()
        v = QVBoxLayout(self)
        v.addWidget(label("Ключи Telegram API", "h1"))
        v.addWidget(label(
            "Нужны один раз. Это бесплатно и занимает минуту:<br>"
            "1. Откройте <a style='color:#5fa2ff' href='https://my.telegram.org/apps'>my.telegram.org/apps</a> и войдите по номеру.<br>"
            "2. Заполните «App title» и «Short name» любыми словами, платформа — Desktop.<br>"
            "3. Скопируйте сюда <b>App api_id</b> и <b>App api_hash</b>.<br><br>"
            "<span style='color:#8a93a6'>Ключи хранятся только на этом компьютере и никуда не отправляются.</span>"))
        f = QFormLayout()
        self.id = QLineEdit(str(c.get("api_id", "")))
        self.id.setPlaceholderText("например 1234567")
        self.hash = QLineEdit(c.get("api_hash", ""))
        self.hash.setPlaceholderText("32 символа")
        self.hash.setEchoMode(QLineEdit.PasswordEchoOnEdit)
        f.addRow("api_id", self.id)
        f.addRow("api_hash", self.hash)
        v.addLayout(f)
        h = QHBoxLayout()
        h.addStretch()
        h.addWidget(btn("Отмена", self.reject))
        h.addWidget(btn("Сохранить", self.save, True))
        v.addLayout(h)

    def save(self):
        i, hs = self.id.text().strip(), self.hash.text().strip()
        if not i.isdigit() or not re.fullmatch(r"[0-9a-fA-F]{32}", hs):
            return warn(self, "api_id — только цифры, api_hash — 32 символа (буквы a–f и цифры).")
        CONFIG.write_text(json.dumps({"api_id": int(i), "api_hash": hs}), encoding="utf-8")
        run(TG.reset())
        self.accept()


class LoginDialog(QDialog):
    """Вход: QR-код (быстрее) или номер телефона + код."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Вход в Telegram")
        self.setMinimumWidth(460)
        self.qr_alive = True
        v = QVBoxLayout(self)
        v.addWidget(label("Вход в Telegram", "h1"))
        v.addWidget(label("Программа только читает состав папок: не вступает в группы и ничего не пишет.", "muted"))
        tabs = QTabWidget()
        v.addWidget(tabs)

        # --- QR ---
        q = QWidget()
        qv = QVBoxLayout(q)
        self.qr = QLabel("Готовлю QR-код…")
        self.qr.setAlignment(Qt.AlignCenter)
        self.qr.setMinimumSize(280, 280)
        qv.addWidget(self.qr)
        qv.addWidget(label("На телефоне: Telegram → Настройки → Устройства → «Подключить устройство» → наведите камеру.",
                           "muted"))
        tabs.addTab(q, "📱 QR-код")

        # --- телефон ---
        p = QWidget()
        pf = QFormLayout(p)
        self.phone = QLineEdit()
        self.phone.setPlaceholderText("+79991234567")
        self.code = QLineEdit()
        self.code.setPlaceholderText("код из Telegram")
        self.code.setEnabled(False)
        self.send_btn = btn("Получить код", self.send_code)
        self.code_btn = btn("Войти", self.sign_code, True)
        self.code_btn.setEnabled(False)
        pf.addRow("Номер", self.phone)
        pf.addRow("", self.send_btn)
        pf.addRow("Код", self.code)
        pf.addRow("", self.code_btn)
        tabs.addTab(p, "☎️ Номер телефона")

        # --- облачный пароль (2FA) ---
        self.pw_box = QWidget()
        ph = QHBoxLayout(self.pw_box)
        ph.setContentsMargins(0, 0, 0, 0)
        self.pw = QLineEdit()
        self.pw.setEchoMode(QLineEdit.Password)
        self.pw.setPlaceholderText("облачный пароль (двухэтапная проверка)")
        ph.addWidget(self.pw)
        ph.addWidget(btn("Войти", self.sign_pw, True))
        self.pw_box.hide()
        v.addWidget(self.pw_box)
        self.status = label("", "muted")
        v.addWidget(self.status)
        run(self.qr_loop(), err=self.fail)

    def done(self, r):
        self.qr_alive = False
        super().done(r)

    async def qr_loop(self):
        await TG.connect()
        qr = await TG.client.qr_login()
        while self.qr_alive:
            ui(self.show_qr, qr.url)
            try:
                await qr.wait(timeout=25)
                return ui(lambda _: self.accept())
            except asyncio.TimeoutError:
                await qr.recreate()
            except errors.SessionPasswordNeededError:
                return ui(self.need_pw)

    def show_qr(self, url):
        img = qrcode.make(url, border=2, box_size=8)
        b = BytesIO()
        img.save(b, "PNG")
        pm = QPixmap()
        pm.loadFromData(b.getvalue())
        self.qr.setPixmap(pm.scaled(280, 280, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def need_pw(self, _=None):
        self.qr_alive = False
        self.pw_box.show()
        self.pw.setFocus()
        self.status.setText("У аккаунта включён облачный пароль — введите его.")

    def fail(self, e):
        if isinstance(e, errors.SessionPasswordNeededError):
            return self.need_pw()
        self.status.setText("❌ " + human_error(e))

    def send_code(self):
        ph = self.phone.text().strip().replace(" ", "")
        if not re.fullmatch(r"\+?\d{8,15}", ph):
            return warn(self, "Введите номер в формате +79991234567")
        self.send_btn.setEnabled(False)
        self.status.setText("Отправляю код…")

        async def go():
            await TG.connect()
            await TG.client.send_code_request(ph)

        def ok(_):
            self.code.setEnabled(True)
            self.code_btn.setEnabled(True)
            self.code.setFocus()
            self.status.setText("Код пришёл в Telegram (в чат «Telegram») — введите его.")

        def err(e):
            self.send_btn.setEnabled(True)
            self.fail(e)
        run(go(), ok, err)

    def sign_code(self):
        ph, code = self.phone.text().strip().replace(" ", ""), self.code.text().strip()
        run(TG.client.sign_in(phone=ph, code=code), lambda _: self.accept(), self.fail)

    def sign_pw(self):
        run(TG.client.sign_in(password=self.pw.text()), lambda _: self.accept(), self.fail)


class Main(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP} {VERSION}")
        self.setWindowIcon(QIcon(res("icon.ico")))
        self.resize(980, 680)
        self.rows: list[dict] = []
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        v = QVBoxLayout(root)
        v.setContentsMargins(18, 14, 18, 14)

        top = QHBoxLayout()
        top.addWidget(label("📂 Ссылки из папки Telegram", "h1", False))
        top.addStretch()
        self.who = label("", "muted", False)
        top.addWidget(self.who)
        top.addWidget(btn("Ключи API", self.edit_api))
        self.out_btn = btn("Выйти из аккаунта", self.logout)
        top.addWidget(self.out_btn)
        v.addLayout(top)

        v.addWidget(label("Вставьте одну или несколько ссылок на папки (каждую с новой строки), например "
                          "<b>https://t.me/addlist/AbCdEf123</b>. Программа ничего не вступает — только смотрит, что в папке.",
                          "muted"))
        self.links = QPlainTextEdit()
        self.links.setPlaceholderText("https://t.me/addlist/...")
        self.links.setFixedHeight(80)
        v.addWidget(self.links)
        h = QHBoxLayout()
        self.go_btn = btn("🔍  Получить ссылки", self.fetch, True)
        h.addWidget(self.go_btn)
        self.status = label("", "muted")
        h.addWidget(self.status, 1)
        v.addLayout(h)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Папка", "Название", "Тип", "Ссылка"])
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.Fixed)
        self.table.setColumnWidth(2, 80)
        hh.setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.cellDoubleClicked.connect(self.open_row)
        v.addWidget(self.table, 1)

        b = QHBoxLayout()
        self.copy_btn = btn("📋  Копировать все ссылки", self.copy)
        self.txt_btn = btn("💾  Сохранить TXT", self.save_txt)
        self.csv_btn = btn("📊  Сохранить для Excel (CSV)", self.save_csv)
        for x in (self.copy_btn, self.txt_btn, self.csv_btn):
            x.setEnabled(False)
            b.addWidget(x)
        b.addStretch()
        b.addWidget(label(f"<a style='color:#5fa2ff' href='{REPO}'>GitHub</a>", "muted", False))
        v.addLayout(b)
        self.start()

    # --- вход ---
    def start(self):
        if not TG.config().get("api_id"):
            if ApiDialog(self).exec() != QDialog.Accepted:
                self.who.setText("нет ключей API")
                return
        self.status.setText("Подключаюсь к Telegram…")
        run(TG.connect(), self.after_connect, self.conn_fail)

    def conn_fail(self, e):
        self.status.setText("❌ " + human_error(e))

    def after_connect(self, authorized):
        if not authorized:
            self.status.setText("")
            if LoginDialog(self).exec() != QDialog.Accepted:
                self.who.setText("не выполнен вход")
                return
        run(TG.me(), lambda n: (self.who.setText(f"👤 {n}"), self.status.setText("Готово — вставьте ссылку на папку.")),
            self.conn_fail)

    def edit_api(self):
        if ApiDialog(self).exec() == QDialog.Accepted:
            self.start()

    def logout(self):
        if QMessageBox.question(self, APP, "Выйти из аккаунта на этом компьютере?\n"
                                           "Сессия программы будет удалена (в Telegram она пропадёт из «Устройств»).") \
                != QMessageBox.Yes:
            return
        run(TG.logout(), lambda _: (self.who.setText(""), self.start()), self.conn_fail)

    # --- папки ---
    def fetch(self):
        slugs = []
        for line in self.links.toPlainText().split():
            s = TG.slug_of(line)
            if s and s not in slugs:
                slugs.append(s)
        if not slugs:
            return warn(self, "Не нашёл ссылок на папки. Нужна ссылка вида https://t.me/addlist/XXXX")
        if not TG.client:
            return warn(self, "Сначала войдите в Telegram.")
        self.go_btn.setEnabled(False)
        self.status.setText(f"Смотрю папки: {len(slugs)}…")

        async def go():
            out, bad = [], []
            for i, s in enumerate(slugs):
                if i:
                    await asyncio.sleep(1.5)      # бережно к лимитам Telegram
                try:
                    out.append(await TG.folder(s))
                except errors.FloodWaitError:
                    raise
                except Exception as e:  # noqa: BLE001
                    bad.append(f"{s}: {human_error(e)}")
            return out, bad
        run(go(), self.show_result, self.fetch_fail)

    def fetch_fail(self, e):
        self.go_btn.setEnabled(True)
        self.status.setText("❌ " + human_error(e))

    def show_result(self, res_):
        folders, bad = res_
        self.go_btn.setEnabled(True)
        self.rows = [r for f in folders for r in f["rows"]]
        self.folders = folders
        self.table.setRowCount(len(self.rows))
        for i, r in enumerate(self.rows):
            for j, val in enumerate((r["folder"], r["title"], r["kind"], r["link"] or "— приватный, нет открытой ссылки")):
                it = QTableWidgetItem(val)
                if j == 3 and not r["link"]:
                    it.setForeground(Qt.gray)
                self.table.setItem(i, j, it)
        pub = sum(1 for r in self.rows if r["link"])
        msg = f"✅ Папок: {len(folders)} · чатов: {len(self.rows)} · с открытой ссылкой: {pub}"
        if bad:
            msg += "\n⚠️ Не получилось: " + "; ".join(bad)
        self.status.setText(msg)
        for x in (self.copy_btn, self.txt_btn, self.csv_btn):
            x.setEnabled(bool(self.rows))

    def open_row(self, row, _col):
        if self.rows[row]["link"]:
            QDesktopServices.openUrl(QUrl(self.rows[row]["link"]))

    def copy(self):
        links = [r["link"] for r in self.rows if r["link"]]
        QGuiApplication.clipboard().setText("\n".join(links))
        self.status.setText(f"📋 Скопировано ссылок: {len(links)}")

    def default_name(self, ext):
        t = self.folders[0]["title"] if len(self.folders) == 1 else "папки"
        t = re.sub(r'[\\/:*?"<>|]', "_", t)[:40]
        docs = Path.home() / "Documents"
        return str((docs if docs.exists() else Path.home()) / f"{t}_{time.strftime('%Y-%m-%d_%H-%M')}.{ext}")

    def save_txt(self):
        fn, _ = QFileDialog.getSaveFileName(self, "Сохранить", self.default_name("txt"), "Текст (*.txt)")
        if not fn:
            return
        lines = []
        for f in self.folders:
            pub = [r for r in f["rows"] if r["link"]]
            priv = [r for r in f["rows"] if not r["link"]]
            lines += [f"Папка «{f['title']}» — {len(f['rows'])} чатов (https://t.me/addlist/{f['slug']})", ""]
            lines += [r["link"] for r in pub]
            lines += ["", "С названиями:"] + [f"{r['link']}  —  {r['title']} ({r['kind']})" for r in pub]
            if priv:
                lines += ["", f"Без открытой ссылки (приватные), {len(priv)}:"] + [f"{r['title']} ({r['kind']})" for r in priv]
            lines += ["", ""]
        Path(fn).write_text("\n".join(lines).strip() + "\n", encoding="utf-8-sig")
        self.saved(fn)

    def save_csv(self):
        fn, _ = QFileDialog.getSaveFileName(self, "Сохранить", self.default_name("csv"), "Таблица CSV (*.csv)")
        if not fn:
            return
        with open(fn, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh, delimiter=";")      # «;» — так русский Excel сразу раскладывает по столбцам
            w.writerow(["Папка", "Название", "Тип", "Ссылка"])
            for r in self.rows:
                w.writerow([r["folder"], r["title"], r["kind"], r["link"]])
        self.saved(fn)

    def saved(self, fn):
        self.status.setText(f"💾 Сохранено: {fn}")
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(fn).parent)))


def main():
    app = QApplication(sys.argv)
    app.setStyleSheet(CSS)
    app.setFont(QFont("Segoe UI", 10))
    app.setWindowIcon(QIcon(res("icon.ico")))
    w = Main()
    w.show()
    code = app.exec()
    asyncio.run_coroutine_threadsafe(TG.reset(), loop).result(5) if TG.client else None
    sys.exit(code)


if __name__ == "__main__":
    main()
