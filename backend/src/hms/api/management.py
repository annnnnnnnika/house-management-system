from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter
from pydantic import ConfigDict, Field, ValidationError
from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from hms.api.models import ChargeDraft, Input, lines, period
from hms.api.portal import Saved, audit, operator
from hms.api.runtime import Principal, Runtime
from hms.application.ports import Actor
from hms.application.security import active_user, require_role
from hms.domain.access import Role
from hms.domain.billing import Charge
from hms.domain.errors import Conflict, HiddenResource, InvalidInput
from hms.infrastructure.store import PgStore

router = APIRouter(prefix="/v1")


class Staff(Input):
    id: UUID
    house_id: UUID
    email: str
    role: Literal["representative", "specialist"]


class Building(Input):
    id: UUID
    organization_id: UUID
    address: str
    accounts: int


class Organization(Input):
    id: UUID
    name: str
    tariff: int
    enabled: bool


class Platform(Input):
    companies: list[Organization]
    buildings: list[Building]
    staff: list[Staff]


def authorize(db: Connection, actor: Actor) -> None:
    active_user(PgStore(db), actor)
    if not operator(db, actor.id):
        raise HiddenResource("platform")


@router.get("/platform")
def platform(actor: Principal, rt: Runtime) -> Platform:
    with rt.engine.begin() as db:
        authorize(db, actor)
        companies = db.execute(
            text("""SELECT o.id,o.name,coalesce(s.tariff,0) tariff,
            coalesce(s.enabled,false) enabled FROM organization o
            LEFT JOIN subscription s ON o.id=s.organization_id ORDER BY o.name""")
        )
        buildings = db.execute(
            text("""SELECT h.id,h.address,h.organization_id,count(a.id) accounts
            FROM house h LEFT JOIN account a ON a.house_id=h.id AND a.closed_at IS NULL
            GROUP BY h.id ORDER BY h.address""")
        )
        staff = db.execute(
            text("""SELECT g.id,g.house_id,u.email,g.role FROM staff_grant g
            JOIN app_user u ON u.id=g.user_id WHERE revoked_at IS NULL ORDER BY u.email""")
        )
        return Platform(
            companies=[Organization.model_validate(r) for r in companies.mappings()],
            buildings=[Building.model_validate(r) for r in buildings.mappings()],
            staff=[Staff.model_validate(r) for r in staff.mappings()],
        )


class Subscription(Input):
    tariff: int = Field(strict=True, ge=0, le=100000)
    enabled: bool


class OrganizationInput(Subscription):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=200)


def subscribe(db: Connection, key: UUID, body: Subscription) -> None:
    db.execute(
        text("""INSERT INTO subscription VALUES (:id,:tariff,:enabled)
        ON CONFLICT(organization_id) DO UPDATE SET tariff=:tariff,enabled=:enabled"""),
        dict(id=key, tariff=body.tariff, enabled=body.enabled),
    )


@router.post("/platform/organizations")
def create_company(body: OrganizationInput, actor: Principal, rt: Runtime) -> Saved:
    with rt.engine.begin() as db:
        authorize(db, actor)
        key = uuid4()
        db.execute(
            text("INSERT INTO organization(id,name) VALUES (:id,:name)"),
            dict(id=key, name=body.name),
        )
        subscribe(db, key, body)
        audit(db, actor, key, "organization.created")
        return Saved(id=key)


@router.put("/platform/organizations/{org_id}")
def subscription(org_id: UUID, body: Subscription, actor: Principal, rt: Runtime) -> Saved:
    with rt.engine.begin() as db:
        authorize(db, actor)
        if not db.scalar(text("SELECT 1 FROM organization WHERE id=:id"), dict(id=org_id)):
            raise HiddenResource("organization")
        subscribe(db, org_id, body)
        audit(db, actor, org_id, "subscription.updated")
        return Saved(id=org_id)


class Address(Input):
    model_config = ConfigDict(str_strip_whitespace=True)
    address: str = Field(min_length=1, max_length=250)


@router.post("/platform/organizations/{org_id}/houses")
def add_house(org_id: UUID, body: Address, actor: Principal, rt: Runtime) -> Saved:
    with rt.engine.begin() as db:
        authorize(db, actor)
        key = uuid4()
        if not db.execute(
            text("""INSERT INTO house(id,organization_id,address)
            SELECT :key,id,:address FROM organization WHERE id=:org ON CONFLICT DO NOTHING"""),
            dict(key=key, address=body.address, org=org_id),
        ).rowcount:
            raise Conflict("invalid_house")
        audit(db, actor, key, "house.created")
        return Saved(id=key)


class Access(Input):
    email: str = Field(min_length=1, max_length=254)
    role: Literal["representative", "specialist"]


@router.post("/platform/houses/{house_id}/staff")
def add_staff(house_id: UUID, body: Access, actor: Principal, rt: Runtime) -> Saved:
    with rt.engine.begin() as db:
        authorize(db, actor)
        key = uuid4()
        if not db.execute(
            text("""INSERT INTO staff_grant(id,user_id,house_id,role)
            SELECT :key,u.id,h.id,:role FROM app_user u CROSS JOIN house h WHERE h.id=:house
            AND u.email=:email AND u.active AND NOT EXISTS
            (SELECT 1 FROM platform_operator WHERE user_id=u.id) ON CONFLICT DO NOTHING"""),
            dict(key=key, house=house_id, email=body.email.strip().lower(), role=body.role),
        ).rowcount:
            raise Conflict("invalid_grant")
        audit(db, actor, key, "staff.added")
        return Saved(id=key)


@router.post("/platform/staff/{grant_id}/revoke")
def remove_staff(grant_id: UUID, actor: Principal, rt: Runtime) -> Saved:
    with rt.engine.begin() as db:
        authorize(db, actor)
        if not db.execute(
            text("""UPDATE staff_grant SET revoked_at=now()
            WHERE id=:id AND revoked_at IS NULL"""),
            dict(id=grant_id),
        ).rowcount:
            raise HiddenResource("grant")
        audit(db, actor, grant_id, "staff.revoked")
        return Saved(id=grant_id)


type Cell = Annotated[str, Field(max_length=150)]


class Batch(Input):
    kind: Literal["accounts", "charges"]
    commit: bool
    rows: list[Annotated[list[Cell], Field(min_length=2, max_length=4)]] = Field(
        min_length=1, max_length=1000
    )


class Preview(Input):
    count: int
    errors: list[str]


@router.post("/houses/{house_id}/import")
def import_rows(house_id: UUID, body: Batch, actor: Principal, rt: Runtime) -> Preview:
    accounts = body.kind == "accounts"
    with rt.engine.begin() as db:
        store = PgStore(db)
        require_role(store, actor, house_id, Role.REPRESENTATIVE if accounts else Role.SPECIALIST)
        store.lock_house(house_id)
        org = db.scalar(text("SELECT organization_id FROM house WHERE id=:id"), dict(id=house_id))
        existing = dict(
            db.execute(
                text("""SELECT number,id FROM account
            WHERE house_id=:id AND closed_at IS NULL"""),
                dict(id=house_id),
            )
            .tuples()
            .all()
        )
        errors: list[str] = []
        new: dict[str, str] = {}
        groups: dict[tuple[str, str], list[tuple[int, str, str]]] = {}
        for index, row in enumerate(body.rows, 2):
            number, *fields = (cell.strip() for cell in row)
            if len(fields) != (1 if accounts else 3) or not number or not all(fields):
                errors.append(f"Строка {index} · Проверьте столбцы и пустые значения")
                continue
            if accounts:
                unit = fields[0]
                if (
                    number in new
                    or unit in new.values()
                    or db.scalar(
                        text("""
                    SELECT 1 FROM account a JOIN unit u ON u.id=a.unit_id WHERE
                    (a.organization_id=:org AND a.number=:number) OR
                    (a.house_id=:house AND u.number=:unit AND a.closed_at IS NULL)"""),
                        dict(org=org, house=house_id, number=number, unit=unit),
                    )
                ):
                    errors.append(f"Строка {index} · Счёт или квартира уже заняты")
                else:
                    new[number] = unit
            elif number not in existing:
                errors.append(f"Строка {index} · Счёт не найден в выбранном доме")
            else:
                month, service, amount = fields
                groups.setdefault((number, month), []).append((index, service, amount))
        drafts = []
        for (number, month), items in groups.items():
            try:
                data = []
                for _, name, value in items:
                    whole, _, fraction = value.replace(",", ".").partition(".")
                    if (
                        not whole.isdecimal()
                        or len(fraction) > 2
                        or (fraction and not fraction.isdecimal())
                    ):
                        raise ValueError
                    data.append(dict(name=name, amount_minor=int(whole + fraction.ljust(2, "0"))))
                draft = ChargeDraft.model_validate(dict(period=month, lines=data))
                charge = Charge(uuid4(), existing[number], period(month), lines(draft))
                if db.scalar(
                    text("""SELECT 1 FROM charge WHERE account_id=:account
                    AND period=CAST(:month AS date)"""),
                    dict(account=charge.account_id, month=month + "-01"),
                ):
                    errors.append(f"Счёт {number} · Начисление за {month} уже есть")
                else:
                    drafts.append(charge)
            except (InvalidInput, ValidationError, ValueError):
                indexes = ", ".join(str(item[0]) for item in items)
                errors.append(f"Строки {indexes} · Проверьте период, суммы и повторы услуг")
        result = Preview(count=len(new) + len(drafts), errors=errors)
        if errors or not body.commit:
            return result
        try:
            for number, unit in new.items():
                key = uuid4()
                db.execute(
                    text("""INSERT INTO unit(id,house_id,number)
                    VALUES (:id,:house,:unit) ON CONFLICT DO NOTHING"""),
                    dict(id=uuid4(), house=house_id, unit=unit),
                )
                db.execute(
                    text("""INSERT INTO account(id,unit_id,house_id,organization_id,number)
                    SELECT :key,id,:house,:org,:number FROM unit
                    WHERE house_id=:house AND number=:unit"""),
                    dict(key=key, house=house_id, org=org, number=number, unit=unit),
                )
                audit(db, actor, key, "account.imported")
            for charge in drafts:
                store.save_charge(charge)
                audit(db, actor, charge.id, "charge.imported")
        except IntegrityError as exc:
            raise Conflict("import_conflict") from exc
        return result
