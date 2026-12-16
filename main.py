
import os
from fastapi import FastAPI, HTTPException, Query
from supabase import create_client, Client

app = FastAPI(
    title="AeroData API",
    description="Aviation information API",
    version="1.0.0"
)

SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY")

supabase: Client | None = None

if SUPABASE_URL and SUPABASE_KEY:
    supabase = create_client(SUPABASE_URL, SUPABASE_KEY)


MESSAGES = {
    "en": {
        "not_found": "No information found.",
        "database_error": "Database connection error.",
        "not_configured": "Database is not configured."
    },
    "tr": {
        "not_found": "Bilgi bulunamadı.",
        "database_error": "Veritabanı bağlantı hatası.",
        "not_configured": "Veritabanı yapılandırılmamış."
    },
    "zh": {
        "not_found": "未找到相关信息。",
        "database_error": "数据库连接错误。",
        "not_configured": "数据库尚未配置。"
    },
    "id": {
        "not_found": "Informasi tidak ditemukan.",
        "database_error": "Kesalahan koneksi database.",
        "not_configured": "Database belum dikonfigurasi."
    },
    "de": {
        "not_found": "Keine Informationen gefunden.",
        "database_error": "Datenbankverbindungsfehler.",
        "not_configured": "Datenbank ist nicht konfiguriert."
    }
}


def get_message(lang: str, key: str) -> str:
    language = lang if lang in MESSAGES else "en"
    return MESSAGES[language][key]


def get_database() -> Client:
    if supabase is None:
        raise HTTPException(
            status_code=503,
            detail="Database is not configured."
        )
    return supabase


@app.get("/")
def home():
    return {
        "name": "AeroData API",
        "status": "online",
        "version": "1.0.0"
    }


@app.get("/health")
def health():
    return {
        "status": "healthy",
        "database_configured": supabase is not None
    }


@app.get("/aircraft/{registration}")
def get_aircraft(
    registration: str,
    lang: str = Query(default="en")
):
    db = get_database()
    registration = registration.strip().upper()

    try:
        result = (
            db.table("aircraft_cache")
            .select("*")
            .eq("registration", registration)
            .limit(1)
            .execute()
        )

        if not result.data:
            raise HTTPException(
                status_code=404,
                detail=get_message(lang, "not_found")
            )

        return {
            "success": True,
            "type": "aircraft",
            "data": result.data[0]
        }

    except HTTPException:
        raise
    except Exception:
        raise HTTPException(
            status_code=500,
            detail=get_message(lang, "database_error")
        )


@app.get("/airport/{icao}")
def get_airport(
    icao: str,
    lang: str = Query(default="en")
):
    db = get_database()
    icao = icao.strip().upper()

    try:
        result = (
            db.table("airports_cache")
            .select("*")
            .eq("icao", icao)
            .limit(1)
            .execute()
        )

        if not result.data:
            raise HTTPException(
                status_code=404,
                detail=get_message(lang, "not_found")
            )

        return {
            "success": True,
            "type": "airport",
            "data": result.data[0]
        }

    except HTTPException:
        raise
    except Exception:
        raise HTTPException(
            status_code=500,
            detail=get_message(lang, "database_error")
        )


@app.get("/airline/{code}")
def get_airline(
    code: str,
    lang: str = Query(default="en")
):
    db = get_database()
    code = code.strip().upper()

    try:
        result = (
            db.table("airlines_cache")
            .select("*")
            .eq("iata", code)
            .limit(1)
            .execute()
        )

        if not result.data:
            result = (
                db.table("airlines_cache")
                .select("*")
                .eq("icao", code)
                .limit(1)
                .execute()
            )

        if not result.data:
            raise HTTPException(
                status_code=404,
                detail=get_message(lang, "not_found")
            )

        return {
            "success": True,
            "type": "airline",
            "data": result.data[0]
        }

    except HTTPException:
        raise
    except Exception:
        raise HTTPException(
            status_code=500,
            detail=get_message(lang, "database_error")
        )
