#!/usr/bin/env python3
"""
Minecraft ModSync - Oyuncu Masaüstü Uygulaması
----------------------------------------------
Harici kütüphane gerektirmez (Python 3 standart kütüphanesi + tkinter).
Sunucudaki mod listesini SHA-256 ile karşılaştırır; eksik/güncel olmayan
modları indirir, kaldırılan modları güvenle yedekleyerek temizler.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
import gzip
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Dict, List, Optional
import tkinter as tk
from tkinter import filedialog, messagebox

# ============================================================================
# YÖNETİCİ HIZLI AYARI (.exe almadan önce burayı kendi sunucu IP'niz yapın!)
# ============================================================================
DEFAULT_SERVER_URL = "http://mcgraw-jc.tun.ply.gg"
DEFAULT_API_KEY = ""
APP_TITLE = "Minecraft ModSync"
APP_VERSION = "1.1.0"
PARALLEL_DOWNLOADS = 6


def get_default_mods_dir() -> Path:
    system = platform.system()
    if system == "Windows":
        appdata = os.environ.get("APPDATA")
        if appdata:
            return Path(appdata) / ".minecraft" / "mods"
        return Path.home() / "AppData" / "Roaming" / ".minecraft" / "mods"
    if system == "Darwin":
        return Path.home() / "Library" / "Application Support" / "minecraft" / "mods"
    return Path.home() / ".minecraft" / "mods"


def get_app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def get_user_config_path() -> Path:
    """Kullanıcı ayarlarını kalıcı olarak saklar."""
    local_cfg = get_app_dir() / "client_config.json"
    # Eğer uygulama klasörü yazılabilirse doğrudan oradaki config'i kullan
    try:
        if local_cfg.exists():
            return local_cfg
        test_file = get_app_dir() / ".write_test"
        test_file.write_text("ok", encoding="utf-8")
        test_file.unlink(missing_ok=True)
        return local_cfg
    except OSError:
        pass

    if platform.system() == "Windows":
        base = Path(os.environ.get("APPDATA", Path.home())) / "MinecraftModSync"
    else:
        base = Path.home() / ".config" / "minecraft-modsync"
    base.mkdir(parents=True, exist_ok=True)
    return base / "client_config.json"


def load_client_config() -> dict:
    cfg = {
        "server_url": DEFAULT_SERVER_URL,
        "api_key": DEFAULT_API_KEY,
        "mods_dir": str(get_default_mods_dir()),
        "remove_extra": True,
        "backup_removed": True,
        "auto_sync": True,
    }
    cfg_path = get_user_config_path()
    if cfg_path.exists():
        try:
            with cfg_path.open("r", encoding="utf-8") as f:
                saved = json.load(f)
            if saved.get("server_url"):
                cfg["server_url"] = saved["server_url"]
            if "api_key" in saved:
                cfg["api_key"] = saved["api_key"]
            if saved.get("mods_dir"):
                cfg["mods_dir"] = saved["mods_dir"]
            if "remove_extra" in saved:
                cfg["remove_extra"] = bool(saved["remove_extra"])
            if "backup_removed" in saved:
                cfg["backup_removed"] = bool(saved["backup_removed"])
            if "auto_sync" in saved:
                cfg["auto_sync"] = bool(saved["auto_sync"])
        except Exception:
            pass
    return cfg


def save_client_config(cfg: dict) -> None:
    cfg_path = get_user_config_path()
    try:
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        with cfg_path.open("w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
    except OSError:
        pass


def normalize_server_url(raw_url: str) -> str:
    url = raw_url.strip()
    if not url:
        raise ValueError("Sunucu adresi boş olamaz.")
    if not url.startswith(("http://", "https://")):
        url = "http://" + url
    return url.rstrip("/")


def format_bytes(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{size} B"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


@dataclass
class SyncPlan:
    server_name: str
    mc_version: str
    loader: str
    to_download: List[dict] = field(default_factory=list)
    to_update: List[dict] = field(default_factory=list)
    to_remove: List[str] = field(default_factory=list)
    up_to_date: List[str] = field(default_factory=list)

    @property
    def total_download_bytes(self) -> int:
        return sum(int(m.get("size", 0)) for m in (self.to_download + self.to_update))

    @property
    def is_synced(self) -> bool:
        return not (self.to_download or self.to_update or self.to_remove)


class SyncEngine:
    """Sunucuyla iletişim ve dosya eşitleme motoru."""

    @staticmethod
    def _build_request(
        url: str, api_key: str = "", accept_gzip: bool = False
    ) -> urllib.request.Request:
        headers = {"User-Agent": f"MinecraftModSync/{APP_VERSION}"}
        if accept_gzip:
            headers["Accept-Encoding"] = "gzip"
        if api_key:
            headers["X-API-Key"] = api_key
        return urllib.request.Request(url, headers=headers)

    @classmethod
    def fetch_manifest(
        cls, server_url: str, api_key: str = "", timeout: int = 15
    ) -> dict:
        base = normalize_server_url(server_url)
        req = cls._build_request(f"{base}/api/manifest", api_key, accept_gzip=True)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw_bytes = resp.read()
                if resp.headers.get("Content-Encoding", "").lower() == "gzip":
                    raw_bytes = gzip.decompress(raw_bytes)
                return json.loads(raw_bytes.decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise RuntimeError(
                    "Yetkilendirme hatası (401): API anahtarı hatalı veya eksik."
                ) from e
            raise RuntimeError(f"Sunucu HTTP hatası: {e.code} {e.reason}") from e
        except urllib.error.URLError as e:
            raise RuntimeError(
                f"Sunucuya bağlanılamadı ({base}). Sunucu açık mı ve port erişilebilir mi?\nDetay: {e.reason}"
            ) from e
        except json.JSONDecodeError as e:
            raise RuntimeError("Sunucudan geçersiz manifest verisi geldi.") from e

    @classmethod
    def compute_plan(
        cls,
        manifest: dict,
        mods_dir: Path,
        remove_extra: bool = True,
        on_log: Optional[Callable[[str, str], None]] = None,
    ) -> SyncPlan:
        plan = SyncPlan(
            server_name=manifest.get("server_name", "Minecraft Sunucusu"),
            mc_version=manifest.get("mc_version", ""),
            loader=manifest.get("loader", ""),
        )

        local_files: Dict[str, Path] = {}
        if mods_dir.exists():
            for entry in mods_dir.iterdir():
                if entry.is_file() and entry.suffix.lower() == ".jar":
                    local_files[entry.name] = entry

        remote_mods = manifest.get("mods", [])
        remote_names = set()
        need_hash: List[tuple] = []

        for mod in remote_mods:
            filename = mod["filename"]
            remote_names.add(filename)
            local_path = local_files.get(filename)

            if local_path is None:
                plan.to_download.append(mod)
            else:
                try:
                    local_size = local_path.stat().st_size
                    if local_size != int(mod.get("size", -1)):
                        plan.to_update.append(mod)
                    else:
                        need_hash.append((mod, local_path))
                except OSError:
                    plan.to_update.append(mod)

        # Paralel SHA-256 doğrulama (yüzlerce modda saniyeler kazandırır)
        if need_hash:
            def _check_one(item):
                mod_item, path_item = item
                try:
                    return mod_item, sha256_file(path_item).lower() == mod_item["sha256"].lower()
                except OSError:
                    return mod_item, False

            with ThreadPoolExecutor(max_workers=min(8, len(need_hash))) as pool:
                for mod_item, matches in pool.map(_check_one, need_hash):
                    if matches:
                        plan.up_to_date.append(mod_item["filename"])
                    else:
                        plan.to_update.append(mod_item)

        if remove_extra:
            for local_name in sorted(local_files.keys(), key=str.lower):
                if local_name not in remote_names:
                    plan.to_remove.append(local_name)

        if on_log:
            on_log(
                f"Analiz tamamlandı: {len(plan.to_download)} yeni, "
                f"{len(plan.to_update)} güncelleme, {len(plan.to_remove)} silinecek, "
                f"{len(plan.up_to_date)} güncel.",
                "info",
            )
        return plan

    @classmethod
    def execute_plan(
        cls,
        server_url: str,
        mods_dir: Path,
        plan: SyncPlan,
        api_key: str = "",
        backup_removed: bool = True,
        on_progress: Optional[Callable[[float, str], None]] = None,
        on_log: Optional[Callable[[str, str], None]] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> dict:
        base = normalize_server_url(server_url)
        mods_dir.mkdir(parents=True, exist_ok=True)

        downloads = plan.to_download + plan.to_update
        update_names = {m["filename"] for m in plan.to_update}
        total_bytes = max(plan.total_download_bytes, 1)
        total_files = len(downloads)

        progress_lock = threading.Lock()
        state = {
            "downloaded_bytes": 0,
            "done_downloads": 0,
            "last_ui_ts": 0.0,
            "t_start": time.monotonic(),
        }
        done_removed = 0

        def _download_one(mod: dict) -> str:
            if cancel_event and cancel_event.is_set():
                raise RuntimeError("İşlem kullanıcı tarafından iptal edildi.")

            filename = mod["filename"]
            expected_hash = mod["sha256"].lower()
            mod_url = mod["url"]
            full_url = (
                mod_url
                if mod_url.startswith(("http://", "https://"))
                else f"{base}{mod_url}"
            )

            dest_path = mods_dir / filename
            tmp_path = mods_dir / f".{filename}.sync.tmp"

            if on_log:
                tag = "Güncelleniyor" if filename in update_names else "İndiriliyor"
                on_log(
                    f"{tag}: {filename} ({format_bytes(int(mod.get('size', 0)))})",
                    "info",
                )

            req = cls._build_request(full_url, api_key)
            hasher = hashlib.sha256()

            try:
                with urllib.request.urlopen(req, timeout=60) as resp, tmp_path.open("wb") as out:
                    while True:
                        if cancel_event and cancel_event.is_set():
                            raise RuntimeError("İşlem kullanıcı tarafından iptal edildi.")
                        chunk = resp.read(256 * 1024)
                        if not chunk:
                            break
                        out.write(chunk)
                        hasher.update(chunk)

                        with progress_lock:
                            state["downloaded_bytes"] += len(chunk)
                            now = time.monotonic()
                            if on_progress and (now - state["last_ui_ts"] >= 0.08):
                                state["last_ui_ts"] = now
                                elapsed = max(now - state["t_start"], 0.05)
                                speed = state["downloaded_bytes"] / elapsed
                                ratio = min(state["downloaded_bytes"] / total_bytes, 1.0)
                                on_progress(
                                    ratio,
                                    f"Paralel indiriliyor ({state['done_downloads']}/{total_files}) • "
                                    f"{format_bytes(state['downloaded_bytes'])} / {format_bytes(total_bytes)} • "
                                    f"{format_bytes(int(speed))}/sn",
                                )

                actual_hash = hasher.hexdigest().lower()
                if actual_hash != expected_hash:
                    tmp_path.unlink(missing_ok=True)
                    raise RuntimeError(
                        f"Bütünlük doğrulaması başarısız (SHA-256 uyuşmuyor): {filename}"
                    )

                os.replace(tmp_path, dest_path)
                with progress_lock:
                    state["done_downloads"] += 1
                    done_count = state["done_downloads"]
                    elapsed = max(time.monotonic() - state["t_start"], 0.05)
                    speed = state["downloaded_bytes"] / elapsed
                    ratio = min(state["downloaded_bytes"] / total_bytes, 1.0)
                if on_progress:
                    on_progress(
                        ratio,
                        f"Paralel indiriliyor ({done_count}/{total_files}) • "
                        f"{format_bytes(state['downloaded_bytes'])} / {format_bytes(total_bytes)} • "
                        f"{format_bytes(int(speed))}/sn",
                    )
                if on_log:
                    on_log(f"Tamamlandı ({done_count}/{total_files}): {filename}", "ok")
                return filename
            except Exception:
                tmp_path.unlink(missing_ok=True)
                raise

        # 1) Yeni ve güncellenecek modları paralel indir (6 eşzamanlı akış)
        if downloads:
            workers = min(PARALLEL_DOWNLOADS, len(downloads))
            if on_log and workers > 1:
                on_log(f"{workers} paralel bağlantı ile hızlı indirme başlatılıyor...", "info")
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [pool.submit(_download_one, mod) for mod in downloads]
                for fut in as_completed(futures):
                    fut.result()

        done_downloads = state["done_downloads"]

        # 2) Sunucuda olmayan modları temizle / yedekle
        if plan.to_remove:
            backup_dir = mods_dir.parent / "mods_yedek"
            if backup_removed:
                backup_dir.mkdir(parents=True, exist_ok=True)

            for name in plan.to_remove:
                if cancel_event and cancel_event.is_set():
                    raise RuntimeError("İşlem kullanıcı tarafından iptal edildi.")
                src = mods_dir / name
                if not src.exists():
                    continue
                if backup_removed:
                    target = backup_dir / name
                    if target.exists():
                        stamp = time.strftime("%Y%m%d_%H%M%S")
                        target = backup_dir / f"{src.stem}_{stamp}{src.suffix}"
                    shutil.move(str(src), str(target))
                    if on_log:
                        on_log(f"Yedeklendi ve kaldırıldı: {name} -> mods_yedek/", "warn")
                else:
                    src.unlink(missing_ok=True)
                    if on_log:
                        on_log(f"Silindi: {name}", "warn")
                done_removed += 1

        if on_progress:
            on_progress(1.0, "Tüm modlar sunucuyla eşitlendi!")

        return {
            "downloaded": done_downloads,
            "removed": done_removed,
            "up_to_date": len(plan.up_to_date),
        }


# ============================================================================
# MODERN KOYU TEMALI TKINTER ARAYÜZÜ
# ============================================================================

COLORS = {
    "bg": "#0f172a",
    "card": "#1e293b",
    "card_alt": "#162033",
    "border": "#334155",
    "text": "#f8fafc",
    "muted": "#94a3b8",
    "input_bg": "#0b1220",
    "primary": "#22c55e",
    "primary_hover": "#16a34a",
    "secondary": "#334155",
    "secondary_hover": "#475569",
    "danger": "#ef4444",
    "danger_hover": "#dc2626",
    "accent": "#38bdf8",
    "warn": "#f59e0b",
}


class ModSyncApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title(f"{APP_TITLE} v{APP_VERSION}")
        self.root.geometry("760x660")
        self.root.minsize(680, 580)
        self.root.configure(bg=COLORS["bg"])

        self.cfg = load_client_config()
        self.busy = False
        self.cancel_event = threading.Event()
        self.last_plan: Optional[SyncPlan] = None

        self.server_url_var = tk.StringVar(value=self.cfg["server_url"])
        self.api_key_var = tk.StringVar(value=self.cfg["api_key"])
        self.mods_dir_var = tk.StringVar(value=self.cfg["mods_dir"])
        self.remove_extra_var = tk.BooleanVar(value=self.cfg["remove_extra"])
        self.backup_removed_var = tk.BooleanVar(value=self.cfg["backup_removed"])
        self.auto_sync_var = tk.BooleanVar(value=self.cfg.get("auto_sync", True))

        self.server_badge_var = tk.StringVar(value="Bağlantı bekleniyor")
        self.status_text_var = tk.StringVar(value="Hazır. Modları eşitlemek için aşağıdaki butona tıklayın.")

        self.stat_vars = {
            "download": tk.StringVar(value="-"),
            "update": tk.StringVar(value="-"),
            "remove": tk.StringVar(value="-"),
            "ok": tk.StringVar(value="-"),
        }

        self._build_ui()
        if self.auto_sync_var.get() and "--no-auto" not in sys.argv:
            self._log("Otomatik eşitleme başlatılıyor...", "info")
            self.root.after(350, self._start_sync)
        else:
            self._log("ModSync hazır. Sunucu adresini doğrulayıp 'Modları Eşitle' butonuna basabilirsiniz.", "info")

    def _build_ui(self) -> None:
        container = tk.Frame(self.root, bg=COLORS["bg"], padx=20, pady=16)
        container.pack(fill="both", expand=True)

        # --- Üst Başlık ---
        header = tk.Frame(container, bg=COLORS["bg"])
        header.pack(fill="x", pady=(0, 14))

        title_box = tk.Frame(header, bg=COLORS["bg"])
        title_box.pack(side="left")
        tk.Label(
            title_box,
            text="MINECRAFT MODSYNC",
            font=("Segoe UI", 16, "bold"),
            fg=COLORS["primary"],
            bg=COLORS["bg"],
        ).pack(anchor="w")
        tk.Label(
            title_box,
            text="Sunucu modlarını tek tıkla otomatik indir ve eşitle",
            font=("Segoe UI", 9),
            fg=COLORS["muted"],
            bg=COLORS["bg"],
        ).pack(anchor="w")

        self.badge_label = tk.Label(
            header,
            textvariable=self.server_badge_var,
            font=("Segoe UI", 9, "bold"),
            fg=COLORS["accent"],
            bg=COLORS["card"],
            padx=12,
            pady=6,
            highlightthickness=1,
            highlightbackground=COLORS["border"],
        )
        self.badge_label.pack(side="right", anchor="center")

        # --- Ayarlar Kartı ---
        settings_card = tk.Frame(
            container,
            bg=COLORS["card"],
            padx=16,
            pady=14,
            highlightthickness=1,
            highlightbackground=COLORS["border"],
        )
        settings_card.pack(fill="x", pady=(0, 12))

        # Satır 1: Sunucu Adresi + İsteğe bağlı API Anahtarı
        row1 = tk.Frame(settings_card, bg=COLORS["card"])
        row1.pack(fill="x", pady=(0, 10))

        url_col = tk.Frame(row1, bg=COLORS["card"])
        url_col.pack(side="left", fill="x", expand=True, padx=(0, 10))
        tk.Label(
            url_col,
            text="Sunucu Adresi (IP:Port veya Alan Adı)",
            font=("Segoe UI", 9, "bold"),
            fg=COLORS["muted"],
            bg=COLORS["card"],
        ).pack(anchor="w", pady=(0, 4))
        self.url_entry = self._create_entry(url_col, self.server_url_var)
        self.url_entry.pack(fill="x", ipady=5)

        key_col = tk.Frame(row1, bg=COLORS["card"], width=180)
        key_col.pack(side="right")
        key_col.pack_propagate(False)
        tk.Label(
            key_col,
            text="API Anahtarı (İsteğe Bağlı)",
            font=("Segoe UI", 9, "bold"),
            fg=COLORS["muted"],
            bg=COLORS["card"],
        ).pack(anchor="w", pady=(0, 4))
        self.key_entry = self._create_entry(key_col, self.api_key_var, show="*")
        self.key_entry.pack(fill="x", ipady=5)

        # Satır 2: Mods Klasörü
        tk.Label(
            settings_card,
            text="Minecraft Mods Klasörü",
            font=("Segoe UI", 9, "bold"),
            fg=COLORS["muted"],
            bg=COLORS["card"],
        ).pack(anchor="w", pady=(0, 4))

        row2 = tk.Frame(settings_card, bg=COLORS["card"])
        row2.pack(fill="x", pady=(0, 10))

        self.mods_entry = self._create_entry(row2, self.mods_dir_var)
        self.mods_entry.pack(side="left", fill="x", expand=True, ipady=5, padx=(0, 8))

        self.browse_btn = self._create_button(
            row2, "Gözat", self._choose_mods_dir, COLORS["secondary"], COLORS["secondary_hover"]
        )
        self.browse_btn.pack(side="left", padx=(0, 6))

        self.open_dir_btn = self._create_button(
            row2, "Klasörü Aç", self._open_mods_dir, COLORS["secondary"], COLORS["secondary_hover"]
        )
        self.open_dir_btn.pack(side="left")

        # Satır 3: Seçenekler
        row3 = tk.Frame(settings_card, bg=COLORS["card"])
        row3.pack(fill="x")

        self.remove_chk = tk.Checkbutton(
            row3,
            text="Sunucuda olmayan eski modları temizle (Önerilen)",
            variable=self.remove_extra_var,
            bg=COLORS["card"],
            fg=COLORS["text"],
            selectcolor=COLORS["input_bg"],
            activebackground=COLORS["card"],
            activeforeground=COLORS["text"],
            font=("Segoe UI", 9),
            cursor="hand2",
        )
        self.remove_chk.pack(side="left", padx=(0, 18))

        self.backup_chk = tk.Checkbutton(
            row3,
            text="Silinen modları mods_yedek klasörüne yedekle",
            variable=self.backup_removed_var,
            bg=COLORS["card"],
            fg=COLORS["text"],
            selectcolor=COLORS["input_bg"],
            activebackground=COLORS["card"],
            activeforeground=COLORS["text"],
            font=("Segoe UI", 9),
            cursor="hand2",
        )
        self.backup_chk.pack(side="left", padx=(0, 14))

        self.auto_chk = tk.Checkbutton(
            row3,
            text="Açılışta otomatik eşitle",
            variable=self.auto_sync_var,
            command=self._persist_settings,
            bg=COLORS["card"],
            fg=COLORS["text"],
            selectcolor=COLORS["input_bg"],
            activebackground=COLORS["card"],
            activeforeground=COLORS["text"],
            font=("Segoe UI", 9),
            cursor="hand2",
        )
        self.auto_chk.pack(side="left")

        # --- İstatistik Kutuları ---
        stats_row = tk.Frame(container, bg=COLORS["bg"])
        stats_row.pack(fill="x", pady=(0, 12))

        stat_defs = [
            ("download", "İndirilecek", COLORS["accent"]),
            ("update", "Güncellenecek", COLORS["warn"]),
            ("remove", "Temizlenecek", COLORS["danger"]),
            ("ok", "Güncel Mod", COLORS["primary"]),
        ]
        for idx, (key, label, color) in enumerate(stat_defs):
            box = tk.Frame(
                stats_row,
                bg=COLORS["card"],
                padx=12,
                pady=10,
                highlightthickness=1,
                highlightbackground=COLORS["border"],
            )
            box.pack(
                side="left",
                fill="x",
                expand=True,
                padx=(0 if idx == 0 else 6, 0 if idx == len(stat_defs) - 1 else 6),
            )
            tk.Label(
                box,
                textvariable=self.stat_vars[key],
                font=("Segoe UI", 16, "bold"),
                fg=color,
                bg=COLORS["card"],
            ).pack(anchor="w")
            tk.Label(
                box,
                text=label,
                font=("Segoe UI", 8),
                fg=COLORS["muted"],
                bg=COLORS["card"],
            ).pack(anchor="w")

        # --- Aksiyon Butonları ---
        actions = tk.Frame(container, bg=COLORS["bg"])
        actions.pack(fill="x", pady=(0, 12))

        self.sync_btn = self._create_button(
            actions,
            "Modları Eşitle",
            self._start_sync,
            COLORS["primary"],
            COLORS["primary_hover"],
            font=("Segoe UI", 11, "bold"),
            padx=22,
            pady=9,
        )
        self.sync_btn.pack(side="left", padx=(0, 10))

        self.check_btn = self._create_button(
            actions,
            "Sadece Kontrol Et",
            self._start_check,
            COLORS["secondary"],
            COLORS["secondary_hover"],
            font=("Segoe UI", 10, "bold"),
            padx=16,
            pady=9,
        )
        self.check_btn.pack(side="left", padx=(0, 10))

        self.cancel_btn = self._create_button(
            actions,
            "İptal",
            self._cancel_operation,
            COLORS["danger"],
            COLORS["danger_hover"],
            font=("Segoe UI", 10, "bold"),
            padx=16,
            pady=9,
        )
        self.cancel_btn.pack(side="right")
        self.cancel_btn.configure(state="disabled")

        # --- İlerleme Çubuğu ---
        prog_card = tk.Frame(
            container,
            bg=COLORS["card"],
            padx=14,
            pady=12,
            highlightthickness=1,
            highlightbackground=COLORS["border"],
        )
        prog_card.pack(fill="x", pady=(0, 12))

        tk.Label(
            prog_card,
            textvariable=self.status_text_var,
            font=("Segoe UI", 9),
            fg=COLORS["text"],
            bg=COLORS["card"],
            anchor="w",
        ).pack(fill="x", pady=(0, 8))

        self.progress_canvas = tk.Canvas(
            prog_card,
            height=12,
            bg=COLORS["input_bg"],
            highlightthickness=0,
        )
        self.progress_canvas.pack(fill="x")
        self.progress_bar = self.progress_canvas.create_rectangle(
            0, 0, 0, 12, fill=COLORS["primary"], width=0
        )
        self._progress_ratio = 0.0
        self.progress_canvas.bind("<Configure>", lambda _e: self._redraw_progress())

        # --- İşlem Günlüğü ---
        log_card = tk.Frame(
            container,
            bg=COLORS["card"],
            padx=12,
            pady=10,
            highlightthickness=1,
            highlightbackground=COLORS["border"],
        )
        log_card.pack(fill="both", expand=True)

        tk.Label(
            log_card,
            text="İşlem Günlüğü",
            font=("Segoe UI", 9, "bold"),
            fg=COLORS["muted"],
            bg=COLORS["card"],
        ).pack(anchor="w", pady=(0, 6))

        log_frame = tk.Frame(log_card, bg=COLORS["input_bg"])
        log_frame.pack(fill="both", expand=True)

        scrollbar = tk.Scrollbar(log_frame)
        scrollbar.pack(side="right", fill="y")

        self.log_text = tk.Text(
            log_frame,
            height=8,
            bg=COLORS["input_bg"],
            fg=COLORS["text"],
            insertbackground=COLORS["text"],
            relief="flat",
            font=("Consolas", 9),
            yscrollcommand=scrollbar.set,
            state="disabled",
            wrap="word",
            padx=8,
            pady=6,
        )
        self.log_text.pack(side="left", fill="both", expand=True)
        scrollbar.config(command=self.log_text.yview)

        self.log_text.tag_configure("info", foreground="#cbd5e1")
        self.log_text.tag_configure("ok", foreground="#4ade80")
        self.log_text.tag_configure("warn", foreground="#fbbf24")
        self.log_text.tag_configure("err", foreground="#f87171")

    def _create_entry(
        self, parent: tk.Widget, var: tk.StringVar, show: str = ""
    ) -> tk.Entry:
        return tk.Entry(
            parent,
            textvariable=var,
            show=show,
            bg=COLORS["input_bg"],
            fg=COLORS["text"],
            insertbackground=COLORS["text"],
            relief="flat",
            font=("Segoe UI", 10),
            highlightthickness=1,
            highlightbackground=COLORS["border"],
            highlightcolor=COLORS["accent"],
        )

    def _create_button(
        self,
        parent: tk.Widget,
        text: str,
        command: Callable[[], None],
        bg: str,
        hover_bg: str,
        font=("Segoe UI", 9, "bold"),
        padx: int = 12,
        pady: int = 6,
    ) -> tk.Button:
        btn = tk.Button(
            parent,
            text=text,
            command=command,
            bg=bg,
            fg=COLORS["text"],
            activebackground=hover_bg,
            activeforeground=COLORS["text"],
            disabledforeground="#64748b",
            relief="flat",
            font=font,
            padx=padx,
            pady=pady,
            cursor="hand2",
            bd=0,
        )
        btn.bind("<Enter>", lambda _e: btn.configure(bg=hover_bg) if btn["state"] == "normal" else None)
        btn.bind("<Leave>", lambda _e: btn.configure(bg=bg))
        return btn

    def _redraw_progress(self) -> None:
        width = self.progress_canvas.winfo_width()
        fill_w = int(width * max(0.0, min(1.0, self._progress_ratio)))
        self.progress_canvas.coords(self.progress_bar, 0, 0, fill_w, 12)

    def _set_progress(self, ratio: float, status: str) -> None:
        self._progress_ratio = ratio
        self.status_text_var.set(status)
        self._redraw_progress()

    def _log(self, message: str, tag: str = "info") -> None:
        stamp = time.strftime("%H:%M:%S")
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"[{stamp}] {message}\n", tag)
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _ui(self, fn: Callable, *args) -> None:
        self.root.after(0, lambda: fn(*args))

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        state = "disabled" if busy else "normal"
        for w in (
            self.sync_btn,
            self.check_btn,
            self.url_entry,
            self.key_entry,
            self.mods_entry,
            self.browse_btn,
            self.remove_chk,
            self.backup_chk,
            self.auto_chk,
        ):
            w.configure(state=state)
        self.cancel_btn.configure(state="normal" if busy else "disabled")

    def _persist_settings(self) -> None:
        save_client_config(
            {
                "server_url": self.server_url_var.get().strip(),
                "api_key": self.api_key_var.get().strip(),
                "mods_dir": self.mods_dir_var.get().strip(),
                "remove_extra": self.remove_extra_var.get(),
                "backup_removed": self.backup_removed_var.get(),
                "auto_sync": self.auto_sync_var.get(),
            }
        )

    def _choose_mods_dir(self) -> None:
        chosen = filedialog.askdirectory(
            title="Minecraft mods klasörünü seçin",
            initialdir=self.mods_dir_var.get() or str(get_default_mods_dir()),
        )
        if chosen:
            self.mods_dir_var.set(chosen)
            self._persist_settings()

    def _open_mods_dir(self) -> None:
        target = Path(self.mods_dir_var.get().strip() or str(get_default_mods_dir()))
        target.mkdir(parents=True, exist_ok=True)
        try:
            if platform.system() == "Windows":
                os.startfile(str(target))
            elif platform.system() == "Darwin":
                subprocess.Popen(["open", str(target)])
            else:
                subprocess.Popen(["xdg-open", str(target)])
        except Exception as e:
            messagebox.showerror("Hata", f"Klasör açılamadı: {e}")

    def _update_stats(self, plan: SyncPlan) -> None:
        self.stat_vars["download"].set(str(len(plan.to_download)))
        self.stat_vars["update"].set(str(len(plan.to_update)))
        self.stat_vars["remove"].set(str(len(plan.to_remove)))
        self.stat_vars["ok"].set(str(len(plan.up_to_date)))
        info_parts = [plan.server_name]
        if plan.mc_version:
            info_parts.append(f"MC {plan.mc_version}")
        self.server_badge_var.set(" • ".join(info_parts))

    def _cancel_operation(self) -> None:
        if self.busy:
            self.cancel_event.set()
            self._log("İptal isteği gönderildi...", "warn")

    def _start_check(self) -> None:
        if self.busy:
            return
        self._persist_settings()
        self.cancel_event.clear()
        self._set_busy(True)
        threading.Thread(target=self._worker, args=(False,), daemon=True).start()

    def _start_sync(self) -> None:
        if self.busy:
            return
        self._persist_settings()
        self.cancel_event.clear()
        self._set_busy(True)
        threading.Thread(target=self._worker, args=(True,), daemon=True).start()

    def _worker(self, apply_changes: bool) -> None:
        server_url = self.server_url_var.get().strip()
        api_key = self.api_key_var.get().strip()
        mods_dir = Path(self.mods_dir_var.get().strip() or str(get_default_mods_dir()))
        remove_extra = self.remove_extra_var.get()
        backup_removed = self.backup_removed_var.get()

        try:
            self._ui(self._set_progress, 0.05, "Sunucudan mod listesi alınıyor...")
            self._ui(self._log, f"Sunucuya bağlanılıyor: {server_url}", "info")

            manifest = SyncEngine.fetch_manifest(server_url, api_key=api_key)
            self._ui(
                self._log,
                f"Bağlandı: {manifest.get('server_name')} ({manifest.get('mod_count', 0)} mod, {format_bytes(int(manifest.get('total_size', 0)))})",
                "ok",
            )

            self._ui(self._set_progress, 0.15, "Yerel modlar taranıyor ve karşılaştırılıyor...")
            plan = SyncEngine.compute_plan(
                manifest,
                mods_dir,
                remove_extra=remove_extra,
                on_log=lambda m, t: self._ui(self._log, m, t),
            )
            self.last_plan = plan
            self._ui(self._update_stats, plan)

            if plan.is_synced:
                self._ui(self._set_progress, 1.0, "Harika! Tüm modlarınız zaten güncel.")
                self._ui(self._log, "Tüm modlar sunucuyla birebir eşleşiyor.", "ok")
                return

            if not apply_changes:
                need_bytes = format_bytes(plan.total_download_bytes)
                self._ui(
                    self._set_progress,
                    0.0,
                    f"Eşitleme gerekiyor ({need_bytes} indirilecek). 'Modları Eşitle' butonuna tıklayın.",
                )
                return

            result = SyncEngine.execute_plan(
                server_url=server_url,
                mods_dir=mods_dir,
                plan=plan,
                api_key=api_key,
                backup_removed=backup_removed,
                on_progress=lambda r, s: self._ui(self._set_progress, r, s),
                on_log=lambda m, t: self._ui(self._log, m, t),
                cancel_event=self.cancel_event,
            )

            # Eşitleme sonrası sayıları güncelle
            final_plan = SyncPlan(
                server_name=plan.server_name,
                mc_version=plan.mc_version,
                loader=plan.loader,
                up_to_date=[m["filename"] for m in manifest.get("mods", [])],
            )
            self._ui(self._update_stats, final_plan)
            self._ui(
                self._log,
                f"Eşitleme bitti! {result['downloaded']} mod indirildi/güncellendi, "
                f"{result['removed']} mod temizlendi. Oyuna girebilirsiniz!",
                "ok",
            )
        except Exception as exc:
            self._ui(self._set_progress, 0.0, f"Hata: {exc}")
            self._ui(self._log, f"HATA: {exc}", "err")
        finally:
            self._ui(self._set_busy, False)


def main() -> None:
    root = tk.Tk()
    try:
        # Windows'ta yüksek DPI ekranlarda net görünüm
        if platform.system() == "Windows":
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    ModSyncApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
