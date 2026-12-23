# Inventario Marina

Aplicación web sencilla para administrar equipos, áreas, proveedores y usuarios. Está hecha con Flask, SQLite, HTML y CSS, con componentes de Bootstrap para adaptarse a teléfonos, tabletas y escritorio.

## Requisitos

- Python 3.10 o posterior
- pip

## Inicio rápido en Windows

En PowerShell, desde la carpeta del proyecto:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:SECRET_KEY = "reemplaza-esto-por-una-clave-larga-y-aleatoria"
python app.py
```

Abre `http://127.0.0.1:5000`. La primera vez, la página de configuración permite crear la cuenta administradora. Después, registra primero las áreas y los proveedores para poder dar de alta equipos.

## Acceso desde la red local

Ejecuta `python app.py` desde la carpeta del proyecto. La aplicación escucha en todas las interfaces y usa el puerto `5000` mediante el servidor WSGI Waitress.

Consulta la dirección IPv4 de la computadora con `ipconfig` y abre `http://DIRECCION_IP:5000` desde otro dispositivo de la misma red. Es necesario permitir el puerto TCP 5000 en el Firewall de Windows y mantener ambos dispositivos en una red que permita comunicación entre equipos.

La clave de sesión se guarda de forma persistente en `.flask_secret_key` si no se define `SECRET_KEY` en el entorno. No subas ese archivo al repositorio.

### Administración rápida en Windows

- Ejecuta `iniciar_reiniciar.bat` para reiniciar únicamente la aplicación que escucha en el puerto `5000` y verla disponible en `0.0.0.0`.
- Ejecuta `respaldar_bd.bat` para crear una copia de `inventario.db` en `backups/`. También puede indicar otra carpeta: `respaldar_bd.bat "D:\Respaldos\Inventario"`.
- La retención predeterminada es de 30 días y puede cambiarse editando `RETENTION_DAYS` en `respaldar_bd.bat`.
- Consulta `PROGRAMAR_RESPALDO_WINDOWS.txt` para configurar el respaldo diario automático en el Programador de tareas.

## Organización del código

- `app.py`: configuración de Flask, rutas y funciones que validan y coordinan cada operación.
- `queries.py`: creación y actualización del esquema SQLite, más las consultas de usuarios, equipos, áreas, proveedores, historial y exportación.
- `templates/`: páginas HTML renderizadas por Flask.
- `static/style.css`: estilos y ajustes responsivos.
- `tests/`: pruebas del flujo de inventario y los permisos.

## Roles

- **Administrador:** gestiona usuarios, áreas, proveedores y todos los datos de equipos; puede eliminar equipos.
- **Estándar:** da de alta equipos, solo modifica nombre, área, persona asignada y estatus; puede crear, editar y dar de baja perfiles estándar o de visualización.
- **Visualización:** consulta únicamente equipos activos y sus documentos.

## Notas

- Los equipos se pueden buscar en tiempo real por nombre o número de serie. Cada equipo tiene un QR descargable que incluye todos sus datos; cualquier persona que lo escanee podrá leerlos.
- Los perfiles requieren correo electrónico y contraseña de al menos 8 caracteres; se rechazan secuencias de cuatro números consecutivos.
- Los cambios de perfiles registran quién los hizo. El administrador puede eliminarlos; los usuarios estándar solo pueden darlos de baja.
- El historial de equipos agrupa movimientos por número de serie y muestra el total de movimientos de cada serie.
- El menú **Hospitalario** reúne Equipos, Mantenimiento e Historial. **Administración** da acceso a Usuarios; solo los administradores ven los catálogos de áreas y proveedores.
- **Proveedores** abre el inventario COPISA con marca, modelo, IP, ubicación, ID COPISA, tipo de conexión, serie, estatus y puerto. La lectura en vivo consulta únicamente las impresoras registradas cuyas IP están en las VLAN `10.1.101.0/24`, `10.1.102.0/24` o `10.1.103.0/24`; no busca dispositivos en la red. La lectura usa la página pública de estado compatible con impresoras Kyocera y no requiere iniciar sesión. La ficha no captura tóner manualmente; muestra los niveles publicados por la impresora o **Sin lectura**.
- El inventario COPISA ofrece un historial de altas, ediciones y eliminaciones que identifica al usuario y detalla los campos modificados.
- El módulo **Mantenimiento** muestra órdenes de servicio; desde Equipos se inicia una orden. Las órdenes pueden editarse, archivarse o eliminarse físicamente (solo administración), y su historial registra quién las creó o modificó. Los estados disponibles son **Activa**, **Hecha** y **Archivada**.
- Las altas, modificaciones, bajas y eliminaciones registran fecha, usuario y detalle en el historial. Las eliminaciones conservan una referencia del equipo.
- El historial empieza a registrar movimientos desde esta actualización; los cambios anteriores no se pueden reconstruir.
- Los datos se guardan en `inventario.db`; las órdenes de compra en PDF se guardan en `uploads/`.
- El número de factura se captura como texto; ya no se requiere adjuntar la factura en PDF.
- Las órdenes de compra tienen un límite de 10 MB y deben ser PDF.
- Excel se descarga desde el botón **Descargar Excel** en la vista de equipos.
- Para un despliegue fuera de una computadora de desarrollo, define una clave `SECRET_KEY` privada y ejecuta Flask detrás de un servidor WSGI con HTTPS. No uses el servidor integrado de desarrollo en producción.
- Bootstrap se carga desde CDN, por lo que la interfaz requiere conexión a internet para descargar sus estilos y componentes.
