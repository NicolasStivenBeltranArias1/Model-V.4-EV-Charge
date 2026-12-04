"""Pruebas de integración completas del backend EV Charge con Pytest.

Cubre las siete carpetas del proyecto bajo `app/`:
  - middleware
  - models
  - schemas
  - utils
  - services
  - controllers
  - routes

Restricciones respetadas:
  - Exclusivamente Pytest (sin unittest, sin TestCase, sin mocks de unittest).
  - Usa la base de datos existente configurada en el proyecto (sin crear otra,
    sin alterar modelos ni configuración de conexión, y sin eliminar datos
    preexistentes; cada prueba limpia únicamente los registros que crea).
"""

from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError, OperationalError

# ============================================================================
# CONFIGURACIÓN DE RUTAS Y ENTORNO EXISTENTE (SIN MODIFICAR app/config/database.py)
# ============================================================================
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Carga .env real del proyecto si existe; solo si no hay variables configuradas
# apunta al SQLite existente (J-K/test.db) y provee un SECRET_KEY válido para JWT.
load_dotenv(PROJECT_ROOT / ".env", override=False)
_has_pg_vars = all(os.getenv(k) for k in ("DB_HOST", "DB_PORT", "DB_USER", "DB_PASSWORD", "DB_NAME"))
if not os.getenv("DATABASE_URL") and not _has_pg_vars:
    os.environ["DATABASE_URL"] = f"sqlite:///{(PROJECT_ROOT / 'test.db').as_posix()}"
if not os.getenv("SECRET_KEY") or len(os.getenv("SECRET_KEY", "").strip()) < 32:
    os.environ["SECRET_KEY"] = "test_integration_secret_key_ev_charge_32_chars_min!"
os.environ.setdefault("ALGORITHM", "HS256")
os.environ.setdefault("ACCESS_TOKEN_EXPIRE_MINUTES", "60")

# Importaciones reales del proyecto
from app.config.database import Base, SessionLocal, engine
from app.main import app
from app.middleware.error_handler import (
    CODIGOS,
    MENSAJE_INESPERADO,
    MENSAJES_POR_DEFECTO,
    ErrorHandler,
    registrar_manejadores,
    respuesta_error,
)

# Models (__init__.py registra todas las entidades en Base.metadata)
from app.models import (
    Calificaciones,
    Cargas,
    Compras,
    Contacto,
    Empresa,
    EstacionCargador,
    EstacionPropia,
    EstadoEstacion,
    Favoritos,
    FotoEstacion,
    HistorialEstacion,
    Incidente,
    MensajeCompra,
    MetodosPago,
    Notificacion,
    PagosReserva,
    Reportes,
    Reservas,
    usuarios,
    vehiculos,
)
from app.models.utils import ahora_utc, generar_uuid

# Schemas
from app.schemas.admin_schema import (
    AdminCargaUpdate,
    AdminEstacionOcmUpdate,
    AdminEstadisticas,
    AdminReporteEstado,
    AdminReservaUpdate,
    EstacionCargadorData,
    EstacionPropiaCreate,
    EstacionPropiaUpdate,
    EstadoUpdate,
)
from app.schemas.asistente_schema import AsistenteChatRequest, AsistenteChatResponse
from app.schemas.auth_schemas import (
    PasswordUpdate,
    PerfilUpdate,
    UsuarioOut,
    UsuarioRegistro,
)
from app.schemas.calificaciones_schema import CalificacionCreate, CalificacionUpdate
from app.schemas.cargas_schema import CargaCreate
from app.schemas.compras_schema import (
    AdminCompraUpdate,
    CompraOut,
    EnvioCompra,
    MensajeCompraCrear,
)
from app.schemas.contacto_schema import ContactoCreate, ContactoRespuesta
from app.schemas.empresa_estadisticas_schema import KpisEmpresa
from app.schemas.empresa_schema import (
    CargadorCreate,
    CargadorUpdate,
    EmpresaCrear,
    EmpresaEstadoUpdate,
    EmpresaPalabrasUpdate,
    EmpresaUpdate,
)
from app.schemas.estacion_empresa_schema import (
    EstacionEmpresaCreate,
    EstacionEmpresaUpdate,
    EstacionEstadoUpdate,
)
from app.schemas.favoritos_schemas import FavoritoCreate
from app.schemas.incidente_schema import (
    IncidenteCreate,
    IncidenteEstadoUpdate,
    ReporteEstadoUpdate,
)
from app.schemas.metodos_pago_schema import MetodoPagoCreate, MetodoPagoUpdate
from app.schemas.notificaciones_schema import NotificacionOut
from app.schemas.olvidar_contraseña import (
    ForgotPasswordSchema,
    ResetPasswordSchema,
    VerifyPinSchema,
)
from app.schemas.pago_schema import PagoCreateSchema, PagoResponseSchema
from app.schemas.reportes_schema import ReporteCreate, ReporteUpdate
from app.schemas.reservas_schemas import (
    EscaneoQR,
    ReservaConfirmadaCreate,
    ReservaCotizacion,
    ReservaCreate,
    ReservaUpdate,
)
from app.schemas.vehiculo_schema import VehiculoCreate, VehiculoUpdate

# Utils
from app.utils.catalogo_productos import PRECIOS_PRODUCTOS, precio_producto
from app.utils.constantes import (
    ACCION_HISTORIAL_CREAR,
    CARGADOR_ESTADO_DISPONIBLE,
    EMPRESA_APROBADA,
    EMPRESA_PENDIENTE,
    EMPRESA_SUSPENDIDA,
    ESTADO_CARGA_VALIDADA,
    ESTADO_ESTACION_ACTIVA,
    ESTADO_ESTACION_INACTIVA,
    ESTADO_ESTACION_MANTENIMIENTO,
    ESTADO_INCIDENTE_ABIERTO,
    ESTADO_INCIDENTE_CERRADO,
    ESTADO_INCIDENTE_EN_PROGRESO,
    ESTADO_INCIDENTE_RESUELTO,
    ESTADO_RESERVA_ACTIVA,
    ESTADO_RESERVA_CANCELADA,
    ESTADO_RESERVA_EN_CURSO,
    ESTADO_RESERVA_REALIZADA,
    ROL_ADMIN,
    ROL_EMPRESA,
    ROL_USUARIO,
    TIPOS_CONECTOR,
    zona_colombia,
)
from app.utils.content_filter import (
    contiene_lenguaje_ofensivo,
    normalizar_contenido,
    validar_contenido,
)
from app.utils.estaciones_empresa import (
    empresa_por_texto,
    lista_palabras,
    normalizar as normalizar_texto_empresa,
)
from app.utils.jwt import (
    create_access_token,
    create_reset_token,
    get_current_user,
    require_admin,
    require_empresa,
    usuario_de_reset_token,
    verify_token,
)
from app.utils.rate_limit import LimiteIntentos, error_demasiados_intentos
from app.utils.response import error_response, success_response
from app.utils.security import hash_password, verify_password

# Services
from app.services.asistente_service import (
    _limpiar_texto as limpiar_texto_asistente,
    _respaldo as respaldo_asistente,
    responder as responder_asistente,
)
from app.services.carga_reserva import KW_SIMULADOS, registrar_carga_de_reserva
from app.services.email_service import (
    EmailDeliveryError,
    _correo_oculto,
    enviar_en_segundo_plano,
    send_login_alert_email,
    send_password_reset_email,
    send_welcome_email,
)
from app.services.qr_service import (
    PREFIJO_QR,
    cargadores_estacion,
    codigo_cargador,
    contenido_qr,
    hoja_imprimible,
    leer_qr,
    normalizar_codigo,
    qr_de_estacion,
    validar_ticket_hoja,
)
from app.services.tarifas_service import (
    MAX_HORAS_RESERVA,
    calcular_precio_reserva,
    cotizar_reserva_servidor,
)

# Controllers
from app.controllers import admin_controller
from app.controllers.admin_reporte_semanal_controller import obtener_reporte_semanal
from app.controllers.auth_controller import (
    actualizar_perfil,
    cambiar_password,
    login_user,
    obtener_perfil,
    register_user,
    validar_password_fuerte,
)
from app.controllers.calificaciones_controller import (
    actualizar_calificacion,
    calificaciones_estacion,
    calificar,
    eliminar_calificacion,
    mis_calificaciones,
)
from app.controllers.carga_qr_controller import escanear_qr, procesar_vencimientos, terminar_carga
from app.controllers.cargas_controller import crear_carga, estadisticas_cargas, listar_cargas
from app.controllers.compras_controller import (
    actualizar_estado_pedido,
    enviar_mensaje_admin,
    enviar_mensaje_comprador,
    listar_compras,
    listar_compras_admin,
    obtener_compra,
    obtener_compra_admin,
    resumen_pedidos_admin,
)
from app.controllers.contacto_controller import (
    crear_contacto,
    listar_contactos,
    responder_contacto,
)
from app.controllers.empresa_controller import (
    actualizar_palabras_empresa,
    actualizar_perfil_empresa,
    asegurar_empresa_operativa,
    cambiar_estado_empresa,
    cambiar_password_por_empresa,
    crear_empresa,
    listar_empresas_admin,
    marca_empresa,
    notificar_empresa,
    obtener_empresa_admin,
    obtener_empresa_por_usuario,
)
from app.controllers.empresa_estaciones_api_controller import (
    cambiar_estado_estacion_api_empresa,
    listar_estaciones_api_empresa,
)
from app.controllers.empresa_estaciones_controller import (
    actualizar_cargador,
    actualizar_estacion_empresa,
    agregar_cargador,
    cambiar_estado_estacion_empresa,
    cargador_por_referencia,
    crear_estacion_empresa,
    detalle_estacion_empresa,
    eliminar_estacion_empresa,
    listar_estaciones_empresa,
    quitar_cargador,
    referencias_cargador,
)
from app.controllers.empresa_estadisticas_controller import (
    dashboard_empresa,
    estadisticas_por_cargador,
    estadisticas_por_estacion,
    resenas_empresa,
    resumen_empresa,
    serie_temporal,
)
from app.controllers.empresa_fotos_controller import (
    _tipo_por_firma,
    eliminar_foto,
    eliminar_foto_admin,
    listar_fotos_admin,
    obtener_contenido_foto,
    subir_foto,
    subir_foto_admin,
)
from app.controllers.empresa_incidentes_controller import (
    cambiar_estado_incidente_empresa,
    cambiar_estado_reporte_empresa,
    crear_incidente_empresa,
    detalle_incidente_empresa,
    listar_incidentes_empresa,
    listar_reportes_empresa,
    reporte_a_incidente,
)
from app.controllers.empresa_reporte_controller import _rango_mes, generar_reporte_mensual
from app.controllers.estacion_estado_controller import cambiar_estado
from app.controllers.estado_controller import obtener_estado_estacion, obtener_estados_lote
from app.controllers.favoritos_controller import (
    agregar_favorito,
    listar_favoritos,
    quitar_favorito,
)
from app.controllers.historial_controller import listar_historial, registrar_historial
from app.controllers.mapa_controller import MapaController
from app.controllers.metodo_pago_controller import (
    actualizar_pago,
    crear_pago,
    eliminar_pago,
    listar_pagos,
)
from app.controllers.notificaciones_controller import (
    crear_notificacion,
    eliminar_notificacion,
    listar_notificaciones,
    listar_notificaciones_admin_global,
    marcar_notificaciones_admin_leidas,
    marcar_notificaciones_leidas,
)
from app.controllers.reportes_controller import (
    actualizar_reporte,
    crear_reporte,
    eliminar_reporte,
    mis_reportes,
    reportes_estacion,
)
from app.controllers.reservas_controller import (
    actualizar_reserva,
    cancelar_reserva,
    crear_reserva,
    crear_reserva_confirmada,
    eliminar_reserva,
    listar_mis_reservas,
)
from app.controllers.vehiculo_controller import (
    actualizar_vehiculo,
    crear_vehiculo,
    eliminar_vehiculo,
    listar_vehiculos,
)


# ============================================================================
# FIXTURES COMPARTIDOS DE PYTEST
# ============================================================================
PASSWORD_PRUEBA = "EvCharge2026*"
PNG_MINIMO = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc`\x00\x00"
    b"\x00\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _uid() -> str:
    return uuid.uuid4().hex[:10]


@pytest.fixture()
def db_session():
    """Sesión real contra la base de datos configurada del proyecto."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.rollback()
        db.close()


@pytest.fixture()
def client():
    """Cliente HTTP real de FastAPI conectado a la aplicación y BD existentes."""
    return TestClient(app)


@pytest.fixture()
def limpiar_datos(db_session):
    """Registra IDs creados durante la prueba y los elimina al finalizar sin tocar datos previos."""
    creados = {
        "usuarios": [],
        "empresas": [],
        "estaciones": [],
        "estados_ocm": [],
        "contactos": [],
        "historial": [],
    }
    yield creados

    # Limpieza ordenada respetando claves foráneas y tablas sin FK
    db = SessionLocal()
    try:
        for hid in creados["historial"]:
            db.query(HistorialEstacion).filter(HistorialEstacion.id == hid).delete(synchronize_session=False)
        for cid in creados["contactos"]:
            db.query(Contacto).filter(Contacto.id == cid).delete(synchronize_session=False)
        for ocm_id in creados["estados_ocm"]:
            db.query(EstadoEstacion).filter(EstadoEstacion.estacion_ocm_id == ocm_id).delete(synchronize_session=False)
            db.query(FotoEstacion).filter(FotoEstacion.estacion_ocm_id == ocm_id).delete(synchronize_session=False)
            db.query(Reservas).filter(Reservas.estacion_ocm_id == ocm_id).delete(synchronize_session=False)
            db.query(Cargas).filter(Cargas.estacion_ocm_id == ocm_id).delete(synchronize_session=False)
            db.query(Reportes).filter(Reportes.estacion_ocm_id == ocm_id).delete(synchronize_session=False)
            db.query(Calificaciones).filter(Calificaciones.estacion_ocm_id == ocm_id).delete(synchronize_session=False)
            db.query(Favoritos).filter(Favoritos.estacion_ocm_id == ocm_id).delete(synchronize_session=False)
        for eid in creados["estaciones"]:
            db.query(Incidente).filter(Incidente.estacion_id == eid).delete(synchronize_session=False)
            db.query(HistorialEstacion).filter(HistorialEstacion.estacion_id == eid).delete(synchronize_session=False)
            db.query(FotoEstacion).filter(FotoEstacion.estacion_id == eid).delete(synchronize_session=False)
            db.query(EstacionCargador).filter(EstacionCargador.estacion_id == eid).delete(synchronize_session=False)
            db.query(Reservas).filter(Reservas.estacion_ocm_id == eid).delete(synchronize_session=False)
            db.query(Cargas).filter(Cargas.estacion_ocm_id == eid).delete(synchronize_session=False)
            db.query(Reportes).filter(Reportes.estacion_ocm_id == eid).delete(synchronize_session=False)
            db.query(Calificaciones).filter(Calificaciones.estacion_ocm_id == eid).delete(synchronize_session=False)
            db.query(Favoritos).filter(Favoritos.estacion_ocm_id == eid).delete(synchronize_session=False)
            db.query(EstacionPropia).filter(EstacionPropia.id == eid).delete(synchronize_session=False)
        for emp_id in creados["empresas"]:
            db.query(HistorialEstacion).filter(HistorialEstacion.empresa_id == emp_id).delete(synchronize_session=False)
            db.query(Incidente).filter(Incidente.empresa_id == emp_id).delete(synchronize_session=False)
            db.query(Empresa).filter(Empresa.id == emp_id).delete(synchronize_session=False)
        for uid in creados["usuarios"]:
            db.query(Notificacion).filter(Notificacion.usuario_id == uid).delete(synchronize_session=False)
            db.query(PagosReserva).filter(PagosReserva.usuario_id == uid).delete(synchronize_session=False)
            compra_ids = [c.id for c in db.query(Compras.id).filter(Compras.usuario_id == uid).all()]
            if compra_ids:
                db.query(MensajeCompra).filter(MensajeCompra.compra_id.in_(compra_ids)).delete(synchronize_session=False)
            db.query(Compras).filter(Compras.usuario_id == uid).delete(synchronize_session=False)
            db.query(Reservas).filter(Reservas.usuario_id == uid).delete(synchronize_session=False)
            db.query(Cargas).filter(Cargas.usuario_id == uid).delete(synchronize_session=False)
            db.query(MetodosPago).filter(MetodosPago.usuario_id == uid).delete(synchronize_session=False)
            db.query(Favoritos).filter(Favoritos.usuario_id == uid).delete(synchronize_session=False)
            db.query(Reportes).filter(Reportes.usuario_id == uid).delete(synchronize_session=False)
            db.query(Calificaciones).filter(Calificaciones.usuario_id == uid).delete(synchronize_session=False)
            db.query(vehiculos).filter(vehiculos.usuario_id == uid).delete(synchronize_session=False)
            db.query(Contacto).filter(Contacto.usuario_id == uid).delete(synchronize_session=False)
            db.query(usuarios).filter(usuarios.id == uid).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()


def _crear_usuario_prueba(db, limpiar_datos, *, rol: str = ROL_USUARIO, prefijo: str = "usr") -> tuple[usuarios, dict[str, str]]:
    tag = _uid()
    user = usuarios(
        nombre=f"Test_{prefijo}",
        apellido="Integracion",
        email=f"test_{prefijo}_{tag}@evcharge.com",
        password_hash=hash_password(PASSWORD_PRUEBA),
        rol=rol,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    limpiar_datos["usuarios"].append(user.id)
    token = create_access_token({"sub": user.id}, user.token_version or 0)
    return user, {"Authorization": f"Bearer {token}"}


def _crear_empresa_prueba(
    db, limpiar_datos, *, estado: str = EMPRESA_APROBADA, palabras_clave: str | None = None
) -> tuple[usuarios, Empresa, dict[str, str], dict]:
    user, headers = _crear_usuario_prueba(db, limpiar_datos, rol=ROL_EMPRESA, prefijo="emp")
    tag = _uid()
    empresa = Empresa(
        usuario_id=user.id,
        nombre_comercial=f"Empresa Test {tag}",
        razon_social=f"Empresa Test {tag} SAS",
        nit=f"900{tag[:6]}",
        email_contacto=f"contacto_{tag}@evcharge.com",
        color_hex="#16a34a",
        estado=estado,
        palabras_clave=palabras_clave,
        creada_por_admin=True,
    )
    db.add(empresa)
    db.commit()
    db.refresh(empresa)
    limpiar_datos["empresas"].append(empresa.id)
    ctx = {
        "empresa": empresa,
        "empresa_id": empresa.id,
        "usuario_id": user.id,
        "usuario_email": user.email,
        "usuario_nombre": f"{user.nombre} {user.apellido}".strip(),
    }
    return user, empresa, headers, ctx


def _crear_estacion_propia_prueba(
    db,
    limpiar_datos,
    *,
    empresa_id: str | None = None,
    estado: str = ESTADO_ESTACION_ACTIVA,
    conector: str = "CCS",
    potencia_kw: float = 50.0,
) -> tuple[EstacionPropia, EstacionCargador]:
    tag = _uid()
    est = EstacionPropia(
        nombre=f"Estacion Test {tag}",
        direccion="Calle 100 # 15-20",
        lat=4.685,
        lon=-74.055,
        tipo_conector=conector,
        potencia_kw=potencia_kw,
        operador="EV Charge Test",
        activa=estado == ESTADO_ESTACION_ACTIVA,
        estado=estado,
        empresa_id=empresa_id,
    )
    db.add(est)
    db.flush()
    carg = EstacionCargador(
        estacion_id=est.id,
        numero=1,
        tipo_conector=conector,
        potencia_kw=potencia_kw,
        corriente="DC",
        bahias=1,
        estado=CARGADOR_ESTADO_DISPONIBLE,
    )
    db.add(carg)
    db.commit()
    db.refresh(est)
    db.refresh(carg)
    limpiar_datos["estaciones"].append(est.id)
    return est, carg


# ============================================================================
# PRUEBAS DE INTEGRACIÓN - MIDDLEWARE
# Archivo: app/middleware/error_handler.py
# ============================================================================

def test_middleware_respuesta_error_y_codigos():
    """
    Carpeta: middleware | Archivo: error_handler.py
    Evalua: Construcción estandarizada de respuestas JSON con `respuesta_error` y mapa `CODIGOS`.
    Resultado esperado: Cada código HTTP mapea a su clave `codigo` y conserva `success=False` y `detail`.
    """
    resp = respuesta_error(404, "Recurso ausente")
    assert resp.status_code == 404
    assert CODIGOS[422] == "validacion"
    assert b'"success":false' in resp.body
    assert b'"codigo":"no_encontrado"' in resp.body
    assert b'"mensaje":"Recurso ausente"' in resp.body


def test_middleware_http_404_y_405_en_app_real(client):
    """
    Carpeta: middleware | Archivo: error_handler.py
    Evalua: Manejador `manejar_http` registrado sobre FastAPI ante rutas inexistentes y métodos inválidos.
    Resultado esperado: 404 y 405 devuelven JSON uniforme en español sin filtrar detalles internos.
    """
    r404 = client.get(f"/ruta-inexistente-{_uid()}")
    assert r404.status_code == 404
    body_404 = r404.json()
    assert body_404["success"] is False
    assert body_404["codigo"] == "no_encontrado"
    assert body_404["mensaje"] == MENSAJES_POR_DEFECTO[404]

    r405 = client.delete("/")
    assert r405.status_code == 405
    body_405 = r405.json()
    assert body_405["success"] is False
    assert body_405["codigo"] == "metodo_no_permitido"


def test_middleware_validacion_422_oculta_input_sensible(client):
    """
    Carpeta: middleware | Archivo: error_handler.py
    Evalua: Manejador `manejar_validacion` ante payloads inválidos en `/auth/registro`.
    Resultado esperado: Retorna HTTP 422 con `codigo='validacion'` y sin incluir `input` ni `ctx` en `detail`.
    """
    resp = client.post("/auth/registro", json={"nombre": "Ana", "email": "correo-malo"})
    assert resp.status_code == 422
    data = resp.json()
    assert data["success"] is False
    assert data["codigo"] == "validacion"
    assert isinstance(data["detail"], list) and len(data["detail"]) >= 1
    assert all("input" not in item and "ctx" not in item for item in data["detail"])


def test_middleware_error_handler_captura_excepcion_no_controlada():
    """
    Carpeta: middleware | Archivo: error_handler.py
    Evalua: Clase `ErrorHandler` (BaseHTTPMiddleware) cuando un endpoint lanza una excepción no controlada.
    Resultado esperado: Retorna HTTP 500 con mensaje genérico sin exponer el traceback ni datos sensibles.
    """
    app_prueba = FastAPI()
    registrar_manejadores(app_prueba)
    app_prueba.add_middleware(ErrorHandler)

    @app_prueba.get("/boom")
    def boom():
        raise RuntimeError("Falla SQL interna secreta: tabla usuarios")

    c = TestClient(app_prueba, raise_server_exceptions=False)
    resp = c.get("/boom")
    assert resp.status_code == 500
    data = resp.json()
    assert data["success"] is False
    assert data["codigo"] == "error_servidor"
    assert data["mensaje"] == MENSAJE_INESPERADO
    assert "secreta" not in resp.text


# ============================================================================
# PRUEBAS DE INTEGRACIÓN - MODELS
# Archivos: app/models/__init__.py, utils.py y los 19 módulos de entidades ORM
# ============================================================================

def test_models_conexion_y_tablas_existentes(db_session):
    """
    Carpeta: models | Archivos: __init__.py y todos los *_model.py
    Evalua: Conexión real a la base de datos y correspondencia de tablas registradas en `Base.metadata`.
    Resultado esperado: Las 20 tablas definidas en los modelos existen en la base de datos conectada.
    """
    assert db_session.execute(text("SELECT 1")).scalar() == 1
    tablas_db = set(inspect(engine).get_table_names())
    tablas_modelos = set(Base.metadata.tables.keys())
    assert len(tablas_modelos) == 20
    assert tablas_modelos.issubset(tablas_db)


def test_models_utils_uuid_y_fecha():
    """
    Carpeta: models | Archivo: utils.py
    Evalua: Generación de UUID únicos (`generar_uuid`) y marca temporal UTC (`ahora_utc`).
    Resultado esperado: Genera UUID v4 válidos distintos y datetime con zona UTC.
    """
    u1, u2 = generar_uuid(), generar_uuid()
    assert u1 != u2
    assert uuid.UUID(u1).version == 4
    dt = ahora_utc()
    assert dt.tzinfo == timezone.utc


def test_models_usuario_vehiculo_y_relaciones(db_session, limpiar_datos):
    """
    Carpeta: models | Archivos: usuario_model.py, vehiculo_model.py
    Evalua: Persistencia, propiedad derivada `is_admin` y relación bidireccional `vehiculos_rel` / `dueno`.
    Resultado esperado: Usuario y vehículo se persisten y enlazan correctamente en BD.
    """
    u_normal, _ = _crear_usuario_prueba(db_session, limpiar_datos, rol=ROL_USUARIO, prefijo="modu")
    u_admin, _ = _crear_usuario_prueba(db_session, limpiar_datos, rol=ROL_ADMIN, prefijo="moda")
    assert u_normal.is_admin is False
    assert u_admin.is_admin is True

    v = vehiculos(usuario_id=u_normal.id, marca="BYD", modelo="Dolphin", anio=2025, autonomia_km=405.0, tipo_conector="CCS")
    db_session.add(v)
    db_session.commit()
    db_session.refresh(u_normal)
    assert len(u_normal.vehiculos_rel) == 1
    assert u_normal.vehiculos_rel[0].dueno.id == u_normal.id


def test_models_empresa_estacion_cargador_incidente_historial_foto(db_session, limpiar_datos):
    """
    Carpeta: models | Archivos: empresa_model.py, estacion_propia_model.py, estacion_cargador_model.py,
                              incidente_model.py, historial_estacion_model.py, foto_estacion_model.py
    Evalua: Persistencia y relaciones entre Empresa, EstacionPropia, EstacionCargador, Incidente,
            HistorialEstacion y restricción CHECK de FotoEstacion.
    Resultado esperado: Relaciones y restricción `ck_fotos_estacion_una_estacion` funcionan en BD real.
    """
    user, empresa, _, _ = _crear_empresa_prueba(db_session, limpiar_datos)
    est, carg = _crear_estacion_propia_prueba(db_session, limpiar_datos, empresa_id=empresa.id)
    assert est.empresa.id == empresa.id
    assert est.id in [e.id for e in empresa.estaciones]

    inc = Incidente(
        estacion_id=est.id,
        cargador_id=carg.id,
        empresa_id=empresa.id,
        usuario_id=user.id,
        tipo="falla",
        titulo="Falla modelo",
        prioridad="alta",
    )
    hist = HistorialEstacion(
        estacion_id=est.id,
        estacion_nombre=est.nombre,
        direccion=est.direccion or "",
        empresa_id=empresa.id,
        usuario_id=user.id,
        usuario_nombre=user.nombre,
        accion=ACCION_HISTORIAL_CREAR,
    )
    foto = FotoEstacion(
        estacion_id=est.id,
        archivo=f"{_uid()}.png",
        tipo="image/png",
        tamano_bytes=len(PNG_MINIMO),
        contenido=PNG_MINIMO,
    )
    db_session.add_all([inc, hist, foto])
    db_session.commit()
    limpiar_datos["historial"].append(hist.id)
    assert inc.estacion.id == est.id
    assert inc.cargador.id == carg.id

    # Verifica CheckConstraint: no permite ambos NULL o ambos con valor
    foto_invalida = FotoEstacion(
        estacion_id=est.id,
        estacion_ocm_id="OCM-999",
        archivo="bad.png",
        tipo="image/png",
        tamano_bytes=10,
        contenido=b"123",
    )
    db_session.add(foto_invalida)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_models_estado_estacion_y_unicidad_ocm(db_session, limpiar_datos):
    """
    Carpeta: models | Archivo: estado_estacion_model.py
    Evalua: Persistencia y restricción `uq_estado_estacion_ocm_id` en `estados_estaciones`.
    Resultado esperado: No permite duplicar `estacion_ocm_id`.
    """
    ocm_id = f"OCM-MOD-{_uid()}"
    limpiar_datos["estados_ocm"].append(ocm_id)
    e1 = EstadoEstacion(estacion_ocm_id=ocm_id, estado="activa", nombre="Est OCM")
    db_session.add(e1)
    db_session.commit()

    db_session.add(EstadoEstacion(estacion_ocm_id=ocm_id, estado="mantenimiento"))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_models_operacion_usuario_reservas_pagos_cargas_comunidad(db_session, limpiar_datos):
    """
    Carpeta: models | Archivos: reserva_model.py, pago_reserva_model.py, carga_model.py,
                              metodo_pago_model.py, favorito_model.py, reporte_model.py,
                              calificacion_model.py, notificacion_model.py, contacto_model.py,
                              compra_model.py
    Evalua: Persistencia y relaciones ORM de los modelos transaccionales y de comunidad.
    Resultado esperado: Todos los registros se guardan con sus claves foráneas y relaciones intactas.
    """
    user, _ = _crear_usuario_prueba(db_session, limpiar_datos, prefijo="modtx")
    est_id = f"OCM-TX-{_uid()}"
    limpiar_datos["estados_ocm"].append(est_id)
    inicio = datetime.now(timezone.utc) + timedelta(hours=2)
    fin = inicio + timedelta(hours=1)

    reserva = Reservas(
        usuario_id=user.id,
        estacion_ocm_id=est_id,
        cargador_id=f"{est_id}-1",
        estacion_nombre="Estacion Modelo",
        fecha_hora_inicio=inicio.replace(tzinfo=None),
        fecha_hora_fin=fin.replace(tzinfo=None),
        costo_pagado=9000.0,
        estado=ESTADO_RESERVA_ACTIVA,
    )
    db_session.add(reserva)
    db_session.flush()

    pago_r = PagosReserva(
        usuario_id=user.id,
        transaccion_id=f"TX-MOD-{_uid()}",
        monto=9000.0,
        metodo="nequi",
        reserva_id=reserva.id,
    )
    carga = Cargas(
        usuario_id=user.id,
        estacion_ocm_id=est_id,
        kwh_cargados=12.5,
        costo_estimado=9000.0,
        estado=ESTADO_CARGA_VALIDADA,
    )
    mp = MetodosPago(usuario_id=user.id, tipo="Nequi", numero="**** 1234", estado=True)
    fav = Favoritos(usuario_id=user.id, estacion_ocm_id=est_id, estacion_nombre="Estacion Modelo")
    rep = Reportes(usuario_id=user.id, estacion_ocm_id=est_id, tipo="averia", descripcion="Conector flojo")
    cal = Calificaciones(usuario_id=user.id, estacion_ocm_id=est_id, puntaje=5, comentario="Excelente")
    notif = Notificacion(usuario_id=user.id, titulo="Hola", mensaje="Prueba", tipo="sistema")
    cont = Contacto(usuario_id=user.id, nombre="Test", correo=user.email, mensaje="Consulta")
    compra = Compras(
        usuario_id=user.id,
        producto="Wallbox Inteligente 22 kW",
        cantidad=1,
        monto=7800000.0,
        metodo="pse",
        transaccion_id=f"TX-CMP-{_uid()}",
    )
    db_session.add_all([pago_r, carga, mp, fav, rep, cal, notif, cont, compra])
    db_session.flush()
    msg = MensajeCompra(compra_id=compra.id, autor_id=user.id, es_admin=False, texto="Cuando llega?")
    db_session.add(msg)
    db_session.commit()
    limpiar_datos["contactos"].append(cont.id)

    db_session.refresh(compra)
    assert len(compra.mensajes) == 1
    assert compra.usuario.id == user.id
    assert reserva.usuario.id == user.id
    assert carga.usuario.id == user.id
    assert rep.usuario.id == user.id
    assert cal.usuario.id == user.id


# ============================================================================
# PRUEBAS DE INTEGRACIÓN - SCHEMAS
# Archivos: los 19 módulos en app/schemas/
# ============================================================================

def test_schemas_auth_vehiculo_y_olvidar_contrasena():
    """
    Carpeta: schemas | Archivos: auth_schemas.py, vehiculo_schema.py, olvidar_contraseña.py
    Evalua: Validación de campos obligatorios, opcionales y tipos en autenticación, vehículos y recuperación.
    Resultado esperado: Acepta entradas válidas y lanza `ValidationError` ante correos o longitudes inválidas.
    """
    reg = UsuarioRegistro(nombre="Carlos", email="carlos@evcharge.co", password=PASSWORD_PRUEBA)
    assert reg.apellido == ""
    with pytest.raises(ValidationError):
        UsuarioRegistro(nombre="Carlos", email="no-es-correo", password=PASSWORD_PRUEBA)

    u_out = UsuarioOut(id="1", nombre="Carlos", email="carlos@evcharge.co", created_at=ahora_utc())
    assert u_out.rol == "usuario"
    assert PerfilUpdate(nombre="Nuevo").email is None
    assert PasswordUpdate(old_password="a", new_password="b").new_password == "b"

    veh = VehiculoCreate(marca="Tesla", modelo="Model 3", tipo_conector="CCS")
    assert veh.autonomia_km == 300 and veh.activo is True
    assert VehiculoUpdate(autonomia_km=420).autonomia_km == 420
    with pytest.raises(ValidationError):
        VehiculoCreate(marca="Tesla", modelo="Model 3", autonomia_km="no-numero", tipo_conector="CCS")

    assert ForgotPasswordSchema(email="a@b.com").email == "a@b.com"
    assert VerifyPinSchema(email="a@b.com", pin="123456").pin == "123456"
    with pytest.raises(ValidationError):
        VerifyPinSchema(email="a@b.com", pin="")
    assert ResetPasswordSchema(token="tok", new_password="Clave123*").token == "tok"


def test_schemas_admin_empresa_estacion_e_incidente():
    """
    Carpeta: schemas | Archivos: admin_schema.py, empresa_schema.py, estacion_empresa_schema.py,
                               empresa_estadisticas_schema.py, incidente_schema.py
    Evalua: Validadores personalizados de conectores, colores hex, URLs, palabras clave, cargadores e incidentes.
    Resultado esperado: Normaliza datos válidos y rechaza valores fuera de catálogo o reglas de negocio.
    """
    assert EstacionCargadorData(tipo_conector="CCS", potencia_kw=50, estado="disponible").bahias == 1
    with pytest.raises(ValidationError):
        EstacionCargadorData(tipo_conector="CCS", potencia_kw=50, estado="roto")

    est_admin = EstacionPropiaCreate(nombre="Norte", lat=4.7, lon=-74.0, tipo_conector="CCS", potencia_kw=50)
    assert est_admin.estado == "activa"
    assert EstacionPropiaUpdate(nombre="Sur").nombre == "Sur"
    assert EstadoUpdate(estado="mantenimiento", motivo="Revision").estado == "mantenimiento"
    assert AdminEstacionOcmUpdate(estado="activa").estado == "activa"
    assert AdminReservaUpdate(estado="activa").estado == "activa"
    assert AdminCargaUpdate(estado="validada").estado == "validada"
    assert AdminReporteEstado(estado="resuelto").estado == "resuelto"
    assert AdminEstadisticas(
        total_usuarios=1, total_vehiculos=1, total_reservas_activas=0,
        total_cargas=0, total_kwh_cargados=0.0, total_reportes_abiertos=0, total_estaciones_propias=0,
    ).total_empresas == 0

    emp = EmpresaCrear(
        nombre_comercial="Volt Colombia",
        color_hex="#AABBCC",
        logo_url="https://ejemplo.com/logo.png",
        palabras_clave="Volt, volt-co",
        usuario_existente_email="user@ejemplo.com",
    )
    assert emp.color_hex == "#aabbcc"
    with pytest.raises(ValidationError):
        EmpresaCrear(
            nombre_comercial="Volt",
            usuario_existente_email="a@b.com",
            usuario_nombre="Nuevo",
            usuario_email="c@d.com",
            usuario_password=PASSWORD_PRUEBA,
        )
    with pytest.raises(ValidationError):
        EmpresaUpdate(logo_url="javascript:alert(1)")
    with pytest.raises(ValidationError):
        EmpresaPalabrasUpdate(palabras_clave="ab")
    with pytest.raises(ValidationError):
        EmpresaEstadoUpdate(estado="bloqueada")

    c1 = CargadorCreate(numero=1, tipo_conector="CCS", potencia_kw=50)
    est_emp = EstacionEmpresaCreate(nombre="Sede 1", lat=4.6, lon=-74.1, cargadores=[c1])
    assert len(est_emp.cargadores) == 1
    with pytest.raises(ValidationError):
        EstacionEmpresaCreate(nombre="Sede 1", lat=4.6, lon=-74.1, cargadores=[c1, c1])
    with pytest.raises(ValidationError):
        EstacionEstadoUpdate(estado="mantenimiento", motivo="corto")
    assert EstacionEmpresaUpdate(nombre="Sede 2").nombre == "Sede 2"
    assert CargadorUpdate(potencia_kw=60).potencia_kw == 60

    kpis = KpisEmpresa(
        total_estaciones=1, estaciones_activas=1, estaciones_mantenimiento=0,
        total_cargadores=1, cargadores_disponibles=1, cargas_mes=0,
        kwh_mes=0.0, ingresos_mes=0.0, reservas_proximas=0, total_resenas=0,
    )
    assert kpis.calificacion_promedio is None

    inc = IncidenteCreate(estacion_id="e1", titulo="Falla cable", tipo="falla", prioridad="alta")
    assert inc.bloquea_estacion is False
    with pytest.raises(ValidationError):
        IncidenteCreate(estacion_id="e1", titulo="Falla", tipo="desconocido")
    assert IncidenteEstadoUpdate(estado="en_progreso").estado == "en_progreso"
    assert ReporteEstadoUpdate(estado="resuelto").estado == "resuelto"


def test_schemas_reservas_pagos_compras_y_comunidad():
    """
    Carpeta: schemas | Archivos: reservas_schemas.py, pago_schema.py, compras_schema.py,
                               calificaciones_schema.py, cargas_schema.py, contacto_schema.py,
                               favoritos_schemas.py, metodos_pago_schema.py, notificaciones_schema.py,
                               reportes_schema.py, asistente_schema.py
    Evalua: Validaciones de montos, teléfonos, rangos de duración, historial de chat y campos requeridos.
    Resultado esperado: Instancia modelos válidos y rechaza formatos o rangos incorrectos.
    """
    ahora = ahora_utc()
    r = ReservaCreate(estacion_ocm_id="1", fecha_hora_inicio=ahora, fecha_hora_fin=ahora + timedelta(hours=1))
    assert ReservaConfirmadaCreate(**r.model_dump(), transaccion_id="TX-1").transaccion_id == "TX-1"
    assert ReservaUpdate(estacion_nombre="Nueva").estacion_nombre == "Nueva"
    assert ReservaCotizacion(duracion_horas=2).duracion_horas == 2
    with pytest.raises(ValidationError):
        ReservaCotizacion(duracion_horas=30)
    assert EscaneoQR(codigo="ABCDE-FGHJK").codigo == "ABCDE-FGHJK"

    envio = EnvioCompra(
        contacto_nombre="Laura Perez",
        contacto_telefono="+573001112233",
        direccion_envio="Cra 7 # 45-10",
        ciudad="Bogotá",
    )
    with pytest.raises(ValidationError):
        EnvioCompra(
            contacto_nombre="Laura",
            contacto_telefono="abc",
            direccion_envio="Cra 7 # 45-10",
            ciudad="Bogotá",
        )
    assert MensajeCompraCrear(texto="Hola").texto == "Hola"
    assert AdminCompraUpdate(estado_pedido="enviado").estado_pedido == "enviado"
    assert CompraOut(
        id="c1", producto="Wallbox", monto=1000, metodo="pse", transaccion_id="TX1",
        estado="aprobada", created_at=ahora,
    ).cantidad == 1

    pago = PagoCreateSchema(tipo_pago="producto", item="Wallbox", monto=1000, metodo="pse", envio=envio)
    assert pago.cantidad == 1
    with pytest.raises(ValidationError):
        PagoCreateSchema(tipo_pago="producto", item="Wallbox", monto=-5, metodo="pse")
    assert PagoResponseSchema(id=1, transaccion_id="T", estado="aprobado", monto=10, item="X", mensaje="OK").id == 1

    assert CalificacionCreate(estacion_ocm_id="1", puntaje=4).comentario == ""
    assert CalificacionUpdate(puntaje=5).puntaje == 5
    assert CargaCreate(estacion_ocm_id="1", kwh_cargados=10.5, costo_estimado=5000).notas == ""
    assert ContactoCreate(nombre="Ana", correo="ana@test.com", mensaje="Hola").apellido == ""
    assert ContactoRespuesta(respuesta="Recibido").respuesta == "Recibido"
    assert FavoritoCreate(estacion_ocm_id="1").estacion_nombre == ""
    assert MetodoPagoCreate(tipo="Nequi", numero="3001234567").estado is True
    assert MetodoPagoUpdate(estado=False).estado is False
    assert NotificacionOut(id="1", titulo="T", mensaje="M", tipo="sistema", leida=False, created_at=ahora).leida is False
    assert ReporteCreate(estacion_ocm_id="1", tipo="averia").descripcion == ""
    assert ReporteUpdate(tipo="otro").tipo == "otro"
    assert AsistenteChatRequest(pregunta="¿Cómo reservo?").historial == []
    assert AsistenteChatResponse(respuesta="Así").respaldo_local is False
    with pytest.raises(ValidationError):
        AsistenteChatRequest(pregunta="")


# ============================================================================
# PRUEBAS DE INTEGRACIÓN - UTILS
# Archivos: app/utils/*.py (__init__.py vacío, verificado por importación del paquete)
# ============================================================================

def test_utils_catalogo_y_constantes():
    """
    Carpeta: utils | Archivos: catalogo_productos.py, constantes.py, __init__.py
    Evalua: Consulta oficial de precios, zona horaria de Colombia y enumeraciones de negocio.
    Resultado esperado: Devuelve precios oficiales en COP, `None` para inexistentes y zona UTC-5 válida.
    """
    assert precio_producto("  Wallbox Inteligente 22 kW ") == 7_800_000
    assert precio_producto("Producto Inexistente") is None
    assert len(PRECIOS_PRODUCTOS) >= 9
    assert "CCS" in TIPOS_CONECTOR
    assert zona_colombia() is not None


def test_utils_content_filter():
    """
    Carpeta: utils | Archivo: content_filter.py
    Evalua: Normalización de texto con leet-speak/tildes y bloqueo de lenguaje ofensivo.
    Resultado esperado: Detecta insultos disfrazados, permite texto respetuoso y lanza HTTP 400 al validar.
    """
    assert normalizar_contenido("H0l@ Múnd0!") == "holamundoi"
    assert normalizar_contenido("H0l@ Múnd0") == "holamundo"
    assert contiene_lenguaje_ofensivo("Excelente servicio de carga") is False
    assert contiene_lenguaje_ofensivo("Esto es una m13rd@") is True
    assert contiene_lenguaje_ofensivo("que h.p") is True
    validar_contenido("Cargador rápido y limpio")
    with pytest.raises(Exception) as exc:
        validar_contenido("Servicio idiota")
    assert getattr(exc.value, "status_code", None) == 400


def test_utils_estaciones_empresa():
    """
    Carpeta: utils | Archivo: estaciones_empresa.py
    Evalua: Normalización de nombres, extracción sin repetidas de palabras clave y cruce por texto.
    Resultado esperado: Empareja textos sin importar mayúsculas/tildes y retorna None si no coincide.
    """
    assert normalizar_texto_empresa("  Énel   X ") == "enel x"
    assert lista_palabras("Enel X, enelx , Enel  x, ") == ["enel x", "enelx"]
    empresas = [("EMP_ENEL", ["enel x"]), ("EMP_TERPEL", ["terpel"])]
    assert empresa_por_texto("Estación Terpel Voltex", empresas) == "EMP_TERPEL"
    assert empresa_por_texto("Otra estación", empresas) is None


def test_utils_jwt_y_security(db_session, limpiar_datos):
    """
    Carpeta: utils | Archivos: jwt.py, security.py
    Evalua: Hashing bcrypt, creación/decodificación de access y reset tokens, revocación por `token_version`
            y dependencias de autorización (`get_current_user`, `require_admin`, `require_empresa`).
    Resultado esperado: Verifica contraseñas reales, rechaza tokens inválidos/revocados y aplica roles.
    """
    hashed = hash_password(PASSWORD_PRUEBA)
    assert verify_password(PASSWORD_PRUEBA, hashed) is True
    assert verify_password("Incorrecta1*", hashed) is False
    assert verify_password("abc", "hash-corrupto") is False

    user, _ = _crear_usuario_prueba(db_session, limpiar_datos, rol=ROL_USUARIO, prefijo="jwt")
    token = create_access_token({"sub": user.id}, user.token_version or 0)
    payload = verify_token(token)
    assert payload["sub"] == user.id
    assert get_current_user(token=token, db=db_session).id == user.id

    with pytest.raises(Exception) as exc_admin:
        require_admin(current_user=user)
    assert getattr(exc_admin.value, "status_code", None) == 403
    with pytest.raises(Exception) as exc_emp:
        require_empresa(current_user=user)
    assert getattr(exc_emp.value, "status_code", None) == 403

    # Reset token invalidado automáticamente al cambiar password_hash
    r_token = create_reset_token(user)
    assert usuario_de_reset_token(r_token, db_session).id == user.id
    user.token_version = 1
    user.password_hash = hash_password("OtraClave2026*")
    db_session.commit()
    with pytest.raises(Exception):
        get_current_user(token=token, db=db_session)
    with pytest.raises(Exception):
        usuario_de_reset_token(r_token, db_session)


def test_utils_rate_limit_y_response():
    """
    Carpeta: utils | Archivos: rate_limit.py, response.py
    Evalua: Limitador de ventana deslizante en memoria y helpers `success_response` / `error_response`.
    Resultado esperado: Bloquea al superar el máximo, limpia la clave y genera respuestas HTTP esperadas.
    """
    lim = LimiteIntentos(maximo=2, ventana_segundos=60)
    clave = f"test:{_uid()}"
    assert lim.consumir(clave) is True
    assert lim.consumir(clave) is True
    assert lim.consumir(clave) is False
    assert lim.bloqueado(clave) is True
    lim.limpiar(clave)
    assert lim.bloqueado(clave) is False
    assert error_demasiados_intentos("Espera").status_code == 429

    ok = success_response("Hecho", {"id": 1})
    assert ok == {"status": "success", "message": "Hecho", "data": {"id": 1}}
    with pytest.raises(Exception) as exc:
        error_response("Fallo", "detalle", status_code=400)
    assert getattr(exc.value, "status_code", None) == 400


# ============================================================================
# PRUEBAS DE INTEGRACIÓN - SERVICES
# Archivos: app/services/*.py (__init__.py vacío, verificado por importación del paquete)
# ============================================================================

def test_services_asistente(monkeypatch):
    """
    Carpeta: services | Archivo: asistente_service.py
    Evalua: Limpieza de secretos, respaldo local inteligente y manejo de fallback sin clave de OpenAI.
    Resultado esperado: Omite contraseñas del texto y entrega respuesta útil en modo respaldo local.
    """
    assert "[omitido]" in limpiar_texto_asistente("mi password=SuperSecret123")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    resp, sugerencias, respaldo, err = responder_asistente(
        "¿Cómo reservo un cargador?",
        [{"role": "user", "content": "Hola"}],
        clave_usuario=f"asist:{_uid()}",
    )
    assert respaldo is True
    assert err is None
    assert "reserva" in resp.lower() or "cargador" in resp.lower()
    assert len(sugerencias) >= 1


def test_services_carga_reserva_idempotente(db_session, limpiar_datos):
    """
    Carpeta: services | Archivo: carga_reserva.py
    Evalua: `registrar_carga_de_reserva` en BD real y su idempotencia (no duplica carga para la misma reserva).
    Resultado esperado: Crea una sola carga validada con cálculo de kWh y notificación al usuario.
    """
    user, _ = _crear_usuario_prueba(db_session, limpiar_datos, prefijo="srvcr")
    est_id = f"OCM-CR-{_uid()}"
    limpiar_datos["estados_ocm"].append(est_id)
    inicio = datetime.now(timezone.utc) + timedelta(hours=1)
    reserva = Reservas(
        usuario_id=user.id,
        estacion_ocm_id=est_id,
        estacion_nombre="Estacion Carga Reserva",
        fecha_hora_inicio=inicio.replace(tzinfo=None),
        fecha_hora_fin=(inicio + timedelta(hours=2)).replace(tzinfo=None),
        costo_pagado=18000.0,
        estado=ESTADO_RESERVA_REALIZADA,
    )
    db_session.add(reserva)
    db_session.commit()

    registrar_carga_de_reserva(db_session, reserva, 2.0, "Carga lista")
    db_session.flush()
    registrar_carga_de_reserva(db_session, reserva, 2.0, "Carga duplicada")
    db_session.commit()

    cargas = db_session.query(Cargas).filter(Cargas.usuario_id == user.id).all()
    assert len(cargas) == 1
    assert cargas[0].kwh_cargados == round(2.0 * KW_SIMULADOS, 2)
    assert cargas[0].costo_estimado == 18000.0
    assert cargas[0].estado == ESTADO_CARGA_VALIDADA


def test_services_email_service(monkeypatch):
    """
    Carpeta: services | Archivo: email_service.py
    Evalua: Enmascaramiento de correo, manejo de error sin credenciales SMTP y envío vía Brevo simulado por monkeypatch.
    Resultado esperado: Falla de forma controlada sin credenciales y arma el payload correcto cuando Brevo está activo.
    """
    assert _correo_oculto("juan@ejemplo.com") == "ju***@ejemplo.com"
    monkeypatch.delenv("BREVO_API_KEY", raising=False)
    monkeypatch.delenv("SENDER_EMAIL", raising=False)
    monkeypatch.delenv("SENDER_PASSWORD", raising=False)
    with pytest.raises(EmailDeliveryError):
        send_welcome_email("dest@ejemplo.com", "Juan")

    # Con enviar_en_segundo_plano(None, ...) no debe lanzar excepción si SMTP falla
    enviar_en_segundo_plano(None, send_welcome_email, "dest@ejemplo.com", "Juan")

    enviados = []

    class FakeResp:
        status_code = 201

    def fake_post(url, headers=None, json=None, timeout=None, allow_redirects=False):
        enviados.append((url, json))
        return FakeResp()

    monkeypatch.setenv("BREVO_API_KEY", "brevo-test-key")
    monkeypatch.setenv("SENDER_EMAIL", "noreply@evcharge.co")
    monkeypatch.setattr("app.services.email_service.requests.post", fake_post)
    send_password_reset_email("dest@ejemplo.com", "Juan", "123456", 10)
    send_login_alert_email("dest@ejemplo.com", "Juan", "Navegador Chrome", "127.0.0.1", ahora_utc())
    assert len(enviados) == 2
    assert "123456" in enviados[0][1]["textContent"]


def test_services_qr_service(db_session, limpiar_datos):
    """
    Carpeta: services | Archivo: qr_service.py
    Evalua: Firma HMAC de QR, normalización de código manual, lectura/validación, generación de PNG/HTML y tickets.
    Resultado esperado: Firma y verifica QR reales de estación propia en BD, y rechaza firmas alteradas.
    """
    _, empresa, _, _ = _crear_empresa_prueba(db_session, limpiar_datos)
    est, carg = _crear_estacion_propia_prueba(db_session, limpiar_datos, empresa_id=empresa.id)

    datos_est = cargadores_estacion(db_session, est.id)
    assert datos_est["estacion_id"] == est.id
    assert len(datos_est["cargadores"]) == 1

    qr_info = qr_de_estacion(db_session, est.id)
    contenido = qr_info["cargadores"][0]["contenido"]
    codigo = qr_info["cargadores"][0]["codigo"]
    assert contenido.startswith(f"{PREFIJO_QR}|")
    assert qr_info["cargadores"][0]["imagen"].startswith("data:image/png;base64,")

    assert leer_qr(contenido)["referencia"] == carg.id
    assert leer_qr(normalizar_codigo(codigo.replace("-", "").lower()))["codigo"] == codigo

    with pytest.raises(Exception) as exc_bad:
        leer_qr(f"{PREFIJO_QR}|{est.id}|{carg.id}|AAAAA-AAAAA")
    assert getattr(exc_bad.value, "status_code", None) == 400

    ticket = qr_info["hoja_url"].split("ticket=")[1]
    validar_ticket_hoja(ticket, est.id)
    html_hoja = hoja_imprimible(db_session, est.id)
    assert est.nombre in html_hoja and codigo in html_hoja


def test_services_tarifas_service(db_session, limpiar_datos):
    """
    Carpeta: services | Archivo: tarifas_service.py
    Evalua: Cálculo de tarifas (`calcular_precio_reserva`) y cotización oficial desde BD (`cotizar_reserva_servidor`).
    Resultado esperado: Calcula tarifas coherentes con el cargador real de BD y rechaza duraciones inválidas.
    """
    r_base = calcular_precio_reserva("Estacion Enel", "Enel X", "CCS", 60, 2)
    assert r_base["horas"] == 2 and r_base["tarifa_hora"] == 6500 and r_base["total"] >= 1000

    est, carg = _crear_estacion_propia_prueba(db_session, limpiar_datos, conector="GB/T", potencia_kw=120.0)
    cotizacion = cotizar_reserva_servidor(db_session, est.id, carg.id, 1.5)
    assert cotizacion["tarifa_hora"] == 8000
    assert cotizacion["total"] >= 1000

    with pytest.raises(Exception) as exc_dur:
        cotizar_reserva_servidor(db_session, est.id, carg.id, MAX_HORAS_RESERVA + 5)
    assert getattr(exc_dur.value, "status_code", None) == 400


# ============================================================================
# PRUEBAS DE INTEGRACIÓN - CONTROLLERS
# Archivos: todos los módulos en app/controllers/
# ============================================================================

def test_controllers_auth_y_vehiculo(db_session, limpiar_datos):
    """
    Carpeta: controllers | Archivos: auth_controller.py, vehiculo_controller.py
    Evalua: Registro, validación de contraseña fuerte, login con huella, perfil, cambio de contraseña y CRUD vehículos.
    Resultado esperado: Flujo completo persiste en BD y bloquea duplicados o contraseñas débiles.
    """
    with pytest.raises(Exception):
        validar_password_fuerte("debil")

    email = f"ctrl_auth_{_uid()}@evcharge.com"
    res_reg = register_user(db_session, "Laura", "Gomez", email, PASSWORD_PRUEBA, tareas=None)
    user = res_reg["usuario"]
    limpiar_datos["usuarios"].append(user.id)
    assert user.email == email

    res_login = login_user(db_session, email, PASSWORD_PRUEBA, ip="10.0.0.1", user_agent="Chrome/120")
    assert res_login["access_token"]

    v = crear_vehiculo(db_session, user.id, VehiculoCreate(marca="Kia", modelo="EV6", tipo_conector="CCS"))
    assert len(listar_vehiculos(db_session, user.id)) == 1
    assert obtener_perfil(user, db_session)["vehiculo_activo"].id == v.id

    v_upd = actualizar_vehiculo(db_session, user.id, v.id, VehiculoUpdate(autonomia_km=500))
    assert v_upd.autonomia_km == 500

    actualizar_perfil(user, PerfilUpdate(nombre="Laura Editada"), db_session)
    assert user.nombre == "Laura Editada"

    cambio = cambiar_password(user, PasswordUpdate(old_password=PASSWORD_PRUEBA, new_password="NuevaClave2026*"), db_session)
    assert cambio["ok"] is True

    assert eliminar_vehiculo(db_session, user.id, v.id) == {"ok": True}


def test_controllers_favoritos_calificaciones_reportes_cargas_metodos_notificaciones_contacto(db_session, limpiar_datos):
    """
    Carpeta: controllers | Archivos: favoritos_controller.py, calificaciones_controller.py,
                                   reportes_controller.py, cargas_controller.py,
                                   metodo_pago_controller.py, notificaciones_controller.py,
                                   contacto_controller.py
    Evalua: Operaciones CRUD, validaciones de negocio, enmascaramiento de tarjeta, filtros y notificaciones.
    Resultado esperado: Todos los controladores operan sobre la BD real y devuelven errores HTTP ante reglas violadas.
    """
    user, _ = _crear_usuario_prueba(db_session, limpiar_datos, prefijo="ctrlusr")
    est_id = f"OCM-CT-{_uid()}"
    limpiar_datos["estados_ocm"].append(est_id)

    # Favoritos
    assert agregar_favorito(db_session, user.id, FavoritoCreate(estacion_ocm_id=est_id, estacion_nombre="EstFav")) == {"ok": True}
    assert len(listar_favoritos(db_session, user.id)) == 1
    assert quitar_favorito(db_session, user.id, est_id) == {"ok": True}

    # Calificaciones
    assert calificar(db_session, user.id, CalificacionCreate(estacion_ocm_id=est_id, puntaje=5, comentario="Muy bien")) == {"ok": True}
    cals = mis_calificaciones(db_session, user.id)
    assert len(cals) == 1
    actualizar_calificacion(db_session, user.id, cals[0].id, CalificacionUpdate(puntaje=4, comentario="Bien"))
    assert calificaciones_estacion(db_session, est_id)["promedio"] == 4.0
    assert eliminar_calificacion(db_session, user.id, cals[0].id) == {"ok": True}

    # Reportes
    rep = crear_reporte(db_session, user.id, ReporteCreate(estacion_ocm_id=est_id, tipo="averia", descripcion="Cable dañado"))
    assert len(mis_reportes(db_session, user.id)) == 1
    assert len(reportes_estacion(db_session, est_id)) == 1
    rep_upd = actualizar_reporte(db_session, user.id, rep.id, ReporteUpdate(descripcion="Cable reparable"))
    assert rep_upd.descripcion == "Cable reparable"
    assert eliminar_reporte(db_session, user.id, rep.id) == {"ok": True}

    # Cargas
    carga = crear_carga(db_session, user.id, CargaCreate(estacion_ocm_id=est_id, kwh_cargados=15.0, costo_estimado=12000.0))
    assert len(listar_cargas(db_session, user.id)) == 1
    assert estadisticas_cargas(db_session, user.id)["total_cargas"] == 0  # pendiente no cuenta
    carga.estado = ESTADO_CARGA_VALIDADA
    db_session.commit()
    assert estadisticas_cargas(db_session, user.id)["total_kwh"] == 15.0

    # Métodos de pago
    mp = crear_pago(db_session, user.id, MetodoPagoCreate(tipo="Nequi", numero="3001234567"))
    assert mp.numero == "**** 4567"
    assert len(listar_pagos(db_session, user.id)) == 1
    assert actualizar_pago(db_session, user.id, mp.id, MetodoPagoUpdate(estado=False)).estado is False
    assert eliminar_pago(db_session, user.id, mp.id) == {"ok": True}

    # Notificaciones
    n = crear_notificacion(db_session, user.id, "Aviso", "Mensaje de prueba", "sistema")
    db_session.commit()
    db_session.refresh(n)
    assert len(listar_notificaciones(db_session, user.id)) >= 1
    assert marcar_notificaciones_leidas(db_session, user.id) == {"ok": True}
    assert marcar_notificaciones_admin_leidas(db_session) == {"ok": True}
    assert len(listar_notificaciones_admin_global(db_session)) >= 1
    assert eliminar_notificacion(db_session, n.id, user.id) is True

    # Contacto
    cont = crear_contacto(db_session, ContactoCreate(nombre="Mario", correo=user.email, mensaje="Necesito soporte"), usuario=user)
    limpiar_datos["contactos"].append(cont.id)
    assert any(c.id == cont.id for c in listar_contactos(db_session))
    cont_resp = responder_contacto(db_session, cont.id, "Ya revisamos tu caso.")
    assert cont_resp.estado == "respondido"


def test_controllers_reservas_estado_y_carga_qr(db_session, limpiar_datos):
    """
    Carpeta: controllers | Archivos: reservas_controller.py, estado_controller.py, carga_qr_controller.py
    Evalua: Creación de reserva pendiente y confirmada con pago, solapamiento, consulta de estado,
            cancelación con reembolso y vencimientos automáticos (`procesar_vencimientos`).
    Resultado esperado: Respeta la máquina de estados, evita doble reserva y procesa vencimientos en BD.
    """
    u1, _ = _crear_usuario_prueba(db_session, limpiar_datos, prefijo="res1")
    u2, _ = _crear_usuario_prueba(db_session, limpiar_datos, prefijo="res2")
    est, carg = _crear_estacion_propia_prueba(db_session, limpiar_datos)

    inicio = datetime.now(timezone.utc) + timedelta(hours=3)
    fin = inicio + timedelta(hours=1)
    r_pend = crear_reserva(
        db_session,
        u1.id,
        ReservaCreate(estacion_ocm_id=est.id, cargador_id=carg.id, estacion_nombre=est.nombre, fecha_hora_inicio=inicio, fecha_hora_fin=fin),
    )
    assert r_pend.estado == "pendiente"
    actualizar_reserva(db_session, u1.id, r_pend.id, ReservaUpdate(estacion_nombre="Nombre Actualizado"))

    # Crear pago aprobado y confirmar reserva en una franja distinta a r_pend
    inicio_act = inicio + timedelta(hours=2)
    fin_act = fin + timedelta(hours=2)
    pago = PagosReserva(
        usuario_id=u1.id,
        transaccion_id=f"TX-RES-{_uid()}",
        monto=9000.0,
        metodo="pse",
        estado="aprobado",
        estacion_ocm_id=est.id,
        cargador_id=carg.id,
        fecha_hora_inicio=inicio_act.replace(tzinfo=None),
        fecha_hora_fin=fin_act.replace(tzinfo=None),
    )
    db_session.add(pago)
    db_session.commit()

    with pytest.raises(Exception) as exc_mismatch:
        crear_reserva_confirmada(
            db_session,
            u1.id,
            ReservaConfirmadaCreate(
                estacion_ocm_id=est.id, cargador_id=carg.id, estacion_nombre=est.nombre,
                fecha_hora_inicio=inicio_act + timedelta(hours=2), fecha_hora_fin=fin_act + timedelta(hours=2),
                transaccion_id=pago.transaccion_id,
            ),
        )
    assert getattr(exc_mismatch.value, "status_code", None) == 409

    r_act = crear_reserva_confirmada(
        db_session,
        u1.id,
        ReservaConfirmadaCreate(
            estacion_ocm_id=est.id, cargador_id=carg.id, estacion_nombre=est.nombre,
            fecha_hora_inicio=inicio_act, fecha_hora_fin=fin_act,
            transaccion_id=pago.transaccion_id,
        ),
    )
    assert r_act.estado == ESTADO_RESERVA_ACTIVA
    assert len(listar_mis_reservas(db_session, u1.id)) == 2

    # Estado en vivo del cargador reservado y lote
    est_estado = obtener_estado_estacion(db_session, est.id)
    assert carg.id in est_estado["cargadores_reservados"]
    assert est.id in obtener_estados_lote(db_session, [est.id])

    # Solapamiento para u2 sobre la reserva activa r_act
    with pytest.raises(Exception) as exc_solap:
        crear_reserva(
            db_session,
            u2.id,
            ReservaCreate(estacion_ocm_id=est.id, cargador_id=carg.id, fecha_hora_inicio=inicio_act, fecha_hora_fin=fin_act),
        )
    assert getattr(exc_solap.value, "status_code", None) == 400

    # Carga QR: rechazo en estado pendiente y vencimiento automático por no llegar
    with pytest.raises(Exception) as exc_qr_pend:
        escanear_qr(db_session, u1.id, r_pend.id, "ABCDE-FGHJK")
    assert getattr(exc_qr_pend.value, "status_code", None) == 400

    # Cancelación con reembolso
    canc = cancelar_reserva(db_session, u1.id, r_act.id)
    assert canc["ok"] is True and canc["reembolso"] == 9000.0

    # Vencimiento automático (`procesar_vencimientos`) de una reserva pasada sin escaneo
    r_vencida = Reservas(
        usuario_id=u2.id,
        estacion_ocm_id=est.id,
        cargador_id=carg.id,
        estacion_nombre=est.nombre,
        fecha_hora_inicio=(datetime.now(timezone.utc) - timedelta(hours=2)).replace(tzinfo=None),
        fecha_hora_fin=(datetime.now(timezone.utc) - timedelta(hours=1)).replace(tzinfo=None),
        estado=ESTADO_RESERVA_ACTIVA,
    )
    db_session.add(r_vencida)
    db_session.commit()
    res_venc = procesar_vencimientos(db_session)
    assert res_venc["canceladas"] >= 1

    # Terminar carga sobre reserva que no está en curso -> 400; luego marcar realizada y eliminar
    with pytest.raises(Exception) as exc_term:
        terminar_carga(db_session, u1.id, r_pend.id)
    assert getattr(exc_term.value, "status_code", None) == 400
    r_pend.estado = ESTADO_RESERVA_REALIZADA
    db_session.commit()
    assert eliminar_reserva(db_session, u1.id, r_pend.id) == {"ok": True}


def test_controllers_compras(db_session, limpiar_datos):
    """
    Carpeta: controllers | Archivo: compras_controller.py
    Evalua: Listado de compras, mensajes comprador/admin, resumen y transiciones de `estado_pedido`.
    Resultado esperado: Flujo completo de pedido y mensajería persiste y bloquea cambios tras cierre.
    """
    comprador, _ = _crear_usuario_prueba(db_session, limpiar_datos, prefijo="comp")
    admin, _ = _crear_usuario_prueba(db_session, limpiar_datos, rol=ROL_ADMIN, prefijo="admcomp")

    compra = Compras(
        usuario_id=comprador.id,
        producto="Cargador Portátil 7,4 kW",
        cantidad=1,
        monto=2400000.0,
        metodo="pse",
        transaccion_id=f"TX-COMP-{_uid()}",
        contacto_nombre="Comprador Test",
        ciudad="Medellín",
    )
    db_session.add(compra)
    db_session.commit()

    assert len(listar_compras(db_session, comprador.id)) == 1
    assert any(c.id == compra.id for c in listar_compras_admin(db_session, busqueda=compra.transaccion_id))

    msg_c = enviar_mensaje_comprador(db_session, compra.id, comprador, "¿Cuándo despachan?")
    assert msg_c.es_admin is False
    assert resumen_pedidos_admin(db_session)["mensajes_sin_leer"] >= 1

    obtener_compra_admin(db_session, compra.id)
    msg_a = enviar_mensaje_admin(db_session, compra.id, admin, "Mañana sale el envío.")
    assert msg_a.es_admin is True
    assert obtener_compra(db_session, compra.id, comprador.id).mensajes_sin_leer == 0

    actualizada = actualizar_estado_pedido(db_session, compra.id, "entregado")
    assert actualizada.estado_pedido == "entregado"
    with pytest.raises(Exception) as exc_cerrada:
        actualizar_estado_pedido(db_session, compra.id, "pendiente")
    assert getattr(exc_cerrada.value, "status_code", None) == 400


def test_controllers_empresa_estaciones_estado_incidentes_historial_fotos(db_session, limpiar_datos):
    """
    Carpeta: controllers | Archivos: empresa_controller.py, empresa_estaciones_controller.py,
                                   estacion_estado_controller.py, empresa_incidentes_controller.py,
                                   historial_controller.py, empresa_fotos_controller.py
    Evalua: Gestión de empresa, CRUD de estaciones/cargadores, cambio de estado con historial y
            cancelación de reservas, máquina de estados de incidentes, conversión reporte->incidente y fotos.
    Resultado esperado: Reglas RN-E03..RN-E11 se cumplen íntegramente sobre la base de datos.
    """
    # Crear empresa vía controller con usuario nuevo
    tag = _uid()
    emp_dict = crear_empresa(
        EmpresaCrear(
            nombre_comercial=f"NovaCharge {tag}",
            nit=f"800{tag[:6]}",
            palabras_clave=f"novac{tag[:4]}",
            usuario_nombre="Gerente",
            usuario_email=f"gerente_{tag}@evcharge.com",
            usuario_password=PASSWORD_PRUEBA,
        ),
        db_session,
    )
    limpiar_datos["empresas"].append(emp_dict["id"])
    limpiar_datos["usuarios"].append(emp_dict["usuario_id"])
    assert any(e["id"] == emp_dict["id"] for e in listar_empresas_admin(db_session, busqueda=tag))
    assert obtener_empresa_admin(emp_dict["id"], db_session)["id"] == emp_dict["id"]

    empresa = obtener_empresa_por_usuario(db_session, emp_dict["usuario_id"])
    assert marca_empresa(empresa)["nombre"] == empresa.nombre_comercial
    asegurar_empresa_operativa(empresa)

    actualizar_palabras_empresa(empresa.id, EmpresaPalabrasUpdate(palabras_clave=f"nova{tag[:4]}"), db_session)
    actualizar_perfil_empresa(EmpresaUpdate(telefono="3001112233"), empresa, db_session)
    assert cambiar_password_por_empresa(old_password=PASSWORD_PRUEBA, new_password="NuevaEmp2026*", empresa=empresa, db=db_session)["ok"] is True

    ctx = {
        "empresa": empresa,
        "empresa_id": empresa.id,
        "usuario_id": empresa.usuario_id,
        "usuario_email": emp_dict["usuario_email"],
        "usuario_nombre": "Gerente",
    }

    # Crear estación de empresa con cargador
    est_out = crear_estacion_empresa(
        EstacionEmpresaCreate(
            nombre=f"Est Nova {tag}",
            direccion="Av 68",
            lat=4.65,
            lon=-74.1,
            cargadores=[CargadorCreate(numero=1, tipo_conector="CCS", potencia_kw=60)],
        ),
        ctx,
        db_session,
    )
    eid = est_out["id"]
    limpiar_datos["estaciones"].append(eid)
    assert len(listar_estaciones_empresa(ctx, db_session)) == 1
    assert detalle_estacion_empresa(eid, ctx, db_session)["total_cargadores"] == 1
    assert notificar_empresa(db_session, eid, "Prueba", "Mensaje a empresa") is not None

    # Editar estación, agregar/actualizar/quitar cargador
    actualizar_estacion_empresa(eid, EstacionEmpresaUpdate(descripcion="Nueva desc"), ctx, db_session)
    est_c2 = agregar_cargador(eid, CargadorCreate(numero=2, tipo_conector="Type 2", potencia_kw=22), ctx, db_session)
    c2_id = [c["id"] for c in est_c2["cargadores"] if c["numero"] == 2][0]
    actualizar_cargador(eid, c2_id, CargadorUpdate(potencia_kw=25), ctx, db_session)
    est_obj = db_session.query(EstacionPropia).filter(EstacionPropia.id == eid).first()
    assert cargador_por_referencia(db_session, eid, f"{eid}-2").id == c2_id
    assert len(referencias_cargador(db_session, eid, cargador_por_referencia(db_session, eid, c2_id))) == 2
    quitar_cargador(eid, c2_id, ctx, db_session)

    # Cambiar estado con motivo válido y reserva futura cancelada
    u_res, _ = _crear_usuario_prueba(db_session, limpiar_datos, prefijo="resfut")
    r_fut = Reservas(
        usuario_id=u_res.id,
        estacion_ocm_id=eid,
        cargador_id=f"{eid}-1",
        estacion_nombre=est_obj.nombre,
        fecha_hora_inicio=(datetime.now(timezone.utc) + timedelta(days=1)).replace(tzinfo=None),
        fecha_hora_fin=(datetime.now(timezone.utc) + timedelta(days=1, hours=1)).replace(tzinfo=None),
        costo_pagado=5000.0,
        estado=ESTADO_RESERVA_ACTIVA,
    )
    db_session.add(r_fut)
    db_session.commit()

    res_mant = cambiar_estado_estacion_empresa(
        eid,
        EstacionEstadoUpdate(estado=ESTADO_ESTACION_MANTENIMIENTO, motivo="Mantenimiento preventivo programado"),
        ctx,
        db_session,
    )
    assert res_mant["estado"] == ESTADO_ESTACION_MANTENIMIENTO
    assert res_mant["reservas_canceladas"] == 1

    cambiar_estado(db_session, est_obj, ESTADO_ESTACION_ACTIVA, "Mantenimiento completado con exito", actor_id=ctx["usuario_id"], actor_nombre="Gerente")
    db_session.commit()

    # Incidentes y conversión de reporte a incidente
    rep_usr = crear_reporte(db_session, u_res.id, ReporteCreate(estacion_ocm_id=eid, tipo="averia", descripcion="Pantalla apagada"))
    assert listar_reportes_empresa(ctx, db_session)["total"] == 1
    inc_rep = reporte_a_incidente(rep_usr.id, ctx, db_session)
    assert inc_rep["reporte_id"] == rep_usr.id
    assert cambiar_estado_reporte_empresa(rep_usr.id, "resuelto", ctx, db_session)["estado"] == "resuelto"

    inc_bloq = crear_incidente_empresa(
        IncidenteCreate(estacion_id=eid, titulo="Falla electrica grave", tipo="falla", prioridad="alta", bloquea_estacion=True),
        ctx,
        db_session,
    )
    assert detalle_incidente_empresa(inc_bloq["id"], ctx, db_session)["bloquea_estacion"] is True
    assert listar_incidentes_empresa(ctx, db_session)["total"] >= 2
    assert cambiar_estado_incidente_empresa(inc_bloq["id"], IncidenteEstadoUpdate(estado=ESTADO_INCIDENTE_EN_PROGRESO), ctx, db_session)["estado"] == ESTADO_INCIDENTE_EN_PROGRESO
    cerrado = cambiar_estado_incidente_empresa(inc_bloq["id"], IncidenteEstadoUpdate(estado=ESTADO_INCIDENTE_RESUELTO, solucion="Reemplazo de breaker"), ctx, db_session)
    assert cerrado["puede_reactivar"] is True

    # Historial y firmas de fotos
    hist = listar_historial(db_session, empresa.id)
    assert hist["total"] >= 4
    assert registrar_historial(db_session, empresa_id=None, usuario_id=None, usuario_nombre="Admin", estacion=est_obj, accion="editar") is None
    assert _tipo_por_firma(PNG_MINIMO) == ("image/png", "png")
    assert _tipo_por_firma(b"texto-plano") is None

    # Suspensión y borrado lógico
    cambiar_estado_empresa(empresa.id, EmpresaEstadoUpdate(estado=EMPRESA_SUSPENDIDA, motivo="Revisión"), db_session)
    with pytest.raises(Exception) as exc_susp:
        asegurar_empresa_operativa(empresa)
    assert getattr(exc_susp.value, "status_code", None) == 403
    cambiar_estado_empresa(empresa.id, EmpresaEstadoUpdate(estado=EMPRESA_APROBADA), db_session)

    assert eliminar_estacion_empresa(eid, "Cierre definitivo de sede de prueba", ctx, db_session)["ok"] is True


def test_controllers_empresa_fotos_estadisticas_y_reportes(db_session, limpiar_datos):
    """
    Carpeta: controllers | Archivos: empresa_fotos_controller.py, empresa_estadisticas_controller.py,
                                   empresa_reporte_controller.py
    Evalua: Subida/consulta/eliminación de fotos en BD, KPIs/dashboard/reseñas de empresa y rango mensual.
    Resultado esperado: Fotos y estadísticas funcionan con datos reales de BD; `serie_temporal` valida entradas
                        y en PostgreSQL ejecuta `date_trunc` (en SQLite se comprueba el comportamiento del dialecto).
    """
    import asyncio
    from io import BytesIO
    from fastapi import UploadFile

    _, empresa, _, ctx = _crear_empresa_prueba(db_session, limpiar_datos)
    est, carg = _crear_estacion_propia_prueba(db_session, limpiar_datos, empresa_id=empresa.id)
    u_cli, _ = _crear_usuario_prueba(db_session, limpiar_datos, prefijo="estcli")

    db_session.add(Cargas(
        usuario_id=u_cli.id, estacion_ocm_id=est.id, cargador_id=carg.id,
        estacion_nombre=est.nombre, kwh_cargados=22.0, costo_estimado=15000.0, estado=ESTADO_CARGA_VALIDADA,
    ))
    db_session.add(Calificaciones(
        usuario_id=u_cli.id, estacion_ocm_id=est.id, estacion_nombre=est.nombre, puntaje=5, comentario="Excelente",
    ))
    db_session.commit()

    # Subida y consulta de foto
    upload = UploadFile(filename="foto.png", file=BytesIO(PNG_MINIMO))
    est_con_foto = asyncio.run(subir_foto(est.id, upload, ctx, db_session))
    assert len(est_con_foto["fotos"]) == 1
    foto_id = est_con_foto["fotos"][0]["id"]
    assert obtener_contenido_foto(foto_id, db_session).tamano_bytes == len(PNG_MINIMO)
    assert len(listar_fotos_admin(est.id, db_session)) == 1
    assert eliminar_foto(est.id, foto_id, ctx, db_session)["fotos"] == []

    upload_adm = UploadFile(filename="adm.png", file=BytesIO(PNG_MINIMO))
    admin_u, _ = _crear_usuario_prueba(db_session, limpiar_datos, rol=ROL_ADMIN, prefijo="fadm")
    fotos_adm = asyncio.run(subir_foto_admin(est.id, upload_adm, admin_u, db_session))
    assert len(fotos_adm) == 1
    assert eliminar_foto_admin(est.id, fotos_adm[0]["id"], admin_u, db_session) == []

    # Estadísticas
    resumen = resumen_empresa(ctx, db_session)
    assert resumen["total_cargas"] == 1 and resumen["total_kwh"] == 22.0
    por_est = estadisticas_por_estacion(ctx, db_session)
    assert por_est[0]["estacion_id"] == est.id
    por_carg = estadisticas_por_cargador(ctx, db_session)
    assert por_carg["total_sesiones_con_cargador"] == 1
    resenas = resenas_empresa(ctx, db_session)
    assert resenas["promedio"] == 5.0
    dash = dashboard_empresa(ctx, db_session)
    assert dash["kpis"]["cargas_mes"] == 1

    # Rango mensual y serie temporal
    ini, fin, etiqueta = _rango_mes("2026-10")
    assert ini < fin and "octubre" in etiqueta
    with pytest.raises(Exception):
        _rango_mes("invalido")
    with pytest.raises(Exception):
        serie_temporal(ctx, db_session, granularidad="hora")

    if db_session.get_bind().dialect.name == "postgresql":
        assert "puntos" in serie_temporal(ctx, db_session, granularidad="dia")
        assert "<!doctype html>" in generar_reporte_mensual("2026-12", ctx, db_session).lower()
    else:
        # En SQLite `date_trunc` / `timezone` (PostgreSQL) no existen de forma nativa
        with pytest.raises(OperationalError):
            serie_temporal(ctx, db_session, granularidad="dia")


def test_controllers_admin_reporte_semanal_mapa_y_api_empresa(db_session, limpiar_datos, monkeypatch):
    """
    Carpeta: controllers | Archivos: admin_controller.py, admin_reporte_semanal_controller.py,
                                   mapa_controller.py, empresa_estaciones_api_controller.py
    Evalua: Funciones administrativas en BD, reporte semanal, cálculo de rutas/OCM (con HTTP externo
            interceptado vía monkeypatch) y asignación de estaciones OCM a empresa por palabras clave.
    Resultado esperado: Admin CRUD, reporte semanal y mapa responden con la estructura esperada.
    """
    u_std, _ = _crear_usuario_prueba(db_session, limpiar_datos, prefijo="admop")
    admin_controller.actualizar_usuario(u_std.id, {"is_admin": True}, db_session)
    assert u_std.is_admin is True
    assert admin_controller.obtener_estadisticas(db_session)["total_usuarios"] >= 1
    assert any(u.id == u_std.id for u in admin_controller.listar_usuarios(db_session, busqueda=u_std.email))

    est = admin_controller.crear_estacion(
        EstacionPropiaCreate(nombre=f"AdmEst {_uid()}", lat=4.65, lon=-74.08, tipo_conector="CCS", potencia_kw=50),
        db_session,
    )
    limpiar_datos["estaciones"].append(est.id)
    admin_controller.actualizar_estacion(est.id, EstacionPropiaUpdate(descripcion="Editada"), db_session)
    admin_controller.cambiar_estado_estacion(est.id, EstadoUpdate(estado="mantenimiento"), db_session)
    assert est.estado == "mantenimiento"

    ocm_id = f"OCM-ADM-{_uid()}"
    limpiar_datos["estados_ocm"].append(ocm_id)
    assert admin_controller.cambiar_estado_estacion_ocm(ocm_id, EstadoUpdate(estado="inactiva"), db_session)["estado"] == "inactiva"
    admin_controller.actualizar_estacion_ocm(ocm_id, AdminEstacionOcmUpdate(nombre="OCM Edit", estado="activa"), db_session)
    assert admin_controller.eliminar_estacion_ocm(ocm_id, db_session) == {"ok": True}

    rep_sem = obtener_reporte_semanal(db_session, semanas_atras=0)
    assert len(rep_sem["metricas"]) == 16 and len(rep_sem["por_dia"]) == 7

    # Interceptar llamadas externas OCM/OSRM con monkeypatch (sin unittest)
    class FakeResp:
        def __init__(self, payload):
            self._payload = payload

        def raise_for_status(self):
            return None

        def json(self):
            return self._payload

    def fake_ocm_get(url, params=None, timeout=None):
        return FakeResp([{
            "ID": 999001,
            "AddressInfo": {"Title": "Enel X Calle 80", "AddressLine1": "Cll 80", "Latitude": 4.70, "Longitude": -74.10, "Town": "Bogota"},
            "OperatorInfo": {"Title": "Enel X"},
            "Connections": [{"ConnectionType": {"Title": "CCS"}, "PowerKW": 50, "CurrentType": {"Title": "DC"}, "Quantity": 2}],
        }])

    monkeypatch.setattr(admin_controller, "_ESTACIONES_OCM_CACHE", None)
    monkeypatch.setattr(admin_controller.requests, "get", fake_ocm_get)
    _, _, _, ctx = _crear_empresa_prueba(db_session, limpiar_datos, palabras_clave="enel x")
    limpiar_datos["estados_ocm"].append("999001")
    api_ests = listar_estaciones_api_empresa(ctx, db_session)
    assert any(e["id"] == "999001" for e in api_ests)
    assert cambiar_estado_estacion_api_empresa("999001", EstadoUpdate(estado="mantenimiento"), ctx, db_session)["estado"] == "mantenimiento"
    assert len(admin_controller.listar_estaciones_mapa_bogota(db_session)) >= 1
    assert len(admin_controller.listar_estaciones_mapa_cercanas(db_session, 4.70, -74.10, 10)) >= 1

    # MapaController
    def fake_mapa_get(url, timeout=None):
        if "project-osrm.org" in url:
            return FakeResp({
                "routes": [{
                    "distance": 12000,
                    "duration": 900,
                    "geometry": {"type": "LineString", "coordinates": [[-74.1, 4.6], [-74.05, 4.7]]},
                    "legs": [{"steps": [{"maneuver": {"type": "depart"}, "name": "Cra 30", "distance": 500}]}],
                }]
            })
        return FakeResp([{"ID": 999001, "AddressInfo": {"Title": "Enel X", "Latitude": 4.7, "Longitude": -74.1}}])

    mapa = MapaController()
    monkeypatch.setattr("app.controllers.mapa_controller.requests.get", fake_mapa_get)
    assert mapa.obtener_ruta_vial(4.6, -74.1, 4.7, -74.05)["type"] == "LineString"
    viaje = mapa.planificar_viaje(4.6, -74.1, 4.7, -74.05, autonomia_km=300)
    assert viaje["distancia_total_km"] == 12.0
    assert len(mapa.obtener_estaciones_cercanas(4.65, -74.08)) == 1

    assert admin_controller.eliminar_estacion(est.id, db_session) == {"ok": True}


# ============================================================================
# PRUEBAS DE INTEGRACIÓN - ROUTES
# Archivos: los 21 routers en app/routes/ (__init__.py vacío)
# ============================================================================

def test_routes_raiz_y_registro_completo_de_rutas(client):
    """
    Carpeta: routes | Archivos: app/main.py y todos los routers en app/routes/
    Evalua: Ruta raíz `/` y registro efectivo de rutas en la instancia `FastAPI`.
    Resultado esperado: `/` responde 200 y el esquema OpenAPI incluye las rutas de todos los módulos.
    """
    home = client.get("/")
    assert home.status_code == 200
    assert home.json()["success"] is True

    rutas = set(client.get("/openapi.json").json()["paths"].keys())
    esperadas = {
        "/auth/registro", "/auth/login", "/auth/perfil", "/api/auth/forgot-password",
        "/vehiculos", "/favoritos", "/calificaciones", "/cargas", "/reportes",
        "/pagos", "/notificaciones", "/contacto", "/estado/lote", "/api/pagos/procesar",
        "/compras", "/admin/compras", "/admin/usuarios", "/asistente/chat",
        "/empresa/estaciones", "/media/fotos/{foto_id}", "/admin/estaciones/{estacion_id}/qr",
        "/buscar-ruta", "/reservar", "/reservar-confirmada",
    }
    assert esperadas.issubset(rutas)


def test_routes_auth_y_recuperacion_contrasena(client, db_session, limpiar_datos, monkeypatch):
    """
    Carpeta: routes | Archivos: auth_routes.py, olvidar_contraseña.py
    Evalua: Endpoints `/auth/registro`, `/auth/login`, `/auth/perfil`, `/auth/password`,
            `/api/auth/forgot-password`, `/api/auth/verify-pin` y `/api/auth/reset-password`.
    Resultado esperado: Flujo HTTP completo de cuenta y recuperación de contraseña con PIN real en BD.
    """
    email = f"rt_auth_{_uid()}@evcharge.com"
    r_reg = client.post("/auth/registro", json={"nombre": "Sofia", "apellido": "Rojas", "email": email, "password": PASSWORD_PRUEBA})
    assert r_reg.status_code == 200
    uid = r_reg.json()["usuario"]["id"]
    limpiar_datos["usuarios"].append(uid)

    r_login = client.post("/auth/login", data={"username": email, "password": PASSWORD_PRUEBA})
    assert r_login.status_code == 200
    headers = {"Authorization": f"Bearer {r_login.json()['access_token']}"}

    assert client.get("/auth/perfil", headers=headers).json()["usuario"]["email"] == email
    assert client.put("/auth/perfil", json={"nombre": "Sofia Edit"}, headers=headers).status_code == 200

    pines = []
    monkeypatch.setattr(
        "app.routes.olvidar_contraseña.send_password_reset_email",
        lambda dest, nom, pin, mins: pines.append(pin),
    )
    assert client.post("/api/auth/forgot-password", json={"email": email}).status_code == 200
    assert len(pines) == 1

    r_pin_bad = client.post("/api/auth/verify-pin", json={"email": email, "pin": "000000"})
    assert r_pin_bad.status_code == 400
    r_pin = client.post("/api/auth/verify-pin", json={"email": email, "pin": pines[0]})
    assert r_pin.status_code == 200
    reset_tok = r_pin.json()["reset_token"]

    nueva_clave = "ResetClave2026*"
    assert client.post("/api/auth/reset-password", json={"token": reset_tok, "new_password": nueva_clave}).status_code == 200
    # Token anterior revocado por token_version
    assert client.get("/auth/perfil", headers=headers).status_code == 401
    # Login con nueva contraseña y cambio por /auth/password
    r_login2 = client.post("/auth/login", data={"username": email, "password": nueva_clave})
    assert r_login2.status_code == 200
    h2 = {"Authorization": f"Bearer {r_login2.json()['access_token']}"}
    assert client.put("/auth/password", json={"old_password": nueva_clave, "new_password": PASSWORD_PRUEBA}, headers=h2).status_code == 200


def test_routes_usuario_vehiculos_favoritos_calificaciones_reportes_cargas_pagos_notificaciones_contacto(client, db_session, limpiar_datos):
    """
    Carpeta: routes | Archivos: vehiculos_routes.py, favoritos_routes.py, calificaciones_routes.py,
                               reportes_routes.py, cargas_routes.py, metodos_pago_routes.py,
                               notificaciones_routes.py, contacto_routes.py
    Evalua: Endpoints REST autenticados y públicos del usuario conductor junto con administración de contactos.
    Resultado esperado: Códigos HTTP 200/401/403 correctos y persistencia verificable en base de datos.
    """
    assert client.get("/vehiculos").status_code == 401
    _, h_usr = _crear_usuario_prueba(db_session, limpiar_datos, prefijo="rtu")
    _, h_adm = _crear_usuario_prueba(db_session, limpiar_datos, rol=ROL_ADMIN, prefijo="rtadm")
    est_id = f"OCM-RT-{_uid()}"
    limpiar_datos["estados_ocm"].append(est_id)

    # Vehículos
    rv = client.post("/vehiculos", json={"marca": "Renault", "modelo": "Zoe", "tipo_conector": "Type 2"}, headers=h_usr)
    assert rv.status_code == 200
    vid = rv.json()["id"]
    assert len(client.get("/vehiculos", headers=h_usr).json()) == 1
    assert client.put(f"/vehiculos/{vid}", json={"autonomia_km": 380}, headers=h_usr).status_code == 200
    assert client.delete(f"/vehiculos/{vid}", headers=h_usr).status_code == 200

    # Favoritos
    assert client.post("/favoritos", json={"estacion_ocm_id": est_id, "estacion_nombre": "Fav"}, headers=h_usr).status_code == 200
    assert len(client.get("/favoritos", headers=h_usr).json()) == 1
    assert client.delete(f"/favoritos/{est_id}", headers=h_usr).status_code == 200

    # Calificaciones
    assert client.post("/calificaciones", json={"estacion_ocm_id": est_id, "puntaje": 5, "comentario": "Genial"}, headers=h_usr).status_code == 200
    cals = client.get("/mis-calificaciones", headers=h_usr).json()
    assert client.put(f"/calificaciones/{cals[0]['id']}", json={"puntaje": 4, "comentario": "Muy buena"}, headers=h_usr).status_code == 200
    assert client.get(f"/calificaciones/{est_id}").json()["total"] == 1
    assert client.delete(f"/calificaciones/{cals[0]['id']}", headers=h_usr).status_code == 200

    # Reportes
    rr = client.post("/reportes", json={"estacion_ocm_id": est_id, "tipo": "averia", "descripcion": "Sin luz"}, headers=h_usr)
    assert rr.status_code == 200
    rid = rr.json()["id"]
    assert len(client.get("/mis-reportes", headers=h_usr).json()) == 1
    assert len(client.get(f"/reportes/{est_id}").json()) == 1
    assert client.put(f"/reportes/{rid}", json={"descripcion": "Sin pantalla"}, headers=h_usr).status_code == 200
    assert client.delete(f"/reportes/{rid}", headers=h_usr).status_code == 200

    # Cargas y Métodos de pago
    assert client.post("/cargas", json={"estacion_ocm_id": est_id, "kwh_cargados": 8.5, "costo_estimado": 6000}, headers=h_usr).status_code == 200
    assert len(client.get("/cargas", headers=h_usr).json()) == 1
    assert "total_cargas" in client.get("/cargas/estadisticas", headers=h_usr).json()

    rmp = client.post("/pagos", json={"tipo": "Daviplata", "numero": "3105556677"}, headers=h_usr)
    assert rmp.status_code == 200
    pid = rmp.json()["id"]
    assert len(client.get("/pagos", headers=h_usr).json()) == 1
    assert client.put(f"/pagos/{pid}", json={"estado": False}, headers=h_usr).status_code == 200
    assert client.delete(f"/pagos/{pid}", headers=h_usr).status_code == 200

    # Notificaciones
    notifs = client.get("/notificaciones", headers=h_usr).json()
    assert len(notifs) >= 1
    assert client.patch("/notificaciones/leidas", headers=h_usr).status_code == 200
    assert client.delete(f"/notificaciones/{notifs[0]['id']}", headers=h_usr).status_code == 200
    assert client.get("/notificaciones", headers=h_adm).status_code == 200
    assert client.patch("/notificaciones/leidas", headers=h_adm).status_code == 200

    # Contacto
    rc = client.post("/contacto", json={"nombre": "Luis", "correo": "luis@test.com", "mensaje": "Consulta API"})
    assert rc.status_code == 200
    cid = rc.json()["id"]
    limpiar_datos["contactos"].append(cid)
    assert client.get("/admin/contactos", headers=h_usr).status_code == 403
    assert any(c["id"] == cid for c in client.get("/admin/contactos", headers=h_adm).json())
    assert client.patch(f"/admin/contactos/{cid}/respuesta", json={"respuesta": "Respondido"}, headers=h_adm).status_code == 200


def test_routes_pagos_compras_admin_compras_y_reservas(client, db_session, limpiar_datos):
    """
    Carpeta: routes | Archivos: pagos.py, compras_routes.py, admin_compras_routes.py,
                               reservas_routes.py, estado_routes.py
    Evalua: Flujo end-to-end de compra de producto en tienda y flujo de cotización + pago +
            confirmación + cancelación de reserva sobre estación real en BD.
    Resultado esperado: Respuestas HTTP 201/200 y validación de precios en servidor (409 si manipulado).
    """
    _, h_usr = _crear_usuario_prueba(db_session, limpiar_datos, prefijo="rtpay")
    _, h_adm = _crear_usuario_prueba(db_session, limpiar_datos, rol=ROL_ADMIN, prefijo="rtpadm")
    est, carg = _crear_estacion_propia_prueba(db_session, limpiar_datos, conector="CCS", potencia_kw=50.0)

    # 1. Pago de producto con precio manipulado -> 409; precio oficial -> 201
    envio = {
        "contacto_nombre": "Andrea Diaz",
        "contacto_telefono": "3001234567",
        "direccion_envio": "Cra 15 # 80-20",
        "ciudad": "Bogotá",
    }
    r_bad_price = client.post("/api/pagos/procesar", json={
        "tipo_pago": "producto", "item": "Wallbox Inteligente 22 kW",
        "monto": 100.0, "metodo": "pse", "cantidad": 1, "envio": envio,
    }, headers=h_usr)
    assert r_bad_price.status_code == 409

    r_ok_prod = client.post("/api/pagos/procesar", json={
        "tipo_pago": "producto", "item": "Wallbox Inteligente 22 kW",
        "monto": 7_800_000.0, "metodo": "pse", "cantidad": 1, "envio": envio,
    }, headers=h_usr)
    assert r_ok_prod.status_code == 201

    compras = client.get("/compras", headers=h_usr).json()
    assert len(compras) == 1
    compra_id = compras[0]["id"]
    assert client.get(f"/compras/{compra_id}", headers=h_usr).status_code == 200
    assert client.post(f"/compras/{compra_id}/mensajes", json={"texto": "Gracias"}, headers=h_usr).status_code == 201

    assert len(client.get("/admin/compras", headers=h_adm).json()) >= 1
    assert "por_estado" in client.get("/admin/compras/resumen", headers=h_adm).json()
    assert client.get(f"/admin/compras/{compra_id}", headers=h_adm).status_code == 200
    assert client.patch(f"/admin/compras/{compra_id}/estado", json={"estado_pedido": "confirmado"}, headers=h_adm).status_code == 200
    assert client.post(f"/admin/compras/{compra_id}/mensajes", json={"texto": "Confirmado"}, headers=h_adm).status_code == 201

    # 2. Cotización, pago de reserva, confirmación, estado y cancelación
    cot = client.post("/reservas/cotizar", json={"estacion_ocm_id": est.id, "cargador_id": carg.id, "duracion_horas": 1}, headers=h_usr)
    assert cot.status_code == 200
    monto_res = cot.json()["total"]

    inicio = (datetime.now(timezone.utc) + timedelta(hours=4)).isoformat()
    fin = (datetime.now(timezone.utc) + timedelta(hours=5)).isoformat()
    reserva_payload = {
        "estacion_ocm_id": est.id, "cargador_id": carg.id,
        "estacion_nombre": est.nombre, "fecha_hora_inicio": inicio, "fecha_hora_fin": fin,
    }
    rp_res = client.post("/api/pagos/procesar", json={
        "tipo_pago": "reserva", "item": est.nombre,
        "monto": monto_res, "metodo": "nequi", "reserva": reserva_payload,
    }, headers=h_usr)
    assert rp_res.status_code == 201
    tx_id = rp_res.json()["transaccion_id"]

    r_conf = client.post("/reservar-confirmada", json={**reserva_payload, "transaccion_id": tx_id}, headers=h_usr)
    assert r_conf.status_code == 200
    rid = r_conf.json()["id"]
    assert r_conf.json()["estado"] == ESTADO_RESERVA_ACTIVA

    assert carg.id in client.get(f"/estado/{est.id}").json()["cargadores_reservados"]
    assert est.id in client.post("/estado/lote", json={"ids": [est.id]}).json()

    assert len(client.get("/mis-reservas", headers=h_usr).json()) == 1
    assert client.patch(f"/reservas/{rid}/cancelar", headers=h_usr).json()["reembolso"] == monto_res

    # Reserva pendiente editable y rutas QR de validación temprana
    r_pend = client.post("/reservar", json=reserva_payload, headers=h_usr)
    assert r_pend.status_code == 200
    rid_p = r_pend.json()["id"]
    assert client.put(f"/reservas/{rid_p}", json={"estacion_nombre": "Edit"}, headers=h_usr).status_code == 200
    assert client.post(f"/reservas/{rid_p}/escanear", json={"codigo": "ABCDE-FGHJK"}, headers=h_usr).status_code == 400
    assert client.post(f"/reservas/{rid_p}/terminar", headers=h_usr).status_code == 400
    assert client.delete(f"/reservas/{rid_p}", headers=h_usr).status_code == 400


def test_routes_empresa_media_qr_y_admin(client, db_session, limpiar_datos):
    """
    Carpeta: routes | Archivos: empresa_routes.py, media_routes.py, qr_routes.py, admin_routes.py
    Evalua: Endpoints del panel de empresa, subida/lectura pública de fotos en `/media/fotos/{id}`,
            generación/impresión HTML de QR y endpoints administrativos de usuarios/estaciones/reporte semanal.
    Resultado esperado: Respuestas HTTP conformes a los `response_model`, permisos por rol y contenido binario/HTML válido.
    """
    _, empresa, h_emp, _ = _crear_empresa_prueba(db_session, limpiar_datos)
    _, h_adm = _crear_usuario_prueba(db_session, limpiar_datos, rol=ROL_ADMIN, prefijo="rtad2")
    _, h_usr = _crear_usuario_prueba(db_session, limpiar_datos, prefijo="rtus2")

    assert client.get("/empresa/perfil", headers=h_usr).status_code == 403
    assert client.get("/empresa/perfil", headers=h_emp).status_code == 200
    assert client.put("/empresa/perfil", json={"descripcion": "Red nacional"}, headers=h_emp).status_code == 200

    # Crear estación y cargador en /empresa/estaciones
    tag = _uid()
    r_est = client.post("/empresa/estaciones", json={
        "nombre": f"Est Route {tag}",
        "direccion": "Calle 26",
        "lat": 4.66,
        "lon": -74.09,
        "cargadores": [{"numero": 1, "tipo_conector": "CCS", "potencia_kw": 50}],
    }, headers=h_emp)
    assert r_est.status_code == 200
    eid = r_est.json()["id"]
    limpiar_datos["estaciones"].append(eid)

    assert len(client.get("/empresa/estaciones", headers=h_emp).json()) == 1
    assert client.get(f"/empresa/estaciones/{eid}", headers=h_emp).status_code == 200
    assert client.put(f"/empresa/estaciones/{eid}", json={"descripcion": "Actualizada"}, headers=h_emp).status_code == 200

    # Fotos de empresa 
    r_foto = client.post(
        f"/empresa/estaciones/{eid}/fotos",
        files={"archivo": ("test.png", PNG_MINIMO, "image/png")},
        headers=h_emp,
    )
    assert r_foto.status_code == 200
    foto_url = r_foto.json()["fotos"][0]["url"]
    foto_id = r_foto.json()["fotos"][0]["id"]
    r_media = client.get(foto_url)
    assert r_media.status_code == 200 and r_media.headers["content-type"] == "image/png"
    assert client.delete(f"/empresa/estaciones/{eid}/fotos/{foto_id}", headers=h_emp).status_code == 200

    # QR routes
    r_qr_emp = client.get(f"/empresa/estaciones/{eid}/qr", headers=h_emp)
    assert r_qr_emp.status_code == 200
    hoja_url = r_qr_emp.json()["hoja_url"]
    assert client.get(f"/admin/estaciones/{eid}/qr", headers=h_adm).status_code == 200
    r_hoja = client.get(hoja_url)
    assert r_hoja.status_code == 200 and "EV Charge" in r_hoja.text

    # Incidentes, historial, dashboard y estadísticas HTTP
    r_inc = client.post("/empresa/incidentes", json={"estacion_id": eid, "titulo": "Revisar pantalla", "tipo": "falla", "prioridad": "baja"}, headers=h_emp)
    assert r_inc.status_code == 200
    inc_id = r_inc.json()["id"]
    assert client.get("/empresa/incidentes", headers=h_emp).status_code == 200
    assert client.get(f"/empresa/incidentes/{inc_id}", headers=h_emp).status_code == 200
    assert client.patch(f"/empresa/incidentes/{inc_id}/estado", json={"estado": "cerrado"}, headers=h_emp).status_code == 200
    assert client.get("/empresa/historial", headers=h_emp).json()["total"] >= 3
    assert client.get("/empresa/dashboard", headers=h_emp).status_code == 200
    assert client.get("/empresa/estadisticas/resumen", headers=h_emp).status_code == 200
    assert client.get("/empresa/estadisticas/estaciones", headers=h_emp).status_code == 200
    assert client.get("/empresa/estadisticas/cargadores", headers=h_emp).status_code == 200
    assert client.get("/empresa/resenas", headers=h_emp).status_code == 200

    # Admin endpoints generales
    assert client.get("/admin/usuarios", headers=h_adm).status_code == 200
    assert client.get("/admin/estadisticas", headers=h_adm).status_code == 200
    assert client.get("/admin/reporte-semanal", headers=h_adm).status_code == 200
    assert client.get("/admin/estaciones", headers=h_adm).status_code == 200
    assert client.get("/admin/reportes", headers=h_adm).status_code == 200
    assert client.get("/admin/reservas", headers=h_adm).status_code == 200
    assert client.get("/admin/calificaciones", headers=h_adm).status_code == 200
    assert client.get("/admin/cargas", headers=h_adm).status_code == 200
    assert client.get("/admin/notificaciones", headers=h_adm).status_code == 200
    assert client.get("/admin/empresas", headers=h_adm).status_code == 200
    assert client.get(f"/admin/empresas/{empresa.id}", headers=h_adm).status_code == 200


def test_routes_asistente_y_mapa(client, db_session, limpiar_datos, monkeypatch):
    """
    Carpeta: routes | Archivos: asistente_routes.py, mapa_routes.py
    Evalua: Endpoint `/asistente/chat` (en modo respaldo local) y endpoints de mapa/rutas/estaciones.
    Resultado esperado: Responde 200 con estructura válida y manejo de coordenadas inválidas (400).
    """
    monkeypatch.setenv("OPENAI_API_KEY", "")
    r_chat = client.post("/asistente/chat", json={"pregunta": "¿Cómo agrego un favorito?", "historial": []})
    assert r_chat.status_code == 200
    assert r_chat.json()["respaldo_local"] is True

    class FakeResp:
        def __init__(self, payload):
            self._payload = payload

        def raise_for_status(self):
            return None

        def json(self):
            return self._payload

    def fake_mapa_get(url, params=None, timeout=None):
        if "project-osrm.org" in url:
            return FakeResp({
                "routes": [{
                    "distance": 8500,
                    "duration": 600,
                    "geometry": {"type": "LineString", "coordinates": [[-74.1, 4.6], [-74.08, 4.66]]},
                    "legs": [{"steps": []}],
                }]
            })
        return FakeResp([{"ID": 888001, "AddressInfo": {"Title": "Estacion OCM", "Latitude": 4.66, "Longitude": -74.08}}])

    monkeypatch.setattr("requests.get", fake_mapa_get)
    monkeypatch.setattr(admin_controller, "_ESTACIONES_OCM_CACHE", None)

    assert client.get("/buscar-ruta", params={"user_lat": 4.6, "user_lon": -74.1, "dest_lat": 4.66, "dest_lon": -74.08}).status_code == 200
    assert client.get("/planificar-viaje", params={"origen_lat": 4.6, "origen_lon": -74.1, "destino_lat": 4.66, "destino_lon": -74.08}).status_code == 200
    assert client.get("/mostrar-estacion", params={"lat": 4.65, "lon": -74.08}).status_code == 200
    assert client.get("/estaciones-mapa").status_code == 200
    assert client.get("/estaciones-bogota").status_code == 200
    assert client.get("/estaciones-cercanas", params={"latitud": 4.65, "longitud": -74.08}).status_code == 200
    assert client.get("/estaciones-cercanas", params={"latitud": 200, "longitud": -74.08}).status_code == 400
