"""One-time, additive import. Run from the project directory."""
import asyncio
from config import load_config, save_config
from app import sidebar, save_sidebar, Folder, FilterRequest

STOP = "на запчасти,не включается,требует ремонта,сломан,разбит,под восстановление,не работает,дефект,в наличии много,рассрочка,доставка по рб,безнал,с ндс,опт,аренда,прокат,услуги".split(",")
SETS = {
    "Строительный инструмент": [
        ("Лазерные нивелиры (Bosch / Leica)",150,700,"лазерный уровень,нивелир,bosch gll,leica lino,ada cube","штатив,приемник,рейка,очки"),
        ("Строительные пылесосы",150,650,"строительный пылесос,karcher wd,bosch gas,makita vc,metabo asa","мешки,фильтр,шланг,насадка"),
        ("Штроборезы и плиткорезы",150,900,"штроборез,бороздодел,плиткорез,фиолент,wandeli,rubi,battipav","диск,ролик"),
        ("Сварочные полуавтоматы",250,950,"полуавтомат,сварочный,solaris,aurora,spark,hugong,mig","маска,проволока,редуктор,баллон,горелка"),
        ("Виброплиты",400,1300,"виброплита,трамбовка","")],
    "Садовая и силовая техника": [
        ("Мойки высокого давления (Karcher K5-K7)",250,900,"karcher k5,karcher k7,керхер к5,керхер к7,мойка высокого давления","k2,k3,k4,к2,к3,к4,пеногенератор,пистолет,шланг"),
        ("Генераторы (3–6 кВт)",350,1400,"генератор бензиновый,инверторный генератор,электростанция",""),
        ("Брендовые бензопилы и триммеры (Stihl / Husqvarna)",200,950,"stihl,штиль,husqvarna,хускварна","цепь,шина,карбюратор,стартер,катушка,леска,масло,реплика,копия"),
        ("Мотоблоки и культиваторы",500,2200,"мотоблок,культиватор,мтз,shtenli,fermer","фреза,плуг,окучник,прицеп,адаптер,колеса")],
    "Оборудование для бизнеса": [
        ("Зерновые кофемашины",300,1300,"кофемашина,delonghi,saeco,nivona,jura,melitta","рожковая,капсульная,гейзерная,капучинатор,таблетки"),
        ("Металлические стеллажи (склад / ПВЗ)",50,800,"металлический стеллаж,складской стеллаж,архивный стеллаж,стеллажи",""),
        ("Холодильные витрины и лари",250,1200,"холодильная витрина,морозильный ларь,холодильный шкаф","")],
    "Автоаксессуары и колеса": [
        ("Автобоксы и багажники на крышу",200,1100,"автобокс,бокс на крышу,поперечины,thule,atlant,lux",""),
        ("Автономные отопители",180,900,"webasto,вебасто,eberspacher,сухой фен,автономный отопитель","насос,пульт,свеча,блок управления"),
        ("Комплекты дисков с резиной (R17–R20)",400,1600,"диски с резиной,комплект колес,литые диски r17,литые диски r18,литые диски r19,литые диски r20","1 диск,один диск,распаровка,докатка,колпаки,болты")],
    "Климатика и реабилитация": [
        ("Осушители воздуха",180,800,"осушитель воздуха,строительный осушитель,ballu,electrolux,master",""),
        ("Медицинские кровати и коляски",200,1100,"медицинская кровать,функциональная кровать,инвалидная коляска","")]
}


def presets():
    for i, (folder, rows) in enumerate(SETS.items(), 1):
        for j, (name, low, high, words, local) in enumerate(rows, 1):
            yield folder, FilterRequest(
                profile=f"resale_{i}_{j}", name=name, resale=True, spec=f"{i}_{j}",
                region="minsk_plus", only_private=True, interval_seconds=180,
                min_price_byn=low, max_price_byn=high, text_words=words.split(","),
                exclude_words=STOP + (local.split(",") if local else [])).model_dump()


async def install(source=presets):
    data = load_config()
    layout = await sidebar()
    existing = {q["profile"] for q in data["queries"]}
    added = 0
    for name, item in source():
        if item["profile"] in existing:
            continue
        folder = next((g for g in layout.folders if g.name.casefold() == name.casefold()), None)
        if folder is None:
            folder = Folder(name=name)
            layout.folders.insert(next((i for i,g in enumerate(layout.folders) if not g.name),
                                       len(layout.folders)), folder)
        folder.ids.append(item["profile"])
        data["queries"].append(item)
        added += 1
    if added:
        original = load_config()
        save_config(data)
        try:
            await save_sidebar(layout)
        except Exception:
            save_config(original)
            raise
    print("added", added, "total", len(data["queries"]))


if __name__ == "__main__":
    asyncio.run(install())
