from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter
from pydantic import ConfigDict, Field
from sqlalchemy import Connection, text

from hms.api.models import Input
from hms.api.runtime import Principal, Runtime
from hms.application.ports import Actor
from hms.application.security import (
    active_user,
    require_member,
    require_publication_read,
    require_role,
)
from hms.domain.access import Role
from hms.domain.errors import Conflict, HiddenResource, InvalidInput
from hms.infrastructure.store import PgStore

router = APIRouter(prefix="/v1")


def audit(db: Connection, actor: Actor, target: UUID, action: str) -> None:
    db.execute(
        text("""
        INSERT INTO audit_log(id,actor_id,resource_id,action,request_id,created_at)
        VALUES (:id,:actor,:target,:action,:request,now())
    """),
        dict(id=uuid4(), actor=actor.id, target=target, action=action, request=actor.request_id),
    )


class Saved(Input):
    id: UUID


class Event(Input):
    event_key: str
    account_id: UUID
    target: UUID
    kind: Literal["bill", "attempt", "report", "news", "inquiry"]
    title: str
    created_at: datetime
    seen: bool


class Portal(Input):
    operator: bool
    events: list[Event]


def operator(db: Connection, user: UUID) -> bool:
    return (
        db.scalar(text("SELECT 1 FROM platform_operator WHERE user_id=:user"), dict(user=user))
        is not None
    )


def events(db: Connection, user: UUID) -> list[Event]:
    rows = db.execute(
        text("""
    WITH owned AS (
        SELECT a.id,a.house_id FROM membership m JOIN account a ON a.id=m.account_id
        WHERE m.user_id=:user AND m.revoked_at IS NULL AND a.closed_at IS NULL
    ), homes AS (
        SELECT DISTINCT ON(house_id) * FROM owned ORDER BY house_id,id
    ), feed(account_id,target,kind,title,created_at) AS (
        SELECT o.id,c.id,'bill','Начисление за '||to_char(c.period,'MM.YYYY'),c.created_at
        FROM owned o JOIN charge c ON c.account_id=o.id WHERE c.status IN ('published','paid')
        UNION ALL
        SELECT o.id,p.id,'attempt',CASE WHEN p.status='succeeded' THEN 'Оплата прошла'
        ELSE 'Оплата не прошла' END,p.resolved_at FROM owned o
        JOIN charge c ON c.account_id=o.id JOIN payment p ON p.charge_id=c.id
        WHERE p.actor_id=:user AND p.status!='pending'
        UNION ALL
        SELECT h.id,r.id,'report','Расходы дома за '||to_char(r.period,'MM.YYYY'),r.published_at
        FROM homes h JOIN report r ON r.house_id=h.house_id WHERE r.status='published'
        UNION ALL
        SELECT h.id,a.id,'news',a.title,a.published_at FROM homes h
        JOIN announcement a ON a.house_id=h.house_id WHERE a.status='published'
        UNION ALL
        SELECT o.id,i.id,'inquiry','Ответ на обращение',i.answered_at FROM owned o
        JOIN inquiry i ON i.account_id=o.id WHERE i.author=:user AND i.reply IS NOT NULL
    )
    SELECT f.*,kind||':'||target AS event_key,s.user_id IS NOT NULL AS seen FROM feed f
    LEFT JOIN notification_seen s ON s.user_id=:user AND s.event_key=kind||':'||target
    ORDER BY created_at DESC,target
    """),
        dict(user=user),
    )
    return [Event.model_validate(row) for row in rows.mappings()]


@router.get("/me/portal")
def portal(rt: Runtime, actor: Principal) -> Portal:
    with rt.engine.begin() as db:
        active_user(PgStore(db), actor)
        return Portal(operator=operator(db, actor.id), events=events(db, actor.id))


class Seen(Input):
    keys: list[Annotated[str, Field(max_length=60)]] = Field(min_length=1, max_length=500)


@router.post("/me/seen")
def seen(body: Seen, rt: Runtime, actor: Principal) -> Saved:
    with rt.engine.begin() as db:
        active_user(PgStore(db), actor)
        keys = set(body.keys)
        if not keys.issubset({e.event_key for e in events(db, actor.id)}):
            raise HiddenResource("event")
        db.execute(
            text("INSERT INTO notification_seen VALUES (:user,:key) ON CONFLICT DO NOTHING"),
            [dict(user=actor.id, key=k) for k in sorted(keys)],
        )
        return Saved(id=actor.id)


class Message(Input):
    model_config = ConfigDict(str_strip_whitespace=True)
    body: str = Field(min_length=1, max_length=2000)


class Inquiry(Message):
    id: UUID
    number: str
    unit: str
    created_at: datetime
    reply: str | None
    answered_at: datetime | None


class Inquiries(Input):
    items: list[Inquiry]


def messages(
    db: Connection,
    *,
    account: UUID | None = None,
    author: UUID | None = None,
    house: UUID | None = None,
) -> Inquiries:
    rows = db.execute(
        text("""
        SELECT i.id,a.number,u.number AS unit,i.created_at,i.body,i.reply,i.answered_at
        FROM inquiry i JOIN account a ON i.account_id=a.id JOIN unit u ON u.id=a.unit_id
        WHERE (a.id=:account AND i.author=:author) OR a.house_id=:house
        ORDER BY i.created_at DESC
    """),
        dict(account=account, author=author, house=house),
    )
    return Inquiries(items=[Inquiry.model_validate(r) for r in rows.mappings()])


@router.get("/accounts/{account_id}/inquiries")
def personal_inquiries(account_id: UUID, actor: Principal, rt: Runtime) -> Inquiries:
    with rt.engine.begin() as db:
        require_member(PgStore(db), actor, account_id)
        return messages(db, account=account_id, author=actor.id)


@router.post("/accounts/{account_id}/inquiries")
def submit_inquiry(account_id: UUID, body: Message, actor: Principal, rt: Runtime) -> Saved:
    with rt.engine.begin() as db:
        store = PgStore(db)
        store.lock_user(actor.id)
        require_member(store, actor, account_id)
        key = uuid4()
        db.execute(
            text("""INSERT INTO inquiry(id,account_id,author,body)
           VALUES (:id,:account,:author,:body)"""),
            dict(id=key, account=account_id, author=actor.id, body=body.body),
        )
        audit(db, actor, key, "inquiry.created")
        return Saved(id=key)


@router.get("/houses/{house_id}/inquiries")
def house_inquiries(house_id: UUID, actor: Principal, rt: Runtime) -> Inquiries:
    with rt.engine.begin() as db:
        require_role(PgStore(db), actor, house_id, Role.REPRESENTATIVE)
        return messages(db, house=house_id)


@router.post("/inquiries/{inquiry_id}/reply")
def reply(inquiry_id: UUID, body: Message, actor: Principal, rt: Runtime) -> Saved:
    with rt.engine.begin() as db:
        house = db.scalar(
            text("""SELECT a.house_id FROM inquiry i JOIN account a
            ON i.account_id=a.id WHERE i.id=:id"""),
            dict(id=inquiry_id),
        )
        if not house:
            raise HiddenResource("inquiry")
        require_role(PgStore(db), actor, house, Role.REPRESENTATIVE)
        if not db.execute(
            text("""UPDATE inquiry SET reply=:body,responder=:actor,
            answered_at=now() WHERE id=:id AND reply IS NULL"""),
            dict(body=body.body, actor=actor.id, id=inquiry_id),
        ).rowcount:
            raise Conflict("already_answered")
        audit(db, actor, inquiry_id, "inquiry.answered")
        return Saved(id=inquiry_id)


type Short = Annotated[str, Field(max_length=250)]


class Contact(Input):
    model_config = ConfigDict(str_strip_whitespace=True)
    phone: Short
    email: Short
    office: Short
    hours: Short
    details: Short
    site: Short
    description: str = Field(max_length=1000)


class Company(Contact):
    name: str


@router.get("/houses/{house_id}/contact")
def company(house_id: UUID, rt: Runtime, actor: Principal) -> Company:
    with rt.engine.begin() as db:
        store = PgStore(db)
        active_user(store, actor)
        if not store.has_role(actor.id, house_id, Role.SPECIALIST):
            require_publication_read(store, actor, house_id)
        row = (
            db.execute(
                text("""SELECT o.name,c.* FROM house h
            JOIN organization o ON h.organization_id=o.id
            LEFT JOIN contact c ON o.id=c.organization_id WHERE h.id=:id"""),
                dict(id=house_id),
            )
            .mappings()
            .one()
        )
        return Company.model_validate({k: row[k] or "" for k in Company.model_fields})


@router.put("/houses/{house_id}/contact")
def update_company(house_id: UUID, body: Contact, rt: Runtime, actor: Principal) -> Saved:
    with rt.engine.begin() as db:
        require_role(PgStore(db), actor, house_id, Role.REPRESENTATIVE)
        if body.site and not body.site.startswith("https://"):
            raise InvalidInput("https_required")
        key = db.scalar(
            text("""INSERT INTO contact
            SELECT organization_id,:phone,:email,:office,:hours,:details,:site,:description
            FROM house WHERE id=:house ON CONFLICT(organization_id) DO UPDATE SET
            phone=:phone,email=:email,office=:office,hours=:hours,details=:details,
            site=:site,description=:description RETURNING organization_id"""),
            dict(house=house_id, **body.model_dump()),
        )
        audit(db, actor, key, "contact.updated")
        return Saved(id=key)
