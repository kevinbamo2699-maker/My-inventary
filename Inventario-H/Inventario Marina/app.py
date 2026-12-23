import base64
import binascii
import hmac
import ipaddress
import struct
from io import BytesIO
from http.cookiejar import CookieJar
import os
import re
import secrets
import sqlite3
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.request import HTTPCookieProcessor, HTTPRedirectHandler, Request as UrlRequest, build_opener
import uuid
from datetime import date, datetime, timedelta
from functools import wraps
from pathlib import Path

from flask import (
    Flask,
    abort,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    send_from_directory,
    session,
    url_for,
)
from openpyxl import Workbook
import qrcode
from qrcode.image.svg import SvgPathImage
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

import queries


# Centralizamos rutas y valores permitidos para que el resto de la app los reutilice.
BASE_DIR = Path(__file__).resolve().parent
DATABASE = Path(os.environ.get("INVENTORY_DATABASE", BASE_DIR / "inventario.db"))
UPLOAD_FOLDER = Path(os.environ.get("INVENTORY_UPLOAD_FOLDER", BASE_DIR / "uploads"))
ALLOWED_ROLES = {"admin", "standard", "viewer"}
ROLE_LABELS = {
    "admin": "Administrador",
    "standard": "Estándar",
    "viewer": "Visualización",
}
EQUIPMENT_STATUSES = ("Activo", "En reparación", "Baja")
SERVICE_TYPES = (
    "Mantenimiento preventivo",
    "Mantenimiento correctivo",
    "Instalación o configuración",
    "Diagnóstico",
    "Limpieza",
    "Otros",
)
SERVICE_PRIORITIES = ("Alta", "Media", "Baja")
SERVICE_STATUSES = ("Activa", "Hecha", "Archivada")
EQUIPMENT_CONDITIONS = ("Operativo", "Con limitaciones", "Fuera de servicio")
ROOM_NUMBERS = (
    "101", "102", "103", "104", "105", "106", "107", "108", "109", "110",
    "111", "112", "114", "206", "208", "209", "210", "211",
)
ROOM_INSPECTION_STATUSES = ("Funciona", "No funciona", "No aplica")
ROOM_INSPECTION_FIELDS = (
    ("emergency_room_status", "Llamado de emergencia — habitación"),
    ("emergency_bath_status", "Llamado de emergencia — baño"),
    ("tv_status", "TV"),
    ("tv_remote_status", "Control de TV"),
    ("base_phone_status", "Teléfono de base"),
)
MAX_ROOM_OBSERVATIONS_LENGTH = 2000
MAX_EQUIPMENT_NOTES_LENGTH = 2000
MAX_SUPERVISOR_NAME_LENGTH = 120
MAX_ROOM_SIGNATURE_BYTES = 256 * 1024
MIN_PASSWORD_LENGTH = 8

app = Flask(__name__)
secret_key = os.environ.get("SECRET_KEY", "").strip()
if not secret_key:
    secret_key_path = BASE_DIR / ".flask_secret_key"
    try:
        secret_key = secret_key_path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        secret_key = secrets.token_hex(32)
        secret_key_path.write_text(secret_key + "\n", encoding="utf-8")
app.config["SECRET_KEY"] = secret_key
app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER


def get_db():
    """Abre una conexión SQLite y la reutiliza durante la solicitud actual."""
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
        queries.enable_foreign_keys(g.db)
    return g.db


def initialize_database():
    """Crea las tablas necesarias y agrega columnas sin borrar datos existentes."""
    UPLOAD_FOLDER.mkdir(exist_ok=True)
    db = sqlite3.connect(DATABASE)
    try:
        queries.initialize_schema(db)
        db.commit()
    finally:
        db.close()


@app.before_request
def prepare_request():
    """Valida que cada formulario enviado venga de una sesión legítima."""
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    if request.method == "POST":
        submitted = request.form.get("csrf_token", "")
        if not submitted and request.is_json:
            payload = request.get_json(silent=True) or {}
            submitted = payload.get("csrf_token", "")
        if not hmac.compare_digest(session["csrf_token"], submitted):
            abort(400, description="La solicitud no pasó la validación de seguridad.")


@app.teardown_appcontext
def close_db(_error=None):
    """Cierra la conexión al terminar la solicitud para liberar SQLite."""
    db = g.pop("db", None)
    if db is not None:
        db.close()


@app.context_processor
def template_values():
    """Hace disponible el token CSRF en todos los formularios HTML."""
    return {"csrf_token": session.get("csrf_token", "")}


def login_required(view):
    """Impide que una ruta se use sin iniciar sesión."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.get("user") is None:
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped


def roles_required(*roles):
    """Permite una ruta solo a usuarios autenticados con alguno de estos roles."""
    def decorator(view):
        @wraps(view)
        @login_required
        def wrapped(*args, **kwargs):
            if g.user["role"] not in roles:
                abort(403)
            return view(*args, **kwargs)

        return wrapped

    return decorator


@app.before_request
def load_user():
    """Carga el usuario de la sesión para usar su rol en rutas y plantillas."""
    user_id = session.get("user_id")
    user = queries.get_user_by_id(get_db(), user_id) if user_id else None
    g.user = user if user and user["is_active"] else None


def get_equipment(equipment_id):
    """Obtiene el equipo junto con los nombres legibles de su área y proveedor."""
    return queries.get_equipment(get_db(), equipment_id)


def record_equipment_movement(db, equipment_id, equipment, username, action, details):
    """Guarda el actor y una copia de identificación del equipo para el historial."""
    queries.insert_equipment_movement(
        db,
        equipment_id,
        equipment,
        username,
        action,
        details,
        datetime.now().astimezone().isoformat(timespec="seconds"),
    )


def describe_equipment_changes(item, values):
    """Compara el equipo anterior con el formulario y resume solo los cambios."""
    db = get_db()
    changes = []
    field_labels = (
        ("name", "Nombre"),
        ("notes", "Notas y observaciones"),
        ("model", "Modelo"),
        ("equipment_type", "Tipo de equipo"),
        ("brand", "Marca"),
        ("ram", "RAM"),
        ("disk_space", "Espacio de disco"),
        ("storage_type", "Tipo de almacenamiento"),
        ("processor", "Procesador"),
        ("generation", "Generación"),
        ("operating_system", "Sistema operativo"),
        ("serial_number", "Número de serie"),
        ("warranty_expiration", "Vencimiento de garantía"),
        ("invoice_number", "Número de factura"),
        ("assigned_to", "Persona asignada"),
        ("status", "Estatus"),
        ("retirement_reason", "Motivo de baja"),
        ("por_contrato", "Por contrato"),
    )
    for field, label in field_labels:
        old_value = item[field]
        new_value = values[field]
        if old_value != new_value:
            changes.append(f"{label}: {old_value or '—'} → {new_value or '—'}")
    if item["entry_date"] != values["entry_date"]:
        changes.append("Fecha de ingreso actualizada")

    related_fields = (
        ("area_id", "area_name", "Área", "areas"),
        ("provider_id", "provider_name", "Proveedor", "providers"),
    )
    for field, old_name, label, table in related_fields:
        new_id = values[field]
        if item[field] != new_id:
            new_name = queries.get_catalog_name(db, table, new_id)
            changes.append(f"{label}: {item[old_name]} → {new_name}")

    if item["purchase_order_file"] != values["purchase_order_file"]:
        changes.append("Orden de compra: archivo actualizado")
    if item["responsiva_file"] != values["responsiva_file"]:
        changes.append("Responsiva de equipo: archivo actualizado")
    return changes


def equipment_choices():
    """Carga las áreas y proveedores que se muestran en los selectores."""
    db = get_db()
    return {
        "areas": queries.list_areas(db),
        "providers": queries.list_providers(db),
    }


def is_valid_email(email):
    """Acepta un correo con una estructura básica y fácil de reconocer."""
    return bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email))


def password_error(password):
    """Devuelve el motivo de rechazo si la contraseña incumple la política."""
    if len(password) < MIN_PASSWORD_LENGTH:
        return "La contraseña debe tener al menos 8 caracteres."
    for index in range(len(password) - 3):
        digits = password[index:index + 4]
        if digits.isdigit():
            values = [int(digit) for digit in digits]
            if all(right - left == 1 for left, right in zip(values, values[1:])):
                return "La contraseña no puede contener 4 números consecutivos."
            if all(left - right == 1 for left, right in zip(values, values[1:])):
                return "La contraseña no puede contener 4 números consecutivos."
    return None


def record_user_movement(db, user_id, target, action, details):
    """Guarda el usuario afectado, quién hizo el cambio y su descripción."""
    queries.insert_user_movement(
        db,
        user_id,
        target,
        g.user["username"] if g.get("user") else target["username"],
        action,
        details,
        datetime.now().astimezone().isoformat(timespec="seconds"),
    )


def user_changes(before, after, password_changed=False):
    """Resume los datos del perfil que realmente se modificaron."""
    changes = []
    for field, label in (("username", "Usuario"), ("email", "Correo"), ("role", "Permisos")):
        old_value = before[field]
        new_value = after[field]
        if old_value != new_value:
            if field == "role":
                old_value = ROLE_LABELS[old_value]
                new_value = ROLE_LABELS[new_value]
            changes.append(f"{label}: {old_value or '—'} → {new_value or '—'}")
    if password_changed:
        changes.append("Contraseña actualizada")
    return changes


def would_remove_last_active_admin(db, target):
    """Evita que una edición o baja deje el sistema sin administrador activo."""
    if target["role"] != "admin":
        return False
    active_admins = queries.count_admins(db)
    return active_admins <= (1 if target["is_active"] else 0)


def save_pdf(field_name, current_file=None):
    """Valida un PDF subido y lo guarda con un nombre generado por la aplicación."""
    uploaded = request.files.get(field_name)
    if not uploaded or not uploaded.filename:
        return current_file
    original_name = secure_filename(uploaded.filename)
    if Path(original_name).suffix.lower() != ".pdf":
        raise ValueError("Solo se permiten archivos PDF.")
    if uploaded.mimetype != "application/pdf" and not original_name.lower().endswith(".pdf"):
        raise ValueError("El archivo debe ser un PDF.")
    if uploaded.stream.read(5) != b"%PDF-":
        raise ValueError("El contenido del archivo no parece ser un PDF válido.")
    uploaded.stream.seek(0)
    stored_name = f"{uuid.uuid4().hex}.pdf"
    uploaded.save(app.config["UPLOAD_FOLDER"] / stored_name)
    return stored_name


def read_equipment_form(existing=None, admin=True):
    """Valida el formulario; estándar solo puede cambiar asignación y notas."""
    choices = equipment_choices()
    if admin:
        model = request.form.get("model", "").strip()
        equipment_type = request.form.get("equipment_type", "").strip()
        brand = request.form.get("brand", "").strip()
        ram = request.form.get("ram", "").strip()
        disk_space = request.form.get("disk_space", "").strip()
        storage_type = request.form.get("storage_type", "").strip()
        processor = request.form.get("processor", "").strip()
        generation = request.form.get("generation", "").strip()
        operating_system = request.form.get("operating_system", "").strip()
        serial_number = request.form.get("serial_number", "").strip()
        entry_date = request.form.get("entry_date", "").strip()
        warranty_expiration = request.form.get("warranty_expiration", "").strip()
        invoice_number = request.form.get("invoice_number", "").strip()
        provider_id = request.form.get("provider_id", "")
        line_telephone = request.form.get("line_telephone", "").strip()
        imei = request.form.get("imei", "").strip()
        invoice_file = existing["invoice_file"] if existing else None
        purchase_order_file = existing["purchase_order_file"] if existing else None
        responsiva_file = existing["responsiva_file"] if existing else None
        por_contrato = existing["por_contrato"] if existing and "por_contrato" in existing.keys() else 0
    else:
        model = existing["model"]
        equipment_type = existing["equipment_type"]
        brand = existing["brand"]
        ram = existing["ram"]
        disk_space = existing["disk_space"]
        storage_type = existing["storage_type"]
        processor = existing["processor"]
        generation = existing["generation"]
        operating_system = existing["operating_system"]
        serial_number = existing["serial_number"]
        entry_date = existing["entry_date"]
        warranty_expiration = existing["warranty_expiration"]
        invoice_number = existing["invoice_number"]
        provider_id = existing["provider_id"]
        line_telephone = existing["line_telephone"] if "line_telephone" in existing.keys() else ""
        imei = existing["imei"] if "imei" in existing.keys() else ""
        invoice_file = existing["invoice_file"]
        purchase_order_file = existing["purchase_order_file"]
        responsiva_file = existing["responsiva_file"]
        por_contrato = existing["por_contrato"] if existing and "por_contrato" in existing.keys() else 0

    name = request.form.get("name", "").strip()
    existing_notes = (
        existing["notes"]
        if existing and "notes" in existing.keys()
        else ""
    )
    notes = request.form.get("notes", existing_notes).strip()
    area_id = request.form.get("area_id", "")
    if not area_id:
        submitted_area = request.form.get("area_search", "").strip().casefold()
        area_id = next(
            (
                str(area["id"])
                for area in choices["areas"]
                if area["name"].casefold() == submitted_area
            ),
            "",
        )
    assigned_to = request.form.get("assigned_to", "").strip()
    status = request.form.get("status", "")
    retirement_reason = request.form.get("retirement_reason", "").strip()

    if not name or not area_id or status not in EQUIPMENT_STATUSES:
        raise ValueError("Completa el nombre, el área y un estatus válido.")
    if len(notes) > MAX_EQUIPMENT_NOTES_LENGTH:
        raise ValueError("Las notas y observaciones no pueden superar 2000 caracteres.")
    if status == "Baja" and not retirement_reason:
        raise ValueError("Indica el motivo de baja del equipo.")
    if status != "Baja":
        retirement_reason = ""
    is_mobile = equipment_type.upper() in ("CELULARES", "TELEFONO")
    if is_mobile and (not line_telephone or not imei):
        raise ValueError("Para celulares captura la línea telefónica y el IMEI.")
    if not is_mobile:
        line_telephone = ""
        imei = ""
    if admin and (
        not model
        or not equipment_type
        or not brand
        or not ram
        or not disk_space
        or not storage_type
        or not processor
        or not generation
        or not operating_system
        or not serial_number
        or not entry_date
        or not warranty_expiration
        or not provider_id
    ):
        raise ValueError("Completa todos los campos obligatorios.")

    try:
        area_id = int(area_id)
        provider_id = int(provider_id) if admin else provider_id
    except ValueError:
        raise ValueError("Selecciona un área y proveedor válidos.") from None

    if not any(int(area["id"]) == area_id for area in choices["areas"]):
        raise ValueError("El área seleccionada no existe.")
    if admin and not any(int(provider["id"]) == provider_id for provider in choices["providers"]):
        raise ValueError("El proveedor seleccionado no existe.")
    if admin:
        try:
            date.fromisoformat(entry_date)
            date.fromisoformat(warranty_expiration)
        except ValueError:
            raise ValueError("La fecha de ingreso o de garantía no es válida.") from None
        purchase_order_file = save_pdf("purchase_order_file", purchase_order_file)
        responsiva_file = save_pdf("responsiva_file", responsiva_file)
        por_contrato = (
            1
            if equipment_type.casefold() == "celulares"
            and request.form.get("por_contrato") == "on"
            else 0
        )
    elif equipment_type.casefold() != "celulares":
        por_contrato = 0

    return {
        "model": model,
        "equipment_type": equipment_type,
        "brand": brand,
        "ram": ram,
        "disk_space": disk_space,
        "storage_type": storage_type,
        "processor": processor,
        "generation": generation,
        "operating_system": operating_system,
        "serial_number": serial_number,
        "name": name,
        "line_telephone": line_telephone,
        "imei": imei,
        "notes": notes,
        "area_id": area_id,
        "entry_date": entry_date,
        "warranty_expiration": warranty_expiration,
        "invoice_number": invoice_number,
        "invoice_file": invoice_file,
        "purchase_order_file": purchase_order_file,
        "responsiva_file": responsiva_file,
        "provider_id": provider_id,
        "assigned_to": assigned_to,
        "status": status,
        "retirement_reason": retirement_reason,
        "por_contrato": por_contrato,
    }


def read_room_inspection_form():
    room_number = request.form.get("room_number", "").strip()
    if room_number not in ROOM_NUMBERS:
        raise ValueError("Selecciona una habitación válida.")

    values = {
        field: request.form.get(field, "").strip()
        for field, _label in ROOM_INSPECTION_FIELDS
    }
    if any(value not in ROOM_INSPECTION_STATUSES for value in values.values()):
        raise ValueError("Selecciona un resultado válido para cada elemento.")

    observations = request.form.get("observations", "").strip()
    if len(observations) > MAX_ROOM_OBSERVATIONS_LENGTH:
        raise ValueError("Las observaciones no pueden superar 2000 caracteres.")

    supervisor_name = request.form.get("supervisor_name", "").strip()
    if not supervisor_name or len(supervisor_name) > MAX_SUPERVISOR_NAME_LENGTH:
        raise ValueError("Escribe el nombre de Supervisión de Enfermería (máximo 120 caracteres).")

    signature_data = request.form.get("signature_data", "")
    data_url_prefix = "data:image/png;base64,"
    if not signature_data.startswith(data_url_prefix):
        raise ValueError("Captura la firma dibujada de Supervisión de Enfermería.")
    encoded_signature = signature_data[len(data_url_prefix):]
    if len(encoded_signature) > ((MAX_ROOM_SIGNATURE_BYTES + 2) // 3) * 4:
        raise ValueError("La firma es demasiado grande; vuelve a dibujarla.")
    try:
        signature_png = base64.b64decode(encoded_signature, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("La firma dibujada no tiene un formato válido.") from None

    if (
        len(signature_png) < 33
        or not signature_png.startswith(b"\x89PNG\r\n\x1a\n")
        or signature_png[8:12] != b"\x00\x00\x00\r"
        or signature_png[12:16] != b"IHDR"
    ):
        raise ValueError("La firma dibujada no es una imagen PNG válida.")
    width, height = struct.unpack(">II", signature_png[16:24])
    if not (1 <= width <= 4096 and 1 <= height <= 2048):
        raise ValueError("La imagen de la firma tiene dimensiones no válidas.")
    if len(signature_png) > MAX_ROOM_SIGNATURE_BYTES:
        raise ValueError("La firma es demasiado grande; vuelve a dibujarla.")

    return {
        "room_number": room_number,
        **values,
        "observations": observations,
        "supervisor_name": supervisor_name,
        "signature_png": signature_png,
    }


def read_service_order_form(item):
    """Valida los datos operativos y devuelve una orden con sus materiales."""
    start_date = request.form.get("start_date", "").strip()
    end_date = request.form.get("end_date", "").strip()
    priority = request.form.get("priority", "")
    service_types = request.form.getlist("service_types")
    reported_failure = request.form.get("reported_failure", "").strip()
    diagnosis = request.form.get("diagnosis", "").strip()
    equipment_conditions = request.form.getlist("equipment_condition")
    recommendations = request.form.get("recommendations", "").strip()
    received_by = request.form.get("received_by", "").strip()
    received_signature = request.form.get("received_signature", "").strip()

    try:
        start = date.fromisoformat(start_date)
        end = date.fromisoformat(end_date)
    except ValueError:
        raise ValueError("Las fechas de inicio y término deben ser válidas.") from None
    if end < start:
        raise ValueError("La fecha de término no puede ser anterior a la fecha de inicio.")
    if priority not in SERVICE_PRIORITIES:
        raise ValueError("Selecciona una prioridad válida.")
    if not service_types or any(value not in SERVICE_TYPES for value in service_types):
        raise ValueError("Selecciona al menos un tipo de servicio válido.")
    if not reported_failure or not diagnosis:
        raise ValueError("Describe la falla reportada y el diagnóstico.")
    if (
        len(equipment_conditions) != 1
        or equipment_conditions[0] not in EQUIPMENT_CONDITIONS
    ):
        raise ValueError("Selecciona un único estado operativo para el equipo.")
    if not received_by:
        raise ValueError("Captura el nombre de quien recibió el equipo.")

    quantities = request.form.getlist("material_quantity")
    descriptions = request.form.getlist("material_description")
    materials = []
    for quantity, description in zip(quantities, descriptions):
        quantity = quantity.strip()
        description = description.strip()
        if not quantity and not description:
            continue
        try:
            quantity_value = int(quantity)
        except ValueError:
            raise ValueError("La cantidad de cada refacción o material debe ser un número entero.") from None
        if quantity_value <= 0 or not description:
            raise ValueError("Cada refacción o material requiere una cantidad mayor a cero y una descripción.")
        materials.append((quantity_value, description))

    db = get_db()
    technician_id = request.form.get("technician_user_id", "").strip()
    equipment_area_id = item["area_id"] if "area_id" in item.keys() else None
    if equipment_area_id is None:
        equipment_row = db.execute(
            "SELECT area_id FROM equipment WHERE id = ?", (item["id"],)
        ).fetchone()
        equipment_area_id = equipment_row["area_id"] if equipment_row else None
    technicians = (
        queries.list_users_for_maintenance_area(db, equipment_area_id)
        if equipment_area_id is not None
        else []
    )
    allowed_ids = {str(row["id"]) for row in technicians}
    if technician_id and technician_id in allowed_ids:
        technician = next(row for row in technicians if str(row["id"]) == technician_id)
    else:
        technician = next(
            (row for row in technicians if row["id"] == g.user["id"]),
            technicians[0] if technicians else g.user,
        )

    return {
        "equipment_id": item["id"],
        "equipment_type": item["equipment_type"],
        "brand": item["brand"],
        "model": item["model"],
        "serial_number": item["serial_number"],
        "area_name": item["area_name"],
        "assigned_to": item["assigned_to"],
        "equipment_status": item["status"],
        "equipment_name": item["name"],
        "start_date": start_date,
        "end_date": end_date,
        "duration_days": (end - start).days,
        "priority": priority,
        "service_types": "\n".join(service_types),
        "reported_failure": reported_failure,
        "diagnosis": diagnosis,
        "equipment_condition": equipment_conditions[0],
        "recommendations": recommendations,
        "technician_user_id": technician["id"],
        "technician_name": technician["username"],
        "usuario_asignado_id": technician["id"],
        "area_id": equipment_area_id,
        "fecha_programada": request.form.get("fecha_programada", "").strip() or None,
        "received_by": received_by,
        "received_signature": received_signature,
        "materials": materials,
    }


def record_service_order_movement(db, order, action, details):
    """Registra quién realizó una acción sobre una orden de servicio."""
    queries.insert_service_order_movement(
        db,
        order["id"],
        order["folio"],
        g.user["username"],
        action,
        details,
        datetime.now().astimezone().isoformat(timespec="seconds"),
    )


def describe_service_order_changes(order, values, materials):
    changes = []
    field_labels = (
        ("start_date", "Fecha de inicio"),
        ("end_date", "Fecha de término"),
        ("priority", "Prioridad"),
        ("service_types", "Tipo de servicio"),
        ("reported_failure", "Falla reportada"),
        ("diagnosis", "Diagnóstico"),
        ("equipment_condition", "Estado del equipo"),
        ("recommendations", "Recomendaciones"),
        ("received_by", "Recibido por"),
    )
    for field, label in field_labels:
        if order[field] != values[field]:
            changes.append(f"{label} actualizado")
    current_materials = [
        (row["quantity"], row["description"])
        for row in queries.list_service_order_materials(get_db(), order["id"])
    ]
    if current_materials != materials:
        changes.append("Refacciones y materiales actualizados")
    return changes


@app.route("/setup", methods=["GET", "POST"])
def setup():
    """Permite crear el primer administrador; después la ruta deja de estar disponible."""
    db = get_db()
    if queries.count_users(db):
        return redirect(url_for("login"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        password_problem = password_error(password)
        if not re.fullmatch(r"[\w.@+-]{3,50}", username) or not is_valid_email(email):
            flash("Usa un usuario válido y un correo electrónico válido.", "danger")
        elif password_problem:
            flash(password_problem, "danger")
        else:
            try:
                queries.create_user(
                    db, username, email, generate_password_hash(password), "admin"
                )
                target = queries.get_user_by_username(db, username)
                record_user_movement(
                    db,
                    target["id"],
                    target,
                    "Alta",
                    "Cuenta administradora inicial creada.",
                )
                db.commit()
                flash("Administrador creado. Ya puedes iniciar sesión.", "success")
                return redirect(url_for("login"))
            except sqlite3.IntegrityError:
                flash("Ese usuario o correo ya está registrado.", "danger")
    return render_template("setup.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    """Comprueba la contraseña y guarda el identificador de usuario en la sesión."""
    db = get_db()
    if queries.count_users(db) == 0:
        return redirect(url_for("setup"))
    if request.method == "POST":
        user = queries.get_user_by_username(
            db, request.form.get("username", "").strip()
        )
        if user and check_password_hash(user["password_hash"], request.form.get("password", "")):
            session.clear()
            session["user_id"] = user["id"]
            session["csrf_token"] = secrets.token_hex(32)
            return redirect(url_for("equipment_dashboard"))
        flash("Usuario o contraseña incorrectos.", "danger")
    return render_template("login.html")


@app.post("/logout")
@login_required
def logout():
    """Termina la sesión actual."""
    session.clear()
    return redirect(url_for("login"))


@app.get("/")
@login_required
def index():
    """Muestra todos los equipos o, para visualización, solo los activos."""
    search_term = request.args.get("q", "").strip()
    db = get_db()
    all_equipment = list(
        queries.list_equipment(db, active_only=g.user["role"] == "viewer")
    )
    equipment = list(all_equipment)
    filter_values = {
        "area": request.args.get("filter_area", "").strip(),
        "type": request.args.get("filter_type", "").strip(),
        "brand": request.args.get("filter_brand", "").strip(),
        "entry_from": request.args.get("entry_from", "").strip(),
        "entry_to": request.args.get("entry_to", "").strip(),
        "expiration_from": request.args.get("expiration_from", "").strip(),
        "expiration_to": request.args.get("expiration_to", "").strip(),
        "status": request.args.get("filter_status", "").strip(),
        "assigned": request.args.get("filter_assigned", "").strip(),
    }
    if search_term:
        needle = search_term.casefold()
        equipment = [
            item for item in equipment
            if needle in str(item["name"] or "").casefold()
            or needle in str(item["serial_number"] or "").casefold()
        ]
    if filter_values["area"]:
        equipment = [item for item in equipment if str(item["area_id"]) == filter_values["area"]]
    if filter_values["type"]:
        equipment = [item for item in equipment if str(item["equipment_type"]).casefold() == filter_values["type"].casefold()]
    if filter_values["brand"]:
        equipment = [item for item in equipment if str(item["brand"]).casefold() == filter_values["brand"].casefold()]
    if filter_values["status"]:
        equipment = [item for item in equipment if str(item["status"]).casefold() == filter_values["status"].casefold()]
    if filter_values["assigned"]:
        needle = filter_values["assigned"].casefold()
        equipment = [item for item in equipment if needle in str(item["assigned_to"] or "").casefold()]
    if filter_values["entry_from"]:
        equipment = [item for item in equipment if str(item["entry_date"] or "") >= filter_values["entry_from"]]
    if filter_values["entry_to"]:
        equipment = [item for item in equipment if str(item["entry_date"] or "") <= filter_values["entry_to"]]
    if filter_values["expiration_from"]:
        equipment = [item for item in equipment if str(item["warranty_expiration"] or "") >= filter_values["expiration_from"]]
    if filter_values["expiration_to"]:
        equipment = [item for item in equipment if str(item["warranty_expiration"] or "") <= filter_values["expiration_to"]]

    filter_options = {
        "areas": db.execute("SELECT id, name FROM areas ORDER BY name").fetchall(),
        "types": db.execute("SELECT DISTINCT equipment_type FROM equipment WHERE TRIM(equipment_type) != '' ORDER BY equipment_type").fetchall(),
        "brands": db.execute("SELECT DISTINCT brand FROM equipment WHERE TRIM(brand) != '' ORDER BY brand").fetchall(),
        "statuses": EQUIPMENT_STATUSES,
    }
    has_filters = bool(search_term or any(filter_values.values()))
    return render_template(
        "index.html", equipment=equipment, search_term=search_term,
        filter_values=filter_values, filter_options=filter_options,
        has_filters=has_filters, all_equipment=all_equipment
    )


@app.get("/equipos/dashboard")
@login_required
def equipment_dashboard():
    """Presenta estadísticas generales y desgloses del inventario de equipos."""
    db = get_db()
    totals = db.execute(
        """
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN status = 'Activo' THEN 1 ELSE 0 END) AS active,
               SUM(CASE WHEN status = 'En reparación' THEN 1 ELSE 0 END) AS repair,
               SUM(CASE WHEN status = 'Baja' THEN 1 ELSE 0 END) AS retired
        FROM equipment
        """
    ).fetchone()
    contract = db.execute(
        """
        SELECT COUNT(*) AS total
        FROM equipment
        WHERE UPPER(TRIM(equipment_type)) = 'CELULARES' AND por_contrato = 1
        """
    ).fetchone()["total"]
    by_type = db.execute(
        """
        SELECT COALESCE(NULLIF(UPPER(TRIM(equipment_type)), ''), 'Sin tipo') AS label,
               COUNT(*) AS total,
               SUM(CASE WHEN status = 'Activo' THEN 1 ELSE 0 END) AS active,
               SUM(CASE WHEN status = 'En reparación' THEN 1 ELSE 0 END) AS repair,
               SUM(CASE WHEN status = 'Baja' THEN 1 ELSE 0 END) AS retired,
               SUM(CASE WHEN UPPER(TRIM(equipment_type)) = 'CELULARES' AND por_contrato = 1 THEN 1 ELSE 0 END) AS contract
        FROM equipment
        GROUP BY COALESCE(NULLIF(UPPER(TRIM(equipment_type)), ''), 'Sin tipo')
        ORDER BY label
        """
    ).fetchall()
    by_area = db.execute(
        """
        SELECT a.id AS id,
               a.name AS label,
               COUNT(e.id) AS total,
               SUM(CASE WHEN e.status = 'Activo' THEN 1 ELSE 0 END) AS active,
               SUM(CASE WHEN e.status = 'En reparación' THEN 1 ELSE 0 END) AS repair,
               SUM(CASE WHEN e.status = 'Baja' THEN 1 ELSE 0 END) AS retired
        FROM areas a
        LEFT JOIN equipment e ON e.area_id = a.id
        GROUP BY a.id, a.name
        HAVING COUNT(e.id) > 0
        ORDER BY a.name
        """
    ).fetchall()
    type_area_rows = db.execute(
        """
        SELECT COALESCE(NULLIF(UPPER(TRIM(e.equipment_type)), ''), 'Sin tipo') AS equipment_type,
               a.name AS area,
               COUNT(*) AS total
        FROM equipment e
        JOIN areas a ON a.id = e.area_id
        GROUP BY COALESCE(NULLIF(UPPER(TRIM(e.equipment_type)), ''), 'Sin tipo'), a.name
        """
    ).fetchall()
    matrix = {}
    for row in type_area_rows:
        matrix.setdefault(row["equipment_type"], {})[row["area"]] = row["total"]

    return render_template(
        "equipment_dashboard.html",
        totals=totals,
        contract=contract,
        by_type=by_type,
        by_area=by_area,
        matrix=matrix,
    )


def add_calendar_years(value, years):
    """Suma años calendario y ajusta aniversarios de 29 de febrero."""
    try:
        return value.replace(year=value.year + years)
    except ValueError:
        return value.replace(year=value.year + years, month=2, day=28)


def equipment_lifespan_status(item, today=None):
    """Calcula el semáforo de vida útil sin exponer la fecha de ingreso."""
    equipment_type = unicodedata.normalize(
        "NFKD", str(item.get("equipment_type") or "")
    ).encode("ascii", "ignore").decode("ascii").casefold().replace("-", " ")
    if "laptop" in equipment_type:
        useful_years, warning_years = 5, 3
    elif "all in one" in equipment_type:
        useful_years, warning_years = 8, 5
    elif "monitor" in equipment_type:
        useful_years, warning_years = 10, 7
    elif "tablet" in equipment_type or any(
        term in equipment_type
        for term in ("telefono", "celular", "smartphone", "smart phone", "phone")
    ):
        useful_years, warning_years = 5, 2
    else:
        return {"key": "unknown", "label": "Tipo sin regla de vida útil"}

    entry_date_value = item.get("entry_date")
    if not entry_date_value:
        return {"key": "unknown", "label": "Fecha de ingreso pendiente"}
    try:
        entry_date = date.fromisoformat(str(entry_date_value))
    except ValueError:
        return {"key": "unknown", "label": "Fecha de ingreso pendiente"}

    current_date = today or date.today()
    if current_date >= add_calendar_years(entry_date, useful_years):
        return {"key": "red", "label": "Vida útil cumplida"}
    if current_date >= add_calendar_years(entry_date, warning_years):
        return {"key": "yellow", "label": "Próximo al fin de vida útil"}
    return {"key": "green", "label": "Vida útil en rango"}


@app.get("/equipos/consulta-ubicacion")
@login_required
def equipment_area_view():
    """Permite consultar el inventario detallado de un área seleccionada."""
    db = get_db()
    areas = queries.list_areas(db)
    area_filter = request.args.get("area_id", "").strip()
    selected_area = None
    area_equipment = []
    if area_filter:
        try:
            selected_area_id = int(area_filter)
        except ValueError:
            abort(400)
        selected_area = queries.get_area(db, selected_area_id)
        if selected_area is None:
            abort(404)
        rows = queries.list_equipment_for_area(
            db, selected_area_id, active_only=g.user["role"] == "viewer"
        )
        for row in rows:
            item = dict(row)
            item["life_status"] = equipment_lifespan_status(item)
            area_equipment.append(item)

    return render_template(
        "equipment_area_view.html",
        areas=areas,
        selected_area=selected_area,
        area_equipment=area_equipment,
    )


@app.route("/habitaciones/verificacion", methods=["GET", "POST"])
@login_required
def room_inspections():
    db = get_db()
    can_create = g.user["role"] in ("admin", "standard")
    form_values = None
    selected_room = request.args.get("room", "").strip()

    if request.method == "POST":
        if not can_create:
            abort(403)
        try:
            values = read_room_inspection_form()
            values["created_by"] = g.user["username"]
            values["created_at"] = datetime.now().astimezone().isoformat(
                timespec="seconds"
            )
            queries.add_room_inspection(db, values)
            db.commit()
            flash("Verificación guardada correctamente.", "success")
            return redirect(
                url_for("room_inspections", room=values["room_number"])
            )
        except ValueError as error:
            flash(
                f"{error} Vuelve a dibujar la firma después de corregir el formulario.",
                "danger",
            )
            posted_room = request.form.get("room_number", "").strip()
            selected_room = posted_room if posted_room in ROOM_NUMBERS else ""
            form_values = {
                field: request.form.get(field, "")
                for field, _label in ROOM_INSPECTION_FIELDS
            }
            form_values["observations"] = request.form.get("observations", "")
            form_values["supervisor_name"] = request.form.get(
                "supervisor_name", ""
            )

    if selected_room and selected_room not in ROOM_NUMBERS:
        abort(404)

    inspections = []
    if selected_room:
        for row in queries.list_room_inspections(db, selected_room):
            inspection = dict(row)
            inspection["signature_base64"] = base64.b64encode(
                inspection.pop("signature_png")
            ).decode("ascii")
            inspections.append(inspection)

    return render_template(
        "room_inspections.html",
        rooms=ROOM_NUMBERS,
        inspection_counts=queries.list_room_inspection_counts(db),
        selected_room=selected_room,
        inspections=inspections,
        checklist_fields=ROOM_INSPECTION_FIELDS,
        status_options=ROOM_INSPECTION_STATUSES,
        can_create=can_create,
        form_values=form_values or {},
    )


def read_service_order_filters(args):
    """Lee los filtros del buscador de órdenes y descarta valores vacíos."""
    folio = args.get("folio", "").strip()[:80]
    equipment = args.get("equipment", "").strip()[:120]
    start_date = args.get("start_date", "").strip()
    end_date = args.get("end_date", "").strip()
    priority = args.get("priority", "").strip()
    service_type = args.get("service_type", "").strip()
    area_name = args.get("area", "").strip()
    status = args.get("status", "").strip()
    equipment_type = args.get("equipment_type", "").strip()

    if start_date:
        try:
            date.fromisoformat(start_date)
        except ValueError:
            start_date = ""
    if end_date:
        try:
            date.fromisoformat(end_date)
        except ValueError:
            end_date = ""
    if priority not in SERVICE_PRIORITIES:
        priority = ""
    if service_type not in SERVICE_TYPES:
        service_type = ""
    if status not in SERVICE_STATUSES:
        status = ""

    filters = {
        "folio": folio,
        "equipment": equipment,
        "start_date": start_date,
        "end_date": end_date,
        "priority": priority,
        "service_type": service_type,
        "area_name": area_name,
        "status": status,
        "equipment_type": equipment_type,
    }
    return {key: value for key, value in filters.items() if value}


def parse_service_order_ids(raw_ids):
    order_ids = []
    seen = set()
    for value in raw_ids:
        try:
            order_id = int(value)
        except (TypeError, ValueError):
            continue
        if order_id > 0 and order_id not in seen:
            seen.add(order_id)
            order_ids.append(order_id)
    return order_ids


def service_order_materials_text(db, order_id):
    materials = queries.list_service_order_materials(db, order_id)
    if not materials:
        return "—"
    return "; ".join(
        f"{material['quantity']} × {material['description']}" for material in materials
    )


def build_service_orders_workbook(db, orders):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Órdenes de servicio"
    sheet.append(
        [
            "Folio",
            "Equipo",
            "Número de serie",
            "Tipo de equipo",
            "Área asignada",
            "Fecha de inicio",
            "Fecha de término",
            "Duración (días)",
            "Prioridad",
            "Tipo de servicio",
            "Estatus",
            "Técnico",
            "Recibido por",
            "Falla reportada",
            "Diagnóstico",
            "Condición",
            "Materiales",
        ]
    )
    for order in orders:
        sheet.append(
            [
                order["folio"],
                order["equipment_name"],
                order["serial_number"],
                order["equipment_type"],
                order["area_name"],
                order["start_date"],
                order["end_date"],
                order["duration_days"],
                order["priority"],
                order["service_types"].replace("\n", ", "),
                order["status"],
                order["technician_name"],
                order["received_by"],
                order["reported_failure"],
                order["diagnosis"],
                order["equipment_condition"],
                service_order_materials_text(db, order["id"]),
            ]
        )
    sheet.freeze_panes = "A2"
    if sheet.max_row > 1:
        sheet.auto_filter.ref = sheet.dimensions
    for column in sheet.columns:
        letter = column[0].column_letter
        sheet.column_dimensions[letter].width = min(
            max(len(str(cell.value or "")) for cell in column) + 2, 36
        )
    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    return output


def build_service_orders_pdf(db, orders):
    import base64
    from xml.sax.saxutils import escape

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import (
        Image,
        PageBreak,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    output = BytesIO()
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "OrderTitle",
        parent=styles["Heading1"],
        fontSize=14,
        textColor=colors.HexColor("#073146"),
        spaceAfter=8,
    )
    label_style = ParagraphStyle(
        "OrderLabel",
        parent=styles["Normal"],
        fontSize=8,
        textColor=colors.HexColor("#36576c"),
        leading=11,
    )
    value_style = ParagraphStyle(
        "OrderValue",
        parent=styles["Normal"],
        fontSize=9,
        leading=12,
    )

    def text(value):
        return escape(str(value or "—"))

    word_label_style = ParagraphStyle(
        "WordLabel",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=8,
        leading=9,
    )
    word_value_style = ParagraphStyle(
        "WordValue",
        parent=styles["Normal"],
        fontSize=8,
        leading=9,
    )
    section_style = ParagraphStyle(
        "WordSection",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=9,
        alignment=1,
        leading=10,
    )

    def word_field(label, value):
        return Paragraph(f"<b>{text(label)}</b> {text(value)}", word_value_style)

    def word_table(rows, col_widths, style=None):
        table = Table(rows, colWidths=col_widths)
        commands = [
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 3),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ("TOPPADDING", (0, 0), (-1, -1), 2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ]
        if style:
            commands.extend(style)
        table.setStyle(TableStyle(commands))
        return table

    def section_heading(name):
        table = Table([[Paragraph(name, section_style)]], colWidths=[16.5 * cm])
        table.setStyle(TableStyle([
            ("BOX", (0, 0), (-1, -1), 0.5, colors.black),
            ("TOPPADDING", (0, 0), (-1, -1), 2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ]))
        return table

    def detail_flowables(order):
        flowables = []
        logo_path = Path(app.static_folder) / "hospital-joya-word.jpg"
        if not logo_path.exists():
            logo_path = Path(app.static_folder) / "logohjm.png"
        header_left = Image(str(logo_path), width=3.2 * cm, height=1.9 * cm) if logo_path.exists() else ""
        header_title = Paragraph("ORDEN DE SERVICIO", ParagraphStyle(
            "WordTitle", parent=styles["Heading1"], fontName="Helvetica-Bold",
            fontSize=22, alignment=1, leading=24,
        ))
        header = Table([[header_left, header_title]], colWidths=[3.8 * cm, 12.7 * cm], hAlign="CENTER")
        header.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ]))
        flowables.extend([header, Spacer(1, 0.12 * cm), section_heading("DATOS DEL EQUIPO")])

        equipment_rows = [
            [word_field("Equipo:", order["equipment_name"]), word_field("Folio:", order["folio"])],
            [word_field("Marca:", order["brand"]), word_field("Fecha de Inicio:", order["start_date"])],
            [word_field("Modelo:", order["model"]), word_field("Fecha de Término:", order["end_date"])],
            [word_field("No. de Serie:", order["serial_number"]), word_field("Tiempo (hrs/min):", f"{order['duration_days']} día(s)")],
            [word_field("No. del Inventario:", ""), word_field("Prioridad:", f"{order['priority']}")],
            [word_field("Ubicación:", order["area_name"]), ""],
        ]
        equipment_table = word_table(equipment_rows, [8.25 * cm, 8.25 * cm])
        equipment_table.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.3, colors.grey),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ]))
        flowables.append(equipment_table)

        types = (order["service_types"] or "").lower()
        selected = lambda needle: "[X]" if needle in types else "[ ]"
        preventive = selected("preventivo")
        corrective = selected("correctivo")
        revision = "[X]" if "diagnóstico" in types or "limpieza" in types else "[ ]"
        installation = "[X]" if "instalación" in types or "configuración" in types else "[ ]"
        other = selected("otros")
        service_rows = [
            [Paragraph("Tipo de Servicio:", word_label_style), Paragraph(f"{preventive} Mantenimiento Preventivo", word_value_style), Paragraph(f"{revision} Revisión", word_value_style)],
            ["", Paragraph(f"{corrective} Mantenimiento Correctivo", word_value_style), Paragraph(f"{other} Otro:", word_value_style)],
            ["", "", Paragraph(f"{installation} Instalación", word_value_style)],
        ]
        service_table = word_table(service_rows, [3.8 * cm, 6.35 * cm, 6.35 * cm])
        service_table.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.3, colors.grey),
        ]))
        flowables.extend([Spacer(1, 0.08 * cm), service_table, Spacer(1, 0.08 * cm)])

        information_rows = [
            [Paragraph("<b>Situación Reportada</b>", word_label_style), Paragraph(text(order["reported_failure"]), word_value_style)],
            [Paragraph("<b>Situación Detectada</b>", word_label_style), Paragraph(text(order["diagnosis"]), word_value_style)],
            [Paragraph("<b>Descripción del Servicio realizado</b>", word_label_style), Paragraph(text(order["diagnosis"]), word_value_style)],
        ]
        information_table = word_table(information_rows, [4.8 * cm, 11.7 * cm])
        information_table.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.4, colors.black),
            ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#edf3f6")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        flowables.append(information_table)
        flowables.append(Spacer(1, 0.08 * cm))
        condition = order["equipment_condition"] or ""
        state_rows = [[
            Paragraph("Estado Final:", word_label_style),
            Paragraph(f"{'[X]' if condition == 'Operativo' else '[ ]'} Operativo", word_value_style),
            Paragraph(f"{'[X]' if condition == 'Con limitaciones' else '[ ]'} Con Fallas", word_value_style),
            Paragraph(f"{'[X]' if condition == 'Fuera de servicio' else '[ ]'} Fuera de Servicio", word_value_style),
        ]]
        flowables.append(word_table(state_rows, [3.0 * cm, 4.16 * cm, 4.16 * cm, 5.18 * cm]))
        recommendations = word_table(
            [[Paragraph("<b>Recomendaciones al Usuario</b>", word_label_style),
              Paragraph(text(order["recommendations"]), word_value_style)]],
            [4.8 * cm, 11.7 * cm],
        )
        recommendations.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.4, colors.black),
            ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#edf3f6")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ]))
        flowables.extend([
            Spacer(1, 0.08 * cm),
            recommendations,
            Spacer(1, 0.08 * cm),
            section_heading("REFACCIONES, MATERIAL, INSUMOS, ACCESORIOS UTILIZADOS"),
        ])

        materials = queries.list_service_order_materials(db, order["id"])
        material_rows = [[
            Paragraph("<b>Cantidad</b>", word_value_style),
            Paragraph("<b>Descripción</b>", word_value_style),
            Paragraph("<b>Cantidad</b>", word_value_style),
            Paragraph("<b>Descripción</b>", word_value_style),
            Paragraph("<b>Cantidad</b>", word_value_style),
            Paragraph("<b>Descripción</b>", word_value_style),
        ]]
        for start in range(0, max(len(materials), 1), 3):
            row = []
            for material_index in range(start, start + 3):
                if material_index < len(materials):
                    row.extend([Paragraph(text(materials[material_index]["quantity"]), word_value_style),
                                Paragraph(text(materials[material_index]["description"]), word_value_style)])
                else:
                    row.extend([Paragraph("", word_value_style), Paragraph("", word_value_style)])
            material_rows.append(row)
        material_table = word_table(material_rows, [1.1 * cm, 4.4 * cm, 1.1 * cm, 4.4 * cm, 1.1 * cm, 4.4 * cm])
        material_table.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.4, colors.black),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ]))
        flowables.append(material_table)

        received_signature = order["received_signature"] if "received_signature" in order.keys() else ""
        received_cell = [Paragraph(text(order["received_by"]), word_value_style)]
        if received_signature.startswith("data:image"):
            try:
                encoded = received_signature.split(",", 1)[1]
                received_cell.append(Image(BytesIO(base64.b64decode(encoded)), width=5.0 * cm, height=1.5 * cm))
            except (ValueError, base64.binascii.Error):
                pass
        signatures = [
            [Paragraph("<b>Realizó</b><br/><font size='7'>(Nombre y Firma)</font>", word_value_style),
             Paragraph("<b>Recibió</b><br/><font size='7'>(Nombre y Firma del Responsable de Área)</font>", word_value_style)],
            [Paragraph(text(order["technician_name"]), word_value_style),
             received_cell],
        ]
        signature_table = word_table(signatures, [8.25 * cm, 8.25 * cm])
        signature_table.setStyle(TableStyle([
            ("LINEABOVE", (0, 1), (-1, 1), 0.5, colors.black),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
        ]))
        flowables.extend([Spacer(1, 0.15 * cm), signature_table])
        return flowables

    if len(orders) == 1:
        document = SimpleDocTemplate(
            output,
            pagesize=letter,
            title="Orden de servicio",
            leftMargin=1.5 * cm,
            rightMargin=1.5 * cm,
            topMargin=1.5 * cm,
            bottomMargin=1.5 * cm,
        )
        document.build(detail_flowables(orders[0]))
    else:
        document = SimpleDocTemplate(
            output,
            pagesize=letter,
            title="Órdenes de servicio",
            leftMargin=1.5 * cm,
            rightMargin=1.5 * cm,
            topMargin=1.5 * cm,
            bottomMargin=1.5 * cm,
        )
        stories = []
        for index, order in enumerate(orders):
            stories.extend(detail_flowables(order))
            if index < len(orders) - 1:
                stories.append(PageBreak())
        document.build(stories)
    output.seek(0)
    return output


@app.get("/mantenimiento")
@login_required
def maintenance():
    """Muestra las órdenes de servicio activas, hechas y archivadas."""
    db = get_db()
    filters = read_service_order_filters(request.args)
    dashboard_area = request.args.get("dashboard_area", "").strip()
    if g.user["role"] == "standard":
        assigned_areas = [row["name"] for row in queries.list_user_maintenance_areas(db, g.user["id"])]
        allowed_area_names = assigned_areas
    else:
        allowed_area_names = None
    if g.user["role"] == "standard" and filters.get("area_name") not in (None, "", *allowed_area_names):
        filters.pop("area_name", None)
    dashboard = queries.service_order_dashboard(db, dashboard_area or None, allowed_area_names)
    if dashboard_area and dashboard_area not in dashboard["areas"]:
        dashboard_area = ""
        dashboard = queries.service_order_dashboard(db, None, allowed_area_names)
    filter_options = queries.list_service_order_filter_options(db)
    if allowed_area_names is not None:
        filter_options["areas"] = [area for area in filter_options["areas"] if area in allowed_area_names]
    filters_allowed = filters.copy()
    if g.user["role"] == "standard" and "area_name" not in filters_allowed:
        pass
    orders = queries.list_service_orders(db, filters_allowed, allowed_area_names)
    if allowed_area_names is None:
        area_counts = {
            row["area_name"]: row["total"]
            for row in db.execute(
                "SELECT COALESCE(NULLIF(area_name, ''), 'Sin asignar') AS area_name, COUNT(*) AS total FROM service_orders GROUP BY area_name"
            ).fetchall()
        }
    else:
        area_counts = {
            row["area_name"]: row["total"]
            for row in db.execute(
                "SELECT COALESCE(NULLIF(area_name, ''), 'Sin asignar') AS area_name, COUNT(*) AS total FROM service_orders WHERE area_name IN ({}) GROUP BY area_name".format(
                    ",".join("?" for _ in allowed_area_names)
                ),
                allowed_area_names,
            ).fetchall()
        } if allowed_area_names else {}
    return render_template(
        "maintenance.html",
        orders=orders,
        filters=filters,
        filter_options=filter_options,
        service_types=SERVICE_TYPES,
        priorities=SERVICE_PRIORITIES,
        statuses=SERVICE_STATUSES,
        dashboard=dashboard,
        dashboard_area=dashboard_area,
        assigned_area_names=allowed_area_names or [],
        area_counts=area_counts,
    )


def maintenance_allowed_areas(db):
    if g.user["role"] == "admin":
        return None
    return [
        row["name"] for row in queries.list_user_maintenance_areas(db, g.user["id"])
    ]


def removed_maintenance_progress_dashboard():
    db = get_db()
    areas = db.execute(
        "SELECT id, name FROM areas ORDER BY name"
    ).fetchall()
    allowed = maintenance_allowed_areas(db)
    area_filter = request.args.get("area", "").strip()
    if allowed is not None:
        areas = [area for area in areas if area["name"] in allowed]
    technicians = db.execute(
        "SELECT id, username FROM users WHERE is_active = 1 ORDER BY username"
    ).fetchall()
    return render_template(
        "maintenance_progress_dashboard.html",
        areas=areas,
        technicians=technicians,
        can_edit=g.user["role"] == "admin",
    )


def removed_maintenance_progress_api():
    OPTIMAL_THRESHOLD = 85
    RISK_THRESHOLD = 60
    db = get_db()
    period = request.args.get("period", "month")
    technician_id = request.args.get("technician", "").strip()
    today = date.today()
    if period == "week":
        start = today - timedelta(days=today.weekday())
        end = start + timedelta(days=6)
    elif period.startswith("month-week-"):
        try:
            week_number = int(period.rsplit("-", 1)[1])
        except ValueError:
            return jsonify(error="Semana no válida."), 400
        month_start = today.replace(day=1)
        start = month_start + timedelta(days=(week_number - 1) * 7)
        if start.month != today.month:
            start = today.replace(day=28)
        end = min(month_start + timedelta(days=week_number * 7 - 1), (month_start.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1))
        if start > end:
            return jsonify(summary={}, areas=[], technicians=[], error="La semana no existe en este mes.")
    elif period == "custom":
        try:
            start = date.fromisoformat(request.args.get("from", ""))
            end = date.fromisoformat(request.args.get("to", ""))
        except ValueError:
            return jsonify(error="Rango de fechas no válido."), 400
    else:
        start = today.replace(day=1)
        end = (start.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)

    allowed = maintenance_allowed_areas(db)
    where = ["date(COALESCE(o.fecha_programada, o.start_date)) BETWEEN date(?) AND date(?)"]
    params = [start.isoformat(), end.isoformat()]
    if allowed is not None:
        if not allowed:
            return jsonify(summary={}, areas=[], overdue=0)
        placeholders = ",".join("?" for _ in allowed)
        where.append(f"COALESCE(o.area_name, 'Sin asignar') IN ({placeholders})")
        params.extend(allowed)
    if technician_id:
        where.append("COALESCE(o.usuario_asignado_id, o.technician_user_id) = ?")
        params.append(int(technician_id))
    if area_filter:
        if allowed is not None and area_filter not in allowed:
            return jsonify(summary={}, areas=[], technicians=[], overdue=0)
        where.append("COALESCE(o.area_name, 'Sin asignar') = ?")
        params.append(area_filter)
    sql_where = "WHERE " + " AND ".join(where)
    rows = db.execute(
        f"""
        SELECT o.*, COALESCE(o.area_name, 'Sin asignar') AS resolved_area,
               COALESCE(o.usuario_asignado_id, o.technician_user_id) AS resolved_user
        FROM service_orders o
        {sql_where}
        """,
        params,
    ).fetchall()
    def completion_date(row):
        if row["fecha_completada"]:
            return str(row["fecha_completada"])[:10]
        if row["updated_at"]:
            return str(row["updated_at"])[:10]
        return None

    def metrics(subset):
        non_archived = [row for row in subset if row["status"] != "Archivada"]
        completed = [row for row in non_archived if row["status"] == "Hecha"]
        active = [row for row in non_archived if row["status"] != "Hecha"]
        overdue_rows = [row for row in active if row["fecha_programada"] and str(row["fecha_programada"]) < today.isoformat()]
        due_soon = [row for row in active if row["fecha_programada"] and today.isoformat() <= str(row["fecha_programada"]) <= (today + timedelta(days=2)).isoformat()]
        ontime = sum(1 for row in completed if completion_date(row) and row["fecha_programada"] and completion_date(row) <= str(row["fecha_programada"]))
        late = sum(1 for row in completed if completion_date(row) and row["fecha_programada"] and completion_date(row) > str(row["fecha_programada"]))
        denominator = sum(1 for row in completed) + len(overdue_rows)
        compliance = None if denominator == 0 else round((ontime / denominator) * 100)
        percent = round((len(completed) / len(non_archived)) * 100) if non_archived else 0
        if compliance is not None and compliance < RISK_THRESHOLD or overdue_rows:
            status, label = "red", "Atrasado / Crítico"
        elif compliance is not None and compliance >= OPTIMAL_THRESHOLD and not overdue_rows:
            status, label = "green", "En tiempo / Óptimo"
        elif (compliance is not None and RISK_THRESHOLD <= compliance < OPTIMAL_THRESHOLD) or due_soon:
            status, label = "amber", "En riesgo / Atención"
        else:
            status, label = "amber", "En riesgo / Atención"
        return {
            "percent": percent, "compliance": compliance, "ontime": ontime, "late": late,
            "overdue": len(overdue_rows), "active": len(active), "done": len(completed),
            "archived": len([row for row in subset if row["status"] == "Archivada"]),
            "status": status, "label": label,
        }

    areas = []
    area_names = sorted({row["resolved_area"] or "Sin asignar" for row in rows})
    for area_name in area_names:
        subset = [row for row in rows if (row["resolved_area"] or "Sin asignar") == area_name]
        item = {"area": area_name, **metrics(subset)}
        technician_names = db.execute(
            """SELECT DISTINCT u.username FROM usuario_areas_mantenimiento ua JOIN users u ON u.id=ua.usuario_id
               JOIN areas a ON a.id=ua.area_id WHERE a.name=? ORDER BY u.username""",
            (area_name,),
        ).fetchall()
        item["technicians"] = [row["username"] for row in technician_names] or ["Sin asignar"]
        areas.append(item)

    technician_rows = []
    technician_names = sorted({(row["resolved_user"] or 0) for row in rows})
    for user_id in technician_names:
        subset = [row for row in rows if (row["resolved_user"] or 0) == user_id]
        name_row = db.execute("SELECT username FROM users WHERE id=?", (user_id,)).fetchone() if user_id else None
        item = {"technician_id": user_id, "technician": name_row["username"] if name_row else "Sin asignar", **metrics(subset)}
        technician_rows.append(item)

    overdue = sum(item["overdue"] for item in areas)
    summary = {
        "equipment": db.execute(
            "SELECT COUNT(*) FROM equipment WHERE status != 'Baja'"
        ).fetchone()[0],
        "active": sum(item["active"] for item in areas),
        "done": sum(item["done"] for item in areas),
        "overdue": overdue,
    }
    return jsonify(summary=summary, areas=areas, technicians=technician_rows)


@app.get("/mantenimiento/calendario")
@login_required
def maintenance_calendar():
    db = get_db()
    allowed = maintenance_allowed_areas(db)
    areas = db.execute("SELECT id, name FROM areas ORDER BY name").fetchall()
    if allowed is not None:
        areas = [area for area in areas if area["name"] in allowed]
    equipment = db.execute(
        """
        SELECT e.id, e.name, e.area_id, COALESCE(e.serial_number,'') AS serial_number,
               a.name AS area_name
        FROM equipment e JOIN areas a ON a.id=e.area_id
        ORDER BY e.name
        """
    ).fetchall()
    if allowed is not None:
        allowed_ids = {area["id"] for area in areas}
        equipment = [row for row in equipment if row["area_id"] in allowed_ids]
    technicians_by_area = {}
    for area in areas:
        technicians_by_area[str(area["id"])] = [
            {"id": row["id"], "username": row["username"]}
            for row in queries.list_users_for_maintenance_area(db, area["id"])
        ]
    return render_template(
        "maintenance_calendar.html",
        areas=areas,
        equipment=equipment,
        can_edit=g.user["role"] == "admin",
        technicians_by_area=technicians_by_area,
        all_technicians=[
            {"id": row["id"], "username": row["username"]}
            for row in db.execute(
                "SELECT id, username FROM users WHERE is_active=1 ORDER BY username"
            ).fetchall()
        ],
        service_types=SERVICE_TYPES,
    )


@app.get("/mantenimiento/api/calendario")
@login_required
def maintenance_calendar_api():
    db = get_db()
    allowed = maintenance_allowed_areas(db)
    month = request.args.get("month", date.today().strftime("%Y-%m"))
    try:
        first = date.fromisoformat(month + "-01")
    except ValueError:
        return jsonify(error="Mes no válido."), 400
    next_month = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
    params = [first.isoformat(), next_month.isoformat()]
    clauses = ["date(COALESCE(o.fecha_programada, o.start_date)) >= date(?)", "date(COALESCE(o.fecha_programada, o.start_date)) < date(?)"]
    if allowed is not None:
        if not allowed:
            return jsonify(events=[], pending_equipment=[])
        placeholders = ",".join("?" for _ in allowed)
        clauses.append(f"COALESCE(o.area_name, 'Sin asignar') IN ({placeholders})")
        params.extend(allowed)
    sql = f"""
        SELECT o.id, o.folio, o.equipment_name, o.area_name, o.status,
               COALESCE(o.usuario_asignado_id, o.technician_user_id) AS assigned_user_id,
               COALESCE(o.fecha_programada, o.start_date) AS scheduled_date,
               u.username AS technician_name
        FROM service_orders o
        LEFT JOIN users u ON u.id = COALESCE(o.usuario_asignado_id, o.technician_user_id)
        WHERE {' AND '.join(clauses)}
        ORDER BY scheduled_date
    """
    events = [{
        "id": row["id"], "folio": row["folio"], "equipment": row["equipment_name"] or "Sin asignar",
        "area": row["area_name"] or "Sin asignar", "status": row["status"] or "Activa",
        "assigned_user_id": row["assigned_user_id"], "technician": row["technician_name"] or "Sin asignar",
        "date": str(row["scheduled_date"])[:10],
    } for row in db.execute(sql, params).fetchall()]
    pending = db.execute("""
        SELECT e.id, e.name, e.area_id, a.name AS area_name
        FROM equipment e JOIN areas a ON a.id=e.area_id
        WHERE NOT EXISTS (
            SELECT 1 FROM service_orders o WHERE o.equipment_id=e.id AND o.status!='Archivada'
        ) ORDER BY e.name
    """).fetchall()
    pending_equipment = [{
        "id": row["id"], "name": row["name"], "area_id": row["area_id"], "area": row["area_name"]
    } for row in pending if allowed is None or row["area_name"] in allowed]
    return jsonify(events=events, pending_equipment=pending_equipment)


@app.post("/mantenimiento/api/calendario/programar")
@roles_required("admin")
def maintenance_calendar_schedule():
    db = get_db()
    data = request.get_json(silent=True) or request.form
    area_ids = data.get("area_ids") or []
    equipment_ids = data.get("equipment_ids") or []
    if not isinstance(area_ids, list):
        area_ids = [str(area_ids)]
    if not isinstance(equipment_ids, list):
        equipment_ids = [str(equipment_ids)]
    area_ids = [str(value).strip() for value in area_ids if str(value).strip()]
    equipment_ids = [str(value).strip() for value in equipment_ids if str(value).strip()]
    if not area_ids:
        return jsonify(error="Selecciona al menos un área."), 400
    if not equipment_ids:
        return jsonify(error="Selecciona al menos un equipo de cómputo."), 400
    scheduled_date = data.get("fecha_programada", "").strip()
    technician_id = data.get("usuario_asignado_id", "").strip()
    service_type = data.get("service_type", "Mantenimiento preventivo").strip()
    observations = data.get("observations", "").strip()
    status = data.get("status", "Activa").strip() or "Activa"
    if status not in SERVICE_STATUSES:
        return jsonify(error="Estado inicial no válido."), 400
    if service_type not in SERVICE_TYPES:
        return jsonify(error="Tipo de mantenimiento no válido."), 400
    try:
        date.fromisoformat(scheduled_date)
    except ValueError:
        return jsonify(error="Fecha programada no válida."), 400
    technician = db.execute("SELECT id, username FROM users WHERE id=?", (technician_id,)).fetchone() if technician_id else None
    if technician_id and technician is None:
        return jsonify(error="El técnico seleccionado no existe."), 400
    created_ids = []
    for equipment_id in equipment_ids:
        equipment = db.execute(
            "SELECT e.*, a.name AS area_name FROM equipment e JOIN areas a ON a.id=e.area_id WHERE e.id=?",
            (equipment_id,),
        ).fetchone()
        if equipment is None:
            return jsonify(error=f"El equipo {equipment_id} no existe."), 404
        if str(equipment["area_id"]) not in area_ids:
            return jsonify(error=f"El equipo {equipment['name']} no pertenece a las áreas seleccionadas."), 400
        folio = queries.next_service_order_folio(db, scheduled_date.replace("-", ""))
        cursor = db.execute(
            """
            INSERT INTO service_orders
            (folio,equipment_id,equipment_type,brand,model,serial_number,area_name,assigned_to,
             equipment_status,equipment_name,start_date,end_date,duration_days,priority,
             service_types,reported_failure,diagnosis,equipment_condition,recommendations,
             technician_user_id,technician_name,received_by,received_signature,created_at,
             created_by,status,fecha_programada,area_id,usuario_asignado_id)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                folio,equipment["id"],equipment["equipment_type"],equipment["brand"],equipment["model"],
                equipment["serial_number"],equipment["area_name"],equipment["assigned_to"] or "",
                equipment["status"],equipment["name"],scheduled_date,scheduled_date,0,"Media",
                service_type, observations, observations, "Operativo", observations,
                technician["id"] if technician else None,technician["username"] if technician else "Sin asignar",
                "", "",datetime.now().astimezone().isoformat(timespec="seconds"),g.user["username"],
                status,scheduled_date,equipment["area_id"],technician["id"] if technician else None,
            ),
        )
        created_ids.append(cursor.lastrowid)
    db.commit()
    return jsonify(ok=True, order_ids=created_ids)


@app.post("/mantenimiento/api/calendario/<int:order_id>/cancelar")
@roles_required("admin")
def maintenance_calendar_cancel(order_id):
    db = get_db()
    data = request.get_json(silent=True) or request.form
    mode = str(data.get("mode", "cancel")).lower()
    order = queries.get_service_order(db, order_id)
    if order is None:
        return jsonify(error="Programación no encontrada."), 404
    if mode == "delete":
        queries.delete_service_order(db, order_id)
    else:
        queries.set_service_order_status(db, order_id, "Archivada")
    db.commit()
    return jsonify(ok=True)


@app.post("/mantenimiento/api/calendario/<int:order_id>")
@roles_required("admin")
def maintenance_calendar_update(order_id):
    db = get_db()
    data = request.get_json(silent=True) or request.form
    order = queries.get_service_order(db, order_id)
    if order is None:
        return jsonify(error="Orden no encontrada."), 404
    scheduled_date = data.get("fecha_programada", "").strip()
    if scheduled_date:
        try:
            date.fromisoformat(scheduled_date)
        except ValueError:
            return jsonify(error="Fecha programada no válida."), 400
    technician_id = data.get("usuario_asignado_id", "").strip()
    update_technician = "usuario_asignado_id" in data
    status = data.get("status", "").strip()
    if status and status not in SERVICE_STATUSES:
        return jsonify(error="Estado no válido."), 400
    technician = db.execute("SELECT id, username FROM users WHERE id=?", (technician_id,)).fetchone() if technician_id else None
    if technician_id and technician is None:
        return jsonify(error="El técnico seleccionado no existe."), 400
    if status:
        queries.set_service_order_status(db, order_id, status)
    if update_technician:
        db.execute(
            """
            UPDATE service_orders SET fecha_programada=?,
            usuario_asignado_id=?, technician_user_id=?, technician_name=?,
            updated_at=? WHERE id=?
            """,
            (scheduled_date or None, technician["id"] if technician else None,
             technician["id"] if technician else None, technician["username"] if technician else "Sin asignar",
             datetime.now().astimezone().isoformat(timespec="seconds"), order_id),
        )
    else:
        db.execute(
            """
            UPDATE service_orders SET fecha_programada=?,
            updated_at=? WHERE id=?
            """,
            (scheduled_date or None, datetime.now().astimezone().isoformat(timespec="seconds"), order_id),
        )
    db.commit()
    return jsonify(ok=True)


@app.post("/mantenimiento/ordenes/exportar")
@login_required
def service_orders_export():
    """Exporta las órdenes seleccionadas a Excel o PDF."""
    export_format = request.form.get("export_format", "").strip().lower()
    order_ids = parse_service_order_ids(request.form.getlist("order_ids"))
    if export_format not in {"xlsx", "pdf"}:
        abort(400, description="El formato de exportación no es válido.")
    if not order_ids:
        flash("Selecciona al menos una orden de servicio para exportar.", "danger")
        return redirect(url_for("maintenance"))
    db = get_db()
    orders = queries.list_service_orders_by_ids(db, order_ids)
    if g.user["role"] == "standard":
        assigned_areas = {
            row["name"]
            for row in queries.list_user_maintenance_areas(db, g.user["id"])
        }
        orders = [order for order in orders if order["area_name"] in assigned_areas]
    if not orders:
        flash("No se encontraron las órdenes seleccionadas.", "danger")
        return redirect(url_for("maintenance"))
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    if export_format == "xlsx":
        output = build_service_orders_workbook(db, orders)
        return send_file(
            output,
            as_attachment=True,
            download_name=f"ordenes-servicio-{stamp}.xlsx",
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    output = build_service_orders_pdf(db, orders)
    return send_file(
        output,
        as_attachment=True,
        download_name=f"ordenes-servicio-{stamp}.pdf",
        mimetype="application/pdf",
    )


@app.get("/mantenimiento/ordenes/<int:service_order_id>/exportar.<fmt>")
@login_required
def service_order_export(service_order_id, fmt):
    """Exporta una sola orden de servicio a Excel o PDF."""
    fmt = fmt.lower()
    if fmt not in {"xlsx", "pdf"}:
        abort(404)
    db = get_db()
    orders = queries.list_service_orders_by_ids(db, [service_order_id])
    if not orders:
        abort(404)
    if g.user["role"] == "standard":
        assigned_areas = {
            row["name"]
            for row in queries.list_user_maintenance_areas(db, g.user["id"])
        }
        if orders[0]["area_name"] not in assigned_areas:
            abort(404)
    folio = orders[0]["folio"].replace("/", "-")
    if fmt == "xlsx":
        return send_file(
            build_service_orders_workbook(db, orders),
            as_attachment=True,
            download_name=f"{folio}.xlsx",
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    return send_file(
        build_service_orders_pdf(db, orders),
        as_attachment=True,
        download_name=f"{folio}.pdf",
        mimetype="application/pdf",
    )


@app.route("/mantenimiento/equipos/<int:equipment_id>/orden", methods=["GET", "POST"])
@roles_required("admin", "standard")
def service_order_create(equipment_id):
    """Crea una orden de servicio a partir de los datos actuales del equipo."""
    item = get_equipment(equipment_id)
    if item is None:
        abort(404)

    db = get_db()
    if g.user["role"] == "standard":
        assigned_areas = {
            row["name"]
            for row in queries.list_user_maintenance_areas(db, g.user["id"])
        }
        if item["area_name"] not in assigned_areas:
            abort(404)
    folio = queries.next_service_order_folio(db, date.today().isoformat().replace("-", ""))
    if request.method == "POST":
        try:
            values = read_service_order_form(item)
            values["folio"] = folio
            values["created_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
            values["created_by"] = g.user["username"]
            values["status"] = "Activa"
            materials = values.pop("materials")
            order_id = queries.insert_service_order(db, values)
            for quantity, description in materials:
                queries.insert_service_order_material(
                    db, order_id, quantity, description
                )
            order = queries.get_service_order(db, order_id)
            record_service_order_movement(
                db, order, "Creación", "Orden de servicio creada."
            )
            db.commit()
            flash(f"Orden de servicio {folio} creada correctamente.", "success")
            return redirect(url_for("maintenance"))
        except (ValueError, sqlite3.IntegrityError) as error:
            flash(
                str(error)
                if isinstance(error, ValueError)
                else "No fue posible guardar la orden de servicio.",
                "danger",
            )

    return render_template(
        "service_order_form.html",
        item=item,
        folio=folio,
        service_types=SERVICE_TYPES,
        priorities=SERVICE_PRIORITIES,
        conditions=EQUIPMENT_CONDITIONS,
        order=None,
        materials=[],
        maintenance_technicians=queries.list_users_for_maintenance_area(db, item["area_id"]),
        form_values=request.form if request.method == "POST" else None,
    )


@app.route("/mantenimiento/ordenes/<int:service_order_id>/editar", methods=["GET", "POST"])
@roles_required("admin", "standard")
def service_order_edit(service_order_id):
    """Edita los datos de servicio y permite actualizar el estado de la orden."""
    db = get_db()
    order = queries.get_service_order(db, service_order_id)
    if order is None:
        abort(404)
    if g.user["role"] == "standard":
        assigned_areas = {
            row["name"]
            for row in queries.list_user_maintenance_areas(db, g.user["id"])
        }
        if order["area_name"] not in assigned_areas:
            abort(404)
    equipment_snapshot = dict(order)
    equipment_snapshot["id"] = order["equipment_id"]
    equipment_snapshot["status"] = order["equipment_status"]
    equipment_snapshot["name"] = order["equipment_name"]

    if request.method == "POST":
        status_action = request.form.get("status_action")
        if status_action:
            status_by_action = {
                "done": ("Hecha", "Mantenimiento terminado."),
                "pending": ("Activa", "Orden marcada como activa/pendiente."),
                "cancel": ("Archivada", "Orden cancelada y archivada."),
            }
            if status_action not in status_by_action:
                abort(400)
            new_status, details = status_by_action[status_action]
            old_status = order["status"]
            queries.set_service_order_status(db, service_order_id, new_status)
            if old_status != new_status:
                record_service_order_movement(
                    db,
                    order,
                    "Cambio de estado",
                    f"Estatus: {old_status} → {new_status}. {details}",
                )
            db.commit()
            flash(f"Estatus de {order['folio']}: {new_status}.", "success")
            return redirect(url_for("service_order_edit", service_order_id=service_order_id))

        try:
            values = read_service_order_form(equipment_snapshot)
            materials = values.pop("materials")
            values["technician_user_id"] = order["technician_user_id"]
            values["technician_name"] = order["technician_name"]
            changes = describe_service_order_changes(order, values, materials)
            if changes:
                queries.update_service_order(db, service_order_id, values)
                queries.replace_service_order_materials(db, service_order_id, materials)
                record_service_order_movement(
                    db, order, "Edición", "; ".join(changes)
                )
            db.commit()
            flash(f"Orden de servicio {order['folio']} actualizada.", "success")
            return redirect(url_for("maintenance"))
        except (ValueError, sqlite3.IntegrityError) as error:
            flash(
                str(error)
                if isinstance(error, ValueError)
                else "No fue posible actualizar la orden de servicio.",
                "danger",
            )

    return render_template(
        "service_order_form.html",
        item=equipment_snapshot,
        order=order,
        folio=order["folio"],
        service_types=SERVICE_TYPES,
        priorities=SERVICE_PRIORITIES,
        conditions=EQUIPMENT_CONDITIONS,
        materials=queries.list_service_order_materials(db, service_order_id),
        form_values=request.form if request.method == "POST" else None,
    )


@app.post("/mantenimiento/ordenes/<int:service_order_id>/archivar")
@roles_required("admin", "standard")
def service_order_archive(service_order_id):
    """Archiva una orden sin eliminarla de la base de datos."""
    db = get_db()
    order = queries.get_service_order(db, service_order_id)
    if order is None:
        abort(404)
    if g.user["role"] == "standard":
        assigned_areas = {
            row["name"] for row in queries.list_user_maintenance_areas(db, g.user["id"])
        }
        if order["area_name"] not in assigned_areas:
            abort(404)
    if order["status"] != "Archivada":
        queries.set_service_order_status(db, service_order_id, "Archivada")
        record_service_order_movement(
            db,
            order,
            "Archivado",
            f"Estatus: {order['status']} → Archivada.",
        )
        db.commit()
        flash(f"Orden {order['folio']} archivada.", "success")
    else:
        flash(f"La orden {order['folio']} ya está archivada.", "info")
    return redirect(url_for("maintenance"))


@app.post("/mantenimiento/ordenes/<int:service_order_id>/eliminar")
@roles_required("admin")
def service_order_delete(service_order_id):
    """Registra la eliminación y luego borra físicamente la orden y sus materiales."""
    db = get_db()
    order = queries.get_service_order(db, service_order_id)
    if order is None:
        abort(404)
    record_service_order_movement(
        db,
        order,
        "Eliminación",
        "Orden de servicio eliminada físicamente de la base de datos.",
    )
    queries.delete_service_order(db, service_order_id)
    db.commit()
    flash(f"Orden {order['folio']} eliminada.", "success")
    return redirect(url_for("maintenance"))


@app.get("/mantenimiento/ordenes/<int:service_order_id>/historial")
@login_required
def service_order_history(service_order_id):
    """Muestra quién creó, editó, cambió el estado o eliminó la orden."""
    db = get_db()
    order = queries.get_service_order(db, service_order_id)
    if order is None:
        abort(404)
    if g.user["role"] == "standard":
        assigned_areas = {
            row["name"] for row in queries.list_user_maintenance_areas(db, g.user["id"])
        }
        if order["area_name"] not in assigned_areas:
            abort(404)
    movements = queries.list_service_order_movements(db, service_order_id)
    return render_template(
        "service_order_history.html", order=order, movements=movements
    )


@app.get("/administracion")
@roles_required("admin", "standard")
def administration():
    """Agrupa la gestión de usuarios y los catálogos bajo Administración."""
    return render_template("administration.html")


@app.get("/historial")
@roles_required("admin", "standard")
def movement_history():
    """Agrupa los movimientos y cuenta cuántos tiene cada número de serie."""
    groups = queries.list_equipment_movement_groups(get_db())
    return render_template(
        "history.html", groups=groups, movements=None, item=None
    )


@app.get("/equipos/<int:equipment_id>/historial")
@roles_required("admin", "standard")
def equipment_history(equipment_id):
    """Muestra los movimientos de un equipo que aún existe en el inventario."""
    item = get_equipment(equipment_id)
    if item is None:
        abort(404)
    movements = queries.list_movements_for_equipment(get_db(), equipment_id)
    return render_template(
        "history.html", groups=None, movements=movements, item=item,
        serial_number=item["serial_number"],
    )


@app.get("/historial/serie/<path:serial_number>")
@roles_required("admin", "standard")
def serial_history(serial_number):
    """Muestra juntos los movimientos que comparten número de serie."""
    movements = queries.list_movements_for_serial(get_db(), serial_number)
    if not movements:
        abort(404)
    return render_template(
        "history.html",
        groups=None,
        movements=movements,
        item=None,
        serial_number=serial_number,
    )


def equipment_qr_data(item):
    """Arma el texto legible que el teléfono obtiene al escanear el QR."""
    fields = (
        ("Equipo", item["name"]),
        ("Tipo de equipo", item["equipment_type"]),
        ("Marca", item["brand"]),
        ("Modelo", item["model"]),
        ("Número de serie", item["serial_number"]),
        ("RAM", item["ram"]),
        ("Espacio de disco", item["disk_space"]),
        ("Tipo de almacenamiento", item["storage_type"]),
        ("Procesador", item["processor"]),
        ("Generación", item["generation"]),
        ("Sistema operativo", item["operating_system"]),
        ("Área", item["area_name"]),
        ("Persona asignada", item["assigned_to"] or "Sin asignar"),
        ("Vencimiento de garantía", item["warranty_expiration"]),
        ("Número de factura", item["invoice_number"]),
        ("Proveedor", item["provider_name"]),
        ("Estatus", item["status"]),
    )
    return "Inventario Marina\n" + "\n".join(
        f"{label}: {value or '—'}" for label, value in fields
    )


@app.get("/equipos/<int:equipment_id>/qr")
@login_required
def equipment_qr(equipment_id):
    """Muestra el código QR y el resumen del equipo seleccionado."""
    item = get_equipment(equipment_id)
    if item is None or (
        g.user["role"] == "viewer" and item["status"] != "Activo"
    ):
        abort(404)
    return render_template("equipment_qr.html", item=item)


@app.get("/equipos/<int:equipment_id>/qr.svg")
@login_required
def equipment_qr_svg(equipment_id):
    """Genera una imagen SVG con los datos del equipo codificados en QR."""
    item = get_equipment(equipment_id)
    if item is None or (
        g.user["role"] == "viewer" and item["status"] != "Activo"
    ):
        abort(404)

    qr = qrcode.QRCode(
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=4,
    )
    qr.add_data(equipment_qr_data(item))
    qr.make(fit=True)
    image = qr.make_image(image_factory=SvgPathImage)
    output = BytesIO()
    image.save(output)
    output.seek(0)
    return send_file(
        output,
        mimetype="image/svg+xml",
        as_attachment=request.args.get("download") == "1",
        download_name=f"equipo-{secure_filename(item['serial_number'])}-qr.svg",
    )


@app.route("/equipos/nuevo", methods=["GET", "POST"])
@roles_required("admin", "standard")
def equipment_create():
    """Registra un equipo y, en la misma operación, su movimiento de alta."""
    choices = equipment_choices()
    if request.method == "POST":
        try:
            values = read_equipment_form(admin=True)
            db = get_db()
            equipment_id = queries.insert_equipment(db, values)
            record_equipment_movement(
                db,
                equipment_id,
                values,
                g.user["username"],
                "Alta",
                "Equipo dado de alta en el inventario.",
            )
            db.commit()
            flash("Equipo agregado correctamente.", "success")
            return redirect(url_for("index"))
        except (ValueError, sqlite3.IntegrityError) as error:
            flash(str(error) if isinstance(error, ValueError) else "El número de serie ya existe.", "danger")
    return render_template("equipment_form.html", item=None, choices=choices, is_admin=True)


@app.route("/equipos/<int:equipment_id>/editar", methods=["GET", "POST"])
@roles_required("admin", "standard")
def equipment_edit(equipment_id):
    """Actualiza el equipo y registra quién cambió cada dato."""
    item = get_equipment(equipment_id)
    if item is None:
        abort(404)
    is_admin = g.user["role"] == "admin"
    choices = equipment_choices()
    if request.method == "POST":
        try:
            values = read_equipment_form(existing=item, admin=is_admin)
            values["id"] = equipment_id
            db = get_db()
            changes = describe_equipment_changes(item, values)
            if is_admin:
                queries.update_equipment_admin(db, values)
            else:
                queries.update_equipment_standard(db, values)
            if changes:
                action = "Baja" if item["status"] != "Baja" and values["status"] == "Baja" else "Edición"
                record_equipment_movement(
                    db,
                    equipment_id,
                    values,
                    g.user["username"],
                    action,
                    "; ".join(changes),
                )
            db.commit()
            flash("Equipo actualizado.", "success")
            return redirect(url_for("index"))
        except (ValueError, sqlite3.IntegrityError) as error:
            flash(str(error) if isinstance(error, ValueError) else "El número de serie ya existe.", "danger")
    return render_template("equipment_form.html", item=item, choices=choices, is_admin=is_admin)


@app.post("/equipos/<int:equipment_id>/eliminar")
@roles_required("admin")
def equipment_delete(equipment_id):
    """Registra la eliminación antes de borrar el equipo y sus archivos adjuntos."""
    item = get_equipment(equipment_id)
    if item is None:
        abort(404)
    db = get_db()
    record_equipment_movement(
        db,
        equipment_id,
        item,
        g.user["username"],
        "Eliminación",
        (
            f"Equipo eliminado del inventario. Estatus: {item['status']}; "
            f"área: {item['area_name']}; "
            f"persona asignada: {item['assigned_to'] or '—'}."
        ),
    )
    queries.delete_equipment(db, equipment_id)
    db.commit()
    for filename in (
        item["invoice_file"],
        item["purchase_order_file"],
        item["responsiva_file"],
    ):
        if filename:
            (UPLOAD_FOLDER / filename).unlink(missing_ok=True)
    flash("Equipo eliminado.", "success")
    return redirect(url_for("index"))


@app.route("/areas", methods=["GET", "POST"])
@roles_required("admin")
def areas():
    """Permite dar de alta áreas y ver cuántos equipos están asignados."""
    db = get_db()
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        if not name:
            flash("El nombre del área es obligatorio.", "danger")
        else:
            try:
                queries.insert_area(db, name)
                db.commit()
                flash("Área agregada.", "success")
                return redirect(url_for("areas"))
            except sqlite3.IntegrityError:
                flash("Ya existe un área con ese nombre.", "danger")
    rows = queries.list_areas_with_equipment_count(db)
    return render_template("catalog.html", title="Áreas", rows=rows, kind="area")


@app.get("/areas/<int:area_id>")
@roles_required("admin")
def area_detail(area_id):
    """Lista los equipos que pertenecen al área seleccionada."""
    db = get_db()
    area = queries.get_area(db, area_id)
    if area is None:
        abort(404)
    equipment = queries.list_equipment_for_area(db, area_id)
    return render_template("catalog_detail.html", title="Área", entry=area, equipment=equipment)


@app.route("/proveedores", methods=["GET", "POST"])
@roles_required("admin")
def providers():
    """Permite dar de alta proveedores y contar sus equipos."""
    db = get_db()
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        if not name:
            flash("El nombre del proveedor es obligatorio.", "danger")
        else:
            try:
                queries.insert_provider(db, name)
                db.commit()
                flash("Proveedor agregado.", "success")
                return redirect(url_for("providers"))
            except sqlite3.IntegrityError:
                flash("Ya existe un proveedor con ese nombre.", "danger")
    rows = queries.list_providers_with_equipment_count(db)
    return render_template("catalog.html", title="Proveedores", rows=rows, kind="provider")


@app.get("/proveedores/<int:provider_id>")
@roles_required("admin")
def provider_detail(provider_id):
    """Lista los equipos que fueron comprados a este proveedor."""
    db = get_db()
    provider = queries.get_provider(db, provider_id)
    if provider is None:
        abort(404)
    equipment = queries.list_equipment_for_provider(db, provider_id)
    return render_template("catalog_detail.html", title="Proveedor", entry=provider, equipment=equipment)


COPISA_STATUSES = ("Activo", "Inactivo", "En mantenimiento")
COPISA_CONNECTION_TYPES = ("ETHERNET", "WiFi")
COPISA_TONER_NETWORKS = tuple(
    ipaddress.ip_network(f"10.1.{vlan}.0/24")
    for vlan in (101, 102, 103)
)
TONER_MODEL_PATH = "js/jssrc/model/startwlm/Hme_Toner.model.htm"
TONER_LEVEL_LIMIT = 256 * 1024


class NoPrinterRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, new_url):
        return None


def parse_kyocera_toner_model(model_html):
    """Convierte el modelo público de Kyocera en niveles de tóner legibles."""
    mode_match = re.search(
        r"_pp\.ColorOrMono\s*=\s*['\"](color|mono)['\"]", model_html
    )
    if mode_match is None:
        return {"levels": [], "error": "La impresora no proporcionó el tipo de tóner."}

    raw_levels = re.findall(
        r"Renaming\.push\(parseInt\(\s*['\"]([^'\"]*)['\"]\s*,\s*10\s*\)\)",
        model_html,
    )
    colors = ("Negro",) if mode_match.group(1) == "mono" else (
        "Negro", "Cian", "Magenta", "Amarillo"
    )
    if len(raw_levels) < len(colors):
        return {"levels": [], "error": "La impresora no proporcionó todos los niveles."}

    levels = []
    for color, raw_level in zip(colors, raw_levels):
        try:
            percent = int(raw_level)
        except ValueError:
            percent = None
        if percent is not None and not 0 <= percent <= 100:
            percent = None
        levels.append({"name": color, "percent": percent})
    return {"levels": levels, "error": None}


def read_printer_toner(ip_address):
    """Lee los porcentajes públicos de tóner de las impresoras autorizadas."""
    try:
        address = ipaddress.ip_address(ip_address)
    except ValueError:
        return {"levels": [], "error": "La dirección IP de la impresora no es válida."}
    if not any(
        address in network
        and address not in (network.network_address, network.broadcast_address)
        for network in COPISA_TONER_NETWORKS
    ):
        return {
            "levels": [],
            "error": "La consulta automática solo está habilitada para las redes "
            "10.1.101.0/24, 10.1.102.0/24 y 10.1.103.0/24.",
        }

    base_url = f"http://{address}/"
    opener = build_opener(
        HTTPCookieProcessor(CookieJar()),
        NoPrinterRedirectHandler(),
    )

    def fetch(path, referer=None):
        headers = {
            "User-Agent": "Mozilla/5.0",
            "Accept": "text/html,*/*",
        }
        if referer:
            headers["Referer"] = referer
        request = UrlRequest(base_url + path, headers=headers)
        with opener.open(request, timeout=5) as response:
            body = response.read(TONER_LEVEL_LIMIT + 1)
        if len(body) > TONER_LEVEL_LIMIT:
            raise ValueError("La respuesta de la impresora excede el tamaño permitido.")
        return body.decode("utf-8", "replace")

    try:
        fetch("")
        fetch("startwlm/Start_Wlm.htm", referer=base_url)
        model_html = fetch(TONER_MODEL_PATH, referer=base_url + "startwlm/Hme_Toner.htm")
    except HTTPError as error:
        return {"levels": [], "error": f"La impresora respondió con HTTP {error.code}."}
    except (URLError, TimeoutError, ValueError) as error:
        reason = getattr(error, "reason", error)
        return {"levels": [], "error": f"No se pudo consultar la impresora: {reason}"}

    return parse_kyocera_toner_model(model_html)


def copisa_template_values(devices, item=None):
    """Prepara lecturas de tóner y enlaces para los equipos COPISA."""
    toner_statuses = {
        device["id"]: read_printer_toner(device["ip_address"])
        for device in devices
    }
    low_toner_printers = []
    for device in devices:
        low_levels = [
            level
            for level in toner_statuses[device["id"]]["levels"]
            if level["percent"] is not None and level["percent"] < 15
        ]
        if low_levels:
            low_toner_printers.append({"device": device, "levels": low_levels})
    return {
        "areas": queries.list_areas(get_db()),
        "connection_types": COPISA_CONNECTION_TYPES,
        "selected_connection_type": (
            copisa_connection_type_value(item["connection_type"])
            if item
            else "ETHERNET"
        ),
        "toner_statuses": toner_statuses,
        "low_toner_printers": low_toner_printers,
        "printer_urls": {
            device["id"]: copisa_printer_url(device["ip_address"])
            for device in devices
        },
    }


def read_copisa_equipment_form(existing=None):
    """Valida los datos capturados para un equipo del inventario COPISA."""
    values = {
        "brand": request.form.get("brand", "").strip()[:100],
        "model": request.form.get("model", "").strip()[:120],
        "ip_address": request.form.get("ip_address", "").strip(),
        "toner": existing["toner"] if existing else "",
        "location": request.form.get("location", "").strip()[:120],
        "copisa_id": request.form.get("copisa_id", "").strip()[:80],
        "connection_type": request.form.get("connection_type", "").strip()[:80],
        "serial_number": request.form.get("serial_number", "").strip()[:120],
        "status": request.form.get("status", "").strip(),
        "port": request.form.get("port", "").strip(),
    }
    if any(not values[field] for field in (
        "brand", "model", "ip_address", "location", "copisa_id",
        "connection_type", "serial_number", "status", "port",
    )):
        raise ValueError("Completa todos los campos obligatorios.")
    try:
        address = ipaddress.ip_address(values["ip_address"])
    except ValueError as error:
        raise ValueError("Ingresa una dirección IP válida para la impresora.") from error
    values["ip_address"] = str(address)
    if values["status"] not in COPISA_STATUSES:
        raise ValueError("Selecciona un estatus válido.")
    if values["connection_type"] not in COPISA_CONNECTION_TYPES and not (
        existing and values["connection_type"] == existing["connection_type"]
    ):
        raise ValueError("Selecciona un tipo de conexión válido.")
    if not any(
        area["name"] == values["location"] for area in queries.list_areas(get_db())
    ) and not (existing and values["location"] == existing["location"]):
        raise ValueError("Selecciona un área registrada.")
    try:
        values["port"] = int(values["port"])
    except ValueError as error:
        raise ValueError("El puerto debe ser un número entre 1 y 65535.") from error
    if not 1 <= values["port"] <= 65535:
        raise ValueError("El puerto debe ser un número entre 1 y 65535.")
    return values


def copisa_printer_url(ip_address):
    """Crea un enlace HTTP para la página pública del dispositivo seleccionado."""
    address = ipaddress.ip_address(ip_address)
    host = f"[{address}]" if address.version == 6 else str(address)
    return f"http://{host}/"


def copisa_connection_type_value(value):
    """Normaliza los valores históricos de conexión para el selector actual."""
    normalized = value.strip().casefold()
    if normalized == "ethernet":
        return "ETHERNET"
    if normalized in ("wifi", "wi-fi"):
        return "WiFi"
    return value


def describe_copisa_equipment_changes(item, values):
    """Resume los campos COPISA que cambiaron para el historial."""
    field_labels = (
        ("brand", "Marca"),
        ("model", "Modelo"),
        ("ip_address", "IP"),
        ("location", "Ubicación / área"),
        ("copisa_id", "ID COPISA"),
        ("connection_type", "Tipo de conexión"),
        ("serial_number", "Número de serie"),
        ("status", "Estatus"),
        ("port", "Puerto"),
    )
    changes = []
    for field, label in field_labels:
        old_value = item[field]
        new_value = values[field]
        if old_value != new_value:
            changes.append(f"{label}: {old_value or '—'} → {new_value or '—'}")
    return changes


def record_copisa_equipment_movement(db, device, action, details):
    """Registra quién realizó una acción sobre un equipo COPISA."""
    queries.insert_copisa_equipment_movement(
        db,
        device,
        g.user["username"],
        action,
        details,
        datetime.now().astimezone().isoformat(timespec="seconds"),
    )


@app.get("/proveedores/copisa")
@roles_required("admin")
def copisa_inventory():
    """Muestra el inventario COPISA y los niveles de tóner de cada impresora."""
    devices = queries.list_copisa_equipment(get_db())
    return render_template(
        "copisa.html",
        devices=devices,
        **copisa_template_values(devices),
        statuses=COPISA_STATUSES,
        item=None,
    )


@app.get("/proveedores/copisa/historial")
@roles_required("admin")
def copisa_equipment_history():
    """Muestra el historial de altas, ediciones y eliminaciones COPISA."""
    movements = queries.list_copisa_equipment_movements(get_db())
    return render_template("copisa_history.html", movements=movements)


@app.post("/proveedores/copisa")
@roles_required("admin")
def copisa_equipment_create():
    """Registra un equipo COPISA y evita direcciones IP o puertos inválidos."""
    try:
        values = read_copisa_equipment_form()
        db = get_db()
        device_id = queries.insert_copisa_equipment(db, values)
        device = queries.get_copisa_equipment(db, device_id)
        record_copisa_equipment_movement(
            db, device, "Alta", "Registro creado."
        )
        db.commit()
        flash("Equipo COPISA agregado.", "success")
        return redirect(url_for("copisa_inventory"))
    except (ValueError, sqlite3.IntegrityError) as error:
        get_db().rollback()
        message = str(error) if isinstance(error, ValueError) else (
            "El ID COPISA o número de serie ya está registrado."
        )
        flash(message, "danger")
        return redirect(url_for("copisa_inventory"))


@app.route("/proveedores/copisa/<int:device_id>/editar", methods=["GET", "POST"])
@roles_required("admin")
def copisa_equipment_edit(device_id):
    """Permite modificar una ficha COPISA existente."""
    db = get_db()
    item = queries.get_copisa_equipment(db, device_id)
    if item is None:
        abort(404)
    if request.method == "POST":
        try:
            values = read_copisa_equipment_form(existing=item)
            changes = describe_copisa_equipment_changes(item, values)
            queries.update_copisa_equipment(db, device_id, values)
            if changes:
                updated_device = queries.get_copisa_equipment(db, device_id)
                record_copisa_equipment_movement(
                    db, updated_device, "Edición", "; ".join(changes)
                )
            db.commit()
            flash("Equipo COPISA actualizado.", "success")
            return redirect(url_for("copisa_inventory", equipo=device_id))
        except (ValueError, sqlite3.IntegrityError) as error:
            db.rollback()
            message = str(error) if isinstance(error, ValueError) else (
                "El ID COPISA o número de serie ya está registrado."
            )
            flash(message, "danger")
    devices = queries.list_copisa_equipment(db)
    return render_template(
        "copisa.html",
        devices=devices,
        **copisa_template_values(devices, item=item),
        statuses=COPISA_STATUSES,
        item=item,
    )


@app.post("/proveedores/copisa/<int:device_id>/eliminar")
@roles_required("admin")
def copisa_equipment_delete(device_id):
    """Elimina una ficha del inventario COPISA."""
    db = get_db()
    device = queries.get_copisa_equipment(db, device_id)
    if device is None:
        abort(404)
    record_copisa_equipment_movement(
        db, device, "Eliminación", "Registro eliminado."
    )
    queries.delete_copisa_equipment(db, device_id)
    db.commit()
    flash("Equipo COPISA eliminado.", "success")
    return redirect(url_for("copisa_inventory"))


@app.route("/usuarios", methods=["GET", "POST"])
@roles_required("admin", "standard")
def users():
    """Permite a admin y estándar dar de alta perfiles con permisos permitidos."""
    db = get_db()
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        role = request.form.get("role", "")
        problem = password_error(password)
        if not re.fullmatch(r"[\w.@+-]{3,50}", username) or not is_valid_email(email):
            flash("Ingresa un usuario válido y un correo electrónico válido.", "danger")
        elif problem:
            flash(problem, "danger")
        elif role not in ALLOWED_ROLES:
            flash("Selecciona un perfil de permisos válido.", "danger")
        elif g.user["role"] == "standard" and role == "admin":
            flash("Solo un administrador puede crear otro perfil administrador.", "danger")
        else:
            try:
                queries.create_user(db, username, email, generate_password_hash(password), role)
                target = queries.get_user_by_username(db, username)
                record_user_movement(
                    db,
                    target["id"],
                    target,
                    "Alta",
                    f"Perfil creado con permisos de {ROLE_LABELS[role]}.",
                )
                db.commit()
                flash("Usuario creado.", "success")
                return redirect(url_for("users"))
            except sqlite3.IntegrityError:
                flash("Ese nombre de usuario o correo ya está registrado.", "danger")
    user_rows = queries.list_users(db)
    return render_template(
        "users.html",
        users=user_rows,
        can_create_admin=g.user["role"] == "admin",
    )


@app.route("/usuarios/<int:user_id>/editar", methods=["GET", "POST"])
@roles_required("admin", "standard")
def user_edit(user_id):
    """Actualiza un perfil y guarda en el historial quién hizo el cambio."""
    db = get_db()
    target = queries.get_user_for_deletion(db, user_id)
    if target is None:
        abort(404)
    is_admin = g.user["role"] == "admin"
    if not is_admin and target["role"] == "admin":
        abort(403)

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        role = request.form.get("role", target["role"])
        password = request.form.get("password", "")
        problem = password_error(password) if password else None
        if not re.fullmatch(r"[\w.@+-]{3,50}", username) or not is_valid_email(email):
            flash("Ingresa un usuario válido y un correo electrónico válido.", "danger")
        elif problem:
            flash(problem, "danger")
        elif role not in ALLOWED_ROLES:
            flash("Selecciona un perfil de permisos válido.", "danger")
        elif not is_admin and role == "admin":
            flash("Solo un administrador puede asignar permisos de administrador.", "danger")
        elif role != "admin" and would_remove_last_active_admin(db, target):
            flash("Debe quedar al menos un administrador activo.", "danger")
        else:
            try:
                password_hash = generate_password_hash(password) if password else None
                queries.update_user(
                    db, user_id, username, email, role, password_hash
                )
                updated = queries.get_user_for_deletion(db, user_id)
                changes = user_changes(target, updated, password_changed=bool(password))
                if is_admin:
                    queries.set_user_maintenance_areas(
                        db,
                        user_id,
                        request.form.getlist("maintenance_area_ids"),
                    )
                if changes:
                    record_user_movement(
                        db, user_id, updated, "Modificación", "; ".join(changes)
                    )
                db.commit()
                flash("Perfil actualizado.", "success")
                return redirect(url_for("users"))
            except sqlite3.IntegrityError:
                flash("Ese nombre de usuario o correo ya está registrado.", "danger")

    assigned_area_ids = {
        row["id"] for row in queries.list_user_maintenance_areas(db, user_id)
    }
    return render_template(
        "user_form.html",
        user=target,
        can_manage_admin=is_admin,
        is_current_user=target["id"] == g.user["id"],
        maintenance_areas=queries.list_areas(db),
        assigned_area_ids=assigned_area_ids,
    )


@app.post("/usuarios/<int:user_id>/estado")
@roles_required("admin", "standard")
def user_toggle_status(user_id):
    """Da de baja o reactiva un perfil sin borrar su información histórica."""
    db = get_db()
    target = queries.get_user_for_deletion(db, user_id)
    if target is None:
        abort(404)
    if g.user["role"] == "standard" and target["role"] == "admin":
        abort(403)

    requested_state = request.form.get("is_active", "")
    if requested_state not in {"0", "1"}:
        abort(400)
    is_active = int(requested_state)
    if target["id"] == g.user["id"]:
        flash("No puedes dar de baja o reactivar tu propia cuenta.", "danger")
    elif not is_active and would_remove_last_active_admin(db, target):
        flash("Debe quedar al menos un administrador activo.", "danger")
    elif target["is_active"] != is_active:
        queries.set_user_active(db, user_id, is_active)
        updated = queries.get_user_for_deletion(db, user_id)
        action = "Reactivación" if is_active else "Baja"
        details = "Cuenta reactivada." if is_active else "Cuenta dada de baja."
        record_user_movement(db, user_id, updated, action, details)
        db.commit()
        flash(details, "success")
    else:
        flash("El perfil ya tenía ese estado.", "info")
    return redirect(url_for("users"))


@app.get("/usuarios/historial")
@roles_required("admin", "standard")
def user_movement_history():
    """Muestra el historial de cambios de todos los perfiles."""
    movements = queries.list_user_movements(get_db())
    return render_template("user_history.html", movements=movements, user=None)


@app.get("/usuarios/<int:user_id>/historial")
@roles_required("admin", "standard")
def user_history(user_id):
    """Muestra los movimientos de un perfil concreto."""
    db = get_db()
    target = queries.get_user_for_deletion(db, user_id)
    if target is None:
        abort(404)
    if g.user["role"] == "standard" and target["role"] == "admin":
        abort(403)
    movements = queries.list_movements_for_user(db, user_id)
    return render_template(
        "user_history.html", movements=movements, user=target
    )


@app.post("/usuarios/<int:user_id>/eliminar")
@roles_required("admin")
def user_delete(user_id):
    """El administrador elimina perfiles; la auditoría conserva una copia del perfil."""
    db = get_db()
    target = queries.get_user_for_deletion(db, user_id)
    if target is None:
        abort(404)
    if target["id"] == g.user["id"]:
        flash("No puedes eliminar tu propia cuenta.", "danger")
    elif would_remove_last_active_admin(db, target):
        flash("Debe quedar al menos un administrador activo.", "danger")
    else:
        record_user_movement(
            db,
            user_id,
            target,
            "Eliminación",
            f"Perfil eliminado. Correo: {target['email'] or '—'}; "
            f"permisos: {ROLE_LABELS[target['role']]}.",
        )
        queries.delete_user(db, user_id)
        db.commit()
        flash("Usuario eliminado.", "success")
    return redirect(url_for("users"))


@app.get("/exportar.xlsx")
@roles_required("admin", "standard")
def export_excel():
    """Construye y descarga una hoja Excel con los datos del inventario."""
    from io import BytesIO

    rows = queries.list_equipment_for_export(get_db())
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Inventario"
    sheet.append(
        ["Tipo de equipo", "Marca", "Modelo", "RAM", "Espacio de disco",
         "Tipo de almacenamiento", "Procesador", "Generación", "Sistema operativo",
         "Número de serie", "Nombre del equipo", "Área", "Persona asignada",
         "Vencimiento de garantía", "Número de factura", "Proveedor", "Estatus"]
    )
    for row in rows:
        sheet.append(list(row))
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for column in sheet.columns:
        letter = column[0].column_letter
        sheet.column_dimensions[letter].width = min(
            max(len(str(cell.value or "")) for cell in column) + 2, 32
        )
    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    from flask import send_file

    return send_file(
        output,
        as_attachment=True,
        download_name="inventario.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@app.get("/archivos/<path:filename>")
@login_required
def download_file(filename):
    """Entrega un PDF solo si está asociado a un equipo visible para ese rol."""
    db = get_db()
    match = queries.get_attachment_status(db, filename)
    if match is None or (g.user["role"] == "viewer" and match["status"] != "Activo"):
        abort(404)
    return send_from_directory(app.config["UPLOAD_FOLDER"], filename, as_attachment=True)


@app.errorhandler(403)
def forbidden(_error):
    """Muestra una respuesta clara cuando el rol no tiene permiso."""
    return render_template("error.html", code=403, message="No tienes permisos para acceder a esta sección."), 403


@app.errorhandler(404)
def not_found(_error):
    """Muestra una respuesta clara cuando el registro o la ruta no existen."""
    return render_template("error.html", code=404, message="No encontramos lo que buscas."), 404


# Prepara o actualiza el esquema antes de aceptar solicitudes.
initialize_database()

if __name__ == "__main__":
    try:
        from waitress import serve
    except ImportError:
        app.run(host="0.0.0.0", port=5000, debug=False)
    else:
        serve(app, host="0.0.0.0", port=5000)
