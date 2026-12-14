"""Sık sorulan net sorular: acil durum, servis kayıtları, usta, talep açma ve gider dönemi.

Cevapları kod kurar (LLM'siz): embedding servisi kapalıyken de çalışır, bilgi uydurulmaz.
"""

import calendar
import re
from datetime import date, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.grounding import normalize
from app.assistant.formatting import MONTHS, format_date
from app.assistant.planner import mentions_topic
from app.assistant.tools import BoatRef
from app.core.config import Settings
from app.db.models.external import Boat, Craftsman, ServiceOrder
from app.db.session import worker_session
from app.domain.enums import ServiceOrderStatus
from app.schemas.assistant import SourceRef

# --- Acil durum ----------------------------------------------------------------------------------

_EMERGENCY = re.compile(
    r"\bsu (aliyor|aliyo|doluyor|basti|aliyoruz)|\bbatiyor|\bbatmak uzere|\byangin|"
    r"\b(teknede|teknemde|motorda|motordan) (duman|alev|yangin)|\bduman (cikiyor|geliyor)|"
    r"\b(yakit|benzin|mazot|gaz) (kacag|kokusu|sizint|siziyor)|\bdenize dustu"
)
EMERGENCY_REPLY = (
    "Bu acil bir durum olabilir. Can güvenliğiniz tehlikedeyse hemen Sahil Güvenlik'i (158) veya "
    "112'yi arayın; denizdeyseniz VHF 16. kanaldan yardım çağrısı yapın.\n"
    "• Herkes can yeleğini giysin.\n"
    "• Su alıyorsa: sintine pompasını çalıştırın, gövde vanalarını ve hortumları kontrol edin.\n"
    "• Yangın, duman veya yakıt kokusu varsa: motoru durdurun, yakıt vanasını kapatın, elektriği "
    "kesin; kıvılcım çıkaracak hiçbir şey yapmayın.\n"
    "Güvende olduktan sonra Miço Usta servis ekibini arayın."
)


def emergency_reply(question: str) -> str | None:
    return EMERGENCY_REPLY if _EMERGENCY.search(normalize(question)) else None


# --- Servis kayıtları ----------------------------------------------------------------------------

_STATUS = {
    ServiceOrderStatus.YENI_ATANDI.value: "usta atandı",
    ServiceOrderStatus.KESIFTE.value: "keşifte",
    ServiceOrderStatus.ONAYLANDI.value: "onaylandı",
    ServiceOrderStatus.DEVAM_EDIYOR.value: "devam ediyor",
    ServiceOrderStatus.TAMAMLANDI.value: "tamamlandı",
}
_MAX_ORDERS = 6
CALL_HINT = (
    "Sohbet üzerinden servis talebi açamıyorum. Usta çağırmak için Miço Usta servis hattını "
    "arayın; görüşmenize göre servis emri oluşturulur."
)


def records_intent(question: str) -> str | None:
    """ "acik" (açık talepler), "gecmis", "usta", "cagir" ya da None."""
    text = normalize(question)
    tokens = text.split()

    def has(*prefixes: str) -> bool:
        return any(t.startswith(p) for t in tokens for p in prefixes)

    if has("usta") and has("cagir", "gonder", "istiyorum", "lazim", "talep"):
        return "cagir"
    if "servis talebi" in text and has("olustur", "acmak", "acabilir", "istiyorum"):
        return "cagir"
    if (has("acik", "bekleyen", "aktif") or "devam eden" in text) and has(
        "servis", "talep", "talebi", "is", "emir", "emri"
    ):
        return "acik"
    if has("servis", "usta") and has("durum", "ne zaman gelecek"):
        return "acik"
    if mentions_topic(tokens) or has("onerdi", "soyledi", "demisti", "yapmaliyim", "yapmam"):
        return None
    if has("usta") and has("hangi", "kim", "adi", "telefon"):
        return "usta"
    if has("servis", "bakim", "islem") and has("gecmis", "goster", "listele", "hangi", "neler"):
        return "gecmis"
    if has("yapilan") and has("is", "islem"):
        return "gecmis"
    return None


async def records_reply(
    intent: str,
    owner_id: str,
    boat: BoatRef | None,
    *,
    session: AsyncSession | None = None,
) -> tuple[str, list[SourceRef]]:
    """Yalnızca bu sahibin servis emirlerinden cevap ve kaynakları."""
    if session is None:
        async with worker_session(Settings()) as sess:
            return await records_reply(intent, owner_id, boat, session=sess)

    when = func.coalesce(
        ServiceOrder.completed_at, ServiceOrder.scheduled_at, ServiceOrder.created_at
    )
    stmt = (
        select(ServiceOrder, Boat.name, Craftsman.full_name, Craftsman.phone)
        .join(Boat, ServiceOrder.boat_id == Boat.id)
        .outerjoin(Craftsman, ServiceOrder.craftsman_id == Craftsman.id)
        .where(Boat.owner_id == UUID(owner_id))
        .order_by(when.desc())
    )
    if boat:
        stmt = stmt.where(Boat.id == UUID(boat.id))
    rows = (await session.execute(stmt)).all()
    done = ServiceOrderStatus.TAMAMLANDI.value
    if intent in ("acik", "cagir"):
        rows = [r for r in rows if r[0].status != done]

    shown = rows[:_MAX_ORDERS]
    sources, lines = [], []
    for order, boat_name, craftsman, phone in shown:
        moment = order.completed_at or order.scheduled_at or order.created_at
        on = moment.date()
        job = order.description or "Bakım/onarım"
        person = craftsman or "henüz atanmadı"
        if intent == "usta" and phone:
            person += f", {phone}"
        status = _STATUS.get(order.status, order.status)
        lines.append(f"• {format_date(on)} – {boat_name}: {job} (usta: {person}; durum: {status})")
        sources.append(
            SourceRef(
                kind="service_record",
                record_id=str(order.id),
                title=f"{on:%d.%m.%Y} servis kaydı ({boat_name})",
                date=on,
                excerpt=job[:300],
            )
        )
    more = f"\n(ve {len(rows) - len(shown)} kayıt daha)" if len(rows) > len(shown) else ""
    body = "\n".join(lines) + more

    if intent == "cagir":
        extra = f"\nHâlihazırda açık servis işleriniz:\n{body}" if rows else ""
        return CALL_HINT + extra, sources
    if not rows:
        empty = {
            "acik": "Şu an açık bir servis talebiniz görünmüyor.",
            "gecmis": "Kayıtlarınızda servis işlemi bulamadım.",
            "usta": "Kayıtlarınızda teknenize atanmış bir usta bulamadım.",
        }
        return empty[intent], []
    head = {
        "acik": f"{len(rows)} açık servis işiniz var:",
        "gecmis": "Son servis kayıtlarınız (yeniden eskiye):",
        "usta": "Servis kayıtlarınıza göre teknenizle ilgilenen ustalar:",
    }[intent]
    return f"{head}\n{body}", sources


# --- Gider dönemi --------------------------------------------------------------------------------

_MONTH_NAMES = [normalize(m) for m in MONTHS]
_MONTH_SUFFIXES = ("", "da", "de", "ta", "te", "daki", "deki", "taki", "teki")


def date_range(question: str, today: date) -> tuple[date, date, str] | None:
    """Sorudaki dönem ("bu yıl", "ekim ayında", "son 6 ayda") → (başlangıç, bitiş, etiket)."""
    text = normalize(question)
    tokens = text.split()
    if "bu yil" in text or "bu sene" in text:
        return date(today.year, 1, 1), today, f"{today.year} yılında"
    if re.search(r"\b(gecen|onceki) (yil|sene)", text):
        y = today.year - 1
        return date(y, 1, 1), date(y, 12, 31), f"{y} yılında"
    if m := re.search(r"\bson (\d{1,3}|bir|iki|uc|dort|bes|alti)? ?(gun|hafta|ay|yil|sene)", text):
        words = {"bir": 1, "iki": 2, "uc": 3, "dort": 4, "bes": 5, "alti": 6}
        raw = m.group(1) or "1"
        n = int(raw) if raw.isdigit() else words[raw]
        unit = m.group(2)
        days = n * {"gun": 1, "hafta": 7, "ay": 30, "yil": 365, "sene": 365}[unit]
        label = {"gun": "gün", "hafta": "hafta", "ay": "ay", "yil": "yıl", "sene": "yıl"}[unit]
        return today - timedelta(days=min(days, 36500)), today, f"Son {n} {label} içinde"
    year_match = re.search(r"\b(20\d\d)\b", text)
    for i, token in enumerate(tokens):
        for number, name in enumerate(_MONTH_NAMES, 1):
            if token.startswith(name) and (
                token[len(name) :] in _MONTH_SUFFIXES
                or (i + 1 < len(tokens) and tokens[i + 1].startswith("ay"))
            ):
                year = (
                    int(year_match.group(1)) if year_match else today.year - (number > today.month)
                )
                end = date(year, number, calendar.monthrange(year, number)[1])
                return date(year, number, 1), end, f"{MONTHS[number - 1]} {year} döneminde"
    if year_match:
        y = int(year_match.group(1))
        return date(y, 1, 1), date(y, 12, 31), f"{y} yılında"
    return None


def asks_largest(question: str) -> bool:
    text = normalize(question)
    return any(
        p in text for p in ("en pahali", "en yuksek", "en buyuk", "en cok ode", "en fazla ode")
    )
