"""Mowing filters. Vocabulary is copied into each editable profile on import."""
import re

FOLDER = "Техника для покоса и благоустройство"
WORK = "mow_work"
SERVICE = "mow_service"
SPECS = (WORK, SERVICE)
URGENCY = "срочно,переезд,продали дачу,продали участок,освобождаю гараж,не нужен,торг".split(",")
TRIGGERS = ("не заводится,долго стоял,долго лежала,после зимы,требует настройки,"
            "почистить карбюратор,регулировка карбюратора,глохнет,не держит обороты,"
            "заливает свечу,шнур стартера,сломан стартер,требует внимания,"
            "требует обслуживания,под восстановление").split(",")
COMMON = ("рассрочка,в наличии много,доставка по рб,безнал,прокат,аренда,ремонт триммеров,"
          "услуги покоса,электрический,электротриммер,аккумуляторный,wortex,eco,deko,"
          "huter,зубр,лидер,katana,edon,redbo").split(",")
FATAL = ("заклинил,задир,задиры,нет компрессии,пробит картер,оборван шатун,разобран,"
         "в мешке,в коробке разобранный,без двигателя,без мотора,без редуктора,без штанги,"
         "только двигатель,только редуктор,на запчасти").split(",")


def presets():
    from app import FilterRequest
    rows = [
        (WORK, "Покос — Рабочие (выкуп ниже рынка)", 150, 700,
         "stihl fs,штиль fs,husqvarna 128,husqvarna 143,husqvarna 236,husqvarna 323,"
         "husqvarna 525,husqvarna 545,хускварна,echo srm,oleo-mac sparta,oleo mac,"
         "efco stark,кусторез бензиновый,газонокосилка бензиновая,самоходная газонокосилка,"
         "viking,stihl rm,husqvarna lc,makita plm,al-ko,stiga,patriot,champion",
         "не заводится,требует ремонта,под восстановление,сломан,глохнет,плавают обороты,"
         "без искры,сетевой,18v,20v,garvill,штанга,редуктор,карбюратор,стартер,"
         "поршневая,катушка,шпуля,леска,нож для триммера,сбруя,ремень,насадка"),
        (SERVICE, "Покос — Под ТО и мелкий ремонт (карб/стартер)", 40, 220,
         "stihl,штиль,husqvarna,хускварна,echo,oleo-mac,oleo mac,efco,viking,"
         "stiga,al-ko,makita,briggs,honda", "")
    ]
    for spec, name, low, high, words, extra in rows:
        yield FOLDER, FilterRequest(
            profile=spec, name=name, resale=True, spec=spec, only_private=True,
            region="minsk_plus", interval_seconds=180, period={"mode":"relative","minutes":120},
            categories={"Сад и огород":["Садовая техника"],
                        "Ремонт и стройка":["Строительный инструмент"]},
            min_price_byn=low, max_price_byn=high, text_words=words.split(","),
            exclude_words=COMMON + FATAL + (extra.split(",") if extra else [])
        ).model_dump()


def clean(text):
    return re.sub(r"[-‐‑–—\s]+", " ", text.lower().replace("ё", "е")).strip()


def has(text, phrase):
    word = clean(phrase)
    if not word:
        return False
    if word in ("электрический", "сетевой", "аккумуляторный"):
        word = word[:-2]
    if word in ("18v", "20v"):
        return bool(re.search(r"\b" + word[:2] + r"\s*[vв]\b", text))
    if word in ("stihl fs", "штиль fs", "echo srm", "stihl rm", "husqvarna lc", "makita plm"):
        return bool(re.search(r"\b" + word + r"(?=\d|\b)", text))
    if word.startswith("husqvarna "):
        return bool(re.search(r"\bhusqvarna\s*" + word.split()[1] + r"(?!\d)", text))
    return bool(re.search(r"\b" + re.escape(word) + (r"\b" if word.isascii() or word == "торг" else ""), text))


def markers(spec, text):
    text = clean(text)
    return [w for w in (TRIGGERS if spec == SERVICE else []) + URGENCY if has(text, w)]


def matches(q, ad, text):
    text = clean(text)
    title = clean(ad.subject)
    if any(has(text, w) for w in q["exclude_words"]):
        return False
    if not any(has(text, w) for w in q["text_words"]):
        return False
    limits=q.get("limits") or {}
    if not limits.get("enabled",True):
        return True
    if limits.get("skip_parts",True) and re.search(r"\b(?:запчасти|карбюратор|стартер|редуктор|катушка|штанга|двигатель|мотор|нож|ремень|шпуля|леска|свеча|поршневая|запчасть)\b.{0,12}\b(?:для|на|от)\b", title):
        return False
    if limits.get("skip_parts",True) and re.match(r"^(?:продам |продается )?(?:шнур стартера|свеча|ремень|леска|насадка|штанга|карбюратор|стартер|редуктор|катушка|нож|шпуля|двигатель|мотор|запчасти|ремкомплект)\b", title):
        return False
    kind = text + " " + clean(getattr(ad, "equipment", ""))
    mower = re.search(r"\bгазонокосил", kind)
    handheld = re.search(r"\b(?:триммер|бензокос|мотокос|кусторез)", kind)
    # A specific mowing series can identify the tool in the construction category.
    if q["spec"] == WORK and re.search(r"\b(?:(?:stihl|штиль) (?:fs|rm)|echo srm|husqvarna lc|makita plm|efco stark|oleo mac sparta)(?=\d|\b|\s)", text):
        handheld = True
    if not (mower or handheld):
        return False
    if q["spec"] == WORK:
        return not limits.get("require_engine",True) or not has(text, "champion") or any(has(text, w) for w in ("бриггс","briggs","honda","хонда"))
    driven = mower and re.search(r"\bсамоходн", text) and not re.search(r"\bне\s*самоходн", text)
    threshold = limits.get("maximum",130)
    limit = limits.get("driven",220) if driven and not handheld else threshold
    low = limits.get("minimum",40)
    words = limits.get("triggers",TRIGGERS)
    return ((low is None or ad.price_byn>=low) and (limit is None or ad.price_byn<=limit)
            and (not words or threshold is None or ad.price_byn<threshold or any(has(text,w) for w in words)))
