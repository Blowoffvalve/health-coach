"""Who joins and leaves a circle, and who is told (#74); also who is told that an owner moved to a new phone (#75).

An owner's invitation lets someone in only once the owner allows it. Access ends at once, whoever ends it: the owner, the
caregiver or the admin. Everyone it concerns is told, in their own words for the people in it, but only the admin page says
who ended it. An owner turning off coach (#76) can't be hidden: nobody else can.

Caregivers are told on their page (`Store.tell`). The owner, and an admin with a circle of their own, are told by a to-do in
the app. A to-do about access is never shown to anyone else in the circle (`is_private`): one missing would say who ended it."""
import re
import secrets
from datetime import date, timedelta

from coach.changes import listed
from coach.schema import utc_text
from coach.store import Caregiver, Joined, hashed

INVITATION_LIFETIME = timedelta(hours=48)

# The to-dos: ALLOW asks the owner to let someone in, NEW and ENDED tell them, OTHERS tells someone about another's
# circle: an admin its people or its owner's new phone, and an admin or caregiver that it was turned off. COPIED: a caregiver saved a copy.
ALLOW, NEW, ENDED = "allow-caregiver", "new-caregiver", "ended-caregiver"
OTHERS, COPIED = "circle-access", "copy-saved"
_ABOUT = re.compile(f"(?:{ALLOW}|{NEW}|{ENDED})-([0-9]+)-[0-9]+")


def about(to_do: str) -> int | None:
    """The person a to-do on the owner's Home is about; None for any other to-do."""
    found = _ABOUT.fullmatch(to_do)
    return int(found[1]) if found else None


def is_private(to_do: str) -> bool:
    return about(to_do) is not None or to_do.startswith((f"{OTHERS}-", f"{COPIED}-"))


def still_see(names: list[str]) -> str:
    """Who is left once someone's access has ended, for the owner."""
    return (f"{listed(names)} still can." if names else
            "Nobody can see it now. Nobody is told if you don’t answer a medicine reminder.")


class Access:
    def __init__(self, coach):
        self._coach, self._store = coach, coach.store

    def invite(self, circle: int, name: str, can_change: bool) -> str:
        """The secret of a new invitation (`/join/<secret>`) for someone the circle will call `name`."""
        secret = secrets.token_urlsafe(32)
        self._store.add_invitation(hashed(secret), circle, name, can_change, self._coach.clock() + INVITATION_LIFETIME)
        return secret

    def join(self, secret: str, person: int | None, typed_name: str) -> Joined | None:
        """Uses up an invitation for `person`, or for someone new called `typed_name`, and asks the owner about them.
        None if it was used or has expired; ValueError, with nothing used up, for someone in the circle already."""
        with self._store.transaction():
            joined = self._store.join(hashed(secret), person, typed_name, self._coach.clock())
            if joined:
                self.ask(joined.circle_id, joined.person_id)
        return joined

    def ask(self, circle: int, person: int) -> None:
        """Asks the owner whether to let in someone who is waiting."""
        there = self._store.caregiver(circle, person)
        self._answered(circle, person)
        if self._store.used_invitation(circle, person):
            title, body = f"{there.alias} has joined", f"{there.alias} can't see anything until you allow it."
        else:
            title, body = f"Let {there.alias} see your health data again?", f"You stopped sharing with {there.alias}. They can't see anything unless you allow it."
        self._to_do(circle, ALLOW, person, title, body)

    def let_in(self, circle: int, person: int, by: int) -> None:
        """Lets in a caregiver who is waiting. The owner is told, or, if it was the owner, the admin and the primary
        caregivers."""
        with self._store.transaction():
            there = self._store.caregiver(circle, person)
            if there is None or there.is_allowed:
                return
            self._coach.allow_caregiver(circle, person)
            self._answered(circle, person)
            if by != self._owner(circle):
                self._to_do(circle, NEW, person, f"{there.alias} can now see your health data",
                            f"{there.alias} can also change your reminders and medicines." if there.is_primary else
                            f"{there.alias} can't change anything.")
                return
            for reader in self._others(circle, person):
                if reader.is_primary:
                    name = self._store.owner_name(circle, reader.person_id)
                    self._tell(circle, reader.person_id, f"{name} added {there.alias}, who can now see {name}’s health data.")
            self._tell_admins(circle, person, by, "can now see", "The owner allowed it.")

    def end(self, circle: int, person: int, by: int) -> bool:
        """Ends a caregiver's access, or turns down one who is waiting. False if they have no place in the circle."""
        with self._store.transaction():
            there = self._store.caregiver(circle, person)
            if there is None:
                return False
            owner = self._owner(circle)
            owner_name = self._store.owner_name(circle, person)
            self._store.end_access(circle, person, by, self._coach.clock())
            self._answered(circle, person)
            if not there.is_allowed:
                # They never saw anything, and nobody else was told that they might.
                self._tell(circle, person, f"{owner_name}’s health data isn’t shared with you.")
                return True
            self._tell(circle, person, f"You no longer see {owner_name}’s health data.")
            others = self._others(circle, person)
            for reader in others:
                self._tell(circle, reader.person_id, f"{there.alias} no longer sees"
                                                     f" {self._store.owner_name(circle, reader.person_id)}’s health data.")
            if by != owner:
                self._to_do(circle, ENDED, person, f"{there.alias} no longer sees your health data",
                            still_see([c.alias for c in others]))
            left = there.is_primary and not any(c.is_primary for c in others)
            self._tell_admins(circle, person, by, "no longer sees", "The admin page says who ended it." + (
                " No caregiver can change reminders and medicines there now." if left else ""))
        return True

    def phone_moved(self, circle: int) -> None:
        """The owner moved the app to a new phone by themselves: the admin and the primary caregivers are told."""
        owner = self._owner(circle)
        for reader in self._store.caregivers(circle):
            if reader.is_primary and reader.is_allowed:
                self._tell(circle, reader.person_id,
                           f"{self._store.owner_name(circle, reader.person_id)}’s app has moved to a new phone.")
        self._to_admins(circle, owner, (owner,), f"{self._store.account_name(owner)}'s app has moved to a new phone",
                        "They did it from their old phone, which has stopped.")

    def phone_silent(self, circle: int, day: date) -> None:
        """The owner's phone isn't in touch, so nobody can tell whether they are up: a technical problem, for the admin. Once a day."""
        whose = self._store.account_name(self._owner(circle))
        for admin in self._store.admins():
            own = self._store.own_circle(admin)
            if own not in (None, circle) and (data := self._coach.circle(own).data).agreed:
                data.add("to_do", "IGNORE", id=f"{OTHERS}-{circle}-silent-{day}", title=f"{whose}'s phone has stopped sending",
                         body="Check that it is on and online, and that Coach still runs on it. Until it is, nobody is told if they aren't up"
                              " as usual.", due_utc=utc_text(self._coach.clock()))

    def phone_back(self, circle: int) -> None:
        """The phone is in touch again: the admin has nothing left to check."""
        for admin in self._store.admins():
            own = self._store.own_circle(admin)
            if own not in (None, circle):
                self._coach.circle(own).data.remove("to_do", "id LIKE ? AND done_utc IS NULL", (f"{OTHERS}-{circle}-silent-%",))

    def turned_off(self, circle: int) -> None:
        """The owner turned off coach. A caregiver may otherwise go on believing they'd hear of a missed medicine, so they are also
        sent a message, as for an alert."""
        self._turned(circle, lambda name: (f"{name} has turned off coach", f"You no longer see {name}’s health data, and you won’t be told"
                                                                       " about missed medicines."),
                     "They no longer get reminders. Their data is deleted after 30 days, unless they turn it back on.")

    def turned_on(self, circle: int) -> None:
        self._turned(circle, lambda name: (f"{name} has turned coach back on", f"You can see {name}’s health data again, and you’ll be told"
                                                                          " about missed medicines as before."),
                     "Reminders have started again, and the people they share with can see their data.")

    def _turned(self, circle: int, said, to_admins: str) -> None:
        owner, readers = self._owner(circle), [c for c in self._store.caregivers(circle) if c.is_allowed]
        for reader in readers:
            title, body = said(self._store.owner_name(circle, reader.person_id))
            self._tell(circle, reader.person_id, f"{title}. {body}")
            self._coach.circle(circle).alerts.tell_of_page(reader)
            own = self._store.own_circle(reader.person_id)
            if own is not None:
                self._to_do(own, f"{OTHERS}-{circle}", owner, title, body)
        self._to_admins(circle, owner, (owner, *(c.person_id for c in readers)), said(self._store.account_name(owner))[0], to_admins)

    def copied(self, circle: int, person: int) -> None:
        """A caregiver saved a copy of the owner's data: the owner is told, once for what they did in one go."""
        self._coach.circle(circle).data.remove("to_do", "id LIKE ? AND done_utc IS NULL", (f"{COPIED}-{person}-%",))
        self._to_do(circle, COPIED, person, f"{self._store.alias(circle, person)} saved a copy of your health data",
                    "It’s theirs to keep, also if you stop sharing.")

    def _owner(self, circle: int) -> int:
        return self._coach.circle(circle).data.owner_id

    def _others(self, circle: int, person: int) -> list[Caregiver]:
        """The caregivers who see the circle, but for `person`."""
        return [c for c in self._store.caregivers(circle) if c.is_allowed and c.person_id != person]

    def _tell(self, circle: int, reader: int, text: str) -> None:
        self._store.tell(circle, reader, text, self._coach.clock())

    def _to_do(self, circle: int, kind: str, person: int, title: str, body: str) -> None:
        """Before the owner agrees nothing is kept for them; the consent screens list who can see the data."""
        data, now = self._coach.circle(circle).data, self._coach.clock()
        if data.agreed:
            # The time makes each its own message: one about the same person may have gone out before.
            data.add("to_do", "REPLACE", id=f"{kind}-{person}-{int(now.timestamp())}", title=title, body=body, due_utc=utc_text(now))

    def _answered(self, circle: int, person: int) -> None:
        """What the owner was asked or told about someone is out of date."""
        data = self._coach.circle(circle).data
        for (to_do,) in data.rows("to_do", "id", "done_utc IS NULL"):
            if about(to_do) == person:
                data.remove("to_do", "id = ?", (to_do,))

    def _tell_admins(self, circle: int, person: int, by: int, what: str, body: str) -> None:
        """Tells each admin who has a circle of their own in their app, by the names on the admin page. Not one who did it,
        or who is told anyway."""
        whose = self._store.account_name(self._owner(circle))
        self._to_admins(circle, person, (by, person), f"{self._store.account_name(person)} {what} {whose}'s health data", body)

    def _to_admins(self, circle: int, person: int, but: tuple[int, ...], title: str, body: str) -> None:
        """A to-do about `person` in another's circle, for each admin with a circle of their own, `but` for these."""
        for admin in self._store.admins():
            own = self._store.own_circle(admin)
            if own not in (None, circle) and admin not in but:
                self._to_do(own, f"{OTHERS}-{circle}", person, title, body)
