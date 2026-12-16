
import os
import csv
import io
import json

from functools import lru_cache
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Query
from supabase import create_client, Client


app = FastAPI(
    title="AeroData API",
    description="Aviation information API",
    version="1.2.0"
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


def download_csv(filename: str):
    url = OURAIRPORTS_BASE + filename

    request = Request(
        url,
        headers={"User-Agent": "AeroData-API/1.2"}
    )

    with urlopen(request, timeout=120) as response:
        content = response.read().decode("utf-8-sig")

    return csv.DictReader(io.StringIO(content))


def number_or_none(value):
    if not value:
        return None

    try:
        return float(value)
    except (ValueError, TypeError):
        return None


@lru_cache(maxsize=1)
def load_airport_catalog():
    # Load country names.
    countries = {}

    for row in download_csv("countries.csv"):
        code = row.get("code")
        name = row.get("name")

        if code and name:
            countries[code] = name

    # Load airports and create code indexes.
    by_icao = {}
    by_iata = {}
    by_ident = {}

    for row in download_csv("airports.csv"):
        ident = (row.get("ident") or "").upper()
        icao = (row.get("icao_code") or "").upper()
        iata = (row.get("iata_code") or "").upper()

        if not ident:
            continue

        airport = {
            "ident": ident,
            "icao": icao or ident,
            "iata": iata or None,
            "name": row.get("name"),
            "city": row.get("municipality"),
            "country": countries.get(
                row.get("iso_country"),
                row.get("iso_country")
            ),
            "latitude": number_or_none(
                row.get("latitude_deg")
            ),
            "longitude": number_or_none(
                row.get("longitude_deg")
            ),
            "elevation": number_or_none(
                row.get("elevation_ft")
            )
        }

        by_ident[ident] = airport

        if icao:
            by_icao[icao] = airport

        if iata:
            by_iata[iata] = airport

    # Load runway information.
    runways_by_airport = {}

    for row in download_csv("runways.csv"):
        airport_ident = (
            row.get("airport_ident") or ""
        ).upper()

        if not airport_ident:
            continue

        runway = {
            "low_end": row.get("le_ident"),
            "high_end": row.get("he_ident"),
            "length_ft": number_or_none(
                row.get("length_ft")
            ),
            "width_ft": number_or_none(
                row.get("width_ft")
            ),
            "surface": row.get("surface"),
            "lighted": row.get("lighted"),
            "closed": row.get("closed")
        }

        runways_by_airport.setdefault(
            airport_ident, []
        ).append(runway)

    return by_icao, by_iata, by_ident, runways_by_airport


def find_airport(code: str):
    by_icao, by_iata, by_ident, runways = (
        load_airport_catalog()
    )

    airport = (
        by_icao.get(code)
        or by_iata.get(code)
        or by_ident.get(code)
    )

    if not airport:
        return None

    result = {
        "icao": airport["icao"],
        "iata": airport["iata"],
        "name": airport["name"],
        "city": airport["city"],
        "country": airport["country"],
        "latitude": airport["latitude"],
        "longitude": airport["longitude"],
        "elevation": airport["elevation"],
        "photo_url": None,
        "source": "OurAirports",
        "runways": runways.get(
            airport["ident"], []
        )
    }

    return result


def fetch_aircraft_from_adsbdb(registration: str):
    url = (
        f"{ADSBDB_URL}/aircraft/"
        f"{quote(registration, safe='')}"
    )

    request = Request(
        url,
        headers={"User-Agent": "AeroData-API/1.2"}
    )

    try:
        with urlopen(request, timeout=15) as response:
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
        "country": aircraft.get(
            "registered_owner_country_name"
        ),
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
        "version": "1.2.0"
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

        if result.data:
            return {
                "success": True,
                "type": "aircraft",
                "cached": True,
                "data": result.data[0]
            }

        try:
            aircraft = fetch_aircraft_from_adsbdb(
                registration
            )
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

        return {
            "success": True,
            "type": "aircraft",
            "cached": False,
            "data": data
        }

    except HTTPException:
    raise
except Exception as error:
    print("AIRPORT DATABASE ERROR:", repr(error), flush=True)
    raise HTTPException(
        status_code=500,
        detail=get_message(lang, "database_error")
        )

@app.get("/airport/{code}")
def get_airport(
    code: str,
    lang: str = Query(default="en")
):
    db = get_database()
    code = code.strip().upper()

    try:
        # Check ICAO cache first.
        result = (
            db.table("airports_cache")
            .select("*")
            .eq("icao", code)
            .limit(1)
            .execute()
        )

        # Then check IATA cache.
        if not result.data:
            result = (
                db.table("airports_cache")
                .select("*")
                .eq("iata", code)
                .limit(1)
                .execute()
            )

        if result.data:
            return {
                "success": True,
                "type": "airport",
                "cached": True,
                "data": result.data[0]
            }

        # Search OurAirports dataset.
        try:
            airport = find_airport(code)
        except Exception:
            raise HTTPException(
                status_code=503,
                detail=get_message(lang, "provider_error")
            )

        if not airport:
            raise HTTPException(
                status_code=404,
                detail=get_message(lang, "not_found")
            )

        # Save airport and runway data.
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

        return {
            "success": True,
            "type": "airport",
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
