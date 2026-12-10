#!/usr/bin/env python3
"""
Minecraft Otomatik Mod Dağıtım Sunucusu
---------------------------------------
Harici paket gerektirmez (yalnızca Python 3 standart kütüphanesi).
Minecraft sunucusunun `mods` klasörünü tarar, SHA-256 doğrulaması ile
JSON manifest üretir ve oyunculara HTTP üzerinden güvenli şekilde dağıtır.
"""

from __future__ import annotations

import fnmatch
import gzip
import hashlib
import html
import json
import os
import socket
import sys
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.parse import quote, unquote, urlparse

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "server_config.json"

DEFAULT_CONFIG = {
    "host": "0.0.0.0",
    "port": 8085,
    "server_name": "Minecraft Sunucusu",
    "mc_version": "1.20.1",
    "loader": "Forge / Fabric",
    "mods_dir": "./mods",
    "client_only_dir": "./client_mods",
    "api_key": "",
    "exclude_patterns": [
        "*-server.jar",
        "Chunky-*.jar",
    ],
}


def load_config(config_path: Path = CONFIG_PATH) -> dict:
    config = dict(DEFAULT_CONFIG)
    if config_path.exists():
        with config_path.open("r", encoding="utf-8") as f:
            user_cfg = json.load(f)
            config.update(user_cfg)
    else:
        with config_path.open("w", encoding="utf-8") as f:
            json.dump(config, f, indent=2, ensure_ascii=False)
    return config


def resolve_dir(raw_path: str, base_dir: Path) -> Path:
    p = Path(raw_path)
    if not p.is_absolute():
        p = (base_dir / p).resolve()
    return p


class ModCatalog:
    """Mod klasörlerini tarar ve SHA-256 özetlerini önbellekte tutar."""

    def __init__(self, config: dict, base_dir: Path = BASE_DIR):
        self.config = config
        self.base_dir = base_dir
        self.mods_dir = resolve_dir(config.get("mods_dir", "./mods"), base_dir)
        client_only_raw = config.get("client_only_dir", "")
        self.client_only_dir: Optional[Path] = (
            resolve_dir(client_only_raw, base_dir) if client_only_raw else None
        )
        self.exclude_patterns: List[str] = list(config.get("exclude_patterns", []))
        self._lock = threading.Lock()
        # key: str(path) -> (mtime_ns, size, sha256)
        self._hash_cache: Dict[str, Tuple[int, int, str]] = {}

        self.mods_dir.mkdir(parents=True, exist_ok=True)
        if self.client_only_dir:
            self.client_only_dir.mkdir(parents=True, exist_ok=True)

    def _is_excluded(self, filename: str) -> bool:
        for pattern in self.exclude_patterns:
            if fnmatch.fnmatch(filename.lower(), pattern.lower()):
                return True
        return False

    def _sha256_file(self, path: Path) -> Tuple[int, str]:
        stat = path.stat()
        key = str(path)
        with self._lock:
            cached = self._hash_cache.get(key)
            if cached and cached[0] == stat.st_mtime_ns and cached[1] == stat.st_size:
                return stat.st_size, cached[2]

        h = hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        digest = h.hexdigest()

        with self._lock:
            self._hash_cache[key] = (stat.st_mtime_ns, stat.st_size, digest)
        return stat.st_size, digest

    def _scan_files(self) -> Dict[str, Path]:
        """Aktif tüm dağıtılacak mod dosyalarını (filename -> Path) döndürür."""
        files: Dict[str, Path] = {}

        # 1) Sunucunun mods klasörü
        if self.mods_dir.exists():
            for entry in sorted(self.mods_dir.iterdir(), key=lambda p: p.name.lower()):
                if entry.is_file() and entry.suffix.lower() == ".jar":
                    if not self._is_excluded(entry.name):
                        files[entry.name] = entry

        # 2) İsteğe bağlı yalnızca istemci (client-only) modları (Sodium, Iris, OptiFine vb.)
        if self.client_only_dir and self.client_only_dir.exists():
            for entry in sorted(
                self.client_only_dir.iterdir(), key=lambda p: p.name.lower()
            ):
                if entry.is_file() and entry.suffix.lower() == ".jar":
                    if not self._is_excluded(entry.name):
                        files[entry.name] = entry

        return files

    def get_manifest(self) -> dict:
        files = self._scan_files()
        mods = []
        total_size = 0

        for filename in sorted(files.keys(), key=str.lower):
            path = files[filename]
            try:
                size, sha256 = self._sha256_file(path)
            except OSError:
                continue
            total_size += size
            mods.append(
                {
                    "filename": filename,
                    "size": size,
                    "sha256": sha256,
                    "url": f"/api/mods/{quote(filename)}",
                }
            )

        return {
            "server_name": self.config.get("server_name", "Minecraft Sunucusu"),
            "mc_version": self.config.get("mc_version", ""),
            "loader": self.config.get("loader", ""),
            "generated_at": int(time.time()),
            "mod_count": len(mods),
            "total_size": total_size,
            "mods": mods,
        }

    def get_mod_path(self, filename: str) -> Optional[Path]:
        # Path traversal koruması
        if not filename or "/" in filename or "\\" in filename or ".." in filename:
            return None
        files = self._scan_files()
        return files.get(filename)


def format_bytes(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{size} B"


class ModSyncHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(self, server_address, handler_class, catalog: ModCatalog, api_key: str):
        super().__init__(server_address, handler_class)
        self.catalog = catalog
        self.api_key = api_key


class ModSyncRequestHandler(BaseHTTPRequestHandler):
    server: ModSyncHTTPServer

    def log_message(self, format: str, *args) -> None:
        timestamp = time.strftime("%H:%M:%S")
        print(f"[{timestamp}] {self.client_address[0]} - {format % args}", flush=True)

    def _check_auth(self) -> bool:
        expected = self.server.api_key
        if not expected:
            return True
        provided = self.headers.get("X-API-Key", "")
        if provided == expected:
            return True
        self._send_json(
            {"error": "Yetkisiz erişim. Geçerli X-API-Key gerekli."},
            HTTPStatus.UNAUTHORIZED,
        )
        return False

    def _send_json(self, payload: dict, status: HTTPStatus = HTTPStatus.OK) -> None:
        data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        accept_enc = self.headers.get("Accept-Encoding", "")
        use_gzip = "gzip" in accept_enc.lower() and len(data) > 512
        if use_gzip:
            data = gzip.compress(data, compresslevel=5)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        if use_gzip:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _send_status_page(self) -> None:
        manifest = self.server.catalog.get_manifest()
        rows = []
        for mod in manifest["mods"]:
            rows.append(
                f"<tr><td>{html.escape(mod['filename'])}</td>"
                f"<td>{format_bytes(mod['size'])}</td>"
                f"<td><code>{mod['sha256'][:12]}...</code></td></tr>"
            )
        rows_html = (
            "\n".join(rows)
            if rows
            else "<tr><td colspan='3' style='text-align:center;opacity:0.7'>Henüz .jar mod dosyası bulunamadı.</td></tr>"
        )

        page = f"""<!DOCTYPE html>
<html lang="tr">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{html.escape(manifest['server_name'])} - Mod Dağıtım</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; background: #0f172a; color: #e2e8f0; margin: 0; padding: 32px 16px; }}
    .wrap {{ max-width: 860px; margin: 0 auto; }}
    .card {{ background: #1e293b; border: 1px solid #334155; border-radius: 14px; padding: 24px; box-shadow: 0 10px 30px rgba(0,0,0,0.3); }}
    h1 {{ margin: 0 0 8px 0; color: #4ade80; font-size: 24px; }}
    .meta {{ color: #94a3b8; margin-bottom: 20px; font-size: 14px; }}
    .badge {{ display: inline-block; background: #0f172a; border: 1px solid #334155; padding: 4px 10px; border-radius: 999px; margin-right: 8px; color: #e2e8f0; }}
    table {{ width: 100%; border-collapse: collapse; margin-top: 12px; font-size: 14px; }}
    th, td {{ text-align: left; padding: 10px 12px; border-bottom: 1px solid #334155; }}
    th {{ color: #94a3b8; font-weight: 600; }}
    code {{ background: #0f172a; padding: 2px 6px; border-radius: 6px; color: #38bdf8; }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="card">
      <h1>{html.escape(manifest['server_name'])}</h1>
      <div class="meta">
        <span class="badge">Minecraft {html.escape(manifest['mc_version'] or '-')}</span>
        <span class="badge">{html.escape(manifest['loader'] or '-')}</span>
        <span class="badge">{manifest['mod_count']} Mod ({format_bytes(manifest['total_size'])})</span>
      </div>
      <p style="color:#cbd5e1;font-size:14px">
        Mod dağıtım servisi aktif. Oyuncular <b>ModSync</b> uygulamasına bu sunucu adresini girerek tek tıkla modları eşitleyebilir.
      </p>
      <table>
        <thead><tr><th>Mod Dosyası</th><th>Boyut</th><th>SHA-256</th></tr></thead>
        <tbody>{rows_html}</tbody>
      </table>
    </div>
  </div>
</body>
</html>"""
        body = page.encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _serve_mod_file(self, filename: str) -> None:
        mod_path = self.server.catalog.get_mod_path(filename)
        if not mod_path or not mod_path.exists():
            self._send_json({"error": "Mod dosyası bulunamadı."}, HTTPStatus.NOT_FOUND)
            return

        try:
            self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        try:
            file_size = mod_path.stat().st_size
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/java-archive")
            self.send_header("Content-Length", str(file_size))
            self.send_header(
                "Content-Disposition", f'attachment; filename="{mod_path.name}"'
            )
            self.end_headers()

            with mod_path.open("rb") as f:
                while True:
                    chunk = f.read(512 * 1024)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/" or path == "/index.html":
            self._send_status_page()
            return

        if path == "/api/health":
            self._send_json({"status": "ok", "time": int(time.time())})
            return

        if path == "/api/manifest":
            if not self._check_auth():
                return
            manifest = self.server.catalog.get_manifest()
            self._send_json(manifest)
            return

        if path.startswith("/api/mods/"):
            if not self._check_auth():
                return
            raw_name = path[len("/api/mods/") :]
            filename = unquote(raw_name)
            self._serve_mod_file(filename)
            return

        self._send_json({"error": "Bulunamadı."}, HTTPStatus.NOT_FOUND)


def create_server(config_path: Path = CONFIG_PATH) -> ModSyncHTTPServer:
    config = load_config(config_path)
    catalog = ModCatalog(config, base_dir=config_path.parent)
    host = config.get("host", "0.0.0.0")
    port = int(config.get("port", 8085))
    api_key = str(config.get("api_key", "") or "")
    return ModSyncHTTPServer((host, port), ModSyncRequestHandler, catalog, api_key)


def main() -> None:
    config_file = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else CONFIG_PATH
    server = create_server(config_file)
    host, port = server.server_address
    manifest = server.catalog.get_manifest()

    print("=" * 60)
    print(f"  Minecraft Mod Dağıtım Sunucusu Başlatıldı")
    print("=" * 60)
    print(f"  Sunucu Adı      : {manifest['server_name']}")
    print(f"  Adres           : http://{host}:{port}")
    print(f"  Mods Klasörü    : {server.catalog.mods_dir}")
    if server.catalog.client_only_dir:
        print(f"  Client Modları  : {server.catalog.client_only_dir}")
    print(f"  Aktif Mod Sayısı: {manifest['mod_count']} ({format_bytes(manifest['total_size'])})")
    print(f"  API Anahtarı    : {'Aktif' if server.api_key else 'Yok (Herkese Açık)'}")
    print("=" * 60)
    print("  Durdurmak için CTRL+C tuşlarına basın.\n", flush=True)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nSunucu kapatılıyor...")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
