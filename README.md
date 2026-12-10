# Minecraft ModSync — Otomatik Mod Dağıtım Sistemi

Minecraft sunucunuza yeni mod eklediğinizde veya güncellediğinizde arkadaşlarınızın tek tek dosya indirip `.minecraft\mods` klasörüne atma derdini bitiren, **sıfır harici bağımlılıklı** istemci-sunucu mod eşitleme aracı.

---

## Tek Tıkla / Tek Komutla Kurulum

### Windows (Oyuncu veya Sunucu)
- **Zaten klasörü indirdiyseniz:** Kök dizindeki **`KURULUM.bat`** dosyasına çift tıklayın.
  - `[1]` **Oyuncu Kurulumu:** Sunucu IP'sini kaydeder, masaüstüne `Minecraft ModSync` kısayolu oluşturur ve uygulamayı hemen açar.
  - `[2]` **Sunucu Kurulumu:** `server_config.json` oluşturur, Windows Güvenlik Duvarı'nda portu açar, masaüstüne kısayol ekler ve sunucuyu başlatır.
  - `[3]` **ModSync.exe Üret:** Arkadaşlarınıza Discord'dan atabileceğiniz tek dosya `ModSync.exe` oluşturur.
- **Hiç dosya indirmeden tek komutla (PowerShell):**
  ```powershell
  irm https://raw.githubusercontent.com/EpsilonTh303/ModSYNC/main/install.ps1 | iex
  ```

### Linux VDS (Minecraft Sunucusu — 7/24 Arka Plan Servisi)
```bash
curl -sSL https://raw.githubusercontent.com/EpsilonTh303/ModSYNC/main/kurulum_sunucu.sh | bash
```

---

## Neler Yapar?

- **Sunucu Tarafı (`server/`)**:
  - Minecraft sunucunuzun `mods` klasörünü doğrudan tarar ve SHA-256 doğrulaması ile manifest yayınlar.
  - Sadece sunucuda çalışan modları (`exclude_patterns`) otomatik hariç tutar.
  - İsteğe bağlı `client_mods` klasörü ile sadece oyuncuda olması gereken modları (Sodium, Iris, OptiFine, AppleSkin vb.) da otomatik dağıtır.
  - Yeni mod atıp/sildiğinizde sunucuyu yeniden başlatmanız gerekmez; değişiklikler anında yansır.
  - Tarayıcıdan `http://SUNUCU_IP:8085` adresine girerek aktif mod listesini görebilirsiniz.

- **Oyuncu Tarafı (`client/`)**:
  - `%APPDATA%\.minecraft\mods` klasörünü otomatik tanır (istenirse değiştirilebilir).
  - Yalnızca **eksik** veya **değişmiş** modları indirir (SHA-256 bütünlük kontrolü ile bozuk dosya riskini sıfırlar).
  - Sunucudan kaldırılan eski modları otomatik olarak `.minecraft\mods_yedek` klasörüne taşıyarak sürüm çakışmalarını önler.
  - Tek tıkla `.exe` dosyasına dönüştürülüp Discord'dan arkadaşlara gönderilebilir.

---

## 1. Sunucu Kurulumu

1. `server/` klasörünü Minecraft sunucunuzun bulunduğu bilgisayara / VDS'e kopyalayın.
2. `server/server_config.json` dosyasını düzenleyin:
   ```json
   {
     "host": "0.0.0.0",
     "port": 8085,
     "server_name": "Bizim Minecraft Sunucusu",
     "mc_version": "1.20.1",
     "loader": "Forge",
     "mods_dir": "/minecraft-sunucusu/mods",
     "client_only_dir": "./client_mods",
     "api_key": "",
     "exclude_patterns": [
       "*-server.jar",
       "Chunky-*.jar"
     ]
   }
   ```
   - `mods_dir`: Minecraft sunucunuzun gerçek `mods` klasörünün tam yolunu yazın (ör. `C:/MCServer/mods` veya `/home/mc/server/mods`).
   - `client_only_dir`: Sadece oyuncuların kurması gereken modları (Sodium, Iris, JEI vb.) buraya atabilirsiniz.
   - `api_key`: Boş bırakırsanız şifresiz çalışır; bir şifre yazarsanız sadece bu anahtara sahip oyuncular indirebilir.
3. **Port Açma (Firewall)**: `8085` (TCP) portuna sunucunuzun güvenlik duvarından izin verin.
   - Linux (UFW): `sudo ufw allow 8085/tcp`
   - Windows: Gelişmiş Güvenlik Özellikli Windows Defender Güvenlik Duvarı > Gelen Kurallar > Yeni Kural > TCP `8085` İzin Ver.
4. Servisi başlatın:
   - Windows: `server/start_server.bat` dosyasına çift tıklayın.
   - Linux: `chmod +x server/start_server.sh && ./server/start_server.sh` (arka planda çalıştırmak için `screen` veya `tmux` kullanabilirsiniz).

---

## 2. Oyuncular İçin `.exe` Hazırlama

Arkadaşlarınızın Python kurmasına gerek kalmadan doğrudan çift tıklayıp çalıştırması için:

1. `client/mod_sync_app.py` dosyasının en üstündeki `DEFAULT_SERVER_URL` satırını kendi sunucu adresinizle değiştirin:
   ```python
   DEFAULT_SERVER_URL = "http://SUNUCU_IP_ADRESINIZ:8085"
   ```
   *(İsterseniz `DEFAULT_API_KEY` değerini de buraya yazabilirsiniz.)*
2. `client/build_exe.bat` dosyasına çift tıklayın.
3. Oluşan `client/dist/ModSync.exe` dosyasını arkadaşlarınıza gönderin.

Arkadaşlarınız artık oyuna girmeden önce `ModSync.exe` uygulamasını açıp **Modları Eşitle** butonuna basacak; yeni eklediğiniz modlar saniyeler içinde `.minecraft\mods` klasörüne inecek!
