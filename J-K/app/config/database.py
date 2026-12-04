import os
from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.engine import URL, make_url
from sqlalchemy.orm import declarative_base, sessionmaker

load_dotenv(override=False)

DATABASE_URL = os.getenv("DATABASE_URL")

# Si se indica SQLite (por ejemplo para pruebas), lo configuramos directamente
if DATABASE_URL and DATABASE_URL.startswith("sqlite"):
    SQLALCHEMY_DATABASE_URL = DATABASE_URL
    engine = create_engine(
        SQLALCHEMY_DATABASE_URL,
        connect_args={"check_same_thread": False}
    )
else:
    # Configuración original para PostgreSQL
    DB_HOST = os.getenv("DB_HOST")
    DB_PORT = os.getenv("DB_PORT")
    DB_USER = os.getenv("DB_USER")
    DB_PASSWORD = os.getenv("DB_PASSWORD")
    DB_NAME = os.getenv("DB_NAME")

    if DATABASE_URL:
        DATABASE_URL = DATABASE_URL.strip()
        if DATABASE_URL.startswith("postgres://"):
            DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)
        database_url = make_url(DATABASE_URL)
        SQLALCHEMY_DATABASE_URL = database_url.set(drivername="postgresql+psycopg2")
    else:
        if not all([DB_HOST, DB_PORT, DB_USER, DB_PASSWORD, DB_NAME]):
            raise ValueError("Configura DATABASE_URL o las cinco variables DB_* de PostgreSQL")
        SQLALCHEMY_DATABASE_URL = URL.create(
            "postgresql+psycopg2",
            username=DB_USER,
            password=DB_PASSWORD,
            host=DB_HOST,
            port=int(DB_PORT),
            database=DB_NAME,
        )

    engine = create_engine(
        SQLALCHEMY_DATABASE_URL,
        pool_size=5,
        max_overflow=10,
        pool_pre_ping=True
    )

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()