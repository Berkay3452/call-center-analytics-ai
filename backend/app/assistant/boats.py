"""Soruda adı geçen tekneyi çözümler (Ahmet Yılmaz'ın "Poyraz" ve "Yelkovan" tekneleri gibi).

Sahibin birden fazla teknesi olabilir. Soruda bir teknenin adı geçiyorsa araçlar ve arama o
tekneye daraltılır; geçmiyorsa tüm tekneler kapsanır. Soruda başkasının teknesinin adı geçerse
kayıt aranmaz: "bu tekne hesabınızda görünmüyor" denir (cevap başka sahibin verisini içermez).
"""

from dataclasses import dataclass

from app.agents.grounding import normalize
from app.assistant.tools import BoatRef

_MAX_SUFFIX = 4  # "yelkovan" + "in"/"dan"/"lari": Türkçe ek en fazla bu kadar harf
_MIN_TYPO_LEN = 6  # kısa adlarda tek harf farkı başka bir sözcük olabilir
_MIN_FOREIGN_LEN = 4  # çok kısa adlar ("su") sıradan sözcüklerle karışmasın


@dataclass(frozen=True)
class BoatMatch:
    """`boat`: sorulan tekne (tek eşleşme); `foreign`: başkasının teknesi soruldu."""

    boat: BoatRef | None = None
    foreign: bool = False


def mentions_name(question_norm: str, name_norm: str) -> bool:
    """Normalize soruda tekne adı geçiyor mu? Son sözcükte iyelik/hal eki tolere edilir."""
    words = name_norm.split()
    tokens = question_norm.split()
    n = len(words)
    if n == 0 or len(tokens) < n:
        return False
    for i in range(len(tokens) - n + 1):
        window = tokens[i : i + n]
        head_ok = all(window[k] == words[k] for k in range(n - 1))
        last, word = window[-1], words[-1]
        if head_ok and (
            last == word or (last.startswith(word) and len(last) - len(word) <= _MAX_SUFFIX)
        ):
            return True
    return False


def _one_edit(a: str, b: str) -> bool:
    """İki sözcük en fazla bir harf farkıyla (yanlış, eksik, fazla) aynı mı?"""
    if abs(len(a) - len(b)) > 1:
        return False
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    return a[i + 1 :] == b[i + 1 :] or a[i:] == b[i + 1 :] or a[i + 1 :] == b[i:]


def mentions_own_name(question_norm: str, name_norm: str) -> bool:
    """Sahibin KENDİ teknesi için: yazım hatasını da tolere eder ("yakomozun" → "yakamoz").

    Başkasının tekne adlarında kullanılmaz; orada benzerlik yanlış ret üretirdi.
    """
    if mentions_name(question_norm, name_norm):
        return True
    size = len(name_norm)
    if size < _MIN_TYPO_LEN or " " in name_norm:
        return False
    return any(
        _one_edit(token[:n], name_norm) and len(token) - n <= _MAX_SUFFIX
        for token in question_norm.split()
        for n in (size - 1, size, size + 1)
        if len(token) >= n
    )


def resolve_boat(question: str, own: list[BoatRef], other_names: set[str]) -> BoatMatch:
    """Önce sahibin kendi tekneleri, yoksa başkasının tekne adları aranır."""
    text = normalize(question)
    matched = [b for b in own if mentions_name(text, normalize(b.name))]
    if not matched and not any(mentions_name(text, n) for n in other_names):
        matched = [b for b in own if mentions_own_name(text, normalize(b.name))]
    if len(matched) == 1:
        return BoatMatch(boat=matched[0])
    if matched:  # birden fazla tekne adı geçti: daraltma, hepsini kapsa
        return BoatMatch()
    own_names = {normalize(b.name) for b in own}
    for name in other_names:
        if len(name) >= _MIN_FOREIGN_LEN and name not in own_names and mentions_name(text, name):
            return BoatMatch(foreign=True)
    return BoatMatch()


# "Peki ya Yakamoz'unki?" gibi yalnızca tekne değiştiren takip sorusunun dolgu sözcükleri.
_SWITCH_FILLERS = frozenset(
    {
        "peki", "ya", "ki", "unki", "inki", "nunki", "ninki", "nin", "nun", "in", "un", "icin",
        "de", "da", "ne", "acaba", "ile", "olan", "durum", "durumu", "tekne", "teknesi",
        "teknem", "teknemde", "teknede", "teknesinde", "teknesininki", "teknemin",
    }
)  # fmt: skip


def boat_switch_question(
    question: str, previous_questions: list[str], own: list[BoatRef]
) -> str | None:
    """Takip sorusu yalnızca başka bir tekneyi söylüyorsa önceki soru o tekne için sorulur.

    Konu (akü, gider, ...) böylece kaybolmaz; LLM'e bırakılmaz. Aksi halde None.
    """
    names = {normalize(b.name): b for b in own}

    def boat_of(token: str) -> BoatRef | None:
        return next((b for n, b in names.items() if mentions_own_name(token, n)), None)

    def is_switch(text: str) -> BoatRef | None:
        tokens = normalize(text).split()
        found = [b for t in tokens if (b := boat_of(t))]
        rest = [t for t in tokens if not boat_of(t) and t not in _SWITCH_FILLERS]
        return found[0] if len(found) == 1 and not rest else None

    if (boat := is_switch(question)) is None:
        return None
    for previous in reversed(previous_questions):
        if is_switch(previous) is None:
            topic = " ".join(w for w in previous.split() if not boat_of(normalize(w)))
            return f"{boat.name} teknesi için: {topic}"
    return None


# Bu kökler varsa soru teknenin künyesini değil bakımını/işini soruyordur; arama akışına bırakılır.
_NOT_PROFILE = (
    "bakim", "servis", "usta", "degis", "yapil", "yapmal", "ariza", "sorun", "oner", "kullan",
    "gore", "nasil", "neden", "gider", "masraf", "harca", "odeme", "paket", "motor", "aku",
    "filtre", "fatura",
)  # fmt: skip


def boat_info_reply(question: str, own: list[BoatRef], boat: BoatRef | None) -> str | None:
    """ "Teknemin modeli ne?", "Teknelerim hangileri?" gibi künye sorularını kayıttan cevaplar.

    Bilgiler Teknelerim sayfasındaki alanlardır (ad, model, yıl, marina). Künye sorusu değilse None.
    """
    tokens = normalize(question).split()

    def has(*prefixes: str) -> bool:
        return any(t.startswith(p) for t in tokens for p in prefixes)

    if not (boat or has("tekne")) or has(*_NOT_PROFILE):
        return None
    wanted = []
    if has("model", "marka"):
        wanted.append("model")
    if has("marina", "liman", "nerede", "nerde", "bagli"):
        wanted.append("marina")
    if has("yili", "yasi", "uretim") or "kac yil" in " ".join(tokens):
        wanted.append("year")
    general = has("teknelerim", "bilgi", "ozellik", "hangi", "listele", "kayitli") or (
        has("kac") and has("tekne")
    )
    if not wanted and not general:
        return None
    if not own:
        return "Hesabınızda kayıtlı tekne yok. Teknelerim sayfasından ekleyebilirsiniz."

    labels = {"model": "model", "year": "yıl", "marina": "marina"}

    def describe(b: BoatRef) -> str:
        parts = [
            f"{labels[f]}: {getattr(b, f) or 'kayıtlı değil'}"
            for f in (wanted or ["model", "year", "marina"])
        ]
        return f"{b.name} — " + ", ".join(parts)

    if boat:
        return describe(boat) + "."
    head = f"Kayıtlı {len(own)} tekneniz var:" if len(own) > 1 else "Kayıtlı tekneniz:"
    return "\n".join([head, *(f"• {describe(b)}" for b in own)])


def foreign_boat_reply(own: list[BoatRef]) -> str:
    """Başkasının teknesi sorulduğunda: sahibin kendi teknelerini hatırlatan nazik ret."""
    names = ", ".join(b.name for b in own)
    hint = f" Kayıtlı tekneleriniz: {names}." if names else ""
    return "Sorduğunuz tekne hesabınızda görünmüyor, bu yüzden bilgi veremem." + hint
