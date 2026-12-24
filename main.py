import market
import favorites
import resale

import resale_zone as zone
import asyncio, logging
import time
import traffic
from datetime import datetime, timezone, timedelta
from config import Settings, load_config
from database import Database
from kufar_client import KufarClient
from ai_filter import AIFilter
from notifier import TelegramNotifier

import locations
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=[logging.FileHandler(locations.log(), delay=True, encoding="utf-8"), logging.StreamHandler()])

def parse_timestamp(value):
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        stamp = float(value)
        if stamp > 100_000_000_000:
            stamp /= 1000
        try:
            return datetime.fromtimestamp(stamp, timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    text = str(value).strip()
    if text.isdigit():
        return parse_timestamp(int(text))
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)

from publication_period import bounds


async def recent_ads(client, query, size, boundary, stats, stop_event=None):
    from category_filter import search_scopes
    seen = set()
    async for scope in search_scopes(getattr(client, "client", None), query):
        if stop_event is not None and stop_event.is_set():
            return
        if (query.get("profile") or "").startswith("mkt_"):
            import sweep_pages
            sweep_pages.register(query["profile"], scope, stop_event)
        async for ad in scope_ads(client, scope, size, boundary, stats, stop_event, seen):
            yield ad


async def scope_ads(client, query, size, boundary, stats, stop_event, seen):
    total = None
    received = 0
    async for page in client.pages(query, size):
        stats["pages"] += 1
        stats["rows"] += len(page)
        received += len(page)
        if total is None:
            total = getattr(page, "total", None)
        # Only a fully dated, old page ends a descending scan.
        all_old = bool(page)
        for ad in page:
            if stop_event is not None and stop_event.is_set():
                return
            published = parse_timestamp(ad.list_time)
            if published is None or published >= boundary:
                all_old = False
                if ad.ad_id and ad.ad_id not in seen:
                    seen.add(ad.ad_id)
                    yield ad
        if all_old:
            break


    else:
        if total is not None and received < total:
            stats["truncated"] = True


async def scan_ads(client, query, size, boundary, stats, stop_event, feed, watch):
    seen = set()
    async for ad in recent_ads(client, query, size, boundary, stats, stop_event):
        seen.add(ad.ad_id)
        yield ad
    if (query.get("profile") or "").startswith("mkt_") or not query.get("resale") or not feed:
        return
    # Rotate through older matches without paging through the whole city again.
    older = [c["ad_id"] for c in reversed(feed) if c["ad_id"] not in seen]
    if not older:
        return
    start = watch["cursor"] % len(older)
    for uid in (older[start:] + older[:start])[:5]:
        if stop_event and stop_event.is_set():
            break
        watch["cursor"] += 1
        try:
            item = await resale.item_data(client.client, uid)
            ad = client._map(item)
        except Exception:
            stats["unavailable"] = stats.get("unavailable", 0) + 1
            continue
        yield ad


async def run(stop_event=None, status=None, profile=None, on_new_ads=None, on_batch=None, on_lots=None, on_schedule=None,
              feed_store=None):
    settings, config = Settings(), load_config()
    db = Database(str(locations.history(settings.database_path))); await db.connect()
    kufar = KufarClient(config.get("request_timeout_seconds", 20), settings.proxy_url)
    started = datetime.now(timezone.utc)
    collected = set()
    active_feed = None
    watch = {"cursor": 0}
    previous_scan = None
    completed = set()
    deadline = None
    ai = AIFilter(settings.openai_api_key, settings.openai_model, settings.openai_base_url) if settings.openai_api_key else None
    notifier = TelegramNotifier(settings.telegram_token, settings.telegram_chat_id) if settings.telegram_token and settings.telegram_chat_id else None
    warned_unknown_time = set()
    token = traffic.filter_state.set(status)
    try:
        while stop_event is None or not stop_event.is_set():
            iteration_started = asyncio.get_running_loop().time()
            if status is not None: status.update(running=True, next_check=None, last_check=datetime.now().astimezone().isoformat(timespec='seconds'))
            for query in config.get("queries", []):
                if profile and query.get("profile") != profile: continue
                if id(query) in completed:
                    continue
                zone.normalize(query)
                custom = query.get("resale", False)
                analytical = (query.get("profile") or "").startswith("mkt_")
                if (custom or analytical) and not profile:
                    continue  # These searches are started explicitly from the UI.
                alerts = set()
                incomplete = 0
                stats = {"pages": 0, "rows": 0, "started": time.time()}
                stats["interval"] = int(query.get("interval_seconds", config.get("interval_seconds", 180)))
                session = None
                if status is not None:
                    status["progress"] = stats
                matched = {}
                deadline = None
                scan_start = datetime.now(timezone.utc)
                try:
                    feed = status["ads"] if status is not None else None
                    if custom:
                        parent = "Аналитика" if analytical else resale.folder_name(profile)
                        prices = {c["ad_id"]: c["price_byn"] for c in (feed or [])}
                    if feed_store and not analytical and profile != "test":
                        session = feed_store.session_key(status, query)
                        if feed is not active_feed:
                            saved = await feed_store.previous(profile, session)
                            previous_scan = parse_timestamp(saved) if saved else None
                    if feed is not active_feed:
                        active_feed = feed
                        collected = {card["ad_id"] for card in feed}
                    reset = parse_timestamp((status or {}).get("reset_at"))
                    launch = parse_timestamp((status or {}).get("started_at")) or started
                    if analytical:
                        # Clearing replaces the feed, even for an already running worker.
                        policy = tuple(zone.settings().values()) if zone.applies(profile) else ()
                        if watch.get("market_feed") is not feed or "market_ids" not in watch or policy!=watch.get("policy",()):
                            watch["policy"]=policy
                            launch, previous_scan, watch["market_ids"] = await market.retention.resume(profile,query,launch)
                            watch["market_feed"] = feed
                            watch["market_launch"] = launch
                        launch = watch["market_launch"]
                        reset = None
                    cutoff, deadline = bounds(query.get("period", {}), launch)
                    if reset:
                        cutoff = max(cutoff, reset)
                    size = config.get("page_size", 30)
                    # Keep scan_start for the next polling overlap.
                    # The live upper bound advances while pages are loaded.
                    boundary = max(cutoff, previous_scan - timedelta(seconds=60)) if profile and previous_scan else cutoff
                    async for ad in scan_ads(kufar, query, size, boundary, stats, stop_event, feed, watch):
                        if status is not None and feed is not status["ads"]:
                            break
                        if str(ad.ad_id) in favorites.blocked or ad.ad_id == "1101097247":
                            continue
                        published_at = parse_timestamp(ad.list_time)
                        if analytical and str(ad.ad_id) in watch["market_ids"]:
                            if zone.applies(profile) and getattr(ad,'trade_facts',None):
                                await market.refresh_trade(ad)
                            continue
                        if ad.ad_id in collected and (not custom or prices.get(ad.ad_id) == ad.price_byn):
                            continue
                        now = datetime.now(timezone.utc)
                        upper = min(now, deadline) if deadline else now
                        if published_at is None or not cutoff <= published_at <= upper or published_at == reset:
                            if published_at is None and ad.ad_id not in warned_unknown_time:
                                logging.warning("Пропущено объявление %s: не удалось определить дату публикации %r", ad.ad_id, ad.list_time)
                                warned_unknown_time.add(ad.ad_id)
                            continue
                        if query.get("only_free") and not ad.is_free:
                            continue
                        if custom:
                            if not resale.candidate(query, ad):
                                continue
                            try:
                                body = await resale.description(kufar.client, ad)
                            except Exception:
                                incomplete += 1
                                continue
                            listing_text = resale.normalize(ad.subject + " " + body)
                            if not resale.allowed(query, listing_text, ad):
                                continue
                        else:
                            body = ad.description
                            listing_text = f"{ad.subject} {body}".casefold()
                        category_words = [word.casefold() for word in query.get("category_words", []) if word.strip()]
                        if category_words and not all(word in listing_text for word in category_words): continue
                        search_phrases = [phrase.casefold() for phrase in query.get("text_words", []) if phrase.strip()]
                        if not custom and search_phrases and not any(phrase in listing_text for phrase in search_phrases): continue
                        excluded_phrases = [phrase.casefold() for phrase in query.get("exclude_words", []) if phrase.strip()]
                        if not custom and excluded_phrases and any(phrase in listing_text for phrase in excluded_phrases): continue
                        trade = zone.applies(profile)
                        if trade and not zone.accepts(query,ad,listing_text):
                            continue
                        if not trade:
                            if query.get("only_non_private", False) and not ad.is_company: continue
                            if query.get("only_private", True) and (ad.is_company or
                                    (analytical and not ad.private_confirmed)):
                                continue
                        card = {"ad_id": ad.ad_id, "subject": await kufar.card_title(ad), "description": body, "is_free": ad.is_free, "price_byn": ad.price_byn, "list_time": ad.list_time, "area_name": ad.area_name, "ad_link": ad.ad_link, "image_url": ad.image_url}
                        if getattr(ad,"seller_count",None):
                            card["seller_count"]=ad.seller_count
                        if getattr(ad,"gallery_urls",()):
                            card["gallery_urls"]=ad.gallery_urls
                        if analytical or trade:
                            card["facts"] = dict(is_company=ad.is_company, private_confirmed=ad.private_confirmed,
                                seller_ref=getattr(ad,"seller_ref",""),
                                region_code=ad.region_code, area_code=ad.area_code, equipment=ad.equipment,
                                snippet=ad.snippet and not custom, title=ad.subject,
                                category=getattr(ad,"category_code",""),params=getattr(ad,"attributes",None) or {})
                            if trade:
                                card["facts"].update(getattr(ad,"trade_facts",None) or {})
                        if status is not None and feed is not status["ads"]:
                            break
                        if custom:
                            await resale.enrich(card, query, published_at, parent)
                            if feed is not None and feed is not status["ads"]:
                                break
                            if analytical:
                                if not await market.capture(profile, card, published_at):
                                    continue
                                if trade and not zone.matches_purchase(query,card):
                                    continue
                                matched[ad.ad_id] = card
                                continue
                            notify = await db.claim_alert(profile, ad.ad_id, ad.price_byn)
                            matched[ad.ad_id] = card
                            if notify and str(ad.ad_id) not in favorites.blocked:
                                alerts.add(ad.ad_id)
                                if notifier:
                                    try:
                                        await notifier.send(ad, card)
                                    except Exception:
                                        stats["delivery_failed"] = True
                            continue
                        if analytical:
                            if not await market.capture(profile, card, published_at):
                                continue
                            if not trade or zone.matches_purchase(query,card):
                                matched[ad.ad_id] = card
                            continue
                        matched[ad.ad_id] = card
                        already_seen = await db.has_seen(ad.ad_id)
                        if already_seen: continue
                        verdict = await ai.evaluate(ad) if ai else None
                        await db.mark_seen(ad.ad_id, "interesting" if verdict and verdict.get("is_interesting") else "new")
                        if str(ad.ad_id) not in favorites.blocked and verdict and notifier and verdict.get("is_interesting") and verdict.get("deal_score", 0) >= 6:
                            await notifier.send(ad, verdict)
                    if status is not None and feed is status["ads"]:
                        errors = []
                        if stats.get("truncated"):
                            errors.append("Неполная выдача Kufar. Доступные страницы закончились до начала периода")
                        if incomplete:
                            errors.append(f"Нет описания у объявлений: {incomplete}")
                        elif not stats.get("truncated") and not (stop_event and stop_event.is_set()):
                            previous_scan = scan_start
                            if analytical:
                                await market.retention.checkpoint(profile,query,launch,scan_start)
                        if stats.get("unavailable"):
                            errors.append(f"Не удалось обновить цены: {stats['unavailable']}")
                        if stats.get("delivery_failed"):
                            errors.append("Ошибка отправки уведомления")
                        status["error"] = " · ".join(errors)
                except Exception as error:
                    logging.exception("Ошибка обработки запроса %s", query.get("name"))
                    if status is not None:
                        status["error"] = "Поиск неполный. " + (str(error) if isinstance(error, ValueError) else "Ошибка загрузки объявлений")
                finally:
                    # Preserve completed cards even if a later request failed.
                    if favorites.blocked:
                        matched = {uid:c for uid,c in matched.items() if favorites.visible(c)}
                    if status is not None and feed is status["ads"] and matched:
                        if custom and collected.intersection(matched):
                            feed[:] = [c for c in feed if c["ad_id"] not in matched]
                            status["price_version"] = status.get("price_version", 0) + 1
                        feed.extend(matched.values())
                        feed.sort(key=lambda item: parse_timestamp(item["list_time"]), reverse=True)
                        if analytical:
                            alerts = matched.keys() - collected
                        collected.update(matched)
                        status["found"] = len(feed)
                        if on_batch and not analytical:
                            await on_batch(profile, matched.values())
                        alert_ids = [uid for uid in (alerts if custom or analytical else matched) if str(uid) not in favorites.blocked]
                        if (on_lots or on_new_ads) and profile != "test" and alert_ids:
                            label = query.get("name") or profile
                            name = f"{parent} → {label}" if custom else label
                            if on_lots:
                                on_lots(profile, name, len(alert_ids), alert_ids)
                            else:
                                on_new_ads(profile, name, len(alert_ids))
                    # Persist only after the cards have committed, even for an empty scan.
                    if session and previous_scan == scan_start and feed is status["ads"]:
                        await feed_store.checkpoint(profile, session, scan_start)
                    logging.info("Фильтр %s | страниц %d | объявлений получено %d | новых совпадений %d",
                                 query.get("profile"), stats["pages"], stats["rows"], len(matched))
                if deadline and scan_start >= deadline:
                    if profile:
                        return
                    completed.add(id(query))
            if profile:
                active_query = next((item for item in config.get("queries", []) if item.get("profile") == profile), {})
                poll_interval = active_query.get("interval_seconds", config.get("interval_seconds", 180))
            else:
                poll_interval = min((item.get("interval_seconds", config.get("interval_seconds", 180)) for item in config.get("queries", [])), default=config.get("interval_seconds", 180))
            timeout = max(0, int(poll_interval) - (asyncio.get_running_loop().time() - iteration_started))
            if profile and deadline:
                timeout = min(timeout, (deadline - datetime.now(timezone.utc)).total_seconds())
            if timeout <= 0:
                continue
            if status is not None:
                if status.get("progress"):
                    status["progress"]["elapsed"] = max(0, time.time() - status["progress"]["started"])
                status["next_check"] = time.time() + timeout
                if on_schedule:
                    on_schedule()
            if stop_event is None:
                await asyncio.sleep(timeout)
            else:
                try: await asyncio.wait_for(stop_event.wait(), timeout=timeout)
                except asyncio.TimeoutError: pass
    finally:
        import sweep_pages
        sweep_pages.unregister()
        traffic.filter_state.reset(token)
        if status is not None:
            if status.get("progress") and "elapsed" not in status["progress"]:
                status["progress"]["elapsed"] = max(0, time.time() - status["progress"]["started"])
            status.update(running=False, next_check=None)
        await kufar.close(); await db.close()

if __name__ == "__main__": asyncio.run(run())

