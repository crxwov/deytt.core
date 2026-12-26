#!/usr/bin/env python3
"""Синхронизация канонических AWG конфигов с активными клиентами из PostgreSQL.

Поддерживаются только новые контуры:
  - awg0.conf → 10.8.0.x (порт 51820, стандартный)
  - awg3.conf → 10.8.3.x (порт 51823, AmneziaWG 3.1)

FIX: Использует PostgreSQL вместо SQLite для синхронизации с vpn-admin.

Безопасная версия:
- Атомарная запись конфига (temp file + rename)
- Валидация pubkey/ip перед записью
- Rollback из бэкапа при любой ошибке
- Обработка ошибок с информативными сообщениями
"""

import os
import re
import sys
import shutil
import subprocess
import tempfile
import asyncio
from datetime import datetime
from pathlib import Path

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows test runner compatibility
    fcntl = None

import asyncpg

# Импорт DSN из фактического модуля конфигурации бота.
sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'uebot'))
from config import DATABASE_DSN

BACKUP_DIR = Path("/var/backups/deytt")


def _resolve_lock_file() -> str:
    run_lock_dir = Path("/run/lock")
    if run_lock_dir.is_dir() and os.access(run_lock_dir, os.W_OK):
        return str(run_lock_dir / "sync_awg.lock")
    raise RuntimeError("No safe writable lock directory available (/run/lock)")


# Конфигурация интерфейсов: {conf_path: subnet_prefix}
AWG_INTERFACES = {
    "/etc/amnezia/amneziawg/awg0.conf": "10.8.0.",
    "/etc/amnezia/amneziawg/awg3.conf": "10.8.3.",
}

# Регулярные выражения для валидации WireGuard ключей и IP-адресов
WG_PUBKEY_RE = re.compile(r'^[A-Za-z0-9+/]{43}=$')
IP_ADDR_RE = re.compile(r'^(\d{1,3}\.){3}\d{1,3}$')


def validate_pubkey(pubkey: str) -> bool:
    """Проверяет валидность WireGuard публичного ключа."""
    return bool(WG_PUBKEY_RE.match(pubkey.strip()))


def validate_ip(ip: str) -> bool:
    """Проверяет валидность IPv4 адреса."""
    if not IP_ADDR_RE.match(ip.strip()):
        return False
    parts = ip.strip().split('.')
    return all(0 <= int(p) <= 255 for p in parts)


def read_interface_block(conf_path: str) -> list:
    """Читает блок [Interface] из конфига WireGuard."""
    with open(conf_path, 'r') as f:
        lines = f.readlines()

    interface_block = []
    in_interface = False
    for line in lines:
        stripped = line.strip()
        if stripped == "[Interface]":
            in_interface = True
            interface_block.append(line)
        elif in_interface and stripped.startswith("["):
            break
        elif in_interface:
            interface_block.append(line)

    return interface_block


def determine_interface(ip: str) -> str:
    """Определяет интерфейс по IP-адресу клиента."""
    for conf_path, subnet in AWG_INTERFACES.items():
        if ip.strip().startswith(subnet):
            return conf_path
    return None


def ensure_unique_clients(active_clients) -> None:
    """Не допустить запись неоднозначных активных пиров в AWG-конфиги."""
    seen_pubkeys = set()
    seen_ips = set()
    duplicate_ips = set()
    duplicate_pubkeys = 0

    for pubkey, ip in active_clients:
        pubkey_clean = pubkey.strip() if pubkey else ""
        ip_clean = ip.strip() if ip else ""

        if validate_pubkey(pubkey_clean):
            if pubkey_clean in seen_pubkeys:
                duplicate_pubkeys += 1
            seen_pubkeys.add(pubkey_clean)

        if validate_ip(ip_clean):
            if ip_clean in seen_ips:
                duplicate_ips.add(ip_clean)
            seen_ips.add(ip_clean)

    if duplicate_ips or duplicate_pubkeys:
        details = []
        if duplicate_ips:
            details.append("повторяющиеся IP: " + ", ".join(sorted(duplicate_ips)))
        if duplicate_pubkeys:
            details.append(f"повторяющихся публичных ключей: {duplicate_pubkeys}")
        raise RuntimeError(
            "Конфликт активных AWG-клиентов в БД (" + "; ".join(details) + "). "
            "Синхронизация остановлена без изменения конфигов."
        )


LOCK_FILE = _resolve_lock_file()


def acquire_lock():
    """Приобретает эксклюзивную блокировку для предотвращения конкурентного доступа."""
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    raw_fd = os.open(LOCK_FILE, flags, 0o600)
    lock_fd = os.fdopen(raw_fd, 'r+')
    try:
        if fcntl is not None:
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        lock_fd.seek(0)
        lock_fd.truncate()
        lock_fd.write(str(os.getpid()))
        lock_fd.flush()
        return lock_fd
    except (IOError, OSError):
        lock_fd.close()
        print("❌ Другой экземпляр sync_awg.py уже запущен. Выход.")
        raise SystemExit(1)


def release_lock(lock_fd):
    """Снимает блокировку без удаления lock-файла (чтобы не ломать flock между процессами)."""
    if lock_fd:
        try:
            if fcntl is not None:
                fcntl.flock(lock_fd, fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            lock_fd.close()
        except OSError:
            pass


async def get_active_clients_from_pg():
    """Получает активных wireguard-клиентов из PostgreSQL (исключая заблокированных пользователей)."""
    try:
        conn = await asyncpg.connect(DATABASE_DSN)
        try:
            rows = await conn.fetch("""
                SELECT c.client_pubkey, c.ip_address 
                FROM clients c
                LEFT JOIN tg_users u ON u.tg_id = c.tg_id
                WHERE c.type IN ('wireguard', 'wireguard31')
                  AND c.is_active = 1 AND c.client_pubkey IS NOT NULL
                  AND (
                      c.tg_id IS NULL
                      OR (
                          u.blocked_at IS NULL
                          AND u.access_type IN ('trial', 'premium')
                          AND (u.subscription_expires_at IS NULL OR u.subscription_expires_at > NOW())
                      )
                  )
            """)
            return [(row['client_pubkey'], row['ip_address']) for row in rows]
        finally:
            await conn.close()
    except Exception as e:
        print(f"❌ Ошибка подключения к PostgreSQL: {e}")
        raise


def main():
    import argparse
    parser = argparse.ArgumentParser(description="Синхронизация AmneziaWG конфигов с БД")
    parser.add_argument("--force", action="store_true", help="Пропустить интерактивное подтверждение при 0 клиентов")
    args = parser.parse_args()

    print("🔧 Запуск синхронизации AmneziaWG (все интерфейсы)...")
    
    # Приобретаем эксклюзивную блокировку
    lock_fd = acquire_lock()
    conf_backups = {}

    try:
        # 1. Создаём бэкапы конфигов с ограниченными правами доступа (0700 / 0600)
        BACKUP_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            os.chmod(BACKUP_DIR, 0o700)
        except OSError:
            pass
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

        # Бэкапы всех конфигов
        for conf_path in AWG_INTERFACES:
            if os.path.exists(conf_path):
                backup_name = Path(conf_path).stem + f".backup_{timestamp}"
                conf_backup = BACKUP_DIR / backup_name
                shutil.copy2(conf_path, conf_backup)
                try:
                    os.chmod(conf_backup, 0o600)
                except OSError:
                    pass
                conf_backups[conf_path] = conf_backup
                print(f"   ✅ Бэкап {conf_path} → {conf_backup}")
            else:
                print(f"   ⚠️  Конфиг не найден: {conf_path}")

        # 2. Запрашиваем активных клиентов из PostgreSQL
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            active_clients = loop.run_until_complete(get_active_clients_from_pg())
        finally:
            loop.close()

        print(f"✅ Найдено {len(active_clients)} активных wireguard-клиентов в PostgreSQL")
        ensure_unique_clients(active_clients)
        
        if len(active_clients) == 0:
            print(f"⚠️  ВНИМАНИЕ: В PostgreSQL нет активных wireguard-клиентов!")
            print("   Конфиги будут очищены. Проверьте данные в vpn-admin.")
            if not args.force:
                resp = input("   Продолжить? (y/N): ").strip().lower()
                if resp != 'y':
                    print("   Отменено пользователем.")
                    raise SystemExit(0)
            else:
                print("   --force указан, продолжаем автоматически.")

        # 3. Группируем клиентов по интерфейсам
        clients_by_interface = {conf: [] for conf in AWG_INTERFACES}
        skipped = 0
        unmatched = 0

        for pubkey, ip in active_clients:
            pubkey_clean = pubkey.strip() if pubkey else ""
            ip_clean = ip.strip() if ip else ""

            if not validate_pubkey(pubkey_clean):
                print(f"⚠️  Пропущен клиент с невалидным pubkey: '{pubkey_clean[:20]}...'")
                skipped += 1
                continue

            if not validate_ip(ip_clean):
                print(f"⚠️  Пропущен клиент с невалидным IP: '{ip_clean}'")
                skipped += 1
                continue

            iface = determine_interface(ip_clean)
            if iface is None:
                print(f"⚠️  Клиент {ip_clean} не принадлежит ни одной подсети — пропущен")
                unmatched += 1
                continue

            clients_by_interface[iface].append((pubkey_clean, ip_clean))

        for iface, clients in clients_by_interface.items():
            print(f"   📋 {Path(iface).name}: {len(clients)} клиентов")

        if skipped > 0:
            print(f"⚠️  Пропущено {skipped} клиентов с невалидными данными")
        if unmatched > 0:
            print(f"⚠️  {unmatched} клиентов не удалось сопоставить с интерфейсом")

        # 4. Пересобираем каждый конфиг
        for conf_path, subnet in AWG_INTERFACES.items():
            if not os.path.exists(conf_path):
                print(f"⏭️  Пропускаем {conf_path} (файл не существует)")
                continue

            interface_block = read_interface_block(conf_path)
            if not interface_block:
                print(f"❌ Не найден блок [Interface] в {conf_path}")
                continue

            new_conf_lines = list(interface_block)
            clients = clients_by_interface.get(conf_path, [])

            for pubkey, ip in clients:
                new_conf_lines.append("\n[Peer]\n")
                new_conf_lines.append(f"PublicKey = {pubkey}\n")
                new_conf_lines.append(f"AllowedIPs = {ip}/32\n")

            # Атомарная запись с сохранением прав доступа
            conf_dir = os.path.dirname(conf_path)
            orig_mode = (os.stat(conf_path).st_mode & 0o777) if os.path.exists(conf_path) else 0o600
            fd, tmp_path = tempfile.mkstemp(dir=conf_dir, prefix=f"{Path(conf_path).stem}_", suffix=".tmp")
            try:
                with os.fdopen(fd, 'w') as f:
                    f.writelines(new_conf_lines)
                    f.flush()
                    os.fsync(f.fileno())
                try:
                    os.chmod(tmp_path, orig_mode or 0o600)
                except OSError:
                    pass
                os.replace(tmp_path, conf_path)
                print(f"✅ {Path(conf_path).name} записан ({len(clients)} пиров)")
            except Exception:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
                raise

        # 5. Применяем конфиги через awg sync
        for conf_path in AWG_INTERFACES:
            if not os.path.exists(conf_path):
                continue

            try:
                result = subprocess.run(
                    ["sudo", "/usr/bin/awg", "sync", conf_path],
                    capture_output=True,
                    text=True,
                    timeout=10
                )
                if result.returncode == 0:
                    print(f"✅ {Path(conf_path).name} применён через 'awg sync'")
                else:
                    print(f"⚠️  'awg sync' для {Path(conf_path).name} вернул код {result.returncode}")
                    print(f"   stderr: {result.stderr}")
            except subprocess.TimeoutExpired:
                print(f"⚠️  Таймаут применения {Path(conf_path).name}")
            except Exception as e:
                print(f"❌ Ошибка применения {Path(conf_path).name}: {e}")

        print("\n🎉 Синхронизация завершена!")
        print(f"   Бэкапы лежат в: {BACKUP_DIR}")

    except Exception as e:
        print(f"\n❌ КРИТИЧЕСКАЯ ОШИБКА: {e}")

        # Rollback: восстанавливаем конфиги из бэкапов
        for conf_path, backup in conf_backups.items():
            if os.path.exists(backup):
                try:
                    shutil.copy2(backup, conf_path)
                    print(f"♻️  {Path(conf_path).name} восстановлен из бэкапа")
                except Exception as rollback_err:
                    print(f"❌ ОШИБКА ROLLBACK для {Path(conf_path).name}: {rollback_err}")
                    print(f"   Требуется ручное восстановление: cp {backup} {conf_path}")

        raise SystemExit(1)
    finally:
        release_lock(lock_fd)


if __name__ == "__main__":
    main()
