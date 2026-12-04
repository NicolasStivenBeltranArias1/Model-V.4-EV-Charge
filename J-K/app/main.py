# main.py
from dotenv import load_dotenv
load_dotenv()  # Cargar variables de .env
import os

from fastapi import FastAPI
from fastapi import APIRouter
from app.controllers.mapa_controller import MapaController
from fastapi.middleware.cors import CORSMiddleware

router = APIRouter()
mapa_ctrl = MapaController()
@router.get("/api/estaciones")
def obtener_estaciones(lat: float, lon: float):
    return mapa_ctrl.obtener_estaciones_cercanas(lat, lon)

# Configuración e intermedios con prefijo app.
from app.config.database import Base, SessionLocal, engine
from sqlalchemy import text
from app.middleware.error_handler import ErrorHandler, registrar_manejadores
import app.models

# ==========================================
# IMPORTACIÓN DE ROUTERS
# ==========================================
from app.routes.auth_routes import router as auth_router
from app.routes.vehiculos_routes import router as vehicle_router
from app.routes.admin_routes import router as admin_router
from app.routes import mapa_routes
from app.routes import olvidar_contraseña
from app.routes.metodos_pago_routes import router as metodo_pago_router
from app.routes.reservas_routes import router as reservas_router
from app.routes.reportes_routes import router as reportes_router
from app.routes.favoritos_routes import router as favoritos_router
from app.routes.cargas_routes import router as cargas_router
from app.routes.calificaciones_routes import router as calificaciones_router
from app.routes.notificaciones_routes import router as notificaciones_router
from app.routes.contacto_routes import router as contacto_router
from app.routes.estado_routes import router as estado_router
from app.routes import pagos
from app.routes.compras_routes import router as compras_router
from app.routes.admin_compras_routes import router as admin_compras_router
from app.routes import asistente_routes
from app.routes.empresa_routes import router as empresa_router
from app.routes.media_routes import router as media_router
from app.routes.qr_routes import router as qr_router
from app.controllers.carga_qr_controller import iniciar_revisor_vencimientos
from app.controllers.empresa_fotos_controller import migrar_fotos_de_disco

# ==========================================
# CREACIÓN AUTOMÁTICA DE TABLAS
# ==========================================
Base.metadata.create_all(bind=engine)

# Solo ejecutamos las migraciones de PostgreSQL si NO estamos usando SQLite
is_sqlite = "sqlite" in str(engine.url).lower()

if not is_sqlite:
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE estaciones_propias ADD COLUMN IF NOT EXISTS estado VARCHAR DEFAULT 'activa'"))
        connection.execute(text("UPDATE estaciones_propias SET estado = CASE WHEN activa = TRUE THEN 'activa' ELSE 'inactiva' END WHERE estado IS NULL"))
        connection.execute(text("ALTER TABLE estados_estaciones ADD COLUMN IF NOT EXISTS nombre VARCHAR"))
        connection.execute(text("ALTER TABLE estados_estaciones ADD COLUMN IF NOT EXISTS direccion VARCHAR"))
        connection.execute(text("ALTER TABLE estados_estaciones ADD COLUMN IF NOT EXISTS operador VARCHAR"))
        connection.execute(text("ALTER TABLE estaciones_propias ADD COLUMN IF NOT EXISTS operador VARCHAR DEFAULT 'EV Charge'"))
        connection.execute(text("ALTER TABLE estados_estaciones ADD COLUMN IF NOT EXISTS lat FLOAT"))
        connection.execute(text("ALTER TABLE estados_estaciones ADD COLUMN IF NOT EXISTS lon FLOAT"))
        connection.execute(text("ALTER TABLE estados_estaciones ADD COLUMN IF NOT EXISTS eliminada BOOLEAN NOT NULL DEFAULT FALSE"))
        connection.execute(text("ALTER TABLE cargas ADD COLUMN IF NOT EXISTS estado VARCHAR NOT NULL DEFAULT 'pendiente'"))
        connection.execute(text("UPDATE cargas SET estado = 'pendiente' WHERE estado IS NULL"))
        connection.execute(text("ALTER TABLE reservas ADD COLUMN IF NOT EXISTS cargador_id VARCHAR"))
        connection.execute(text("ALTER TABLE reservas ADD COLUMN IF NOT EXISTS costo_pagado FLOAT NOT NULL DEFAULT 0"))
        connection.execute(text("ALTER TABLE reservas ADD COLUMN IF NOT EXISTS iniciada_en TIMESTAMP"))
        connection.execute(text("ALTER TABLE reservas ADD COLUMN IF NOT EXISTS motivo_cancelacion VARCHAR"))
        connection.execute(text("UPDATE reservas SET costo_pagado = 0 WHERE estado = 'cancelada' AND costo_pagado <> 0 AND motivo_cancelacion IS NULL"))
        connection.execute(text("ALTER TABLE cargas ADD COLUMN IF NOT EXISTS cargador_id VARCHAR"))
        connection.execute(text("ALTER TABLE notificaciones ADD COLUMN IF NOT EXISTS admin_leida BOOLEAN NOT NULL DEFAULT FALSE"))
        connection.execute(text("ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS compartir_nombre_reserva BOOLEAN NOT NULL DEFAULT FALSE"))
        connection.execute(text("ALTER TABLE reservas ADD COLUMN IF NOT EXISTS reservante_nombre VARCHAR"))
        connection.execute(text("ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS rol VARCHAR NOT NULL DEFAULT 'usuario'"))
        connection.execute(text(
            "DO $$ BEGIN "
            "IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'usuarios' AND column_name = 'is_admin') THEN "
            "UPDATE usuarios SET rol = 'admin' WHERE is_admin = TRUE AND rol = 'usuario'; "
            "ALTER TABLE usuarios DROP COLUMN is_admin; "
            "END IF; END $$"
        ))
        connection.execute(text("ALTER TABLE estaciones_propias ADD COLUMN IF NOT EXISTS empresa_id VARCHAR REFERENCES empresas(id) ON DELETE CASCADE"))
        connection.execute(text("ALTER TABLE empresas ADD COLUMN IF NOT EXISTS palabras_clave VARCHAR"))
        connection.execute(text("ALTER TABLE fotos_estacion ADD COLUMN IF NOT EXISTS estacion_ocm_id VARCHAR"))
        connection.execute(text("ALTER TABLE fotos_estacion ADD COLUMN IF NOT EXISTS contenido BYTEA"))
        connection.execute(text("ALTER TABLE fotos_estacion ALTER COLUMN estacion_id DROP NOT NULL"))
        connection.execute(text("CREATE INDEX IF NOT EXISTS ix_fotos_estacion_estacion_ocm_id ON fotos_estacion (estacion_ocm_id)"))
        connection.execute(text(
            "DO $$ BEGIN "
            "IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_fotos_estacion_una_estacion') THEN "
            "ALTER TABLE fotos_estacion ADD CONSTRAINT ck_fotos_estacion_una_estacion "
            "CHECK ((estacion_id IS NULL) <> (estacion_ocm_id IS NULL)); "
            "END IF; END $$"
        ))
        connection.execute(text("ALTER TABLE estaciones_propias ADD COLUMN IF NOT EXISTS eliminada BOOLEAN NOT NULL DEFAULT FALSE"))
        connection.execute(text("ALTER TABLE estaciones_propias ALTER COLUMN tipo_conector DROP NOT NULL"))
        connection.execute(text("ALTER TABLE estaciones_propias ALTER COLUMN potencia_kw DROP NOT NULL"))
        connection.execute(text("CREATE INDEX IF NOT EXISTS ix_estaciones_propias_empresa_id ON estaciones_propias (empresa_id)"))
        connection.execute(text("ALTER TABLE estacion_cargadores ADD COLUMN IF NOT EXISTS numero INTEGER"))
        connection.execute(text("ALTER TABLE estacion_cargadores ADD COLUMN IF NOT EXISTS estado VARCHAR NOT NULL DEFAULT 'disponible'"))
        connection.execute(text(
            "UPDATE estacion_cargadores c SET numero = n.rn FROM ("
            "SELECT id, ROW_NUMBER() OVER (PARTITION BY estacion_id ORDER BY id) AS rn FROM estacion_cargadores"
            ") n WHERE c.id = n.id AND c.numero IS NULL"
        ))
        connection.execute(text("ALTER TABLE compras ADD COLUMN IF NOT EXISTS cantidad INTEGER NOT NULL DEFAULT 1"))
        connection.execute(text("ALTER TABLE compras ADD COLUMN IF NOT EXISTS estado_pedido VARCHAR(20) NOT NULL DEFAULT 'pendiente'"))
        connection.execute(text("ALTER TABLE compras ADD COLUMN IF NOT EXISTS contacto_nombre VARCHAR"))
        connection.execute(text("ALTER TABLE compras ADD COLUMN IF NOT EXISTS contacto_telefono VARCHAR(20)"))
        connection.execute(text("ALTER TABLE compras ADD COLUMN IF NOT EXISTS direccion_envio VARCHAR"))
        connection.execute(text("ALTER TABLE compras ADD COLUMN IF NOT EXISTS ciudad VARCHAR"))
        connection.execute(text("ALTER TABLE compras ADD COLUMN IF NOT EXISTS notas_cliente TEXT"))
        connection.execute(text("ALTER TABLE compras ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP"))
        connection.execute(text("ALTER TABLE usuarios ALTER COLUMN reset_pin TYPE VARCHAR(64)"))
        connection.execute(text("ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS reset_pin_intentos INTEGER NOT NULL DEFAULT 0"))
        connection.execute(text("ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS reset_pin_enviado TIMESTAMPTZ"))
        connection.execute(text("ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS token_version INTEGER NOT NULL DEFAULT 0"))
        connection.execute(text("ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS ultimo_login_huella VARCHAR(64)"))
        connection.execute(text("UPDATE usuarios SET reset_pin = NULL, reset_pin_expires = NULL WHERE reset_pin IS NOT NULL AND length(reset_pin) < 64"))
        connection.execute(text("ALTER TABLE pagos_reserva ADD COLUMN IF NOT EXISTS estacion_ocm_id VARCHAR"))
        connection.execute(text("ALTER TABLE pagos_reserva ADD COLUMN IF NOT EXISTS cargador_id VARCHAR"))
        connection.execute(text("ALTER TABLE pagos_reserva ADD COLUMN IF NOT EXISTS fecha_hora_inicio TIMESTAMP"))
        connection.execute(text("ALTER TABLE pagos_reserva ADD COLUMN IF NOT EXISTS fecha_hora_fin TIMESTAMP"))
        connection.execute(text("UPDATE metodos_pago SET numero = CONCAT('**** ', RIGHT(regexp_replace(numero, '[^0-9]', '', 'g'), 4)) WHERE numero IS NOT NULL AND numero !~ '\\*' AND length(regexp_replace(numero, '[^0-9]', '', 'g')) >= 4"))

    # Migración de fotos de disco
    with SessionLocal() as sesion_migracion:
        migrar_fotos_de_disco(sesion_migracion)

# ==========================================
# INSTANCIA FASTAPI
# ==========================================
app = FastAPI(
    title="API Estaciones de Carga - ADSO SENA",
    version="1.0.0"
)


# ==========================================
# CONFIGURACIÓN CORS Y MIDDLEWARE
# ==========================================
registrar_manejadores(app)
app.add_middleware(ErrorHandler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        origen.strip()
        for origen in os.getenv(
            "CORS_ORIGINS",
            "http://localhost:5173,http://127.0.0.1:5173,http://localhost:5174,http://127.0.0.1:5174"
    ).split(",")
        if origen.strip()
    ],
    allow_origin_regex=r"https?://(localhost|127\.0\.0\.1|192\.168\.\d{1,3}\.\d{1,3}|10\.\d{1,3}\.\d{1,3}\.\d{1,3})(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)



# ==========================================
# REGISTRO DE RUTAS
# ==========================================
app.include_router(mapa_routes.router)
app.include_router(auth_router)
app.include_router(olvidar_contraseña.router, prefix="/api/auth", tags=["Recuperación de Contraseña"])
app.include_router(vehicle_router)
app.include_router(admin_router)
app.include_router(metodo_pago_router)
app.include_router(reservas_router)
app.include_router(reportes_router)
app.include_router(favoritos_router)
app.include_router(cargas_router)
app.include_router(calificaciones_router)
app.include_router(notificaciones_router)
app.include_router(contacto_router)
app.include_router(estado_router)
app.include_router(pagos.router)
app.include_router(compras_router)
app.include_router(admin_compras_router)
app.include_router(asistente_routes.router)
app.include_router(empresa_router)
app.include_router(media_router)
app.include_router(qr_router)


@app.on_event("startup")
def arrancar_revisor_reservas():
    iniciar_revisor_vencimientos()

# ==========================================
# RUTA RAÍZ
# ==========================================
@app.get("/")
def home():
    return {
        "success": True,
        "message": "API de Monitoreo de Carga funcionando correctamente ⚡"
    }