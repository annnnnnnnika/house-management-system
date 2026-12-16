from dataclasses import dataclass
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import text
from sqlalchemy.engine import Engine

from hms.infrastructure.credentials import ArgonPasswords


def demo_id(key: str) -> UUID:
    return uuid5(NAMESPACE_URL, "hms-demo:" + key)


@dataclass(frozen=True, slots=True)
class Demo:
    house: UUID = demo_id("house-1")
    other_house: UUID = demo_id("house-2")
    account: UUID = demo_id("account-1")
    resident: UUID = demo_id("resident")
    co_resident: UUID = demo_id("co-resident")
    outsider: UUID = demo_id("outsider")
    representative: UUID = demo_id("representative")
    specialist: UUID = demo_id("specialist")
    charge: UUID = demo_id("charge-current")
    paid_charge: UUID = demo_id("charge-previous")
    prior_payment: UUID = demo_id("payment-previous")


DEMO = Demo()

ORGANIZATION = "INSERT INTO organization VALUES (:id,:name,now()) ON CONFLICT(id) DO NOTHING"
HOUSE = """
INSERT INTO house(id,organization_id,address) VALUES (:id,:org,:address)
ON CONFLICT(id) DO NOTHING
"""
UNIT = "INSERT INTO unit(id,house_id,number) VALUES (:id,:house,:number) ON CONFLICT(id) DO NOTHING"
ACCOUNT = """
INSERT INTO account(id,unit_id,house_id,organization_id,number)
VALUES (:id,:unit,:house,:org,:number) ON CONFLICT(id) DO NOTHING
"""
USER = """
INSERT INTO app_user(id,email,password_hash) VALUES (:id,:email,:password)
ON CONFLICT(id) DO NOTHING
"""
MEMBERSHIP = """
INSERT INTO membership(id,user_id,account_id) VALUES (:id,:user_id,:account)
ON CONFLICT(id) DO NOTHING
"""
GRANT = """
INSERT INTO staff_grant(id,user_id,house_id,role) VALUES (:id,:user_id,:house,:role)
ON CONFLICT(id) DO NOTHING
"""
CHARGE = """
INSERT INTO charge(id,account_id,period,status,total_minor,version,created_at)
VALUES (:id,:account,CAST(:period AS date),:status,:amount,1,
 CAST(:period AS date)+interval '1 month') ON CONFLICT(id) DO NOTHING
"""
LINE = """
INSERT INTO charge_line(id,charge_id,name,normalized_name,position,amount_minor)
VALUES (:id,:charge,:name,:normalized,:position,:amount) ON CONFLICT(id) DO NOTHING
"""
PAYMENT = """
INSERT INTO payment(id,charge_id,actor_id,amount_minor,created_at,resolved_at,status,version)
VALUES (:id,:charge,:actor,135050,'2026-11-07 06:00+00','2026-11-07 06:00+00','succeeded',1)
ON CONFLICT(id) DO NOTHING
"""
REPORT = """
INSERT INTO report(id,house_id,period,revision,version,status,published_at)
VALUES (:id,:house,DATE '2026-11-01',1,1,'published','2026-12-05 05:00+00')
ON CONFLICT(id) DO NOTHING
"""
EXPENSE = """
INSERT INTO expense(id,report_id,category,normalized_category,explanation,position,amount_minor)
VALUES (:id,:report,:name,lower(:name),:note,:position,:amount)
ON CONFLICT(id) DO NOTHING
"""
ANNOUNCEMENT = """
INSERT INTO announcement(id,house_id,title,body,version,status,published_at)
VALUES (:id,:house,:title,:body,1,'published',:published)
ON CONFLICT(id) DO NOTHING
"""


def seed_demo(engine: Engine, password: str) -> None:
    if not 12 <= len(password) <= 128:
        raise ValueError("Invalid DEMO_PASSWORD length")
    encoded = ArgonPasswords().hash(password)
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(180951009)"))
        for index, house_id, label, address in (
            (1, DEMO.house, "УК Линия Севера", "Омск, ул. Янтарная аллея, 12"),
            (2, DEMO.other_house, "ТСЖ Омский контур", "Омск, ул. Тихая роща, 5"),
        ):
            org = demo_id(f"org-{index}")
            conn.execute(text(ORGANIZATION), {"id": org, "name": label})
            conn.execute(
                text("""
                INSERT INTO contact
                VALUES (:org,:phone,:email,:office,:hours,:details,:site,:description)
                ON CONFLICT DO NOTHING
            """),
                dict(
                    org=org,
                    phone=f"+7 (000) 000-00-0{index}",
                    email=f"office{index}@hms.example",
                    office=address + ", офис 1",
                    hours="Пн–Пт, 09:00–18:00",
                    details=f"ИНН 000000000{index} · ОГРН 000000000000{index}",
                    site=f"https://office{index}.example",
                    description="Обслуживание дома и придомовой территории",
                ),
            )
            conn.execute(
                text("""INSERT INTO subscription VALUES (:org,:amount,true)
                ON CONFLICT DO NOTHING"""),
                dict(org=org, amount=15 if index == 1 else 12),
            )
            conn.execute(text(HOUSE), {"id": house_id, "org": org, "address": address})
        for index, house, org_number, number in (
            (1, DEMO.house, 1, "12"),
            (2, DEMO.house, 1, "15"),
            (3, DEMO.other_house, 2, "24"),
        ):
            unit = demo_id(f"unit-{index}")
            conn.execute(text(UNIT), {"id": unit, "house": house, "number": number})
            conn.execute(
                text(ACCOUNT),
                {
                    "id": demo_id(f"account-{index}"),
                    "unit": unit,
                    "house": house,
                    "org": demo_id(f"org-{org_number}"),
                    "number": str(100045820 + index),
                },
            )
        for label in (
            "resident",
            "co-resident",
            "outsider",
            "representative",
            "specialist",
            "operator",
        ):
            conn.execute(
                text(USER),
                {
                    "id": demo_id(label),
                    "email": f"{label}@hms.example",
                    "password": encoded,
                },
            )
        conn.execute(
            text("INSERT INTO platform_operator VALUES (:id) ON CONFLICT DO NOTHING"),
            {"id": demo_id("operator")},
        )
        for label, index in (
            ("resident", 1),
            ("resident", 2),
            ("co-resident", 1),
            ("outsider", 3),
        ):
            conn.execute(
                text(MEMBERSHIP),
                {
                    "id": demo_id(f"membership-{label}-{index}"),
                    "user_id": demo_id(label),
                    "account": demo_id(f"account-{index}"),
                },
            )
        for role in ("representative", "specialist"):
            conn.execute(
                text(GRANT),
                {
                    "id": demo_id(f"grant-{role}"),
                    "user_id": demo_id(role),
                    "house": DEMO.house,
                    "role": role,
                },
            )
        for charge, period, status, heating in (
            (demo_id("december"), "2026-12-01", "draft", 146000),
            (DEMO.charge, "2026-11-01", "published", 125000),
            (DEMO.paid_charge, "2026-10-01", "paid", 100000),
        ):
            lines = (("Отопление", heating), ("Содержание жилья", 30050), ("Вывоз мусора", 5000))
            inserted = conn.execute(
                text(CHARGE),
                {
                    "id": charge,
                    "account": DEMO.account,
                    "period": period,
                    "status": status,
                    "amount": sum(amount for _, amount in lines),
                },
            )
            if not inserted.rowcount:
                continue
            for position, (name, amount) in enumerate(lines):
                conn.execute(
                    text(LINE),
                    {
                        "id": demo_id(f"{charge}-{position}"),
                        "charge": charge,
                        "name": name,
                        "normalized": name.lower(),
                        "position": position,
                        "amount": amount,
                    },
                )
        conn.execute(
            text(PAYMENT),
            {
                "id": DEMO.prior_payment,
                "charge": DEMO.paid_charge,
                "actor": DEMO.resident,
            },
        )
        report = demo_id("report")
        if conn.execute(text(REPORT), {"id": report, "house": DEMO.house}).rowcount:
            for position, (name, note, amount) in enumerate(
                (
                    ("Уборка подъезда", "Влажная уборка и мытьё окон", 5550000),
                    ("Обслуживание лифтов", "Осмотр и регулировка дверей", 4625000),
                    ("Текущий ремонт", "Покраска стен первого этажа", 3700000),
                    ("Инженерные сети", "Подготовка системы отопления", 2775000),
                    ("Освещение", "Замена светильников", 1850000),
                )
            ):
                conn.execute(
                    text(EXPENSE),
                    dict(
                        id=demo_id("expense" + str(position)),
                        report=report,
                        name=name,
                        note=note,
                        position=position,
                        amount=amount,
                    ),
                )
        for index, (title, body, day) in enumerate(
            (
                (
                    "Проверка отопления",
                    "Специалист проверит стояки в подъезде. Работы пройдут с 10 до 14 часов.",
                    16,
                ),
                ("Уборка снега", "В пятницу с 9 до 12 часов освободите проезд для техники.", 12),
                ("Приём жителей", "По вторникам с 17 до 19 часов в офисе на первом этаже.", 8),
            )
        ):
            conn.execute(
                text(ANNOUNCEMENT),
                dict(
                    id=demo_id("announcement" + (str(index) if index else "")),
                    house=DEMO.house,
                    title=title,
                    body=body,
                    published=f"2026-12-{day:02d} 04:00+00",
                ),
            )
