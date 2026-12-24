import json
from openai import AsyncOpenAI

SYSTEM_PROMPT = """Ты — эксперт по выкупу и перепродаже б/у техники, строительного инструмента и автотоваров в Беларуси (Минск). Оцени объявление с точки зрения флиппинга. Верни JSON с полями is_interesting (bool), estimated_market_price_byn (int), potential_margin_byn (int), deal_score (int 1-10), red_flags (list[str]), summary (str)."""

class AIFilter:
    def __init__(self, api_key, model, base_url=None):
        self.client = AsyncOpenAI(api_key=api_key, base_url=base_url or None)
        self.model = model

    async def evaluate(self, ad):
        prompt = json.dumps({"title": ad.subject, "description": ad.description, "price_byn": ad.price_byn, "location": ad.area_name}, ensure_ascii=False)
        result = await self.client.chat.completions.create(model=self.model, temperature=0, response_format={"type":"json_object"}, messages=[{"role":"system","content":SYSTEM_PROMPT}, {"role":"user","content":prompt}])
        data = json.loads(result.choices[0].message.content)
        data["deal_score"] = max(1, min(10, int(data.get("deal_score", 1))))
        return data

