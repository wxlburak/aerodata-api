
import os
import json
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Query
from supabase import create_client, Client


app = FastAPI(
    title="AeroData API",
    description="Aviation information API",
    version="1.1.0"
)

SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY")

supabase: Client | None = None

if SUPABASE_URL and SUPABASE_KEY:
    supabase = create_client(SUPABASE_URL, SUPABASE_KEY)


ADSBDB_URL = "https://api.adsbdb.com/v0"


MESSAGES = {
    "en": {
        "not_found": "No information found.",
        "database_error": "Database connection error.",
        "not_configured": "Database is not configured.",
        "provider_error": "Aircraft data provider is temporarily unavailable."
    },
    "tr": {
        "not_found": "Bilgi bulunamadı.",
        "database_error": "Veritabanı bağlantı hatası.",
        "not_configured": "Veritabanı yapılandırılmamış.",
        "provider_error": "Uçak veri sağlayıcısı şu anda kullanılamıyor."
    },
    "zh": {
        "not_found": "未找到相关信息。",
        "database_error": "数据库连接错误。",
        "not_configured": "数据库尚未配置。",
        "provider_error": "飞机数据服务暂时不可用。"
    },
    "id": {
        "not_found": "Informasi tidak ditemukan.",
        "database_error": "Kesalahan koneksi database.",
        "not_configured": "Database belum dikonfigurasi.",
        "provider_error": "Penyedia data pesawat sementara tidak tersedia."
    },
    "de": {
        "not_found": "Keine Informationen gefunden.",
        "database_error": "Datenbankverbindungsfehler.",
        "not_configured": "Datenbank ist nicht konfiguriert.",
        "provider_error": "Der Flugzeugdatenanbieter ist vorübergehend nicht verfügbar."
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


def fetch_aircraft_from_adsbdb(registration: str):
    url = f"{ADSBDB_URL}/aircraft/{quote(registration, safe='')}"

    request = Request(
        url,
        headers={"User-Agent": "AeroData-API/1.1"}
    )

    try:
        with urlopen(request, timeout=15) as response:
            result = json.loads(response.read().decode("utf-8"))

        return result.get("response", {}).get("aircraft")

    except HTTPError as error:
        if error.code == 404:
            return None
        raise

    except (URLError, TimeoutError, json.JSONDecodeError):
        raise


def convert_aircraft_data(aircraft: dict) -> dict:
    return {
        "registration": aircraft.get("registration"),
        "manufacturer": aircraft.get("manufacturer"),
        "model": aircraft.get("type"),
        "serial_number": None,
        "airline": aircraft.get("registered_owner"),
        "aircraft_age": None,
        "first_flight": None,
        "delivery_date": None,
        "country": aircraft.get("registered_owner_country_name"),
        "photo_url": (
            aircraft.get("url_photo")
            or aircraft.get("url_photo_thumbnail")
        ),
        "source": "ADSBdb"
    }


@app.get("/")
def home():
    return {
        "name": "AeroData API",
        "status": "online",
        "version": "1.1.0"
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
        # First, check Supabase cache.
        result = (
            db.table("aircraft_cache")
            .select("*")
            .eq("registration", registration)
            .limit(1)
            .execute()
        )

        if result.data:
            return {
                "success": True,
                "type": "aircraft",
                "cached": True,
                "data": result.data[0]
            }

        # If not cached, query ADSBdb.
        try:
            aircraft = fetch_aircraft_from_adsbdb(registration)
        except Exception:
            raise HTTPException(
                status_code=503,
                detail=get_message(lang, "provider_error")
            )

        if not aircraft:
            raise HTTPException(
                status_code=404,
                detail=get_message(lang, "not_found")
            )

        aircraft_data = convert_aircraft_data(aircraft)

        if not aircraft_data.get("registration"):
            raise HTTPException(
                status_code=404,
                detail=get_message(lang, "not_found")
            )

        # Save the result to Supabase.
        saved = (
            db.table("aircraft_cache")
            .upsert(aircraft_data)
            .execute()
        )

        data = saved.data[0] if saved.data else aircraft_data

        return {
            "success": True,
            "type": "aircraft",
            "cached": False,
            "data": data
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
