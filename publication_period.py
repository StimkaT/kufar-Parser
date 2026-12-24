"""Publication times from the filter form are Minsk wall-clock minutes."""
from datetime import datetime, timedelta, timezone

MINSK = timezone(timedelta(hours=3))


def minute(value):
    try:
        local = datetime.strptime(value, "%Y-%m-%dT%H:%M")
        return local.replace(tzinfo=MINSK).astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("Укажите дату и время по Минску") from None


def bounds(period, launch):
    mode = period.get("mode", "relative")
    if mode == "launch":
        start = launch
    elif mode == "relative":
        minutes = period.get("minutes", 120)
        if type(minutes) is not int or minutes < 1:
            raise ValueError("Укажите целое число минут больше нуля")
        try:
            start = launch - timedelta(minutes=minutes)
        except OverflowError:
            raise ValueError("Слишком большой период") from None
    elif mode == "date":
        start = minute(period.get("start"))
        if start > launch:
            raise ValueError("Начало периода ещё не наступило")
    else:
        raise ValueError("Неизвестный режим поиска")
    end = None
    if period.get("end") is not None:
        end = minute(period["end"]).replace(second=59, microsecond=999999)
        if end < start:
            raise ValueError("Конец периода раньше начала")
    return start, end
