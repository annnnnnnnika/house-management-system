from dataclasses import dataclass

from hms.application.access import AccessService
from hms.application.billing import BillingService
from hms.application.ports import Clock, PasswordHasher, UnitOfWork
from hms.application.publications import PublicationService
from hms.infrastructure.clock import SystemClock


@dataclass(frozen=True, slots=True)
class Services:
    access: AccessService
    billing: BillingService
    publications: PublicationService


def compose_services(
    uow: UnitOfWork,
    passwords: PasswordHasher,
    *,
    demo_enabled: bool = False,
    clock: Clock | None = None,
) -> Services:
    time = clock if clock is not None else SystemClock()
    return Services(
        AccessService(uow, time, passwords),
        BillingService(uow, time, demo_enabled=demo_enabled),
        PublicationService(uow, time),
    )
