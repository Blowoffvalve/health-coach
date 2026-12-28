"""One circle's lab reports (#60), kept as pictures and nothing else. No model reads them: there is no way yet to measure whether
it copies a value right, and a wrong one would look like a result. So there are no values, trends or ranges."""
from dataclasses import dataclass
from datetime import date
from zoneinfo import ZoneInfo

from coach import pictures
from coach.errors import ApiError
from coach.schema import utc_text

# The most reports a circle can have, pages one can have, and bytes a page can have: they are in the database, which every backup
# and upgrade copies. A page made small enough by the web pages' script is well under a megabyte.
MOST, PAGES_MOST, PICTURE_MAX = 100, 20, 3 * 1024 * 1024


@dataclass(frozen=True)
class LabReport:
    id: int
    tested_on: date
    pages: int


class Labs:
    def __init__(self, data, clock):
        """`data`: the circle's CircleData."""
        self._data, self._clock = data, clock

    def all(self) -> list[LabReport]:
        """The latest test first."""
        with self._data.transaction():
            pages = dict(self._data.rows("lab_picture", "report_id, COUNT(*)", then="GROUP BY report_id"))
            return [LabReport(i, date.fromisoformat(tested), pages[i]) for i, tested in self._data.rows(
                "lab_report", "id, tested_on", "removed_at IS NULL", then="ORDER BY tested_on DESC, id DESC")]

    def find(self, report_id: int) -> LabReport | None:
        return next((r for r in self.all() if r.id == report_id), None)

    def add(self, person: int, picture: bytes, tested_on: date) -> int:
        """A new report with its first page. Returns its id. ApiError(400) for a day still to come, if there are too
        many, or if it isn't a picture; 413 if that is too large."""
        if tested_on > self._clock().astimezone(ZoneInfo(self._data.time_zone)).date():
            raise ApiError(400, "That day hasn’t come yet")
        with self._data.transaction():
            if len(self.all()) >= MOST:
                raise ApiError(400, f"There can be at most {MOST} lab reports")
            [(last,)] = self._data.rows("lab_report", "COALESCE(MAX(id), 0)")
            self._data.add("lab_report", id=last + 1, tested_on=tested_on.isoformat(), added_by=person, added_at=utc_text(self._clock()))
            self._add_picture(last + 1, 1, picture)
        return last + 1

    def add_page(self, report_id: int, picture: bytes) -> None:
        """Another page, after the others. ApiError(404) if the report was removed, otherwise as `add`."""
        with self._data.transaction():
            report = self.find(report_id)
            if report is None:
                raise ApiError(404, "That lab report isn’t there any more")
            if report.pages >= PAGES_MOST:
                raise ApiError(400, f"A lab report can have at most {PAGES_MOST} pages")
            self._add_picture(report_id, report.pages + 1, picture)

    def _add_picture(self, report_id: int, page: int, picture: bytes) -> None:
        mime = pictures.kind(picture)
        if mime is None:
            raise ApiError(400, "Send a picture: JPEG, PNG or WebP")
        if len(picture) > PICTURE_MAX:
            raise ApiError(413, "That picture is too large")
        self._data.add("lab_picture", report_id=report_id, page=page, mime=mime, picture=picture)

    def picture(self, report_id: int, page: int) -> tuple[bytes, str] | None:
        """One page and its type."""
        return self._data.row("lab_picture", "picture, mime", "report_id = ? AND page = ?", (report_id, page))

    def remove(self, report_id: int, person: int) -> None:
        """Deletes a report's pictures for good. Twice does nothing more."""
        with self._data.transaction():
            self._data.remove("lab_picture", "report_id = ?", (report_id,))
            self._data.change("lab_report", {"removed_at": utc_text(self._clock()), "removed_by": person}, "id = ? AND removed_at IS NULL", (report_id,))
        self._data.empty_log()
