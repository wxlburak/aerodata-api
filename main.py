
import os
import csv
import io
import json

from urllib.request import Request, urlopen
from urllib.error import HTTPError
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Query
from supabase import create_client, Client


# ==========================================
# APP CONFIGURATION
# ==========================================

APP_VERSION = "1.3.1"

app = FastAPI(
    title="AeroData API",
    description="Aviation information API",
    version=APP_VERSION
)

SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY")

supabase: Client | None = None

if SUPABASE_URL and SUPABASE_KEY:
    supabase = create_client(SUPABASE_URL, SUPABASE_KEY)


ADSBDB_URL = "https://api.adsbdb.com/v0"

OURAIRPORTS_BASE = (
    "https://davidmegginson.github.io/ourairports-data/"
)

USER_AGENT = "AeroData-API/1.3.1"


# ==========================================
# TRANSLATIONS
# ==========================================

MESSAGES = {
    "en": {
        "not_found": "No information found.",
        "database_error": "Database connection error.",
        "not_configured": "Database is not configured.",
        "provider_error": "Data provider is temporarily unavailable."
    },
    "tr": {
        "not_found": "Bilgi bulunamadı.",
        "database_error": "Veritabanı bağlantı hatası.",
        "not_configured": "Veritabanı yapılandırılmamış.",
        "provider_error": "Veri sağlayıcısı şu anda kullanılamıyor."
    },
    "zh": {
        "not_found": "未找到相关信息。",
        "database_error": "数据库连接错误。",
        "not_configured": "数据库尚未配置。",
        "provider_error": "数据服务暂时不可用。"
    },
    "id": {
        "not_found": "Informasi tidak ditemukan.",
        "database_error": "Kesalahan koneksi database.",
        "not_configured": "Database belum dikonfigurasi.",
        "provider_error": "Penyedia data sementara tidak tersedia."
    },
    "de": {
        "not_found": "Keine Informationen gefunden.",
        "database_error": "Datenbankverbindungsfehler.",
        "not_configured": "Datenbank ist nicht konfiguriert.",
        "provider_error": "Der Datenanbieter ist vorübergehend nicht verfügbar."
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


# ==========================================
# DATA CONVERSION HELPERS
# ==========================================

def parse_number(value):
    if value is None or value == "":
        return None

    try:
        return float(value)
    except (ValueError, TypeError):
        return None


def parse_integer(value):
    """
    Converts values such as 325.0 into integer 325.
    Returns None for empty or invalid values.
    """
    if value is None or value == "":
        return None

    try:
        return int(float(value))
    except (ValueError, TypeError, OverflowError):
        return None


def parse_bool(value):
    return str(value).strip().lower() in (
        "1", "true", "yes"
    )


# ==========================================
# CSV HELPERS
# ==========================================

def open_csv(filename: str):
    url = OURAIRPORTS_BASE + filename

    request = Request(
        url,
        headers={
            "User-Agent": USER_AGENT
        }
    )

    return urlopen(request, timeout=60)


def get_country_name(country_code: str):
    if not country_code:
        return None

    with open_csv("countries.csv") as response:
        stream = io.TextIOWrapper(
            response,
            encoding="utf-8-sig",
            newline=""
        )

        reader = csv.DictReader(stream)

        for row in reader:
            if row.get("code") == country_code:
                return row.get("name")

    return country_code


# ==========================================
# AIRPORT DATA PROVIDER
# ==========================================

def find_airport_row(code: str):
    with open_csv("airports.csv") as response:
        stream = io.TextIOWrapper(
            response,
            encoding="utf-8-sig",
            newline=""
        )

        reader = csv.DictReader(stream)

        for row in reader:
            iata = (
                row.get("iata_code") or ""
            ).upper()

            icao = (
                row.get("icao_code") or ""
            ).upper()

            ident = (
                row.get("ident") or ""
            ).upper()

            if code in (iata, icao, ident):
                return row

    return None


def find_runways(airport_ident: str):
    results = []

    with open_csv("runways.csv") as response:
        stream = io.TextIOWrapper(
            response,
            encoding="utf-8-sig",
            newline=""
        )

        reader = csv.DictReader(stream)

        for row in reader:
            if (
                (row.get("airport_ident") or "").upper()
                != airport_ident.upper()
            ):
                continue

            results.append({
                "low_end": row.get("le_ident"),
                "high_end": row.get("he_ident"),

                # Supabase integer-compatible values
                "length_ft": parse_integer(
                    row.get("length_ft")
                ),

                "width_ft": parse_integer(
                    row.get("width_ft")
                ),

                "surface": row.get("surface"),

                "lighted": parse_bool(
                    row.get("lighted")
                ),

                "closed": parse_bool(
                    row.get("closed")
                )
            })

    return results


def fetch_airport_from_provider(code: str):
    row = find_airport_row(code)

    if not row:
        return None

    ident = row.get("ident")

    if not ident:
        return None

    country = get_country_name(
        row.get("iso_country")
    )

    runways = find_runways(ident)

    return {
        "icao": (
            row.get("icao_code")
            or ident
        ),

        "iata": (
            row.get("iata_code")
            or None
        ),

        "name": row.get("name"),
        "city": row.get("municipality"),
        "country": country,

        "latitude": parse_number(
            row.get("latitude_deg")
        ),

        "longitude": parse_number(
            row.get("longitude_deg")
        ),

        # Supabase integer-compatible value
        "elevation": parse_integer(
            row.get("elevation_ft")
        ),

        "photo_url": None,
        "source": "OurAirports",
        "runways": runways
    }


# ==========================================
# AIRCRAFT DATA PROVIDER
# ==========================================

def fetch_aircraft_from_adsbdb(registration: str):
    url = (
        f"{ADSBDB_URL}/aircraft/"
        f"{quote(registration, safe='')}"
    )

    request = Request(
        url,
        headers={
            "User-Agent": USER_AGENT
        }
    )

    try:
        with urlopen(request, timeout=20) as response:
            result = json.loads(
                response.read().decode("utf-8")
            )

        return result.get(
            "response", {}
        ).get("aircraft")

    except HTTPError as error:
        if error.code == 404:
            return None

        raise


def convert_aircraft_data(aircraft: dict):
    return {
        "registration": aircraft.get("registration"),
        "manufacturer": aircraft.get("manufacturer"),
        "model": aircraft.get("type"),
        "serial_number": None,
        "airline": aircraft.get("registered_owner"),
        "aircraft_age": None,
        "first_flight": None,
        "delivery_date": None,

        "country": aircraft.get(
            "registered_owner_country_name"
        ),

        "photo_url": (
            aircraft.get("url_photo")
            or aircraft.get("url_photo_thumbnail")
        ),

        "source": "ADSBdb"
    }


# ==========================================
# HOME AND HEALTH
# ==========================================

@app.get("/")
def home():
    return {
        "name": "AeroData API",
        "status": "online",
        "version": APP_VERSION
    }


@app.get("/health")
def health():
    return {
        "status": "healthy",
        "database_configured": supabase is not None
    }


# ==========================================
# AIRCRAFT ENDPOINT
# ==========================================

@app.get("/aircraft/{registration}")
def get_aircraft(
    registration: str,
    lang: str = Query(default="en")
):
    db = get_database()
    registration = registration.strip().upper()

    # 1. Check database cache.
    try:
        result = (
            db.table("aircraft_cache")
            .select("*")
            .eq("registration", registration)
            .limit(1)
            .execute()
        )

    except Exception as error:
        print(
            "AIRCRAFT CACHE ERROR:",
            repr(error),
            flush=True
        )

        raise HTTPException(
            status_code=500,
            detail=get_message(lang, "database_error")
        )

    if result.data:
        return {
            "success": True,
            "type": "aircraft",
            "cached": True,
            "data": result.data[0]
        }

    # 2. Fetch from ADSBdb.
    try:
        aircraft = fetch_aircraft_from_adsbdb(
            registration
        )

    except Exception as error:
        print(
            "AIRCRAFT PROVIDER ERROR:",
            repr(error),
            flush=True
        )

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

    # 3. Save to database.
    try:
        saved = (
            db.table("aircraft_cache")
            .upsert(aircraft_data)
            .execute()
        )

        data = (
            saved.data[0]
            if saved.data
            else aircraft_data
        )

    except Exception as error:
        print(
            "AIRCRAFT SAVE ERROR:",
            repr(error),
            flush=True
        )

        raise HTTPException(
            status_code=500,
            detail=get_message(lang, "database_error")
        )

    return {
        "success": True,
        "type": "aircraft",
        "cached": False,
        "data": data
    }


# ==========================================
# AIRPORT ENDPOINT
# ==========================================

@app.get("/airport/{code}")
def get_airport(
    code: str,
    lang: str = Query(default="en")
):
    db = get_database()
    code = code.strip().upper()

    # 1. Check ICAO cache.
    try:
        result = (
            db.table("airports_cache")
            .select("*")
            .eq("icao", code)
            .limit(1)
            .execute()
        )

        # 2. Check IATA cache.
        if not result.data:
            result = (
                db.table("airports_cache")
                .select("*")
                .eq("iata", code)
                .limit(1)
                .execute()
            )

    except Exception as error:
        print(
            "AIRPORT CACHE ERROR:",
            repr(error),
            flush=True
        )

        raise HTTPException(
            status_code=500,
            detail=get_message(lang, "database_error")
        )

    if result.data:
        return {
            "success": True,
            "type": "airport",
            "cached": True,
            "data": result.data[0]
        }

    # 3. Fetch from OurAirports.
    try:
        airport = fetch_airport_from_provider(code)

    except Exception as error:
        print(
            "AIRPORT PROVIDER ERROR:",
            repr(error),
            flush=True
        )

        raise HTTPException(
            status_code=503,
            detail=get_message(lang, "provider_error")
        )

    if not airport:
        raise HTTPException(
            status_code=404,
            detail=get_message(lang, "not_found")
        )

    # 4. Save to Supabase.
    try:
        saved = (
            db.table("airports_cache")
            .upsert(airport)
            .execute()
        )

        data = (
            saved.data[0]
            if saved.data
            else airport
        )

    except Exception as error:
        print(
            "AIRPORT SAVE ERROR:",
            repr(error),
            flush=True
        )

        raise HTTPException(
            status_code=500,
            detail=get_message(lang, "database_error")
        )

    return {
        "success": True,
        "type": "airport",
        "cached": False,
        "data": data
    }


# ==========================================
# AIRLINE ENDPOINT
# ==========================================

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

    except Exception as error:
        print(
            "AIRLINE DATABASE ERROR:",
            repr(error),
            flush=True
        )

        raise HTTPException(
            status_code=500,
            detail=get_message(lang, "database_error")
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
