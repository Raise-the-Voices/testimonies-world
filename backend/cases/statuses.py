"""Which cases are over. Everything that counts or lists open cases uses this."""

from .models import Person

ENDED_STATUSES = (
    Person.Status.RELEASED, Person.Status.DECEASED, Person.Status.FOUND_ALIVE,
    Person.Status.FOUND_DEAD, Person.Status.CASE_CLOSED,
)
