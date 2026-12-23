import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path


def main() -> int:
    if len(sys.argv) != 4:
        print("Uso: respaldar_bd.py RUTA_BASE RUTA_RESPALDOS DIAS_RETENCION")
        return 1

    database = Path(sys.argv[1]).expanduser()
    backup_dir = Path(sys.argv[2]).expanduser()
    try:
        retention_days = int(sys.argv[3])
    except ValueError:
        print("Los dias de retencion deben ser un numero entero.")
        return 1

    if not database.is_file():
        print(f"No existe la base de datos: {database}")
        return 1

    backup_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M")
    destination = backup_dir / f"backup_{timestamp}.db"

    if destination.exists():
        suffix = 1
        while True:
            candidate = backup_dir / f"backup_{timestamp}_{suffix}.db"
            if not candidate.exists():
                destination = candidate
                break
            suffix += 1

    try:
        with sqlite3.connect(database) as source:
            with sqlite3.connect(destination) as target:
                source.backup(target)
    except sqlite3.Error as exc:
        if destination.exists():
            destination.unlink(missing_ok=True)
        print(f"Error al crear el respaldo: {exc}")
        return 1

    if destination.stat().st_size <= 0:
        destination.unlink(missing_ok=True)
        print("El respaldo generado pesa 0 bytes.")
        return 1

    cutoff = datetime.now() - timedelta(days=retention_days)
    removed = 0
    for old_backup in backup_dir.glob("backup_*.db"):
        try:
            modified = datetime.fromtimestamp(old_backup.stat().st_mtime)
        except OSError:
            continue
        if modified < cutoff:
            old_backup.unlink(missing_ok=True)
            removed += 1

    print(f"Respaldo creado: {destination}")
    print(f"Tamano: {destination.stat().st_size} bytes")
    if removed:
        print(f"Respaldos antiguos eliminados: {removed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
