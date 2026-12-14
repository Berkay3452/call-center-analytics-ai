"""Firma bilgi bankası, bakım rehberi ve sahibin kendi arama geçmişi (hepsi salt okunur).

Cevaplar kodda sabittir: aynı soruya her seferinde aynı cevap verilir, sayı uydurulmaz.
Fiyat ve çalışma saati bilgisi sistemde kayıtlı olmadığı için bilerek yazılmamıştır.
"""

import re
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.grounding import normalize
from app.assistant.formatting import format_date
from app.assistant.tools import BoatRef
from app.core.config import Settings
from app.db.models.ai import AnalysisResult, Call
from app.db.session import worker_session

# --- Firma bilgisi -------------------------------------------------------------------------------

_SERVICES = (
    "Miço Usta'nın tekne servis alanları:\n"
    "• Ana makine ve jeneratör\n• Mekanik ve hidrolik\n• Elektrik ve elektronik\n"
    "• Su ve sıhhi tesisat\n• İklimlendirme\n• Tekne güvenliği (can salı, can yeleği, fenerler)\n"
    "• Temizlik ve tekne bakımı\n"
    "Fiyat, işin kapsamına göre teklifle belirlenir."
)
_PACKAGES = (
    "Bakım paketleri:\n• Miço Başlangıç: 2 bakım hakkı\n• Miço Standart: 4 bakım hakkı\n"
    "• Miço VIP: 6 bakım hakkı\n"
    'Kalan hakkınız için "Kaç bakım hakkım kaldı?" diye sorabilirsiniz. Paket ücreti için '
    "Miço Usta ekibine danışın."
)
_REQUEST = (
    "Servis almak için Miço Usta servis hattını arayın; teknenizi, marinanızı ve sorunu "
    "anlatmanız yeterli. Görüşmeniz kaydedilir ve ekip servis emrini oluşturur. Sohbet "
    "üzerinden talep açılmaz."
)
_PRICE = (
    "Sistemde güncel bir fiyat listesi yok; ücret, işin kapsamına göre teklifle belirlenir. "
    'Daha önce ödediğiniz tutarları sorabilirsiniz (ör. "Akü değişimine ne ödedim?").'
)
_COMPANY: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(hangi|ne gibi) (hizmet|servis)\w*|\bhizmetleriniz|neler yapiyorsunuz"),
     _SERVICES),
    (re.compile(r"\bpaketleriniz|\bhangi paket|\bpaket (secenek|cesit)|\bpaketler neler"),
     _PACKAGES),
    (re.compile(r"nasil (servis|usta|randevu)|(servis|randevu) nasil (al|olustur)"), _REQUEST),
    (re.compile(r"\bfiyat (liste|bilgi)\w*|\bfiyatlariniz|\bucretleriniz"), _PRICE),
]  # fmt: skip

# --- Bakım rehberi -------------------------------------------------------------------------------

_MANUAL = "Kesin aralık için motor/ekipman üreticisinin kılavuzu esastır."
_GUIDE: list[tuple[str, str]] = [
    (r"\bkisa hazirlik|\bkislama|\bkis bakim",
     "Kışlama için başlıca adımlar:\n• Motor yağı ve filtresini değiştirin.\n"
     "• Deniz suyu devresini tatlı suyla yıkayıp antifriz basın.\n"
     "• Yakıt deposunu dolu bırakın (yoğuşmayı azaltır).\n• Aküleri şarjlı tutun.\n"
     "• Tatlı su ve pis su tanklarını boşaltın.\n• Sintineyi kurutun, pompayı deneyin.\n"
     "• Anotları ve karinayı kontrol edin."),
    (r"\bimpeller",
     "Impeller, motorun deniz suyu soğutma pompasındaki kauçuk çarktır. Her sezon başında "
     "kontrol edilmeli, genellikle yılda bir değiştirilmelidir."),
    (r"\banot|\btutya",
     "Anot (tutya) galvanik korozyonu önler ve zamanla aşınır. Yılda en az bir kez kontrol "
     "edin; yaklaşık yarısı eridiyse değiştirin."),
    (r"\byakit filtre",
     "Yakıt filtresi genellikle yılda bir veya yaklaşık 250 motor saatinde değiştirilir; "
     "kirli yakıt veya devir düşmesi varsa daha erken."),
    (r"\b(motor yag|yag degisim|yag filtre)",
     "Motor yağı ve yağ filtresi genellikle yılda bir veya 100-250 motor saatinde değiştirilir."),
    (r"\b(zehirli boya|antifouling|karina)",
     "Zehirli boya (antifouling) karinada canlı tutunmasını önler; boya tipine göre genellikle "
     "yılda bir veya iki yılda bir yenilenir."),
    (r"\bhararet|motor\w* (cok )?isin",
     "Motor hararet yapıyorsa devri düşürüp motoru durdurun. Sık nedenler: tıkalı deniz suyu "
     "filtresi, kapalı vana, aşınmış impeller, düşük soğutma suyu. Sıcakken kapağı açmayın."),
    (r"\baku\w*",
     "Akü genellikle uzun süre kullanılmama, yetersiz şarj, açık kalan cihazlar veya kaçak "
     "akım yüzünden boşalır. Kutup başlarını temiz tutun; ömrü tipik olarak 3-5 yıldır."),
    (r"motor\w* (calismiyor|calismadi)|motor\w* mars",
     "Sırayla kontrol edin: vites boşta mı, acil stop anahtarı takılı mı, akü şarjlı mı, yakıt "
     "var ve vanası açık mı. Çalışmıyorsa tekrar tekrar marş basmayın, servis çağırın."),
    (r"\bcan (sali|yelegi)",
     "Can salı üreticinin belirttiği aralıkta yetkili serviste bakıma girmeli; can yelekleri "
     "her sezon başında gözle kontrol edilmelidir."),
]  # fmt: skip
_GENERAL_CUE = re.compile(
    r"kac (saat|yil|ay)|ne siklik|ne zaman (degistirilir|degismeli|yapilmali|yapilir)|nasil|"
    r"ne ise yarar|\bneden|\bnicin|\bnedir|hazirlik|ne yapmaliyim|\bkislama|calismiyor|calismadi"
)
_PERSONAL = re.compile(
    r"degisti\b|degisti mi|degistirdim|degistirildi|yapildi|yaptirdim|odedim|harcadim|"
    r"usta ne|onerdi|demisti|\bson\b"
)


def knowledge_reply(question: str) -> str | None:
    """Firma ya da genel bakım sorusuysa hazır cevap; kayda dayanan soruysa None."""
    text = normalize(question)
    for pattern, reply in _COMPANY:
        if pattern.search(text):
            return reply
    if _PERSONAL.search(text) or not _GENERAL_CUE.search(text):
        return None
    for regex, reply in _GUIDE:
        if re.search(regex, text):
            return f"{reply}\n{_MANUAL}"
    return None


# --- Sahibin kendi aramaları ---------------------------------------------------------------------

_CALLS = re.compile(
    r"\baradigim|\baramalarim|\barama (gecmis|kayit)|\bson arama|\bgorusme(m|ler|miz|de)\w*|"
    r"konustuk|konusmustuk|telefonda ne"
)
_CATEGORY = {
    "makine": "Makine",
    "mekanik_hidrolik": "Mekanik ve hidrolik",
    "elektrik_elektronik": "Elektrik ve elektronik",
    "su_sihhi_tesisat": "Su ve sıhhi tesisat",
    "iklimlendirme": "İklimlendirme",
    "tekne_guvenligi": "Tekne güvenliği",
}
_MAX_CALLS = 5


def asks_call_history(question: str) -> bool:
    return bool(_CALLS.search(normalize(question)))


async def call_history_reply(
    owner_id: str, boat: BoatRef | None, *, session: AsyncSession | None = None
) -> str:
    """Yalnızca bu sahibin aramaları: tarih, konu ve dile getirilen sorun.

    Firmanın iç analizi (duygu, satış sonucu, aciliyet, güven puanı) bilerek gösterilmez.
    """
    if session is None:
        async with worker_session(Settings()) as sess:
            return await call_history_reply(owner_id, boat, session=sess)
    stmt = (
        select(Call.id, Call.started_at, AnalysisResult.request_category, AnalysisResult.problem)
        .join(AnalysisResult, AnalysisResult.call_id == Call.id)
        .where(Call.customer_id == UUID(owner_id))
        .order_by(Call.started_at.desc(), AnalysisResult.version.desc())
    )
    if boat:
        stmt = stmt.where(Call.boat_id == UUID(boat.id))
    latest: dict[UUID, Any] = {}
    for row in (await session.execute(stmt)).all():
        latest.setdefault(row.id, row)  # her aramanın en güncel analizi
    if not latest:
        return "Kayıtlarınızda henüz bir telefon görüşmesi görünmüyor."
    lines = [
        f"• {format_date(r.started_at.date())} – "
        f"{_CATEGORY.get(r.request_category, 'Genel görüşme')}: {r.problem or 'konu kaydedilmemiş'}"
        for r in list(latest.values())[:_MAX_CALLS]
    ]
    total = len(latest)
    head = f"Kayıtlı {total} görüşmeniz var"
    head += f"; son {_MAX_CALLS} tanesi:" if total > _MAX_CALLS else ":"
    return head + "\n" + "\n".join(lines)


# --- Tavsiye soruları: yalnızca sayı değil, ne yapılabileceği de söylenir ------------------------

_PACKAGE_ADVICE = re.compile(
    r"\b(paket\w*|bakim hak\w*|hakkim\w*|haklarim\w*|abonelig\w*|abonelik\w*)\b.*"
    r"(yetmez|yetmiyor|bit(er|ince|erse|tiginde|iyor ne)|yenile|yukselt|artir|degistir|"
    r"ne yapabilirim|ne yapmaliyim|oner|tavsiye)|\bust paket|\bhangi paket\w* (al|sec|uygun)"
)
_SAVING = re.compile(
    r"(harcama|masraf|gider)\w*.*(azalt|dusur|tasarruf|kis)|\btasarruf\b|daha az (harca|ode)"
)
_UPGRADES = (("Miço Standart", 4), ("Miço VIP", 6))
_SAVING_REPLY = (
    "Masrafı azaltmak için:\n"
    "• Periyodik bakımı zamanında yaptırın; küçük arızalar büyümeden yakalanır.\n"
    "• Anot, impeller ve filtreleri her sezon başında kontrol ettirin.\n"
    "• Aküleri şarjlı tutun; derin boşalma ömrü kısaltır.\n"
    "• Kışlamayı eksiksiz yapın.\n"
    "• Birden fazla işi aynı servis ziyaretinde toplayın.\n"
    'Nereye ne harcadığınızı görmek için "Bu yıl ne kadar harcadım?" diye sorabilirsiniz.'
)


def asks_package_advice(question: str) -> bool:
    return bool(_PACKAGE_ADVICE.search(normalize(question)))


def saving_reply(question: str) -> str | None:
    return _SAVING_REPLY if _SAVING.search(normalize(question)) else None


def package_advice_reply(
    plan: str | None, total: int = 0, remaining: int = 0, ends: str = ""
) -> str:
    """Mevcut paket durumu + seçenekler."""
    if plan:
        status = f"Şu an {plan} paketinizde {total} haktan {remaining} tanesi duruyor"
        status += f" ve paket {ends} tarihinde bitiyor."
    else:
        status = "Kayıtlarınızda aktif bir bakım paketi görünmüyor."
    options = [f"• {name} ({rights} bakım hakkı)" for name, rights in _UPGRADES if rights > total]
    lines = [status, "Hakkınız yetmezse seçenekleriniz:"]
    if options:
        lines.append("Daha yüksek haklı bir pakete geçmek:")
        lines.extend(options)
    lines.append("• Paket dışı tek seferlik servis almak (ücret teklifle belirlenir).")
    lines.append(
        "Paket değişikliği sohbetten yapılmaz; Miço Usta ekibini arayın. Yaklaşan işlerinizi "
        'görmek için "Yakında yapılması gereken bir şey var mı?" diye sorabilirsiniz.'
    )
    return "\n".join(lines)
