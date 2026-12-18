import os
import sqlite3
import tempfile
import unittest
import uuid
from datetime import date
from io import BytesIO
from pathlib import Path
from unittest.mock import patch


# Las pruebas usan una base temporal y nunca modifican el inventario real.
TEST_DATA = tempfile.TemporaryDirectory()
os.environ["INVENTORY_DATABASE"] = str(Path(TEST_DATA.name) / "test.db")
os.environ["INVENTORY_UPLOAD_FOLDER"] = str(Path(TEST_DATA.name) / "uploads")
os.environ["SECRET_KEY"] = "test-key"

import app as inventory
from openpyxl import load_workbook


class InventoryFlowTests(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        # Borra el espacio temporal una vez que termina toda la suite.
        TEST_DATA.cleanup()
        super().tearDownClass()

    def setUp(self):
        # Cada prueba inicia con una base y carpeta de adjuntos independientes.
        inventory.DATABASE = Path(TEST_DATA.name) / f"test-{uuid.uuid4().hex}.db"
        inventory.UPLOAD_FOLDER = Path(TEST_DATA.name) / f"uploads-{uuid.uuid4().hex}"
        inventory.app.config["UPLOAD_FOLDER"] = inventory.UPLOAD_FOLDER
        inventory.initialize_database()
        inventory.app.config.update(TESTING=True)
        self.client = inventory.app.test_client()

    def test_existing_database_is_migrated_without_losing_equipment(self):
        # Simula la versión anterior del esquema y comprueba que la migración conserva el equipo.
        original_database = inventory.DATABASE
        original_upload_folder = inventory.UPLOAD_FOLDER
        original_config_upload_folder = inventory.app.config["UPLOAD_FOLDER"]
        legacy_database = Path(TEST_DATA.name) / f"legacy-{uuid.uuid4().hex}.db"
        inventory.DATABASE = legacy_database
        inventory.UPLOAD_FOLDER = Path(TEST_DATA.name) / f"legacy-uploads-{uuid.uuid4().hex}"
        inventory.app.config["UPLOAD_FOLDER"] = inventory.UPLOAD_FOLDER
        try:
            db = sqlite3.connect(legacy_database)
            try:
                db.executescript(
                    """
                    CREATE TABLE users (
                        id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL,
                        password_hash TEXT NOT NULL, role TEXT NOT NULL
                    );
                    CREATE TABLE areas (id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL);
                    CREATE TABLE providers (id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL);
                    CREATE TABLE equipment (
                        id INTEGER PRIMARY KEY, model TEXT NOT NULL,
                        serial_number TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
                        area_id INTEGER NOT NULL REFERENCES areas(id),
                        warranty_expiration TEXT NOT NULL, invoice_file TEXT,
                        purchase_order_file TEXT,
                        provider_id INTEGER NOT NULL REFERENCES providers(id),
                        assigned_to TEXT NOT NULL DEFAULT '',
                        status TEXT NOT NULL DEFAULT 'Activo'
                    );
                    INSERT INTO areas (id, name) VALUES (1, 'Operaciones');
                    INSERT INTO providers (id, name) VALUES (1, 'Proveedor Uno');
                    INSERT INTO equipment
                        (id, model, serial_number, name, area_id, warranty_expiration,
                         invoice_file, purchase_order_file, provider_id, assigned_to, status)
                    VALUES
                        (1, 'Modelo anterior', 'SER-LEGACY', 'Equipo anterior', 1,
                         '2027-12-01', 'factura-anterior.pdf', 'orden-anterior.pdf',
                         1, 'Ana', 'Activo');
                    """
                )
            finally:
                db.close()

            inventory.initialize_database()

            db = sqlite3.connect(legacy_database)
            try:
                columns = {row[1] for row in db.execute("PRAGMA table_info(equipment)")}
                migrated = db.execute(
                    "SELECT model, serial_number, name, invoice_file, invoice_number, "
                    "equipment_type, brand FROM equipment WHERE id=1"
                ).fetchone()
                has_movement_table = db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='equipment_movements'"
                ).fetchone()
                user_columns = {row[1] for row in db.execute("PRAGMA table_info(users)")}
            finally:
                db.close()
            self.assertTrue(
                {
                    "invoice_number",
                    "equipment_type",
                    "brand",
                    "ram",
                    "disk_space",
                    "storage_type",
                    "processor",
                    "generation",
                    "operating_system",
                    "retirement_reason",
                }.issubset(columns)
            )
            self.assertTrue({"email", "is_active"}.issubset(user_columns))
            self.assertTrue(has_movement_table)
            self.assertEqual(
                migrated,
                (
                    "Modelo anterior",
                    "SER-LEGACY",
                    "Equipo anterior",
                    "factura-anterior.pdf",
                    "",
                    "",
                    "",
                ),
            )
        finally:
            inventory.DATABASE = original_database
            inventory.UPLOAD_FOLDER = original_upload_folder
            inventory.app.config["UPLOAD_FOLDER"] = original_config_upload_folder

    def csrf(self):
        # Recupera el token que el servidor exige en cada formulario POST.
        with self.client.session_transaction() as session:
            return session["csrf_token"]

    def post(self, url, data):
        # Envía formularios de prueba con el token de seguridad requerido.
        data["csrf_token"] = self.csrf()
        return self.client.post(url, data=data)

    def login(self, username, password):
        # Inicia una sesión como lo haría una persona desde la página de acceso.
        self.client.get("/login")
        return self.post("/login", {"username": username, "password": password})

    def test_user_profiles_permissions_password_and_history(self):
        self.client.get("/setup")
        self.post(
            "/setup",
            {
                "username": "admin",
                "email": "admin@example.com",
                "password": "secure-password-1",
            },
        )
        self.assertEqual(self.login("admin", "secure-password-1").status_code, 302)
        self.post(
            "/usuarios",
            {
                "username": "standard",
                "email": "standard@example.com",
                "password": "secure-password-2",
                "role": "standard",
            },
        )
        self.post("/logout", {})
        self.assertEqual(self.login("standard", "secure-password-2").status_code, 302)

        self.assertIsNotNone(inventory.password_error("short"))
        self.assertIsNotNone(inventory.password_error("12345678"))
        self.assertIsNotNone(inventory.password_error("Pass1234word"))
        self.assertIsNone(inventory.password_error("Good789x"))

        invalid_admin = self.post(
            "/usuarios",
            {
                "username": "promoted",
                "email": "promoted@example.com",
                "password": "GoodPass88",
                "role": "admin",
            },
        )
        self.assertEqual(invalid_admin.status_code, 200)
        with inventory.app.app_context():
            self.assertIsNone(
                inventory.queries.get_user_by_username(
                    inventory.get_db(), "promoted"
                )
            )
        self.post(
            "/usuarios",
            {
                "username": "sequential-password",
                "email": "sequential@example.com",
                "password": "Pass1234word",
                "role": "viewer",
            },
        )
        with inventory.app.app_context():
            self.assertIsNone(
                inventory.queries.get_user_by_username(
                    inventory.get_db(), "sequential-password"
                )
            )
        self.post(
            "/usuarios",
            {
                "username": "no-email",
                "email": "",
                "password": "GoodPass88",
                "role": "viewer",
            },
        )
        with inventory.app.app_context():
            self.assertIsNone(
                inventory.queries.get_user_by_username(
                    inventory.get_db(), "no-email"
                )
            )

        self.assertEqual(
            self.post(
                "/usuarios",
                {
                    "username": "managed",
                    "email": "managed@example.com",
                    "password": "GoodPass88",
                    "role": "viewer",
                },
            ).status_code,
            302,
        )
        with inventory.app.app_context():
            managed_id = inventory.queries.get_user_by_username(
                inventory.get_db(), "managed"
            )["id"]
        edit_page = self.client.get(f"/usuarios/{managed_id}/editar")
        self.assertEqual(edit_page.status_code, 200)
        self.assertIn(b'name="email"', edit_page.data)

        self.assertEqual(
            self.post(
                f"/usuarios/{managed_id}/editar",
                {
                    "username": "managed-updated",
                    "email": "managed.updated@example.com",
                    "role": "standard",
                    "password": "",
                },
            ).status_code,
            302,
        )
        detail_history = self.client.get(f"/usuarios/{managed_id}/historial")
        self.assertEqual(detail_history.status_code, 200)
        self.assertIn(b"standard", detail_history.data)
        self.assertIn("Permisos: Visualización \u2192 Estándar".encode(), detail_history.data)

        self.assertEqual(
            self.post(
                f"/usuarios/{managed_id}/estado", {"is_active": "0"}
            ).status_code,
            302,
        )
        with inventory.app.app_context():
            managed = inventory.queries.get_user_for_deletion(
                inventory.get_db(), managed_id
            )
        self.assertEqual(managed["is_active"], 0)

        inactive_client = inventory.app.test_client()
        inactive_client.get("/login")
        with inactive_client.session_transaction() as session:
            login_token = session["csrf_token"]
        login_response = inactive_client.post(
            "/login",
            data={
                "csrf_token": login_token,
                "username": "managed-updated",
                "password": "GoodPass88",
            },
        )
        self.assertEqual(login_response.status_code, 200)
        with inactive_client.session_transaction() as session:
            self.assertNotIn("user_id", session)

        self.assertEqual(
            self.post(
                f"/usuarios/{managed_id}/estado", {"is_active": "1"}
            ).status_code,
            302,
        )
        self.assertEqual(
            self.post(f"/usuarios/{managed_id}/eliminar", {}).status_code, 403
        )
        global_history = self.client.get("/usuarios/historial")
        self.assertEqual(global_history.status_code, 200)
        self.assertIn(b"managed-updated", global_history.data)

        self.post("/logout", {})
        self.assertEqual(self.login("admin", "secure-password-1").status_code, 302)
        self.assertEqual(
            self.post(f"/usuarios/{managed_id}/eliminar", {}).status_code, 302
        )
        with inventory.app.app_context():
            deleted_profile = inventory.get_db().execute(
                "SELECT user_id, actor_username FROM user_movements "
                "WHERE action='Eliminaci\u00f3n' AND target_username='managed-updated'"
            ).fetchone()
            admin_id = inventory.queries.get_user_by_username(
                inventory.get_db(), "admin"
            )["id"]
        self.assertIsNone(deleted_profile["user_id"])
        self.assertEqual(deleted_profile["actor_username"], "admin")
        self.assertEqual(
            self.post(f"/usuarios/{admin_id}/eliminar", {}).status_code, 302
        )
        self.assertEqual(self.client.get("/usuarios/historial").status_code, 200)

    def test_setup_permissions_equipment_and_export(self):
        # Recorre el alta, permisos, exportación y auditoría con los tres roles.
        response = self.client.get("/setup")
        self.assertEqual(response.status_code, 200)
        self.post(
            "/setup",
            {
                "username": "admin",
                "email": "admin@example.com",
                "password": "secure-password-1",
            },
        )
        self.assertEqual(self.login("admin", "secure-password-1").status_code, 302)
        self.assertEqual(self.client.get("/administracion").status_code, 200)
        equipment_form = self.client.get("/equipos/nuevo")
        self.assertEqual(equipment_form.status_code, 200)
        self.assertIn(b'name="invoice_number"', equipment_form.data)
        self.assertNotIn(b'name="invoice_file"', equipment_form.data)
        self.assertIn(b'id="equipment_type"', equipment_form.data)
        self.assertIn(b'LAPTOP', equipment_form.data)
        self.assertIn(b'ALL IN ONE', equipment_form.data)
        self.assertIn(b'TABLET', equipment_form.data)
        self.assertIn(b'TELEFONO', equipment_form.data)
        self.assertIn(b'WINDOWS 11', equipment_form.data)
        self.assertIn(b'WINDOWS 10', equipment_form.data)
        self.assertIn(b'ANDROID', equipment_form.data)
        self.assertIn(b'id="area-filter"', equipment_form.data)
        self.assertNotIn(b'id="invoice_number" name="invoice_number" value="" placeholder="Ej. 1234567890" required', equipment_form.data)
        self.assertNotIn(b'id="purchase_order_file" name="purchase_order_file" type="file" accept=".pdf,application/pdf" required', equipment_form.data)
        for field in (
            "equipment_type",
            "brand",
            "ram",
            "disk_space",
            "storage_type",
            "processor",
            "generation",
            "operating_system",
        ):
            self.assertIn(f'name="{field}"'.encode(), equipment_form.data)

        self.post("/areas", {"name": "Operaciones"})
        self.post("/proveedores", {"name": "Proveedor Uno"})
        self.assertEqual(self.client.get("/areas").status_code, 200)
        self.assertEqual(self.client.get("/proveedores").status_code, 200)

        equipment_data = {
            "model": "Modelo X",
            "equipment_type": "LAPTOP",
            "brand": "Marca Uno",
            "ram": "16 GB",
            "disk_space": "512 GB",
            "storage_type": "SSD",
            "processor": "Procesador X",
            "generation": "13",
            "operating_system": "WINDOWS 11",
            "serial_number": "SER-100",
            "name": "Laptop de prueba",
            "area_id": "1",
            "warranty_expiration": "2027-12-01",
            "provider_id": "1",
            "assigned_to": "Ana",
            "status": "Activo",
        }
        missing_required_field = dict(equipment_data)
        missing_required_field.pop("processor")
        response = self.post("/equipos/nuevo", missing_required_field)
        self.assertEqual(response.status_code, 200)
        with inventory.app.app_context():
            equipment_count = inventory.get_db().execute(
                "SELECT COUNT(*) FROM equipment"
            ).fetchone()[0]
        self.assertEqual(equipment_count, 0)
        self.assertEqual(len(list(inventory.UPLOAD_FOLDER.iterdir())), 0)

        response = self.post("/equipos/nuevo", equipment_data)
        self.assertEqual(response.status_code, 302)
        with inventory.app.app_context():
            equipment = dict(
                inventory.get_db().execute(
                    "SELECT * FROM equipment WHERE serial_number='SER-100'"
                ).fetchone()
            )
        self.assertIsNotNone(equipment)
        self.assertEqual(equipment["invoice_number"], "")
        self.assertIsNone(equipment["invoice_file"])
        self.assertEqual(equipment["equipment_type"], "LAPTOP")
        self.assertIsNone(equipment["purchase_order_file"])
        self.assertEqual(len(list(inventory.UPLOAD_FOLDER.iterdir())), 0)
        name_search = self.client.get("/?q=Laptop%20de%20prueba").data
        self.assertIn(b'data-name="laptop de prueba"', name_search)
        self.assertIn(b'value="Laptop de prueba"', name_search)
        serial_search = self.client.get("/?q=SER-100").data
        self.assertIn(b'data-serial="ser-100"', serial_search)
        no_match_search = self.client.get("/?q=sin-resultados").data
        self.assertIn(b'data-name="laptop de prueba"', no_match_search)
        self.assertIn(b'id="search-no-results" hidden', no_match_search)
        self.assertIn(b'/static/search.js', no_match_search)
        self.assertEqual(self.client.get("/equipos/1/qr").status_code, 200)
        qr_response = self.client.get("/equipos/1/qr.svg")
        self.assertEqual(qr_response.status_code, 200)
        self.assertEqual(qr_response.mimetype, "image/svg+xml")
        with inventory.app.app_context():
            qr_payload = inventory.equipment_qr_data(inventory.get_equipment(1))
        self.assertIn("Número de serie: SER-100", qr_payload)
        self.assertIn("Persona asignada: Ana", qr_payload)
        self.assertEqual(self.client.get("/areas/1").status_code, 200)
        self.assertEqual(self.client.get("/proveedores/1").status_code, 200)

        workbook_response = self.client.get("/exportar.xlsx")
        workbook = load_workbook(BytesIO(workbook_response.data), read_only=True)
        self.assertEqual(workbook.active["A2"].value, "LAPTOP")
        self.assertEqual(workbook.active["O1"].value, "Número de factura")
        self.assertIsNone(workbook.active["O2"].value)

        self.post(
            "/usuarios",
            {
                "username": "standard",
                "email": "standard@example.com",
                "password": "secure-password-2",
                "role": "standard",
            },
        )
        self.post(
            "/usuarios",
            {
                "username": "viewer",
                "email": "viewer@example.com",
                "password": "secure-password-3",
                "role": "viewer",
            },
        )
        self.post("/logout", {})
        self.assertEqual(self.login("standard", "secure-password-2").status_code, 302)
        self.assertEqual(self.client.get("/usuarios").status_code, 200)
        self.assertNotIn(b"Administrador: todos los permisos", self.client.get("/usuarios").data)
        administration = self.client.get("/administracion")
        self.assertEqual(administration.status_code, 200)
        self.assertIn(b"Administrar usuarios", administration.data)
        self.assertNotIn(b"Administrar \xc3\xa1reas", administration.data)
        standard_equipment = {
            "model": "Modelo Y",
            "equipment_type": "Laptop",
            "brand": "Marca Dos",
            "ram": "8 GB",
            "disk_space": "256 GB",
            "storage_type": "SSD",
            "processor": "Procesador Y",
            "generation": "12",
            "operating_system": "WINDOWS 10",
            "serial_number": "SER-200",
            "name": "Equipo de usuario estándar",
            "area_id": "1",
            "warranty_expiration": "2028-01-15",
            "invoice_number": "FAC-002",
            "provider_id": "1",
            "assigned_to": "Luis",
            "status": "Activo",
            "purchase_order_file": (BytesIO(b"%PDF-1.4 order"), "orden-estandar.pdf"),
        }
        self.assertEqual(self.post("/equipos/nuevo", standard_equipment).status_code, 302)

        response = self.post(
            "/equipos/1/editar",
            {
                "model": "No debe cambiar",
                "equipment_type": "No debe cambiar",
                "brand": "No debe cambiar",
                "ram": "No debe cambiar",
                "disk_space": "No debe cambiar",
                "storage_type": "No debe cambiar",
                "processor": "No debe cambiar",
                "generation": "No debe cambiar",
                "operating_system": "No debe cambiar",
                "serial_number": "NO-DEBE-CAMBIAR",
                "invoice_number": "NO-DEBE-CAMBIAR",
                "name": "Laptop asignada",
                "area_id": "1",
                "assigned_to": "Luis",
                "status": "Baja",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Indica el motivo de baja del equipo.", response.data)
        self.assertIn(b'id="retirement_reason" name="retirement_reason"', response.data)

        response = self.post(
            "/equipos/1/editar",
            {
                "name": "Laptop asignada",
                "area_id": "1",
                "assigned_to": "Luis",
                "status": "Baja",
                "retirement_reason": "Equipo obsoleto",
            },
        )
        self.assertEqual(response.status_code, 302)
        with inventory.app.app_context():
            updated = inventory.get_db().execute(
                "SELECT model, serial_number, name, assigned_to, status, retirement_reason "
                "FROM equipment WHERE id=1"
            ).fetchone()
        self.assertEqual(updated["model"], "Modelo X")
        self.assertEqual(updated["serial_number"], "SER-100")
        self.assertEqual(updated["name"], "Laptop asignada")
        self.assertEqual(updated["status"], "Baja")
        self.assertEqual(updated["retirement_reason"], "Equipo obsoleto")
        self.assertEqual(self.post("/equipos/1/eliminar", {}).status_code, 403)
        with inventory.app.app_context():
            unchanged_specs = inventory.get_db().execute(
                "SELECT equipment_type, brand, ram, disk_space, storage_type, processor, "
                "generation, operating_system, invoice_number FROM equipment WHERE id=1"
            ).fetchone()
        self.assertEqual(
            tuple(unchanged_specs),
            ("LAPTOP", "Marca Uno", "16 GB", "512 GB", "SSD", "Procesador X", "13", "WINDOWS 11", ""),
        )
        history_page = self.client.get("/equipos/1/historial")
        self.assertEqual(history_page.status_code, 200)
        self.assertIn(b"admin", history_page.data)
        self.assertIn(b"standard", history_page.data)
        self.assertIn("Nombre: Laptop de prueba \u2192 Laptop asignada".encode(), history_page.data)
        with inventory.app.app_context():
            baja_movement = inventory.get_db().execute(
                "SELECT action, username, details FROM equipment_movements "
                "WHERE equipment_id=1 ORDER BY id DESC LIMIT 1"
            ).fetchone()
        self.assertEqual(baja_movement["action"], "Baja")
        self.assertEqual(baja_movement["username"], "standard")
        self.assertIn("Estatus: Activo \u2192 Baja", baja_movement["details"])

        self.post("/logout", {})
        self.assertEqual(self.login("viewer", "secure-password-3").status_code, 302)
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"Equipo de usuario est", page.data)
        self.assertNotIn(b"Laptop asignada", page.data)
        self.assertNotIn(b"Descargar Excel", page.data)
        self.assertEqual(self.client.get("/exportar.xlsx").status_code, 403)
        self.assertEqual(self.client.get("/historial").status_code, 403)
        self.assertEqual(self.client.get("/equipos/1/historial").status_code, 403)
        self.assertEqual(self.client.get("/equipos/1/qr").status_code, 404)
        self.assertEqual(self.client.get("/equipos/2/qr").status_code, 200)
        with inventory.app.app_context():
            active_purchase_order = inventory.get_db().execute(
                "SELECT purchase_order_file FROM equipment WHERE serial_number='SER-200'"
            ).fetchone()["purchase_order_file"]
        file_response = self.client.get(f"/archivos/{active_purchase_order}")
        self.assertEqual(file_response.status_code, 200)
        file_response.close()

        self.post("/logout", {})
        self.assertEqual(self.login("admin", "secure-password-1").status_code, 302)
        self.assertEqual(self.post("/equipos/1/eliminar", {}).status_code, 302)
        self.assertEqual(self.client.get("/equipos/1/historial").status_code, 404)
        all_history = self.client.get("/historial")
        self.assertEqual(all_history.status_code, 200)
        self.assertIn(b"SER-100", all_history.data)
        self.assertIn(b"3", all_history.data)
        serial_history = self.client.get("/historial/serie/SER-100")
        self.assertEqual(serial_history.status_code, 200)
        self.assertIn(b"3 movimiento(s)", serial_history.data)
        self.assertIn(b"Eliminaci", serial_history.data)
        with inventory.app.app_context():
            deleted_movement = inventory.get_db().execute(
                "SELECT equipment_id, username, action FROM equipment_movements "
                "WHERE action='Eliminaci\u00f3n'"
            ).fetchone()
        self.assertIsNone(deleted_movement["equipment_id"])
        self.assertEqual(deleted_movement["username"], "admin")

    def test_kyocera_toner_model_parsing(self):
        color_model = """
        _pp.ColorOrMono = 'color';
        _pp.Renaming.push(parseInt('52',10));
        _pp.Renaming.push(parseInt('46', 10));
        _pp.Renaming.push(parseInt('78', 10));
        _pp.Renaming.push(parseInt('81', 10));
        """
        self.assertEqual(
            inventory.parse_kyocera_toner_model(color_model),
            {
                "levels": [
                    {"name": "Negro", "percent": 52},
                    {"name": "Cian", "percent": 46},
                    {"name": "Magenta", "percent": 78},
                    {"name": "Amarillo", "percent": 81},
                ],
                "error": None,
            },
        )

        mono_model = """
        _pp.ColorOrMono = 'mono';
        _pp.Renaming.push(parseInt('37',10));
        _pp.Renaming.push(parseInt('', 10));
        """
        self.assertEqual(
            inventory.parse_kyocera_toner_model(mono_model),
            {"levels": [{"name": "Negro", "percent": 37}], "error": None},
        )
        self.assertIsNotNone(
            inventory.parse_kyocera_toner_model("_pp.ColorOrMono = 'unknown';")["error"]
        )
        self.assertEqual(
            inventory.read_printer_toner("192.0.2.1")["levels"], []
        )

    def test_toner_reads_registered_printers_in_supported_vlans_only(self):
        model_html = b"_pp.ColorOrMono = 'mono';\n_Renaming.push(parseInt('63',10));"
        for ip_address in ("10.1.101.20", "10.1.102.20", "10.1.103.20"):
            with self.subTest(ip_address=ip_address):
                with patch.object(inventory, "build_opener") as build_opener:
                    opener = build_opener.return_value
                    opener.open.side_effect = [
                        BytesIO(b"index"),
                        BytesIO(b"start"),
                        BytesIO(model_html),
                    ]
                    result = inventory.read_printer_toner(ip_address)

                self.assertEqual(
                    result,
                    {"levels": [{"name": "Negro", "percent": 63}], "error": None},
                )
                self.assertEqual(opener.open.call_count, 3)
                self.assertTrue(
                    all(
                        call.args[0].full_url.startswith(f"http://{ip_address}/")
                        for call in opener.open.call_args_list
                    )
                )

        with patch.object(inventory, "build_opener") as build_opener:
            for ip_address in ("10.1.101.0", "10.1.103.255", "10.1.104.20"):
                with self.subTest(blocked_ip=ip_address):
                    self.assertTrue(
                        inventory.read_printer_toner(ip_address)["error"]
                    )
            build_opener.assert_not_called()

    def test_copisa_inventory_and_printer_status_view(self):
        self.client.get("/setup")
        self.post(
            "/setup",
            {
                "username": "admin",
                "email": "admin@example.com",
                "password": "secure-password-1",
            },
        )
        self.assertEqual(self.login("admin", "secure-password-1").status_code, 302)
        administration = self.client.get("/administracion")
        self.assertIn(b"Administrar usuarios", administration.data)
        self.assertIn(b"Inventario COPISA", administration.data)
        self.post("/areas", {"name": "Sistemas"})
        self.post("/areas", {"name": "Archivo"})
        home_page = self.client.get("/")
        self.assertNotIn(b'class="nav-link" href="/usuarios"', home_page.data)
        copisa_page = self.client.get("/proveedores/copisa")
        self.assertEqual(copisa_page.status_code, 200)
        self.assertIn(b'placeholder="10.1.102.244"', copisa_page.data)
        self.assertIn(b'value="KYOCERA"', copisa_page.data)
        self.assertNotIn(b'name="toner"', copisa_page.data)
        self.assertIn(b'id="area-filter"', copisa_page.data)
        self.assertIn(b'value="Sistemas"', copisa_page.data)
        self.assertIn(b'<option value="ETHERNET" selected>', copisa_page.data)
        self.assertIn(b'<option value="WiFi" >', copisa_page.data)
        self.assertIn(b'<option value="Activo" selected>', copisa_page.data)
        self.assertIn(b'href="/proveedores/copisa/historial"', copisa_page.data)

        device = {
            "brand": "Kyocera",
            "model": "ECOSYS M5526cdw",
            "ip_address": "10.1.102.244",
            "location": "Sistemas",
            "copisa_id": "COP-001",
            "connection_type": "ETHERNET",
            "serial_number": "KY-001",
            "status": "Activo",
            "port": "9100",
        }
        self.assertEqual(self.post("/proveedores/copisa", device).status_code, 302)
        live_toner = {
            "levels": [
                {"name": "Negro", "percent": 52},
                {"name": "Cian", "percent": 46},
                {"name": "Magenta", "percent": 78},
                {"name": "Amarillo", "percent": 81},
            ],
            "error": None,
        }
        with patch.object(inventory, "read_printer_toner", return_value=live_toner):
            response = self.client.get("/proveedores/copisa")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Estado de t\xc3\xb3ner en vivo", response.data)
        self.assertIn(b"http://10.1.102.244/", response.data)
        self.assertIn(b"ECOSYS M5526cdw", response.data)
        self.assertIn(b"52%", response.data)
        self.assertIn(b"46%", response.data)
        self.assertIn("Área: Sistemas".encode("utf-8"), response.data)
        self.assertNotIn(b'id="low-toner-alert"', response.data)

        low_toner = {
            "levels": [
                {"name": "Negro", "percent": 14},
                {"name": "Cian", "percent": 15},
            ],
            "error": None,
        }
        with patch.object(inventory, "read_printer_toner", return_value=low_toner):
            low_toner_page = self.client.get("/proveedores/copisa")
        self.assertIn(b'id="low-toner-alert"', low_toner_page.data)
        alert_content = low_toner_page.data.split(b'id="low-toner-alert"', 1)[1].split(
            b"</div>", 1
        )[0]
        self.assertIn(b"Negro 14%", alert_content)
        self.assertNotIn(b"Cian 15%", alert_content)
        with inventory.app.app_context():
            saved = inventory.queries.get_copisa_equipment(inventory.get_db(), 1)
            self.assertEqual(saved["port"], 9100)

        with patch.object(inventory, "read_printer_toner", return_value=live_toner):
            edit_page = self.client.get("/proveedores/copisa/1/editar")
        self.assertEqual(edit_page.status_code, 200)
        self.assertIn(b'value="COP-001"', edit_page.data)
        updated = dict(device, location="Archivo")
        self.assertEqual(
            self.post("/proveedores/copisa/1/editar", updated).status_code, 302
        )
        with inventory.app.app_context():
            saved = inventory.queries.get_copisa_equipment(inventory.get_db(), 1)
            self.assertEqual(saved["location"], "Archivo")
        history_page = self.client.get("/proveedores/copisa/historial")
        self.assertEqual(history_page.status_code, 200)
        self.assertIn(b"admin", history_page.data)
        self.assertIn(b"Alta", history_page.data)
        self.assertIn(b"Edici\xc3\xb3n", history_page.data)
        self.assertIn(b"Ubicaci\xc3\xb3n / \xc3\xa1rea: Sistemas \xe2\x86\x92 Archivo", history_page.data)

        invalid_ip = dict(device, copisa_id="COP-002", ip_address="not-an-ip")
        self.assertEqual(self.post("/proveedores/copisa", invalid_ip).status_code, 302)
        invalid_port = dict(device, copisa_id="COP-003", port="65536")
        self.assertEqual(self.post("/proveedores/copisa", invalid_port).status_code, 302)
        with inventory.app.app_context():
            count = inventory.get_db().execute(
                "SELECT COUNT(*) FROM copisa_equipment"
            ).fetchone()[0]
        self.assertEqual(count, 1)

        self.assertEqual(
            self.post("/proveedores/copisa/1/eliminar", {}).status_code, 302
        )
        self.assertEqual(self.client.get("/proveedores/copisa").status_code, 200)
        history_page = self.client.get("/proveedores/copisa/historial")
        self.assertIn(b"Eliminaci\xc3\xb3n", history_page.data)
        with inventory.app.app_context():
            count = inventory.get_db().execute(
                "SELECT COUNT(*) FROM copisa_equipment"
            ).fetchone()[0]
        self.assertEqual(count, 0)

    def test_maintenance_orders_include_inactive_equipment_and_persist_details(self):
        self.client.get("/setup")
        self.post(
            "/setup",
            {
                "username": "admin",
                "email": "admin@example.com",
                "password": "secure-password-1",
            },
        )
        self.assertEqual(self.login("admin", "secure-password-1").status_code, 302)
        self.post("/areas", {"name": "Operaciones"})
        self.post("/proveedores", {"name": "Proveedor Uno"})

        equipment_data = {
            "model": "Modelo M",
            "equipment_type": "Laptop",
            "brand": "Marca M",
            "ram": "16 GB",
            "disk_space": "512 GB",
            "storage_type": "SSD",
            "processor": "Procesador M",
            "generation": "13",
            "operating_system": "Windows 11",
            "serial_number": "SER-MANT-1",
            "name": "Laptop mantenimiento",
            "area_id": "1",
            "warranty_expiration": "2027-12-01",
            "invoice_number": "FAC-MANT-1",
            "provider_id": "1",
            "assigned_to": "Ana",
            "status": "Activo",
            "purchase_order_file": (BytesIO(b"%PDF-1.4 order"), "orden-mantenimiento.pdf"),
        }
        self.assertEqual(self.post("/equipos/nuevo", equipment_data).status_code, 302)
        self.assertEqual(
            self.post(
                "/equipos/1/editar",
                {
                    "model": "Modelo M",
                    "equipment_type": "Laptop",
                    "brand": "Marca M",
                    "ram": "16 GB",
                    "disk_space": "512 GB",
                    "storage_type": "SSD",
                    "processor": "Procesador M",
                    "generation": "13",
                    "operating_system": "Windows 11",
                    "serial_number": "SER-MANT-1",
                    "invoice_number": "FAC-MANT-1",
                    "warranty_expiration": "2027-12-01",
                    "provider_id": "1",
                    "name": "Laptop mantenimiento",
                    "area_id": "1",
                    "assigned_to": "Ana",
                    "status": "Baja",
                    "retirement_reason": "Equipo obsoleto",
                },
            ).status_code,
            302,
        )

        maintenance_page = self.client.get("/mantenimiento")
        self.assertEqual(maintenance_page.status_code, 200)
        self.assertNotIn(b"Laptop mantenimiento", maintenance_page.data)
        equipment_page = self.client.get("/")
        self.assertIn(b"Dar mantenimiento", equipment_page.data)

        order_page = self.client.get("/mantenimiento/equipos/1/orden")
        self.assertEqual(order_page.status_code, 200)
        self.assertIn(b'value="Laptop"', order_page.data)
        self.assertIn(b'value="SER-MANT-1"', order_page.data)
        self.assertIn(b'value="admin"', order_page.data)
        self.assertIn(b'name="material_quantity"', order_page.data)

        response = self.post(
            "/mantenimiento/equipos/1/orden",
            {
                "start_date": "2026-12-10",
                "end_date": "2026-12-12",
                "priority": "Alta",
                "service_types": [
                    "Mantenimiento correctivo",
                    "Diagnóstico",
                ],
                "reported_failure": "No enciende",
                "diagnosis": "Fuente dañada",
                "equipment_condition": "Fuera de servicio",
                "recommendations": "Reemplazar fuente",
                "material_quantity": ["1", "2"],
                "material_description": ["Fuente de poder", "Tornillos"],
                "received_by": "Laura",
            },
        )
        self.assertEqual(response.status_code, 302, response.data.decode())
        with inventory.app.app_context():
            order = inventory.get_db().execute(
                "SELECT * FROM service_orders WHERE equipment_id=1"
            ).fetchone()
            materials = inventory.get_db().execute(
                "SELECT quantity, description FROM service_order_materials "
                "WHERE service_order_id=? ORDER BY id",
                (order["id"],),
            ).fetchall()
        self.assertEqual(
            order["folio"],
            f"OS-{date.today().isoformat().replace('-', '')}-0001",
        )
        self.assertEqual(order["duration_days"], 2)
        self.assertEqual(order["technician_name"], "admin")
        self.assertEqual(order["equipment_status"], "Baja")
        self.assertEqual(order["received_by"], "Laura")
        self.assertEqual(order["created_by"], "admin")
        self.assertEqual(order["status"], "Activa")
        self.assertEqual(
            [tuple(material) for material in materials],
            [(1, "Fuente de poder"), (2, "Tornillos")],
        )
        updated_page = self.client.get("/mantenimiento")
        folio = f"OS-{date.today().isoformat().replace('-', '')}-0001"
        self.assertIn(folio.encode(), updated_page.data)
        self.assertIn(b"Activa", updated_page.data)
        self.assertIn(b"order-status-activa", updated_page.data)
        self.assertIn(b"Dashboard de \xc3\xb3rdenes", updated_page.data)
        self.assertIn(b"Buscar \xc3\xb3rdenes de servicio", updated_page.data)
        self.assertIn(b"Exportar", updated_page.data)
        self.assertIn(b"order-select", updated_page.data)

        filtered_alta = self.client.get("/mantenimiento?priority=Alta")
        self.assertIn(folio.encode(), filtered_alta.data)
        self.assertIn(b"1 registro(s)", filtered_alta.data)
        filtered_baja = self.client.get("/mantenimiento?priority=Baja")
        self.assertIn(b"0 registro(s)", filtered_baja.data)
        self.assertIn(
            "No hay órdenes de servicio que coincidan con los filtros.".encode(),
            filtered_baja.data,
        )
        filtered_area = self.client.get("/mantenimiento?area=Operaciones")
        self.assertIn(folio.encode(), filtered_area.data)
        dashboard_area = self.client.get("/mantenimiento?dashboard_area=Operaciones")
        self.assertIn("en Operaciones".encode(), dashboard_area.data)

        excel_response = self.client.get(
            f"/mantenimiento/ordenes/{order['id']}/exportar.xlsx"
        )
        self.assertEqual(excel_response.status_code, 200)
        self.assertIn(
            "spreadsheetml.sheet",
            excel_response.mimetype,
        )
        exported_book = load_workbook(BytesIO(excel_response.data), read_only=True)
        self.assertEqual(exported_book.active["A2"].value, folio)
        self.assertEqual(exported_book.active["B2"].value, "Laptop mantenimiento")

        pdf_response = self.client.get(
            f"/mantenimiento/ordenes/{order['id']}/exportar.pdf"
        )
        self.assertEqual(pdf_response.status_code, 200)
        self.assertEqual(pdf_response.mimetype, "application/pdf")
        self.assertTrue(pdf_response.data.startswith(b"%PDF"))

        bulk_excel = self.post(
            "/mantenimiento/ordenes/exportar",
            {"export_format": "xlsx", "order_ids": [str(order["id"])]},
        )
        self.assertEqual(bulk_excel.status_code, 200)
        bulk_book = load_workbook(BytesIO(bulk_excel.data), read_only=True)
        self.assertEqual(bulk_book.active["A2"].value, folio)

        edit_page = self.client.get(f"/mantenimiento/ordenes/{order['id']}/editar")
        self.assertEqual(edit_page.status_code, 200)
        self.assertIn(b'value="2026-12-10"', edit_page.data)
        self.assertIn(b"Terminar mantenimiento", edit_page.data)
        edited = self.post(
            f"/mantenimiento/ordenes/{order['id']}/editar",
            {
                "start_date": "2026-12-10",
                "end_date": "2026-12-13",
                "priority": "Media",
                "service_types": ["Diagnóstico"],
                "reported_failure": "No enciende",
                "diagnosis": "Fuente reemplazada",
                "equipment_condition": "Operativo",
                "recommendations": "Revisar en un mes",
                "material_quantity": ["1"],
                "material_description": ["Fuente nueva"],
                "received_by": "Laura",
            },
        )
        self.assertEqual(edited.status_code, 302)
        with inventory.app.app_context():
            saved_order = inventory.queries.get_service_order(
                inventory.get_db(), order["id"]
            )
            saved_materials = inventory.queries.list_service_order_materials(
                inventory.get_db(), order["id"]
            )
        self.assertEqual(saved_order["diagnosis"], "Fuente reemplazada")
        self.assertEqual(saved_order["duration_days"], 3)
        self.assertEqual(
            [(material["quantity"], material["description"]) for material in saved_materials],
            [(1, "Fuente nueva")],
        )

        self.post(
            f"/mantenimiento/ordenes/{order['id']}/editar",
            {"status_action": "done"},
        )
        history_page = self.client.get(
            f"/mantenimiento/ordenes/{order['id']}/historial"
        )
        self.assertEqual(history_page.status_code, 200)
        self.assertIn(b"Creaci", history_page.data)
        self.assertIn(b"Edici", history_page.data)
        self.assertIn(b"Cambio de estado", history_page.data)
        self.assertIn(b"admin", history_page.data)
        self.assertIn(b"Hecha", self.client.get("/mantenimiento").data)

        self.post(
            f"/mantenimiento/ordenes/{order['id']}/editar",
            {"status_action": "pending"},
        )
        self.assertEqual(
            self.post(
                f"/mantenimiento/ordenes/{order['id']}/archivar", {}
            ).status_code,
            302,
        )
        with inventory.app.app_context():
            archived = inventory.queries.get_service_order(
                inventory.get_db(), order["id"]
            )
        self.assertEqual(archived["status"], "Archivada")
        self.assertIn(b"order-status-archivada", self.client.get("/mantenimiento").data)

        second_order = self.post(
            "/mantenimiento/equipos/1/orden",
            {
                "start_date": "2026-12-10",
                "end_date": "2026-12-10",
                "priority": "Baja",
                "service_types": ["Diagnóstico"],
                "reported_failure": "Prueba de eliminación",
                "diagnosis": "Sin falla",
                "equipment_condition": "Operativo",
                "received_by": "Laura",
            },
        )
        self.assertEqual(second_order.status_code, 302)
        with inventory.app.app_context():
            removable = inventory.get_db().execute(
                "SELECT id, folio FROM service_orders WHERE folio LIKE '%-0002'"
            ).fetchone()
        self.assertIsNotNone(removable)
        self.post(
            f"/mantenimiento/ordenes/{removable['id']}/editar",
            {"status_action": "cancel"},
        )
        with inventory.app.app_context():
            self.assertEqual(
                inventory.queries.get_service_order(
                    inventory.get_db(), removable["id"]
                )["status"],
                "Archivada",
            )
        self.assertEqual(
            self.post(
                f"/mantenimiento/ordenes/{removable['id']}/eliminar", {}
            ).status_code,
            302,
        )
        with inventory.app.app_context():
            self.assertIsNone(
                inventory.queries.get_service_order(
                    inventory.get_db(), removable["id"]
                )
            )
            deleted_movement = inventory.get_db().execute(
                "SELECT service_order_id, action, username FROM service_order_movements "
                "WHERE folio=? AND action='Eliminación'",
                (removable["folio"],),
            ).fetchone()
        self.assertIsNone(deleted_movement["service_order_id"])
        self.assertEqual(deleted_movement["username"], "admin")


if __name__ == "__main__":
    unittest.main()
