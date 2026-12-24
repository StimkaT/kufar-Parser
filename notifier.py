import html
import httpx

class TelegramNotifier:
    def __init__(self, token, chat_id): self.url, self.chat_id = f"https://api.telegram.org/bot{token}", chat_id
    async def send(self, ad, verdict):
        risks = ", ".join(verdict.get("red_flags", [])) or "не выявлены"
        caption = f"🔥 <b>[Оценка: {verdict.get('deal_score', 0)}/10] {html.escape(ad.subject)}</b>\n\n💰 <b>Цена:</b> {ad.price_byn:.2f} BYN (Рынок: ~{verdict.get('estimated_market_price_byn', 0)} BYN)\n📈 <b>Потенц. маржа:</b> ~{verdict.get('potential_margin_byn', 0)} BYN\n📍 <b>Локация:</b> {html.escape(ad.area_name)}\n🕒 <b>Опубликовано:</b> {html.escape(ad.list_time)}\n\n🤖 <b>Вердикт ИИ:</b> {html.escape(verdict.get('summary', ''))}\n⚠️ <b>Риски:</b> {html.escape(risks)}"
        if verdict.get("instrument"):
            card = verdict
            usd = f" · {card['usd']:.2f} USD" if card.get("usd") is not None else ""
            urgent = "🔥 " + ", ".join(card["markers"]) if card["markers"] else ""
            folder = card.get("notification_folder", card["folder"])
            if card.get("notification_folder") and urgent:
                urgent = "Найдено: " + ", ".join(card["markers"])
            caption = (f"<b>{html.escape(folder)} → {html.escape(card['instrument'])}</b>\n"
                       f"<a href=\"https://www.kufar.by/item/{ad.ad_id}\">{html.escape(card['subject'])}</a>\n"
                       f"{ad.price_byn:.2f} BYN{usd}\n{html.escape(card['area_name'])}\n"
                       f"{card['published']}\n{urgent}")
        async with httpx.AsyncClient(timeout=20) as client:
            method = "sendPhoto" if ad.image_url else "sendMessage"
            payload = {"chat_id": self.chat_id, "caption" if ad.image_url else "text": caption, "parse_mode":"HTML", "reply_markup":{"inline_keyboard":[[{"text":"Открыть на Куфаре", "url":ad.ad_link}]]}}
            if ad.image_url: payload["photo"] = ad.image_url
            response = await client.post(f"{self.url}/{method}", json=payload); response.raise_for_status()

