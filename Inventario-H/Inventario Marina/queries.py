"""Consultas SQLite separadas de las funciones de las rutas web."""


def enable_foreign_keys(db):
    """Activa las relaciones entre tablas en esta conexión SQLite."""
    db.execute("PRAGMA foreign_keys = ON")


def initialize_schema(db):
    """Crea las tablas y agrega las columnas que faltan en bases antiguas."""
    db.executescript(
        """
        PRAGMA foreign_keys = ON;
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            email TEXT NOT NULL DEFAULT '',
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('admin', 'standard', 'viewer')),
            is_active INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS areas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE
        );
        CREATE TABLE IF NOT EXISTS usuario_areas_mantenimiento (
            usuario_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            area_id INTEGER NOT NULL REFERENCES areas(id) ON DELETE CASCADE,
            PRIMARY KEY (usuario_id, area_id)
        );
        CREATE INDEX IF NOT EXISTS idx_usuario_areas_mantenimiento_area
            ON usuario_areas_mantenimiento(area_id);
        CREATE TABLE IF NOT EXISTS providers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE
        );
        CREATE TABLE IF NOT EXISTS copisa_equipment (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            brand TEXT NOT NULL,
            model TEXT NOT NULL,
            ip_address TEXT NOT NULL,
            toner TEXT NOT NULL DEFAULT '',
            location TEXT NOT NULL,
            copisa_id TEXT NOT NULL UNIQUE,
            connection_type TEXT NOT NULL,
            serial_number TEXT NOT NULL UNIQUE,
            status TEXT NOT NULL,
            port INTEGER NOT NULL CHECK (port BETWEEN 1 AND 65535)
        );
        CREATE TABLE IF NOT EXISTS copisa_equipment_movements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            device_id INTEGER REFERENCES copisa_equipment(id) ON DELETE SET NULL,
            device_brand TEXT NOT NULL,
            device_model TEXT NOT NULL,
            ip_address TEXT NOT NULL,
            serial_number TEXT NOT NULL,
            location TEXT NOT NULL,
            username TEXT NOT NULL,
            action TEXT NOT NULL,
            details TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_copisa_equipment_movements_device
            ON copisa_equipment_movements (device_id, id DESC);
        CREATE TABLE IF NOT EXISTS equipment (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            model TEXT NOT NULL,
            equipment_type TEXT NOT NULL DEFAULT '',
            brand TEXT NOT NULL DEFAULT '',
            ram TEXT NOT NULL DEFAULT '',
            disk_space TEXT NOT NULL DEFAULT '',
            storage_type TEXT NOT NULL DEFAULT '',
            processor TEXT NOT NULL DEFAULT '',
            generation TEXT NOT NULL DEFAULT '',
            operating_system TEXT NOT NULL DEFAULT '',
            serial_number TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL,
            area_id INTEGER NOT NULL REFERENCES areas(id),
            entry_date TEXT,
            warranty_expiration TEXT NOT NULL,
            invoice_number TEXT NOT NULL DEFAULT '',
            invoice_file TEXT,
            purchase_order_file TEXT,
            responsiva_file TEXT,
            provider_id INTEGER NOT NULL REFERENCES providers(id),
            assigned_to TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'Activo',
            retirement_reason TEXT NOT NULL DEFAULT '',
            por_contrato INTEGER NOT NULL DEFAULT 0,
            line_telephone TEXT NOT NULL DEFAULT '',
            imei TEXT NOT NULL DEFAULT '',
            notes TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS equipment_movements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            equipment_id INTEGER REFERENCES equipment(id) ON DELETE SET NULL,
            equipment_name TEXT NOT NULL,
            equipment_model TEXT NOT NULL,
            equipment_serial_number TEXT NOT NULL,
            username TEXT NOT NULL,
            action TEXT NOT NULL,
            details TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_equipment_movements_equipment
            ON equipment_movements (equipment_id, id DESC);
        CREATE TABLE IF NOT EXISTS room_inspections (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            room_number TEXT NOT NULL,
            emergency_room_status TEXT NOT NULL
                CHECK (emergency_room_status IN ('Funciona', 'No funciona', 'No aplica')),
            emergency_bath_status TEXT NOT NULL
                CHECK (emergency_bath_status IN ('Funciona', 'No funciona', 'No aplica')),
            tv_status TEXT NOT NULL
                CHECK (tv_status IN ('Funciona', 'No funciona', 'No aplica')),
            tv_remote_status TEXT NOT NULL
                CHECK (tv_remote_status IN ('Funciona', 'No funciona', 'No aplica')),
            base_phone_status TEXT NOT NULL
                CHECK (base_phone_status IN ('Funciona', 'No funciona', 'No aplica')),
            observations TEXT NOT NULL DEFAULT '',
            supervisor_name TEXT NOT NULL,
            signature_png BLOB NOT NULL
                CHECK (length(signature_png) BETWEEN 33 AND 262144),
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_room_inspections_room_date
            ON room_inspections (room_number, created_at DESC, id DESC);
        CREATE TABLE IF NOT EXISTS user_movements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            target_username TEXT NOT NULL,
            target_email TEXT NOT NULL,
            actor_username TEXT NOT NULL,
            action TEXT NOT NULL,
            details TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_user_movements_user
            ON user_movements (user_id, id DESC);
        CREATE TABLE IF NOT EXISTS service_orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            folio TEXT NOT NULL UNIQUE,
            equipment_id INTEGER REFERENCES equipment(id) ON DELETE SET NULL,
            equipment_type TEXT NOT NULL,
            brand TEXT NOT NULL,
            model TEXT NOT NULL,
            serial_number TEXT NOT NULL,
            area_name TEXT NOT NULL,
            assigned_to TEXT NOT NULL DEFAULT '',
            equipment_status TEXT NOT NULL,
            equipment_name TEXT NOT NULL,
            start_date TEXT NOT NULL,
            end_date TEXT NOT NULL,
            duration_days INTEGER NOT NULL,
            priority TEXT NOT NULL CHECK (priority IN ('Alta', 'Media', 'Baja')),
            service_types TEXT NOT NULL,
            reported_failure TEXT NOT NULL,
            diagnosis TEXT NOT NULL,
            equipment_condition TEXT NOT NULL
                CHECK (equipment_condition IN ('Operativo', 'Con limitaciones', 'Fuera de servicio')),
            recommendations TEXT NOT NULL DEFAULT '',
            technician_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            technician_name TEXT NOT NULL,
            received_by TEXT NOT NULL,
            received_signature TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            created_by TEXT NOT NULL DEFAULT 'Desconocido',
            status TEXT NOT NULL DEFAULT 'Activa'
        );
        CREATE INDEX IF NOT EXISTS idx_service_orders_equipment
            ON service_orders (equipment_id, id DESC);
        CREATE TABLE IF NOT EXISTS service_order_movements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            service_order_id INTEGER REFERENCES service_orders(id) ON DELETE SET NULL,
            folio TEXT NOT NULL,
            username TEXT NOT NULL,
            action TEXT NOT NULL,
            details TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_service_order_movements_order
            ON service_order_movements (service_order_id, id DESC);
        CREATE TABLE IF NOT EXISTS service_order_materials (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            service_order_id INTEGER NOT NULL REFERENCES service_orders(id) ON DELETE CASCADE,
            quantity INTEGER NOT NULL CHECK (quantity > 0),
            description TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_service_order_materials_order
            ON service_order_materials (service_order_id);
        """
    )

    existing_user_columns = {
        row[1] for row in db.execute("PRAGMA table_info(users)").fetchall()
    }
    if "email" not in existing_user_columns:
        db.execute("ALTER TABLE users ADD COLUMN email TEXT NOT NULL DEFAULT ''")
    if "is_active" not in existing_user_columns:
        db.execute("ALTER TABLE users ADD COLUMN is_active INTEGER NOT NULL DEFAULT 1")
    db.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email_unique
        ON users (email COLLATE NOCASE) WHERE email != ''
        """
    )

    # Los valores vacíos permiten actualizar una base existente sin borrar equipos.
    existing_columns = {
        row[1] for row in db.execute("PRAGMA table_info(equipment)").fetchall()
    }
    new_columns = {
        "equipment_type": "TEXT NOT NULL DEFAULT ''",
        "brand": "TEXT NOT NULL DEFAULT ''",
        "ram": "TEXT NOT NULL DEFAULT ''",
        "disk_space": "TEXT NOT NULL DEFAULT ''",
        "storage_type": "TEXT NOT NULL DEFAULT ''",
        "processor": "TEXT NOT NULL DEFAULT ''",
        "generation": "TEXT NOT NULL DEFAULT ''",
        "operating_system": "TEXT NOT NULL DEFAULT ''",
        "entry_date": "TEXT",
        "invoice_number": "TEXT NOT NULL DEFAULT ''",
        "responsiva_file": "TEXT",
        "retirement_reason": "TEXT NOT NULL DEFAULT ''",
        "por_contrato": "INTEGER NOT NULL DEFAULT 0",
        "line_telephone": "TEXT NOT NULL DEFAULT ''",
        "imei": "TEXT NOT NULL DEFAULT ''",
        "notes": "TEXT NOT NULL DEFAULT ''",
    }
    for column, definition in new_columns.items():
        if column not in existing_columns:
            db.execute(f"ALTER TABLE equipment ADD COLUMN {column} {definition}")

    existing_order_columns = {
        row[1] for row in db.execute("PRAGMA table_info(service_orders)").fetchall()
    }
    if "created_by" not in existing_order_columns:
        db.execute(
            "ALTER TABLE service_orders ADD COLUMN created_by TEXT NOT NULL DEFAULT 'Desconocido'"
        )
    if "status" not in existing_order_columns:
        db.execute(
            "ALTER TABLE service_orders ADD COLUMN status TEXT NOT NULL DEFAULT 'Activa'"
        )
    if "received_signature" not in existing_order_columns:
        db.execute(
            "ALTER TABLE service_orders ADD COLUMN received_signature TEXT NOT NULL DEFAULT ''"
        )
    existing_order_columns = {
        row[1] for row in db.execute("PRAGMA table_info(service_orders)").fetchall()
    }
    if "fecha_programada" not in existing_order_columns:
        db.execute("ALTER TABLE service_orders ADD COLUMN fecha_programada TEXT")
    if "area_id" not in existing_order_columns:
        db.execute("ALTER TABLE service_orders ADD COLUMN area_id INTEGER")
    if "usuario_asignado_id" not in existing_order_columns:
        db.execute("ALTER TABLE service_orders ADD COLUMN usuario_asignado_id INTEGER")
    existing_order_columns = {
        row[1] for row in db.execute("PRAGMA table_info(service_orders)").fetchall()
    }
    if "fecha_completada" not in existing_order_columns:
        db.execute("ALTER TABLE service_orders ADD COLUMN fecha_completada TEXT")
    if "updated_at" not in existing_order_columns:
        db.execute("ALTER TABLE service_orders ADD COLUMN updated_at TEXT")
    db.execute(
        """
        UPDATE service_orders
        SET area_id = COALESCE(area_id, (
            SELECT id FROM areas WHERE name = service_orders.area_name LIMIT 1
        )),
        usuario_asignado_id = COALESCE(usuario_asignado_id, technician_user_id)
        WHERE area_id IS NULL OR usuario_asignado_id IS NULL
        """
    )


# Usuarios
def count_users(db):
    return db.execute("SELECT COUNT(*) FROM users").fetchone()[0]


def get_user_by_id(db, user_id):
    return db.execute(
        "SELECT id, username, email, role, is_active FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()


def get_user_by_username(db, username):
    return db.execute(
        "SELECT * FROM users WHERE username = ? AND is_active = 1", (username,)
    ).fetchone()


def create_user(db, username, email, password_hash, role):
    db.execute(
        """
        INSERT INTO users (username, email, password_hash, role)
        VALUES (?, ?, ?, ?)
        """,
        (username, email, password_hash, role),
    )


def list_users(db):
    return db.execute(
        "SELECT id, username, email, role, is_active FROM users ORDER BY username"
    ).fetchall()


def get_user_for_deletion(db, user_id):
    return db.execute(
        "SELECT id, username, email, role, is_active FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()


def count_admins(db):
    return db.execute(
        "SELECT COUNT(*) FROM users WHERE role = ? AND is_active = 1", ("admin",)
    ).fetchone()[0]


def update_user(db, user_id, username, email, role, password_hash=None):
    db.execute(
        """
        UPDATE users
        SET username = ?, email = ?, role = ?,
            password_hash = COALESCE(?, password_hash)
        WHERE id = ?
        """,
        (username, email, role, password_hash, user_id),
    )


def set_user_active(db, user_id, is_active):
    db.execute("UPDATE users SET is_active = ? WHERE id = ?", (is_active, user_id))


def delete_user(db, user_id):
    db.execute("DELETE FROM users WHERE id = ?", (user_id,))


# Equipos
def get_equipment(db, equipment_id):
    return db.execute(
        """
        SELECT e.*, a.name AS area_name, p.name AS provider_name
        FROM equipment e
        JOIN areas a ON a.id = e.area_id
        JOIN providers p ON p.id = e.provider_id
        WHERE e.id = ?
        """,
        (equipment_id,),
    ).fetchone()


def list_equipment(db, active_only=False):
    query = """
        SELECT e.*, a.name AS area_name, p.name AS provider_name
        FROM equipment e
        JOIN areas a ON a.id = e.area_id
        JOIN providers p ON p.id = e.provider_id
    """
    conditions = []
    parameters = []
    if active_only:
        conditions.append("e.status = ?")
        parameters.append("Activo")
    if conditions:
        query += " WHERE " + " AND ".join(conditions)
    return db.execute(query + " ORDER BY e.name", parameters).fetchall()


def add_room_inspection(db, values):
    cursor = db.execute(
        """
        INSERT INTO room_inspections
            (room_number, emergency_room_status, emergency_bath_status,
             tv_status, tv_remote_status, base_phone_status, observations,
             supervisor_name, signature_png, created_by, created_at)
        VALUES
            (:room_number, :emergency_room_status, :emergency_bath_status,
             :tv_status, :tv_remote_status, :base_phone_status, :observations,
             :supervisor_name, :signature_png, :created_by, :created_at)
        """,
        values,
    )
    return cursor.lastrowid


def list_room_inspection_counts(db):
    return {
        row["room_number"]: row["total"]
        for row in db.execute(
            """
            SELECT room_number, COUNT(*) AS total
            FROM room_inspections
            GROUP BY room_number
            """
        ).fetchall()
    }


def list_room_inspections(db, room_number):
    return db.execute(
        """
        SELECT *
        FROM room_inspections
        WHERE room_number = ?
        ORDER BY created_at DESC, id DESC
        """,
        (room_number,),
    ).fetchall()


def insert_equipment(db, values):
    cursor = db.execute(
        """
        INSERT INTO equipment
            (model, equipment_type, brand, ram, disk_space, storage_type,
             processor, generation, operating_system, serial_number, name, area_id,
             entry_date, warranty_expiration, invoice_number, invoice_file, purchase_order_file,
             responsiva_file, provider_id, assigned_to, status, retirement_reason,
             por_contrato, line_telephone, imei, notes)
        VALUES
            (:model, :equipment_type, :brand, :ram, :disk_space, :storage_type,
             :processor, :generation, :operating_system, :serial_number, :name, :area_id,
             :entry_date, :warranty_expiration, :invoice_number, :invoice_file, :purchase_order_file,
             :responsiva_file, :provider_id, :assigned_to, :status, :retirement_reason,
             :por_contrato, :line_telephone, :imei, :notes)
        """,
        values,
    )
    return cursor.lastrowid


def update_equipment_admin(db, values):
    db.execute(
        """
        UPDATE equipment SET model=:model, equipment_type=:equipment_type,
            brand=:brand, ram=:ram, disk_space=:disk_space, storage_type=:storage_type,
            processor=:processor, generation=:generation,
            operating_system=:operating_system, serial_number=:serial_number, name=:name,
            area_id=:area_id, entry_date=:entry_date,
            warranty_expiration=:warranty_expiration,
            invoice_number=:invoice_number, purchase_order_file=:purchase_order_file,
            responsiva_file=:responsiva_file, provider_id=:provider_id,
            assigned_to=:assigned_to, status=:status, retirement_reason=:retirement_reason,
            por_contrato=:por_contrato, line_telephone=:line_telephone, imei=:imei, notes=:notes
        WHERE id=:id
        """,
        values,
    )


def update_equipment_standard(db, values):
    db.execute(
        """
        UPDATE equipment
        SET name=:name, area_id=:area_id, assigned_to=:assigned_to, status=:status,
            retirement_reason=:retirement_reason, notes=:notes
        WHERE id=:id
        """,
        values,
    )


def delete_equipment(db, equipment_id):
    db.execute("DELETE FROM equipment WHERE id = ?", (equipment_id,))


# Mantenimiento
def list_user_maintenance_areas(db, user_id):
    return db.execute(
        """
        SELECT a.id, a.name
        FROM usuario_areas_mantenimiento ua
        JOIN areas a ON a.id = ua.area_id
        WHERE ua.usuario_id = ?
        ORDER BY a.name
        """,
        (user_id,),
    ).fetchall()


def set_user_maintenance_areas(db, user_id, area_ids):
    db.execute(
        "DELETE FROM usuario_areas_mantenimiento WHERE usuario_id = ?",
        (user_id,),
    )
    db.executemany(
        """
        INSERT OR IGNORE INTO usuario_areas_mantenimiento (usuario_id, area_id)
        VALUES (?, ?)
        """,
        [(user_id, int(area_id)) for area_id in area_ids],
    )


def list_users_for_maintenance_area(db, area_id):
    return db.execute(
        """
        SELECT u.id, u.username, u.role
        FROM usuario_areas_mantenimiento ua
        JOIN users u ON u.id = ua.usuario_id
        WHERE ua.area_id = ? AND u.is_active = 1
        ORDER BY u.username
        """,
        (area_id,),
    ).fetchall()


def next_service_order_folio(db, date_prefix):
    prefix = f"OS-{date_prefix}-"
    row = db.execute(
        """
        SELECT COALESCE(MAX(CAST(SUBSTR(folio, ?) AS INTEGER)), 0) + 1
        FROM service_orders
        WHERE folio LIKE ?
        """,
        (len(prefix) + 1, prefix + "%"),
    ).fetchone()
    return f"{prefix}{row[0]:04d}"


def insert_service_order(db, values):
    cursor = db.execute(
        """
        INSERT INTO service_orders
            (folio, equipment_id, equipment_type, brand, model, serial_number,
             area_name, assigned_to, equipment_status, equipment_name,
             start_date, end_date, duration_days, priority, service_types,
             reported_failure, diagnosis, equipment_condition, recommendations,
             technician_user_id, technician_name, received_by, received_signature, created_at,
             created_by, status, fecha_programada, area_id, usuario_asignado_id)
        VALUES
            (:folio, :equipment_id, :equipment_type, :brand, :model, :serial_number,
             :area_name, :assigned_to, :equipment_status, :equipment_name,
             :start_date, :end_date, :duration_days, :priority, :service_types,
             :reported_failure, :diagnosis, :equipment_condition, :recommendations,
             :technician_user_id, :technician_name, :received_by, :received_signature, :created_at,
             :created_by, :status, :fecha_programada, :area_id, :usuario_asignado_id)
        """,
        values,
    )
    return cursor.lastrowid


def insert_service_order_material(db, service_order_id, quantity, description):
    db.execute(
        """
        INSERT INTO service_order_materials
            (service_order_id, quantity, description)
        VALUES (?, ?, ?)
        """,
        (service_order_id, quantity, description),
    )


def _service_order_filter_clause(filters):
    filters = filters or {}
    clauses = []
    params = []
    if filters.get("start_date"):
        clauses.append("o.start_date >= ?")
        params.append(filters["start_date"])
    if filters.get("end_date"):
        clauses.append("o.end_date <= ?")
        params.append(filters["end_date"])
    if filters.get("priority"):
        clauses.append("o.priority = ?")
        params.append(filters["priority"])
    if filters.get("folio"):
        clauses.append("LOWER(o.folio) LIKE ?")
        params.append(f"%{filters['folio'].lower()}%")
    if filters.get("equipment"):
        clauses.append(
            "(LOWER(o.equipment_name) LIKE ? OR LOWER(o.serial_number) LIKE ?)"
        )
        needle = f"%{filters['equipment'].lower()}%"
        params.extend([needle, needle])
    if filters.get("service_type"):
        clauses.append("o.service_types LIKE ?")
        params.append(f"%{filters['service_type']}%")
    if filters.get("area_name"):
        clauses.append("o.area_name = ?")
        params.append(filters["area_name"])
    if filters.get("status"):
        clauses.append("o.status = ?")
        params.append(filters["status"])
    if filters.get("equipment_type"):
        clauses.append("o.equipment_type = ?")
        params.append(filters["equipment_type"])
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    return where, params


def list_service_orders(db, filters=None, allowed_area_names=None):
    where, params = _service_order_filter_clause(filters)
    scope_clauses = []
    if allowed_area_names is not None:
        if allowed_area_names:
            placeholders = ",".join("?" for _ in allowed_area_names)
            scope_clauses.append(f"o.area_name IN ({placeholders})")
            params.extend(allowed_area_names)
        else:
            scope_clauses.append("0")
    if scope_clauses:
        scope_where = " AND ".join(scope_clauses)
        where = f"{where} AND {scope_where}" if where else f"WHERE {scope_where}"
    return db.execute(
        f"""
        SELECT o.*, COUNT(m.id) AS material_count
        FROM service_orders o
        LEFT JOIN service_order_materials m ON m.service_order_id = o.id
        {where}
        GROUP BY o.id
        ORDER BY
            CASE o.status
                WHEN 'Activa' THEN 0
                WHEN 'Hecha' THEN 1
                ELSE 2
            END,
            o.id DESC
        """,
        params,
    ).fetchall()


def list_service_orders_by_ids(db, order_ids):
    if not order_ids:
        return []
    placeholders = ",".join("?" for _ in order_ids)
    return db.execute(
        f"""
        SELECT o.*, COUNT(m.id) AS material_count
        FROM service_orders o
        LEFT JOIN service_order_materials m ON m.service_order_id = o.id
        WHERE o.id IN ({placeholders})
        GROUP BY o.id
        ORDER BY
            CASE o.status
                WHEN 'Activa' THEN 0
                WHEN 'Hecha' THEN 1
                ELSE 2
            END,
            o.id DESC
        """,
        tuple(order_ids),
    ).fetchall()


def list_service_order_filter_options(db):
    def distinct_values(column):
        return [
            row[0]
            for row in db.execute(
                f"""
                SELECT DISTINCT {column}
                FROM service_orders
                WHERE {column} IS NOT NULL AND {column} != ''
                ORDER BY {column}
                """
            ).fetchall()
        ]

    return {
        "areas": distinct_values("area_name"),
        "equipment_names": distinct_values("equipment_name"),
        "equipment_types": distinct_values("equipment_type"),
    }


def service_order_dashboard(db, area_name=None, allowed_area_names=None):
    clauses = []
    params = []
    if allowed_area_names is not None:
        if allowed_area_names:
            placeholders = ",".join("?" for _ in allowed_area_names)
            clauses.append(f"area_name IN ({placeholders})")
            params.extend(allowed_area_names)
        else:
            clauses.append("0")
    if area_name:
        clauses.append("area_name = ?")
        params.append(area_name)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    counts = db.execute(
        f"""
        SELECT
            COALESCE(SUM(CASE WHEN status = 'Activa' THEN 1 ELSE 0 END), 0) AS pending,
            COALESCE(SUM(CASE WHEN status = 'Hecha' THEN 1 ELSE 0 END), 0) AS done,
            COALESCE(SUM(CASE WHEN status = 'Archivada' THEN 1 ELSE 0 END), 0) AS archived
        FROM service_orders
        {where}
        """,
        params,
    ).fetchone()

    scoped_clauses = []
    scoped_params = []
    if allowed_area_names is not None:
        if allowed_area_names:
            placeholders = ",".join("?" for _ in allowed_area_names)
            scoped_clauses.append(f"area_name IN ({placeholders})")
            scoped_params.extend(allowed_area_names)
        else:
            scoped_clauses.append("0")
    if area_name:
        scoped_clauses.append("area_name = ?")
        scoped_params.append(area_name)
    scoped_and = (" AND " + " AND ".join(scoped_clauses)) if scoped_clauses else ""
    pending_orders = db.execute(
        f"""
        SELECT * FROM service_orders
        WHERE status = 'Activa' {scoped_and}
        ORDER BY id DESC LIMIT 8
        """,
        scoped_params,
    ).fetchall()
    done_orders = db.execute(
        f"""
        SELECT * FROM service_orders
        WHERE status = 'Hecha' {scoped_and}
        ORDER BY id DESC LIMIT 8
        """,
        scoped_params,
    ).fetchall()
    recent_orders = db.execute(
        f"""
        SELECT * FROM service_orders
        {where}
        ORDER BY created_at DESC, id DESC
        LIMIT 6
        """,
        params,
    ).fetchall()
    return {
        "counts": counts,
        "pending_orders": pending_orders,
        "done_orders": done_orders,
        "recent_orders": recent_orders,
        "areas": (
            list(allowed_area_names)
            if allowed_area_names is not None
            else [
                row[0]
                for row in db.execute(
                    """
                    SELECT DISTINCT area_name
                    FROM service_orders
                    WHERE area_name IS NOT NULL AND area_name != ''
                    ORDER BY area_name
                    """
                ).fetchall()
            ]
        ),
    }


def get_service_order(db, service_order_id):
    return db.execute(
        "SELECT * FROM service_orders WHERE id = ?", (service_order_id,)
    ).fetchone()


def update_service_order(db, service_order_id, values):
    db.execute(
        """
        UPDATE service_orders
        SET start_date=:start_date, end_date=:end_date,
            duration_days=:duration_days, priority=:priority,
            service_types=:service_types, reported_failure=:reported_failure,
            diagnosis=:diagnosis, equipment_condition=:equipment_condition,
            recommendations=:recommendations, received_by=:received_by,
            received_signature=:received_signature,
            technician_user_id=:technician_user_id,
            technician_name=:technician_name,
            usuario_asignado_id=:usuario_asignado_id,
            area_id=:area_id,
            fecha_programada=:fecha_programada
        WHERE id=:id
        """,
        dict(values, id=service_order_id),
    )


def set_service_order_status(db, service_order_id, status):
    from datetime import date, datetime
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    today = date.today().isoformat()
    if status == "Hecha":
        db.execute(
            "UPDATE service_orders SET status=?, fecha_completada=COALESCE(fecha_completada, ?), updated_at=? WHERE id=?",
            (status, today, now, service_order_id),
        )
    else:
        db.execute(
            "UPDATE service_orders SET status=?, fecha_completada=NULL, updated_at=? WHERE id=?",
            (status, now, service_order_id),
        )


def delete_service_order(db, service_order_id):
    db.execute("DELETE FROM service_orders WHERE id = ?", (service_order_id,))


def list_service_order_materials(db, service_order_id):
    return db.execute(
        """
        SELECT quantity, description FROM service_order_materials
        WHERE service_order_id = ? ORDER BY id
        """,
        (service_order_id,),
    ).fetchall()


def replace_service_order_materials(db, service_order_id, materials):
    db.execute(
        "DELETE FROM service_order_materials WHERE service_order_id = ?",
        (service_order_id,),
    )
    for quantity, description in materials:
        insert_service_order_material(db, service_order_id, quantity, description)


def insert_service_order_movement(
    db, service_order_id, folio, username, action, details, created_at
):
    db.execute(
        """
        INSERT INTO service_order_movements
            (service_order_id, folio, username, action, details, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (service_order_id, folio, username, action, details, created_at),
    )


def list_service_order_movements(db, service_order_id):
    return db.execute(
        """
        SELECT * FROM service_order_movements
        WHERE service_order_id = ? ORDER BY id DESC
        """,
        (service_order_id,),
    ).fetchall()


def get_catalog_name(db, table, record_id):
    # El nombre de tabla solo llega desde una lista fija dentro de la aplicación.
    return db.execute(
        f"SELECT name FROM {table} WHERE id = ?", (record_id,)
    ).fetchone()["name"]


# Historial de movimientos
def insert_equipment_movement(
    db, equipment_id, equipment, username, action, details, created_at
):
    db.execute(
        """
        INSERT INTO equipment_movements
            (equipment_id, equipment_name, equipment_model, equipment_serial_number,
             username, action, details, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            equipment_id,
            equipment["name"],
            equipment["model"],
            equipment["serial_number"],
            username,
            action,
            details,
            created_at,
        ),
    )


def list_equipment_movements(db):
    return db.execute(
        "SELECT * FROM equipment_movements ORDER BY id DESC"
    ).fetchall()


def list_movements_for_equipment(db, equipment_id):
    return db.execute(
        "SELECT * FROM equipment_movements WHERE equipment_id = ? ORDER BY id DESC",
        (equipment_id,),
    ).fetchall()


def list_equipment_movement_groups(db):
    return db.execute(
        """
        SELECT movement.equipment_serial_number AS serial_number,
               movement.equipment_name,
               movement.equipment_model,
               (
                   SELECT COUNT(*)
                   FROM equipment_movements AS counted
                   WHERE counted.equipment_serial_number = movement.equipment_serial_number
               ) AS movement_count
        FROM equipment_movements AS movement
        WHERE movement.id = (
            SELECT MAX(latest.id)
            FROM equipment_movements AS latest
            WHERE latest.equipment_serial_number = movement.equipment_serial_number
        )
        ORDER BY movement.id DESC
        """
    ).fetchall()


def list_movements_for_serial(db, serial_number):
    return db.execute(
        """
        SELECT * FROM equipment_movements
        WHERE equipment_serial_number = ?
        ORDER BY id DESC
        """,
        (serial_number,),
    ).fetchall()


# Historial de perfiles de usuario
def insert_user_movement(
    db, user_id, target, actor_username, action, details, created_at
):
    db.execute(
        """
        INSERT INTO user_movements
            (user_id, target_username, target_email, actor_username,
             action, details, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            user_id,
            target["username"],
            target["email"],
            actor_username,
            action,
            details,
            created_at,
        ),
    )


def list_user_movements(db):
    return db.execute("SELECT * FROM user_movements ORDER BY id DESC").fetchall()


def list_movements_for_user(db, user_id):
    return db.execute(
        "SELECT * FROM user_movements WHERE user_id = ? ORDER BY id DESC",
        (user_id,),
    ).fetchall()


# Áreas
def list_areas(db):
    return db.execute("SELECT id, name FROM areas ORDER BY name").fetchall()


def insert_area(db, name):
    db.execute("INSERT INTO areas (name) VALUES (?)", (name,))


def list_areas_with_equipment_count(db):
    return db.execute(
        """
        SELECT a.id, a.name, COUNT(e.id) AS equipment_count
        FROM areas a LEFT JOIN equipment e ON e.area_id = a.id
        GROUP BY a.id ORDER BY a.name
        """
    ).fetchall()


def get_area(db, area_id):
    return db.execute("SELECT * FROM areas WHERE id = ?", (area_id,)).fetchone()


def list_equipment_for_area(db, area_id, active_only=False):
    query = """
        SELECT e.*, p.name AS provider_name FROM equipment e
        JOIN providers p ON p.id = e.provider_id
        WHERE e.area_id = ?
    """
    parameters = [area_id]
    if active_only:
        query += " AND e.status = ?"
        parameters.append("Activo")
    return db.execute(query + " ORDER BY e.name", parameters).fetchall()


# Proveedores
def list_providers(db):
    return db.execute("SELECT id, name FROM providers ORDER BY name").fetchall()


def insert_provider(db, name):
    db.execute("INSERT INTO providers (name) VALUES (?)", (name,))


def list_providers_with_equipment_count(db):
    return db.execute(
        """
        SELECT p.id, p.name, COUNT(e.id) AS equipment_count
        FROM providers p LEFT JOIN equipment e ON e.provider_id = p.id
        GROUP BY p.id ORDER BY p.name
        """
    ).fetchall()


def get_provider(db, provider_id):
    return db.execute(
        "SELECT * FROM providers WHERE id = ?", (provider_id,)
    ).fetchone()


def list_equipment_for_provider(db, provider_id):
    return db.execute(
        """
        SELECT e.*, a.name AS area_name FROM equipment e
        JOIN areas a ON a.id = e.area_id
        WHERE e.provider_id = ? ORDER BY e.name
        """,
        (provider_id,),
    ).fetchall()


# Inventario de equipos del proveedor COPISA
def list_copisa_equipment(db):
    return db.execute(
        "SELECT * FROM copisa_equipment ORDER BY brand, model, serial_number"
    ).fetchall()


def get_copisa_equipment(db, device_id):
    return db.execute(
        "SELECT * FROM copisa_equipment WHERE id = ?", (device_id,)
    ).fetchone()


def insert_copisa_equipment(db, values):
    cursor = db.execute(
        """
        INSERT INTO copisa_equipment
            (brand, model, ip_address, toner, location, copisa_id,
             connection_type, serial_number, status, port)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            values["brand"],
            values["model"],
            values["ip_address"],
            values["toner"],
            values["location"],
            values["copisa_id"],
            values["connection_type"],
            values["serial_number"],
            values["status"],
            values["port"],
        ),
    )
    return cursor.lastrowid


def update_copisa_equipment(db, device_id, values):
    db.execute(
        """
        UPDATE copisa_equipment
        SET brand = ?, model = ?, ip_address = ?, toner = ?, location = ?,
            copisa_id = ?, connection_type = ?, serial_number = ?, status = ?,
            port = ?
        WHERE id = ?
        """,
        (
            values["brand"],
            values["model"],
            values["ip_address"],
            values["toner"],
            values["location"],
            values["copisa_id"],
            values["connection_type"],
            values["serial_number"],
            values["status"],
            values["port"],
            device_id,
        ),
    )


def delete_copisa_equipment(db, device_id):
    db.execute("DELETE FROM copisa_equipment WHERE id = ?", (device_id,))


def insert_copisa_equipment_movement(
    db, device, username, action, details, created_at
):
    db.execute(
        """
        INSERT INTO copisa_equipment_movements
            (device_id, device_brand, device_model, ip_address, serial_number,
             location, username, action, details, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            device["id"],
            device["brand"],
            device["model"],
            device["ip_address"],
            device["serial_number"],
            device["location"],
            username,
            action,
            details,
            created_at,
        ),
    )


def list_copisa_equipment_movements(db):
    return db.execute(
        "SELECT * FROM copisa_equipment_movements ORDER BY id DESC"
    ).fetchall()


# Exportación y descarga de archivos
def list_equipment_for_export(db):
    return db.execute(
        """
        SELECT e.equipment_type, e.brand, e.model, e.ram, e.disk_space,
               e.storage_type, e.processor, e.generation, e.operating_system,
               e.serial_number, e.name, a.name AS area, e.assigned_to,
               e.warranty_expiration, e.invoice_number, p.name AS provider, e.status
        FROM equipment e
        JOIN areas a ON a.id = e.area_id
        JOIN providers p ON p.id = e.provider_id
        ORDER BY e.name
        """
    ).fetchall()


def get_attachment_status(db, filename):
    return db.execute(
        """
        SELECT status FROM equipment
        WHERE invoice_file = ? OR purchase_order_file = ? OR responsiva_file = ?
        """,
        (filename, filename, filename),
    ).fetchone()
