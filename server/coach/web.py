"""The web pages: signing in by link, a circle's own pages, and the admin page. HTML made on the server, plain forms, and one
small script (sharing a link, counting ticks, clearing an admin page nobody uses). The screens are the approved wireframes (#67, #72).

Who may see what: signing in takes a one-time link, or an owner's invitation, which shows nothing until they allow it. A circle's pages (`/people/<id>`) are for its owner and caregivers, and
the settings among them only for whoever may change them. The owner's app opens the same pages inside itself, signed in by
its own token (PHONE_COOKIE), and takes over again at "/". The admin page also takes a code from an authenticator, again
after 10 minutes without activity and at least every 12 hours, and shows how each circle is set up, never health data.
`/move/<code>` and `/start/<secret>` need no signing in: whoever holds a code or link that still works gets the app from it, and
nothing about anyone."""
import base64
import hashlib
import json
import re
import secrets
import threading
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from email import message_from_bytes, policy
from html import escape
from http.cookies import CookieError, SimpleCookie
from urllib.parse import parse_qs, quote, urlsplit
from zoneinfo import ZoneInfo

from coach import local_time, pictures, totp
from coach.access import still_see
from coach.changes import MODULE_NAMES, ago, clock, described, listed, when
from coach.changes import counted as _count, span as _span
from coach.consent import NOTICE, Part
from coach.errors import ApiError
from coach.glucose_notices import KINDS as ABOUT_GLUCOSE
from coach.limits import GuessLimit, TooManyGuesses
from coach.local_time import OwnTime
from coach.medicines import with_days
from coach.phones import RECORD_NAMES, SILENT, PhoneReport
from coach.push import is_allowed
from coach.schema import CADENCES, FULL, HOMES, SIMPLE, UNNAMED, utc_text
from coach.store import CAREGIVER, CHANGES, OWNER, OWNS, SESSION_KEPT, VIEWS, Caregiver, Preferences, Session, hashed
from coach.suggest import CONDITIONS

COOKIE = "coach_session"
# The app's own token, which the app gives its web view for the pages it opens. It works for as long as the phone is paired.
PHONE_COOKIE = "coach_phone"
# Where the browser is, which the script keeps up to date. Nothing goes by it until the person is asked.
ZONE_COOKIE = "coach_zone"
# How long the admin page stays open after a code, and without anyone opening one of its pages or sending one of its forms.
ADMIN_FOR = timedelta(hours=12)
ADMIN_IDLE = timedelta(minutes=10)
# How long the admin page lists that someone was let into a circle, or stopped seeing one.
ACCESS_LISTED = timedelta(days=14)
# The largest form taken, in bytes, and with a photo in it; the longest name.
FORM_MAX = 16 * 1024
PHOTO_MAX = 10 * 1024 * 1024
# The pages that are sent a photo.
TAKES_A_PHOTO = re.compile("/medicines/photo$|/lab-reports/(add|[0-9]{1,18}/pages)$")
NAME_MAX = 60
# How many typed names can be waiting for a link; more are asked to come back.
WAITING_MAX = 20
APP = "Family coach"
GET_APP = "Tap the button, then tap Install. If the phone asks whether to trust this, choose Allow."
# How often the page that follows a phone's setup looks again, in seconds.
FOLLOW_EVERY = 5
# The query with which an admin page opens itself again, so that it doesn't count as activity. SCRIPT knows it too.
AGAIN = "again"
# The apps whose readings can be named.
# What "usual" means while there are too few days of one weekday.
ANY_DAY = "Some days are compared with every day of the last 8 weeks, not just the same weekday."
APPS = {"com.sec.android.app.shealth": "Samsung Health", "com.google.android.apps.fitness": "Fitbit", "com.fitbit.FitbitMobile": "Fitbit",
        "com.withings.wiscale2": "Withings"}
# What each Home shows, as the choice says it.
HOME_SAYS = {SIMPLE: "Reminders and big buttons", FULL: "Everything on one screen"}

# The look of every page (#275), the same as the app's (`Theme.kt`, `Look.kt`): these colours and no others, one accent, and red only for
# problems and for deleting or stopping. `--back`: the page, on which each subject is a card (`--panel`). `--fill`: what is off or missing, and a box on a card.
# `main` is the container: under 12em its text is large for its width, so what stands side by side goes under each other.
# `.week`: the days of a chart under each other once the text is large, as the app does above 1.3x. In `ch`, which grows with the text in the
# app's web view; the `em` of a media query doesn't.
STYLE = """
:root{color-scheme:light dark;--back:light-dark(#f0f1f3,#0f1012);--panel:light-dark(#fff,#1d1e21);--ink:light-dark(#111,#f3f3ef);--soft:light-dark(#4d4d49,#b9b9b2);--hair:light-dark(#dcdee2,#36383d);--fill:light-dark(#e6e8eb,#2b2d31);--main:light-dark(#0b4fc4,#9dc0ff);--onmain:light-dark(#fff,#071d49);--stop:light-dark(#9c1c12,#ffb3a9);--in:min(1em,18px)}
*{box-sizing:border-box;min-width:0}
body{margin:0;padding:1em 16px 2em;background:var(--back);color:var(--ink);font:1.125rem/1.4 Roboto,system-ui,-apple-system,"Segoe UI",sans-serif;overflow-wrap:break-word}
main{max-width:32rem;margin:auto;display:flex;flex-direction:column;gap:1em;container-type:inline-size}
h1,h2,p,ul,form,fieldset{margin:0}
h1{font-size:1.55em;line-height:1.15;text-wrap:balance}
h2{font-size:1.1em;line-height:1.25;margin-top:.5em}
small{font-size:.89em;color:var(--soft);display:block}
a{color:var(--main)}
:focus-visible{outline:3px solid var(--main);outline-offset:3px}
button,input,select{font:inherit;color:inherit}
.b{display:flex;align-items:center;justify-content:center;width:100%;min-height:56px;border-radius:.6em;border:2px solid var(--main);background:var(--main);color:var(--onmain);font-weight:600;padding:.5em min(.8em,14px);text-align:center;text-decoration:none;cursor:pointer}
.b.o{background:none;color:var(--main)}
.b.x{background:none;border-color:var(--stop);color:var(--stop)}
.b.xx{background:var(--stop);border-color:var(--stop)}
.b:disabled{background:var(--fill);border-color:var(--fill);color:var(--soft)}
.back{align-self:flex-start;min-height:48px;display:flex;align-items:center;gap:.4em;font-weight:500;text-decoration:none}main>.back{order:-1}
.card,.rows,.tile,.bars,table,main>svg{background:var(--panel);border-radius:1.1em}
.rows{padding:0 var(--in)}
.r{display:flex;align-items:center;gap:.8em;border-bottom:1px solid var(--hair);padding:.75em 0;min-height:56px;color:inherit;text-decoration:none}
.rows>.r:last-child,.rows>:last-child>.r{border-bottom:0}
.r>span{flex:1}.r strong{display:block;font-weight:600}
a.r::after{content:"\\203a";font-size:1.5em;line-height:1;color:var(--soft)}
.r .b{width:auto;min-height:48px}
button.r{width:100%;border:0;border-bottom:1px solid var(--hair);background:none;font:inherit;text-align:left;cursor:pointer}
form{display:flex;flex-direction:column;gap:1em}
[hidden]{display:none!important}
fieldset{border:0;padding:0}fieldset,.ticks,.found{display:grid;gap:.7em}
legend,label.f{font-weight:600}legend{padding:0;margin-bottom:.35em}
input[type=text],input[type=time],input[type=date],input[type=file],select{display:block;width:100%;min-height:56px;font-size:1em;margin-top:.35em;border:2px solid var(--soft);border-radius:.6em;background:var(--panel);padding:.4em .6em;font-weight:400}
.c{display:flex;gap:min(.8em,14px);align-items:center;min-height:60px;border:2px solid var(--soft);border-radius:.6em;background:var(--panel);padding:.7em min(.8em,14px);cursor:pointer}
.c:has(:checked){border-color:var(--main)}
form:has([name=high_pressure]:not(:checked)) .ticks:has([name=high_pressure_wakes]){display:none}
.c input{flex:none;width:1.3em;height:1.3em;accent-color:var(--main)}
img{display:block;max-width:100%;height:auto}
.num{font-size:3em;line-height:1;font-weight:700;text-align:center;letter-spacing:.06em;padding:.3em 0}
.secret{font-family:ui-monospace,monospace;font-size:1.1em}
.card{padding:var(--in);display:flex;flex-direction:column;gap:.6em}
.card h2{font-size:1.4em;line-height:1.15;margin:0}
.card p{white-space:pre-wrap}
.box{background:var(--fill);border-radius:.6em;padding:min(.8em,14px);display:flex;flex-direction:column;gap:.3em}
table{border-collapse:separate;border-spacing:0;width:100%;font-size:.89em;padding:.35em var(--in)}
th,td{text-align:left;vertical-align:top;padding:.35em .5em .35em 0;border-bottom:1px solid var(--hair)}
tbody tr:last-child td{border-bottom:0}
svg{display:block;width:100%;height:auto}
main>svg{padding:var(--in);overflow:visible}
.i{display:inline-block;flex:none;width:1.2em;height:1.2em;vertical-align:-.2em;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
svg .mark{fill:var(--main)}svg .usual{stroke:currentColor;stroke-width:1.5}svg .axis{stroke:var(--soft);stroke-width:1}svg .trend{fill:none;stroke:var(--main);stroke-width:3}svg .goal{stroke:var(--soft);stroke-width:1.5;stroke-dasharray:6 5}svg text{fill:var(--soft);font-size:min(.75em,22px)}
.bars{padding:.5em var(--in)}
.bars div{display:grid;grid-template-columns:2.7em 1fr 3.8em;gap:.1em .5em;align-items:center;padding:.3em 0}
.bars.times div{grid-template-columns:2.7em 1fr 4.8em}.bars svg{height:1.15em}.bars b{font-weight:400;text-align:right}.bars small{grid-column:2/-1}.bars .part{fill:none;stroke:var(--soft);stroke-width:2;vector-effect:non-scaling-stroke}.bars .lo{stroke:var(--main)}
.bars.ranges{display:none}.bars.ranges div{grid-template-columns:auto 1fr}.bars.ranges svg{order:1;grid-column:1/-1}
.week{container-type:inline-size}@container(max-width:27ch){.bars.ranges{display:block}.ranges+.tile{display:none}}
.tile{display:flex;flex-direction:column;gap:.3em;padding:var(--in);color:inherit;text-decoration:none}
.tile .top{display:flex;flex-wrap:wrap;align-items:baseline;justify-content:space-between;gap:0 .8em}.tile b{font-size:1.9em;line-height:1.1}
.tile text{fill:currentColor}.tile .usual{stroke-width:2.5}svg .gap{fill:var(--fill)}svg .band{fill:var(--main);opacity:.13}.tile .out{fill:var(--panel);stroke:var(--main);stroke-width:2}.tile .second{fill:none;stroke:currentColor;stroke-width:2}.tile .ink{fill:currentColor}
.bad{color:var(--stop);font-weight:600}.r .bad,p.bad{display:flex;align-items:center;gap:.5em}
@container (max-width:30em){.wide text{font-size:22px}}
@container (max-width:12em){h1{font-size:1.25em}.card h2{font-size:1.2em}.num{font-size:1.9em}.tile b{font-size:1.5em}svg text{font-size:.6em}.bars div,.bars.times div{grid-template-columns:1fr auto}.bars svg{grid-row:2;grid-column:1/-1}.bars small{grid-column:1/-1}.r:has(.b){flex-wrap:wrap}.r:has(.b)>span{flex-basis:100%}.c{gap:10px;padding-inline:10px}table{display:block;overflow-x:auto}}
@page{margin:15mm}
@media print{:root{color-scheme:light;--back:#fff;--in:0}body{font-size:11pt;padding:0}main{max-width:none}.back,form,.b{display:none}h2,svg,tr{break-inside:avoid}h2{break-after:avoid}}
"""
# Shares or copies the link in #link, copies the report above a .copy button, says on #count how many boxes are ticked, tells a
# page the browser's time zone (in a cookie, then once more from the start), finds time zones as someone types, makes a chosen photo small
# enough to send, and signs the browser up for alerts. Sharing needs HTTPS; without it only copying is offered.
# An admin page (`_clears_itself`) goes to the code screen when no admin page was opened in this browser for a while: the tabs share
# the time, so one in use keeps the others. A page that opened itself again (AGAIN) isn't in use. It looks at the clock every second, as a timer stands still while the phone or computer sleeps.
SCRIPT = """
const link=document.getElementById('link'),share=document.getElementById('share'),copy=document.getElementById('copy');
if(link){
 if(navigator.share){share.hidden=false;share.onclick=()=>navigator.share({text:link.dataset.text+' '+link.value}).catch(()=>{})}
 copy.hidden=false;
 copy.onclick=async()=>{link.select();try{await navigator.clipboard.writeText(link.value)}catch{document.execCommand('copy')}copy.textContent='Copied'};
}
for(const b of document.querySelectorAll('.copy')){
 b.hidden=false;
 b.onclick=()=>{getSelection().selectAllChildren(b.parentNode.querySelector('p'));document.execCommand('copy');b.textContent='Copied'};
}
const print=document.getElementById('print');
if(print){print.hidden=false;print.onclick=()=>window.print();onload=()=>window.print()}
const count=document.getElementById('count');
if(count){
 const boxes=[...document.querySelectorAll('[type=checkbox]')],say=()=>{const n=boxes.filter(b=>b.checked).length;
  count.textContent=n?`Turn on ${n} ${n===1?'feature':'features'}`:'Leave them all off'};
 for(const b of boxes)b.onchange=say;
 say();
 onpageshow=say;
}
if(document.getElementById('zone')){
 const cookie='coach_zone='+Intl.DateTimeFormat().resolvedOptions().timeZone,has=()=>document.cookie.split('; ').includes(cookie);
 // Only when it has just changed, so a browser that keeps no cookies doesn't go on loading.
 if(!has()){document.cookie=cookie+';path=/;max-age=2592000;samesite=lax';if(has())location.reload()}
}
const find=document.getElementById('find');
if(find){
 const all=[...document.querySelectorAll('[data-find]')],plain=t=>t.normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase().trim(),
  say=()=>{const q=plain(find.value);let n=0;
   for(const l of all){const hit=q?l.dataset.find.includes(q):'common' in l.dataset;n+=hit;l.hidden=!hit&&!l.querySelector('input').checked}
   document.getElementById('find-none').hidden=n>0};
 find.closest('label').hidden=false;
 find.oninput=say;
 // It would send the form with the zone picked before.
 find.onkeydown=e=>{if(e.key==='Enter')e.preventDefault()};
 addEventListener('pageshow',say);
 say();
}
const photo=document.getElementById('photo'),preview=document.getElementById('preview');
if(photo){
 const send=photo.form.querySelector('button');
 let latest=0;
 // A second tap would send it twice. Coming back to the page allows it again.
 photo.form.onsubmit=()=>{setTimeout(()=>{send.disabled=true})};
 addEventListener('pageshow',()=>{send.disabled=false});
 photo.onchange=async()=>{
 const mine=++latest;
 send.disabled=true;
 try{
  const f=photo.files[0],i=await createImageBitmap(f,{imageOrientation:'from-image'}),long=Math.max(i.width,i.height),short=Math.min(i.width,i.height),
   // A long screenshot stays wide enough to read; no canvas gets larger than a phone can draw.
   k=Math.min(1,Math.max(2000/long,1100/short),Math.sqrt(12e6/(long*short))),c=document.createElement('canvas'),g=c.getContext('2d');
  c.width=i.width*k;c.height=i.height*k;
  // What is see-through would turn black.
  g.fillStyle='#fff';g.fillRect(0,0,c.width,c.height);g.drawImage(i,0,0,c.width,c.height);
  const b=await new Promise(r=>c.toBlob(r,'image/jpeg',.85)),t=new DataTransfer();
  if(mine!==latest)return;
  t.items.add(new File([b],'photo.jpg',{type:'image/jpeg'}));photo.files=t.files;
  if(preview){preview.src=URL.createObjectURL(b);preview.hidden=false}
 }catch{if(mine===latest&&preview)preview.hidden=true}
 if(mine===latest)send.disabled=false;
 };
}
const push=document.getElementById('push');
if(push){
 const say=id=>{for(const p of ['push-blocked','push-none'])document.getElementById(p).hidden=p!==id};
 if(!('serviceWorker' in navigator&&'PushManager' in window&&'Notification' in window)){push.hidden=true;say('push-none')}
 push.onclick=async()=>{
  try{
   if(await Notification.requestPermission()!=='granted')return say('push-blocked');
   await navigator.serviceWorker.register('/push.js');
   const m=(await navigator.serviceWorker.ready).pushManager,old=await m.getSubscription();
   if(old)await old.unsubscribe();
   const s=await m.subscribe({userVisibleOnly:true,applicationServerKey:push.dataset.key}),f=document.getElementById('push-form');
   f.elements.endpoint.value=s.endpoint;f.submit();
  }catch{say('push-blocked')}
 };
}
const idle=Number(document.body.dataset.idle);
if(idle){
 if(location.search!=='?again')localStorage.setItem('admin-used',Date.now());
 const look=()=>{
  if(Date.now()-localStorage.getItem('admin-used')<idle)return;
  clearInterval(looking);
  // At once: the code screen may take a while, or not come at all without a connection.
  document.body.hidden=true;
  location.replace('/admin/code');
 },looking=setInterval(look,1000);
 addEventListener('pageshow',look);
 document.addEventListener('visibilitychange',look);
}
"""
# What runs when an alert arrives, also with the page closed. The message is empty (`coach/push.py`); these are the words.
PUSH_SCRIPT = """
addEventListener('push',e=>e.waitUntil(registration.showNotification('There\u2019s an alert for you',{tag:'alert',renotify:true})));
addEventListener('notificationclick',e=>{e.notification.close();e.waitUntil(clients.openWindow('/'))});
"""
_allowed = lambda text: "'sha256-" + base64.b64encode(hashlib.sha256(text.encode()).digest()).decode() + "'"
HEADERS = (
    ("Content-Type", "text/html; charset=utf-8"),
    ("Cache-Control", "no-store"),
    # A link's secret is in the address. "no-referrer" would hide our own pages' origin from `_same_site` too.
    ("Referrer-Policy", "same-origin"),
    ("X-Content-Type-Options", "nosniff"),
    ("X-Robots-Tag", "noindex"),
    ("Content-Security-Policy", f"default-src 'none'; img-src 'self' blob:; worker-src 'self'; manifest-src 'self'; style-src {_allowed(STYLE)}; script-src {_allowed(SCRIPT)};"
                                " form-action 'self'; base-uri 'none'; frame-ancestors 'none'"),
)


@dataclass(frozen=True)
class Page:
    status: int
    html: str | bytes  # bytes: a picture, or files to save
    headers: tuple = HEADERS


@dataclass
class Visit:
    """One request: the form it sent, who sent it, and the cookie to answer with."""
    path: str
    form: dict[str, str]
    caller: str
    browser: str
    host: str
    token: str = ""
    session: Session | None = None
    phone_of: int | None = None  # whose app opened the page inside itself
    photo: tuple[bytes, str] | None = None  # one the form sent, and its type
    query: str = ""
    zone: str | None = None  # the time zone the browser says it is in
    cookies: list[tuple[str, str]] = field(default_factory=list)

    @property
    def person(self) -> int | None:
        """Who it is, for a circle's pages. The admin page asks for a `session`."""
        return self.session.person_id if self.session else self.phone_of


class Stop(Exception):
    """Answers with this page instead."""

    def __init__(self, page: Page):
        super().__init__(page.status)
        self.page = page


class Web:
    def __init__(self, coach, people_routes: tuple, cards):
        """`people_routes`: PEOPLE_ROUTES, and those of `coach/medicine_pages.py` and the other modules like it. `cards`: makes the
        cards of the open alerts for a person (`coach/alert_pages.py`)."""
        self._cards = cards
        self._coach, self._people_routes = coach, people_routes
        self._store = coach.store
        # Each its own count: wrong links don't stop a phone from pairing, nor requests a sign-in.
        self._links, self._codes, self._asks = (GuessLimit(coach.clock) for _ in range(3))
        # The latest authenticator step each admin used, so a code seen over a shoulder can't be used again. A restart
        # forgets them, so codes from before it don't count either.
        self._steps: dict[int, int] = {}
        self._started = totp.step(coach.clock())
        # When each browser last used the admin page, by its session's hash. A restart forgets them, which asks for a code again.
        self._admin_used: dict[str, datetime] = {}

    @staticmethod
    def has(path: str) -> bool:
        """Whether a path is a web page rather than the app's API."""
        return path in ("/", "/ask", "/sign-out", "/admin", "/privacy", "/read", "/preferences", "/time", "/time/pick", "/get-alerts", "/push.js", "/app.webmanifest") or path.startswith(("/in/", "/join/", "/move/", "/start/", "/admin/", "/people/"))

    def largest(self, path: str, headers) -> int:
        """The largest body to read for a page: a photo only from someone who is signed in."""
        signed_in = lambda: (self._store.visit(hashed(_cookie(headers, COOKIE)), self._coach.clock())
                             or self._store.phone(hashed(_cookie(headers, PHONE_COOKIE))))
        return PHOTO_MAX if TAKES_A_PHOTO.search(path) and signed_in() else FORM_MAX

    def handle(self, method: str, target: str, headers, body: bytes | None, caller: str) -> Page:
        """Answers one request. `body` None: it was too large to read."""
        url = urlsplit(target)
        visit = Visit(url.path, {}, caller, browser_of(headers.get("User-Agent") or ""), headers.get("Host") or "", query=url.query)
        try:
            if body is None:
                raise Stop(_page(413, "That picture is too large" if TAKES_A_PHOTO.search(url.path) else "That was too much text"))
            if method == "POST":
                if not _same_site(headers):
                    raise Stop(_page(403, "This page can only be used from its own site"))
                kind = headers.get("Content-Type") or ""
                visit.form, visit.photo = _with_photo(kind, body) if kind.startswith("multipart/form-data") else (_form(body), None)
            visit.token = _cookie(headers, COOKIE)
            visit.zone = local_time.known(_cookie(headers, ZONE_COOKIE))
            visit.session = self._store.visit(hashed(visit.token), self._coach.clock()) if visit.token else None
            if visit.session:
                self._keep_cookie(visit)
            elif phone := self._store.phone(hashed(_cookie(headers, PHONE_COOKIE))):
                person, read_only = phone
                visit.phone_of = None if read_only else person
            page = self._answer(method, visit)
        except Stop as e:
            page = e.page
        except TooManyGuesses as e:
            minutes = -(-e.wait // timedelta(minutes=1))
            page = _page(429, "Too many tries", _p(f"Wait {_count(minutes, 'minute')}, then try again."))
        return Page(page.status, page.html, (*page.headers, *visit.cookies))

    def _answer(self, method: str, visit: Visit) -> Page:
        if visit.path == "/admin" or visit.path.startswith("/admin/"):
            return self._admin(method, visit)
        if visit.path.startswith("/people/"):
            return self._people(method, visit)
        if visit.path.startswith("/in/"):
            secret = visit.path.removeprefix("/in/")
            return self._sign_in(visit, secret) if method == "POST" else self._open_link(visit, secret)
        if visit.path.startswith("/join/"):
            secret = visit.path.removeprefix("/join/")
            return self._join(visit, secret) if method == "POST" else self._invitation(visit, secret)
        if method == "GET" and visit.path.startswith("/move/"):
            return self._new_phone(visit, visit.path.removeprefix("/move/"))
        if method == "GET" and visit.path.startswith("/start/"):
            return self._first_phone(visit, visit.path.removeprefix("/start/"))
        match method, visit.path:
            case "GET", "/":
                return self._your_people(visit)
            case "GET", "/privacy":
                return _privacy(NOTICE)
            case "GET", "/ask":
                return self._who_are_you()
            case "POST", "/ask":
                return self._ask(visit)
            case "POST", "/read":
                return self._read(visit)
            case "GET", "/preferences":
                return self._preferences_page(visit)
            case "POST", "/preferences":
                return self._save_preferences(visit)
            case "GET", "/time":
                return self._time_page(visit)
            case "POST", "/time":
                return self._answer_time(visit)
            case "GET", "/time/pick":
                return self._pick_time_page(visit)
            case "POST", "/time/pick":
                return self._pick_time(visit)
            case "GET", "/get-alerts":
                return self._alerts_page(visit)
            case "POST", "/get-alerts":
                return self._get_alerts(visit)
            case "GET", "/push.js":
                return Page(200, PUSH_SCRIPT, (("Content-Type", "text/javascript; charset=utf-8"), ("Cache-Control", "no-cache")))
            case "GET", "/app.webmanifest":
                return self._manifest(visit)
            case "POST", "/sign-out":
                self._store.end_session(hashed(visit.token))
                self._set_cookie(visit, "", timedelta())
                return _go("/")
        raise _missing()

    # Signing in -----------------------------------------------------------------------

    def _open_link(self, visit: Visit, secret: str) -> Page:
        """What a sign-in link opens. Opening changes nothing: chat apps open links to preview them."""
        found = self._store.link(hashed(secret), self._coach.clock())
        if not found or found[1]:
            if visit.session and self._store.has_place(visit.session.person_id):
                # Also what an iPhone's Home Screen opens every time after the first (`_manifest`).
                return _go("/")
            return self._stopped(secret)
        # The account name is for the admin only, so only a name every circle agrees on.
        names = self._store.names(found[0])
        return _page(200, f"Hello, {names.pop()}" if len(names) == 1 else "Hello",
                     _p("Sign in to the family coach in this browser."), _button(f"/in/{secret}", "Sign in"),
                     _small("You stay signed in until you haven’t visited for 30 days."),
                     _link("/privacy", "Privacy notice"), title=APP)

    def _stopped(self, secret: str) -> Page:
        return _page(410, "This link has stopped working", _p("Each link works once, for 2 days."),
                     _button("/ask", "Ask for a new link", link=secret))

    def _sign_in(self, visit: Visit, secret: str) -> Page:
        token = secrets.token_urlsafe(32)
        if not self._store.sign_in(hashed(secret), hashed(token), visit.browser, self._coach.clock()):
            # Only wrong links are counted. A right one always works: it can't be guessed, and one address may be many people.
            self._links.guess(visit.caller, lambda: False)
            return self._stopped(secret)
        # One session per browser. Alerts turned on in the old one go on, if it was the same person.
        self._store.replace_session(hashed(visit.token), hashed(token))
        visit.token = token
        self._keep_cookie(visit)
        session = self._store.visit(hashed(token), self._coach.clock())
        return _go("/admin" if session and self._store.is_admin(session.person_id) else "/")

    def _keep_cookie(self, visit: Visit) -> None:
        self._set_cookie(visit, visit.token, SESSION_KEPT)

    def _set_cookie(self, visit: Visit, value: str, lasts: timedelta) -> None:
        secure = "; Secure" if (self._coach.url or "").startswith("https:") else ""
        visit.cookies = [("Set-Cookie", f"{COOKIE}={value}; Path=/; Max-Age={int(lasts.total_seconds())}; HttpOnly;"
                                        f" SameSite=Lax{secure}")]

    def _your_people(self, visit: Visit) -> Page:
        if visit.session is None:
            return _signed_out()
        person = visit.session.person_id
        told = [self._glucose_card(notice, circle, person) if kind in ABOUT_GLUCOSE else
                _card(*self._told(text, circle, person), self._cant_show(circle, person) if kind == "digest" else "", _button("/read", "OK", "o", id=notice))
                for notice, text, circle, kind in self._store.notices(person, self._coach.clock())]
        if told and not self._store.has_place(person):
            return _page(200, APP, *told)
        places, waiting = self._store.places(person), self._store.waiting_for(person)
        asked = [part for name in waiting for part in (
            _p(f"{name}’s phone is asking them to allow you. You can’t see anything until they do."),
            _p("If it takes long, give them a call."), _link("/", "Check again"))]
        admin = self._store.is_admin(person)
        if waiting and not places and not admin:
            return _page(200, f"Waiting for {listed(waiting)}", *told, self._time_card(visit, person), *asked)
        cares, alerts = any(not own for *_, own in places), self._coach.alerts_for(person)
        # Whoever an alert is about has that as their card, with their time on it.
        has_alert = {a["circle"] for a in alerts}
        people = [self._person_card(circle, name, person) for circle, name, own in places if not own and circle not in has_alert]
        rows = [part for circle, name, own in places if own or circle in has_alert for part in self._person_rows(circle, name, own)]
        rows += [_row("Get alerts on this phone", "", "/get-alerts")] if cares and not self._store.gets_alerts(hashed(visit.token)) else []
        rows += [_row("My preferences", "Your time, quiet hours and summaries", "/preferences")] if cares else []
        return _page(200, "Your people", *self._cards(self, alerts), *told, self._time_card(visit, person), *people,
                     _rows(*rows) if rows else "" if people else _p("Nobody is sharing their health data with you now."),
                     *([_h2(f"Waiting for {listed(waiting)}"), *asked] if waiting else []),
                     _link("/admin", "Admin page") if admin else "",
                     _button("/sign-out", "Sign out of this browser", "o"))

    def _person_card(self, circle: int, name: str, person: int) -> str:
        """Someone whose data a caregiver sees, and there is no alert about that they are told of. One they aren't told of only leaves "No alerts" out."""
        there = self._coach.circle(circle)
        apart = there.apart(person)
        return _card(_with_sign("h2", name, f"/people/{circle}") if there.notifications_off.shows else _h2(name), *([_p(apart.said(name)) if not apart.is_same else "", _p("No alerts.") if there.alerts.is_quiet() else ""] if there.data.agreed else []),
                     _link(f"/people/{circle}", f"Open {name}"))

    def _person_rows(self, circle: int, name: str, own: bool) -> list[str]:
        """The same for one's own circle, or for someone who has an alert as their card."""
        path = f"/people/{circle}"
        if own or not self._coach.circle(circle).notifications_off.shows:
            return [_row(name, "Your own" if own else "", path)]
        return [_row(name, "", path, sign=_BELL_OFF), _row(_are_off(name), "", f"{path}/notifications")]

    def _glucose_card(self, notice: int, circle: int, person: int) -> str:
        """The approved wireframes `gn-list` and `gn-high` (#327). Nobody says they'll check, and the others aren't told who has seen it."""
        said = self._coach.circle(circle).glucose_notices.said(notice, person)
        return _card(_h2(said["title"]), *map(_p, said["about"]), _small(said["whose_times"]) if said["whose_times"] else "",
                     _link(f"/people/{circle}/glucose", "See the glucose chart"), _button("/read", "OK", "o", id=notice))

    def _cant_show(self, circle: int, person: int) -> str:
        """The last line of a summary about medicines, while notifications are off on the owner's phone. Not stored with it, so it goes as
        soon as they are on."""
        if not self._coach.circle(circle).notifications_off.shows_card(person):
            return ""
        return _p(f"{cant_show(self._store.owner_name(circle, person))}. Notifications are turned off.")

    def _told(self, text: str, circle: int, person: int) -> list[str]:
        """Something a caregiver is told, and whose the times in it are, if it has any. Its days are the owner's, so they are named when it is
        another day for the two. Someone who can't see the circle any more isn't told what time it is there."""
        if CAREGIVER not in self._store.roles(person, circle):
            return [_p(with_days(text, self._coach.clock().astimezone(ZoneInfo(self._store.preferences(person).time_zone)).date()))]
        apart = self._coach.circle(circle).apart(person)
        return [_p(with_days(text, apart.there.date(), apart.is_other_day)),
                "" if apart.is_same or not re.search("[0-9] [ap]m", text) else _small(f"Times are where {self._store.owner_name(circle, person)} is.")]

    def _read(self, visit: Visit) -> Page:
        """OK to something they were told. For someone with nothing left to see, the last one also signs them out."""
        if visit.session is None:
            return _signed_out()
        person = visit.session.person_id
        self._store.notice_read(_number(visit.form.get("id")), person, self._coach.clock())
        if self._store.has_place(person) or self._store.notices(person, self._coach.clock()):
            # Back to the owner's page, if the line was on that.
            circle = _number(visit.form.get("circle"))
            return _go(f"/people/{circle}" if CAREGIVER in self._store.roles(person, circle) else "/")
        self._store.sign_out_everywhere(person)
        self._set_cookie(visit, "", timedelta())
        return _page(200, APP, _p("Nobody is sharing their health data with you now. You can close this page."))

    # Where a caregiver is (#93): nothing changes it but their answer

    def _whose_time(self, visit: Visit) -> tuple[int, OwnTime]:
        """The caregiver a page about their time is for, also one who is still waiting to be let in, and what is known. An owner whose phone
        keeps it right isn't asked."""
        if visit.session is None:
            raise Stop(_signed_out())
        person = visit.session.person_id
        if not self._sees_their_time(person):
            raise _missing()
        own = self._store.own_time(person)
        if own.is_on_phone:
            raise Stop(_go("/"))
        return person, own

    def _sees_their_time(self, person: int) -> list[str]:
        """Who can see a caregiver's time, or will once they let them in: the owners, by the caregiver's names for them."""
        return [name for _, name in self._cares_for(person)] + self._store.waiting_for(person)

    def _time_card(self, visit: Visit, person: int) -> str:
        """On "Your people": asks someone who joined before there was a question, or didn't answer it, and whoever's browser is somewhere
        else now."""
        own, now = self._store.own_time(person), self._coach.clock()
        if own.is_on_phone or not self._sees_their_time(person):
            return ""
        if visit.zone and not own.is_confirmed:
            return _ASKS_ZONE + _card(_h2(self._is_it(visit.zone)), *self._confirm_time(visit, person, own))
        if visit.zone and own.asks_about(visit.zone, now):
            new, old = local_time.city(visit.zone), local_time.city(own.zone)
            said = (f"It’s {local_time.time_in(own.zone, now)} in both now, but not all year." if local_time.is_same_now(visit.zone, own.zone, now) else
                    f"It’s {local_time.with_day(visit.zone, own.zone, now, ' there')}, and {local_time.time_in(own.zone, now)} in {old}.")
            return _ASKS_ZONE + _card(_h2(f"Are you on {new} time now?"), _p(said), _p(f"Your quiet hours go by {old} time."),
                                      _button("/time", f"Yes, use {new} time", answer="yes", zone=visit.zone),
                                      _button("/time", f"No, keep {old} time", "o", answer="keep", zone=visit.zone))
        return _ASKS_ZONE

    def _is_it(self, zone: str) -> str:
        return f"Is it {local_time.time_in(zone, self._coach.clock())} where you are?"

    def _confirm_time(self, visit: Visit, person: int, own: OwnTime) -> list[str]:
        """What stands under "Is it 8:40 am where you are?"."""
        names = self._sees_their_time(person)
        return [_p(f"{_device(visit.browser)} is on {local_time.city(visit.zone)} time. Your quiet hours go by it."), _form_to(
            "/time", _show_time(own.is_shown, f"{listed(names)} {'sees' if len(names) == 1 else 'see'} what time it is for you, so they can pick a good"
                                              " moment to call. They don’t see where you are."),
            '<button class="b" name="answer" value="yes">Yes, that’s right</button><button class="b o" name="answer" value="other">No, choose another</button>',
            zone=visit.zone, asked=1)]

    def _time_page(self, visit: Visit) -> Page:
        """Right after joining."""
        person, own = self._whose_time(visit)
        if own.is_confirmed:
            return _go("/")
        if visit.zone is None:
            return self._pick_time_page(visit)
        return _page(200, self._is_it(visit.zone), _ASKS_ZONE, *self._confirm_time(visit, person, own))

    def _answer_time(self, visit: Visit) -> Page:
        person, _ = self._whose_time(visit)
        form, zone = visit.form, local_time.known(visit.form.get("zone", ""))
        if zone is None or form.get("answer") not in ("yes", "keep", "other"):
            raise _refused("That can’t be right")
        if form["answer"] == "other":
            # Nothing is kept until they have chosen, so what they ticked goes along.
            return _go(f"/time/pick?show={int('show_time' in form)}")
        if form["answer"] == "keep":
            self._store.keep_time_zone(person, zone)
            return _go("/")
        with self._store.transaction():
            self._store.set_time_zone(person, zone)
            if "asked" in form:
                self._store.set_show_time(person, "show_time" in form)
        return _go("/")

    def _pick_time_page(self, visit: Visit) -> Page:
        """Every time zone, with its time now. `show` in the address: they come from the question, with "Show my time" ticked or not."""
        _, own = self._whose_time(visit)
        asked, now = parse_qs(visit.query).get("show", [""])[0], self._coach.clock()
        here = own.zone if own.is_confirmed else visit.zone
        listed_now = list(local_time.choices())
        if here and here not in listed_now:
            listed_now.insert(0, here)
        said = lambda zone: f"It’s {local_time.with_day(zone, here or zone, now, ' there')}" + (f". Also {listed(also)}" if (also := local_time.ALSO.get(zone)) else "")
        options = [_choice("zone", z, local_time.city(z), said(z), z == here).replace(
            "<label", f'<label data-find="{escape(" ".join((local_time.city(z), *local_time.ALSO.get(z, ()))).lower())}"'
                      f'{" data-common" if z in local_time.COMMON else ""}', 1) for z in listed_now]
        is_asked = not own.is_confirmed
        return _page(200, "Where are you?", _back("/time") if is_asked else _back("/preferences", "My preferences"), _ASKS_ZONE, _form_to(
            "/time/pick", _input("find", "Find a big city in your time zone", id="find", placeholder="For example, Paris").replace("<label", "<label hidden", 1),
            f'<div class="found" role="radiogroup" aria-label="Time zone">{"".join(options)}</div>',
            '<p id="find-none" hidden>We can’t find that one. Try a bigger city near you.</p>', _submit("Use this time" if is_asked else "Save"),
            **({"show": asked} if is_asked and asked in ("0", "1") else {})))

    def _pick_time(self, visit: Visit) -> Page:
        person, own = self._whose_time(visit)
        zone = local_time.known(visit.form.get("zone", ""))
        if zone is None:
            raise _refused("Pick a city")
        # They know where their browser is, and chose this: it isn't a reason to ask again.
        elsewhere = visit.zone if visit.zone and not local_time.is_same_all_year(visit.zone, zone, self._coach.clock()) else None
        with self._store.transaction():
            self._store.set_time_zone(person, zone, elsewhere)
            if visit.form.get("show") in ("0", "1"):
                self._store.set_show_time(person, visit.form["show"] == "1")
        return _go("/preferences" if own.is_confirmed else "/")

    # Preferences, and getting alerts

    def _a_caregiver(self, visit: Visit) -> int:
        if visit.session is None:
            raise Stop(_signed_out())
        if all(own for *_, own in self._store.places(visit.session.person_id)):
            raise _missing()
        return visit.session.person_id

    def _preferences_page(self, visit: Visit) -> Page:
        return self._preferences_form(self._a_caregiver(visit), "/preferences", _back("/", "Your people"))

    def _save_preferences(self, visit: Visit) -> Page:
        return self._save_preferences_of(visit, self._a_caregiver(visit), "/preferences", _back("/", "Your people")) or _go("/")

    def _owner_preferences_page(self, visit: Visit, place: "Place") -> Page:
        came = _came_from(visit)
        return self._preferences_form(place.person, f"{place.path}/preferences", _back(_before(place, came)), came=came)

    def _save_owner_preferences(self, visit: Visit, place: "Place") -> Page:
        before = _before(place, _came_from(visit))
        return self._save_preferences_of(visit, place.person, f"{place.path}/preferences", _back(before)) or _go(before)

    def _cares_for(self, person: int) -> list[tuple[int, str]]:
        """The circles someone is a caregiver in: (its id, their name for its owner)."""
        return [(circle, name) for circle, name, own in self._store.places(person) if not own]

    def _preferences_form(self, person: int, path: str, back: str, problem: str = "", came: str = "") -> Page:
        """One person's preferences, whichever page they opened: summaries and alerts are asked of caregivers only. `came`: see `_came_from`."""
        now, others = self._store.preferences(person), self._cares_for(person)
        time = lambda name, label, value: (f'<label class="f">{label}<input type="time" name="{name}" value="{escape(value or "")}"></label>')
        wakes = [_tick(f"wake{c}", f"Wake me for alerts about {name}", checked=bool((there := self._store.caregiver(c, person)) and there.wake_me))
                 for c, name in others]
        hours = ["In your time, not theirs. Alerts wait until they end, unless you marked one “wake me”. Leave both empty for no quiet hours." if others else
                 "The times are where you are now. Leave both empty for no quiet hours."]
        own = self._store.own_circle(person)
        medication = self._coach.circle(own).medication if own is not None else None
        if own is not None:
            hours.append("A medicine due in them makes a sound only if whoever added it said it may, or if it was added before anyone was"
                         " asked. Your other reminders don’t follow them: they come as before.")
        due = [(m, listed([clock(t) for t in times])) for m, times in (medication.in_quiet_hours() if medication else ())]
        return _page(400 if problem else 200, "My preferences", back, _p(problem, "bad") if problem else "", _form_to(
            path, *(self._your_time(person) if others else []), _group("How messages reach you", _choice("voice", 1, "Text and voice", "Messages can speak", now.voice),
                         _choice("voice", 0, "Text only", "Nothing speaks", not now.voice)),
            _p("For now, only medicine reminders speak, if you haven’t answered them.") if own is not None else "",
            _h2("Quiet hours"), time("quiet_start", "Quiet from", now.quiet_start), time("quiet_end", "Quiet until", now.quiet_end),
            _p(" ".join(hours)),
            _points([f"{m.full_name}, {at}: {'makes a sound' if m.quiet_sound else 'no sound, only shown'}" for m, at in due]) if due else "",
            *([_ticks("Wake me", *wakes),
               _group("Show me a summary", *(_choice("cadence", c, text, checked=c == now.digest_cadence) for c, text in (
                   ("daily", "Every day"), ("few_days", "Every few days"), ("weekly", "Every week"))))] if others else []),
            _submit("Save"), **({"asked": "time"} if others else {}), **_hidden(came)),
            _rows(*(_row(f"Alerts about {name}", "Which ones you get", f"/people/{c}/alerts") for c, name in others)) if others else "")

    def _your_time(self, person: int) -> list[str]:
        """A caregiver's time zone, unless their own phone keeps it right, and whether owners see their time."""
        own = self._store.own_time(person)
        return [_h2("Your time"), "" if own.is_on_phone else _rows(
                    _row(f"{local_time.city(own.zone)} time", f"It’s {local_time.time_in(own.zone, self._coach.clock())} now. Tap to change", "/time/pick")
                    if own.is_confirmed else _row("Your time zone", "Not set yet. Tap to set it", "/time")),
                _show_time(own.is_shown, "The people whose data you see can see what time it is for you. They don’t see where you are.")]

    def _save_preferences_of(self, visit: Visit, person: int, path: str, back: str) -> Page | None:
        """Saves what the form of `_preferences_form` sent; the form again if the times can't be right."""
        form, now, others = visit.form, self._store.preferences(person), self._cares_for(person)
        start, end = (form.get(name, "") for name in ("quiet_start", "quiet_end"))
        # Not asked of an owner who cares for nobody, and a page opened before there was a choice of voice doesn't send one.
        cadence, voice = form.get("cadence", now.digest_cadence), form.get("voice", str(int(now.voice)))
        if cadence not in CADENCES or voice not in ("0", "1") or not all(re.fullmatch("(([01][0-9]|2[0-3]):[0-5][0-9])?", t, re.ASCII) for t in (start, end)):
            raise _refused("That can’t be right")
        if bool(start) != bool(end) or start and start == end:
            return self._preferences_form(person, path, back, "Give both times, or neither. They must differ.", _came_from(visit))
        self._store.set_preferences(person, Preferences(now.time_zone, start or None, end or None, cadence, voice == "1"))
        if others and form.get("asked") == "time":
            self._store.set_show_time(person, "show_time" in form)
        for circle, _ in others:
            self._store.set_wake_me(circle, person, f"wake{circle}" in form)
        own = self._store.own_circle(person)
        if own is None:
            return None
        medication = self._coach.circle(own).medication
        medication.changed()
        # Due in quiet hours that weren't there when it was added: without a word, it would have stopped making a sound.
        asked = [m for m, _ in medication.in_quiet_hours() if m.quiet_sound is None]
        return _page(200, "These medicines won’t make a sound", back, _p("They’re due in your quiet hours, so they’re only shown on the"
                                                                         " screen then. Tap one to let it make a sound."),
                     _rows(*(_row(m.full_name, m.when, f"/people/{own}/medicines/{m.id}") for m in asked))) if asked else None

    def _alerts_page(self, visit: Visit) -> Page:
        person, sender = self._a_caregiver(visit), self._coach.web_push
        back = _back("/", "Your people")
        if sender is None:
            return _page(200, "Alerts on this phone", back, _p("This server can’t send alerts. They’re on the first page when you open it."))
        words = _p("An alert only says there is one. It never shows a name, medicine or reading.")
        on_iphone = bool(re.search("iPhone|iPad", visit.browser))
        cant = "The button to turn them on shows here once you’ve opened Coach from your Home Screen." if on_iphone else "This browser can’t get alerts."
        turn_on = [f'<button class="b" id="push" data-key="{escape(sender.public_key)}">Turn on alerts</button>',
                   f'<p class="bad" id="push-blocked" hidden>{_WARN}This phone doesn’t allow alerts from this page. Allow notifications for it in the'
                   ' browser’s settings, then try again.</p><p id="push-none" hidden>' + cant + '</p>',
                   _form_to("/get-alerts", '<input type="hidden" name="endpoint">').replace("<form", '<form id="push-form"')]
        if not on_iphone:
            return _page(200, "Get alerts on this phone", back, words, *turn_on)
        # Safari allows alerts only for a page opened from the Home Screen, which starts signed out: the link in the manifest signs it in.
        secret = self._coach.new_sign_in_link(person)
        return _page(200, "Get alerts on this iPhone", back, "<ol><li>Tap Share at the bottom of Safari.</li><li>Tap “Add to Home Screen”,"
                     " then Add.</li><li>Open Coach from your Home Screen, sign in, and come back to this page to tap “Turn on alerts”.</li></ol>",
                     words, *turn_on, head=f'<link rel="manifest" href="/app.webmanifest?in={secret}">')

    def _get_alerts(self, visit: Visit) -> Page:
        person, endpoint = self._a_caregiver(visit), visit.form.get("endpoint", "")
        if self._coach.web_push is None or not is_allowed(endpoint):
            return _page(400, "This browser can’t get alerts here", _back("/get-alerts"), _p("Use Chrome, Safari or Samsung Internet."))
        self._store.subscribe(person, endpoint, hashed(visit.token), self._coach.clock())
        return _page(200, "Alerts are on for this phone", _p("They come at any hour, unless you set quiet hours."),
                     _link("/preferences", "Set quiet hours"), _link("/", "Your people"))

    def _manifest(self, visit: Visit) -> Page:
        """What "Add to Home Screen" reads. `in`: the secret of a sign-in link for whoever's page it was; it only goes back to who sent it."""
        secret = parse_qs(visit.query).get("in", [""])[0]
        start = f"/in/{secret}" if re.fullmatch(r"[\w-]{20,100}", secret, re.ASCII) else "/"
        return Page(200, json.dumps({"name": APP, "short_name": "Coach", "id": "/", "start_url": start, "scope": "/", "display": "standalone"}),
                    (("Content-Type", "application/manifest+json"), ("Cache-Control", "no-store")))

    # An owner's invitation

    def _invitation(self, visit: Visit, secret: str) -> Page:
        """What an invitation opens. Opening changes nothing, as with a sign-in link. It names the owner and nobody else."""
        circle = self._store.invited_to(hashed(secret), self._coach.clock())
        if circle is None:
            return self._invitation_stopped(visit)
        owner = self._store.owner_name(circle, -1)
        return _page(200, f"{owner} has invited you", _p(f"{owner} wants to share their health data with you. They will be asked"
                                                         " to allow it after you join."),
                     _ASKS_ZONE, _form_to(f"/join/{secret}", _input("name", "Your name", autocomplete="name"), _submit("Join")),
                     _small("You stay signed in on this browser until you haven’t visited for 30 days."),
                     _link("/privacy", "Privacy notice"), title=APP)

    def _invitation_stopped(self, visit: Visit) -> Page:
        return _page(410, "This invitation has stopped working", _p("Each one works once, for 2 days. Ask for a new one from"
                                                                    " the person who sent it."),
                     _link("/", "Your people") if visit.session else "")

    def _join(self, visit: Visit, secret: str) -> Page:
        person = visit.session.person_id if visit.session else None
        # Also asked of someone signed in: the owner sees it, in case the link reached the wrong person.
        name = _name(visit.form.get("name"))
        if not name and self._store.invited_to(hashed(secret), self._coach.clock()):
            raise _refused(f"Your name is needed, at most {NAME_MAX} characters")
        try:
            joined = self._coach.access.join(secret, person, name)
        except ValueError:
            circle = self._store.invited_to(hashed(secret), self._coach.clock())
            mine = self._store.own_circle(person) == circle
            return _page(400, "This is your own invitation" if mine else "You’re in this circle already",
                         _p("Send it to the person you want to add." if mine else "The invitation still works for someone else."),
                         _link("/", "Your people"))
        if joined is None:
            # Counted as wrong links are.
            self._links.guess(visit.caller, lambda: False)
            return self._invitation_stopped(visit)
        # Joining with nothing else left ends older sessions, this one too.
        if not (visit.session and self._store.visit(hashed(visit.token), self._coach.clock())):
            visit.token = secrets.token_urlsafe(32)
            self._store.start_session(joined.person_id, hashed(visit.token), visit.browser, self._coach.clock())
            self._keep_cookie(visit)
        return _go("/" if self._store.own_time(joined.person_id).is_known else "/time")

    def _new_phone(self, visit: Visit, code: str) -> Page:
        """What the camera of an owner's new phone opens from the code on the old one: the app, or where to get it. It can't
        tell whether the app is there, and Android's own way to ask (verified links) goes through Google."""
        if not self._coach.moves.is_open(code):
            return _page(410, "This code has stopped working", _p("On your old phone, open Move to a new phone again, then scan the"
                                                                  " new square."), title=APP)
        to_app = f"coach://move?server={quote(self._base(visit), safe='')}&code={quote(code, safe='')}"
        if self._coach.app.latest() is None:
            return _page(200, "Put the coach on this phone", _p("Ask the person who set up the app to put it on this phone. Then"
                                                                " tap Open the app."), _link(to_app, "Open the app", ""), title=APP)
        return _page(200, "Put the coach on this phone",
                     _p(GET_APP),
                     _link(f"/move/{quote(code, safe='')}/coach.apk", "Get the app", ""),
                     _p("When it’s installed, come back to this page."), _link(to_app, "Open the app"), title=APP)

    def _first_phone(self, visit: Visit, secret: str) -> Page:
        """What the admin's link opens on a phone that doesn't have the app. The app knows no server, so the way back into it says which
        one. It doesn't carry the pairing code: whoever got the link first could pair their own phone. Apart from the rest, as Google Play would replace it (#111)."""
        if not self._coach.is_app_link(secret):
            return _page(410, "This link has stopped working", _p("Each link works for 2 days. Ask for a new one from the person who sent it."),
                         title=APP)
        if self._coach.app.latest() is None:
            return _page(404, "The app isn’t here yet", _p("Tell the person who sent you this link."), title=APP)
        return _page(200, "Put the coach on this phone", _p(GET_APP), _link(f"/start/{quote(secret, safe='')}/coach.apk", "Get the app", ""),
                     _p("When it’s installed, come back to this page."),
                     _link(f"coach://pair?server={quote(self._base(visit), safe='')}", "Open the app"), title=APP)

    def _who_are_you(self, name: str = "") -> Page:
        return _page(200, "Who are you?", _p("We’ll check it’s you, then send you a link."),
                     _form_to("/ask", _input("name", "Your name", name), _submit("Ask for a link")))

    def _ask(self, visit: Visit) -> Page:
        """Someone wants a link. Whoever the server knows (signed in, or holding a link from the last 2 days) doesn't type a
        name; anyone else does, and the admin sees it as typed."""
        known = visit.session.person_id if visit.session else None
        if known is None and visit.form.get("link"):
            found = self._store.link(hashed(visit.form["link"]), self._coach.clock())
            known = found[0] if found else None
        name = None if known else _name(visit.form.get("name"))
        if not known and not name:
            return self._who_are_you(visit.form.get("name", ""))
        # Every request counts, so nobody can keep the admin's phone buzzing.
        self._asks.guess(visit.caller, lambda: False)
        new = self._store.ask_to_sign_in(known, name, visit.browser, self._coach.clock(), WAITING_MAX)
        if new is None:
            return _page(429, "Too many people are asking", _p("Try again tomorrow."))
        if new:
            # Not while they wait: ntfy may be slow or down, and the request is on the admin page either way.
            threading.Thread(target=self._tell_admin, daemon=True).start()
        return _page(200, "We’ve got your request", _p("You’ll get a link in a message. It can take a few hours."),
                     _p("You can close this page."))

    def _tell_admin(self) -> None:
        try:
            self._coach.tell_admin()
        except Exception as e:
            # The kind only: the message may name the topic, which is a secret.
            print(f"sign-in request: ntfy didn't take the message ({type(e).__name__})", flush=True)

    # A circle's pages -----------------------------------------------------------------

    def _people(self, method: str, visit: Visit) -> Page:
        """The pages under `/people/<circle's id>`, or `/people/mine` for the visitor's own circle."""
        if visit.person is None:
            return _signed_out()
        match = re.fullmatch("/people/(mine|[0-9]{1,18})(/.*)?", visit.path)
        circle = match and (self._store.own_circle(visit.person) if match[1] == "mine" else int(match[1]))
        roles = self._store.roles(visit.person, circle) if circle else frozenset()
        if not roles & VIEWS:
            raise _missing()
        for route_method, path, who, answer in self._people_routes:
            found = method == route_method and re.fullmatch(path.replace("<id>", "([0-9]{1,18})"), match[2] or "")
            if found:
                if not roles & who:
                    raise Stop(_page(403, "You can see this person’s data, but not change it", _back(f"/people/{circle}")))
                place = Place(self._coach.circle(circle), visit.person, self._store.owner_name(circle, visit.person),
                              OWNER in roles, bool(roles & CHANGES), visit.session is None)
                off = place.is_mine and place.coach.turning_off.since
                if off and path not in WHILE_OFF:
                    raise Stop(_page(428, "Coach is turned off", _p("Open the app on your phone to turn it back on."),
                                     _link(f"{place.path}/copy", "Save a copy of my data")))
                if not place.coach.data.agreed and not off and path not in BEFORE_AGREEING:
                    raise Stop(_page(428, "You haven’t agreed yet" if place.is_mine else f"{place.name} hasn’t agreed yet",
                                     _p("Open the app on your phone to answer." if place.is_mine else
                                        "They answer a few questions in the app on their phone first. Then come back here."),
                                     "" if place.is_mine else _link(f"{place.path}/leave", "Leave", "x")))
                return answer(self, visit, place, *map(int, found.groups()))
        raise _missing()

    def _seen_by(self, place: "Place") -> list[str]:
        """For a caregiver: who else sees the owner's data, what they call the owner, and the way out."""
        there = sorted(self._allowed(place), key=lambda c: c.person_id != place.person)
        return [_h2(f"The people who can see {place.whose} health data"),
                _rows(*(_row("You" if c.person_id == place.person else c.alias, _may(c)) for c in there)),
                _form_to(f"{place.path}/name", _input("name", "What do you call this person?", place.name), _submit("Save", "o")),
                _link(f"{place.path}/leave", f"Leave: stop seeing {place.whose} data", "x")]

    def _allowed(self, place: "Place") -> list[Caregiver]:
        return [c for c in self._store.caregivers(place.circle) if c.is_allowed]

    def _rename(self, visit: Visit, place: "Place") -> Page:
        if place.is_mine:
            raise _missing()
        self._store.set_owner_alias(place.circle, place.person, _alias(visit, "name"))
        return _go(place.path)

    def _leave_page(self, visit: Visit, place: "Place") -> Page:
        if place.is_mine:
            raise _missing()
        others = [c for c in self._allowed(place) if c.person_id != place.person]
        points = [f"You stop seeing {place.whose} health data straight away.",
                  f"{listed([place.name, *(c.alias for c in others)])} {'are' if others else 'is'} told that your access ended."]
        if place.coach.medication.is_on:
            points.insert(1, f"You won’t get alerts about {place.name} any more.")
        if place.may_change and not any(c.is_primary for c in others):
            points.append(f"You’re the only one besides {place.name} who can change the reminders and medicines. Agree with them who takes over.")
        return _page(200, f"Stop seeing {place.whose} data?", _back(place.path), _points(points),
                     _button(f"{place.path}/leave", "Leave", "xx"), _link(place.path, "Stay"))

    def _leave(self, visit: Visit, place: "Place") -> Page:
        if place.is_mine:
            raise _missing()
        self._coach.access.end(place.circle, place.person, place.person)
        return _go("/")

    # Who can see the owner's data: the owner's own pages

    def _who_page(self, visit: Visit, place: "Place") -> Page:
        there = self._store.caregivers(place.circle)
        rows = [_row(c.alias, "\n".join(filter(None, (_may(c), self._time_for(place, c)))), f"{place.path}/who/{c.person_id}") if c.is_allowed else
                _row(c.alias, "Waiting for your answer. Can’t see anything yet", f"{place.path}/who/{c.person_id}/allow") for c in there]
        return _page(200, "Who can see my data", _back(place.home, "Home" if place.in_app else "Back"),
                     "" if self._allowed(place) else _p("Nobody. Right now, nobody is told if you don’t answer a medicine reminder."),
                     _rows(*rows) if rows else "", _link(f"{place.path}/who/add", "Add someone", ""))

    def _time_for(self, place: "Place", c: Caregiver) -> str:
        """What time it is for a caregiver, for the owner, when it isn't the same and they show it. Nothing says that they don't."""
        own, now, here = self._store.own_time(c.person_id), self._coach.clock(), place.coach.data.time_zone
        if not own.is_shown or not own.is_known or not place.coach.is_zone_known or local_time.is_same_now(own.zone, here, now):
            return ""
        return f"It’s {local_time.with_day(own.zone, here, now)} for {c.alias} now"

    def _there(self, place: "Place", person: int, allowed: bool) -> Caregiver:
        """The caregiver a page is about, if they are in, or still waiting."""
        found = self._store.caregiver(place.circle, person)
        if not found or found.is_allowed != allowed:
            raise Stop(_page(404, "This has changed", _p("They have been answered already, or can’t see your data any more."),
                             _link(f"{place.path}/who", "Who can see my data")))
        return found

    def _who_person(self, visit: Visit, place: "Place", person: int) -> Page:
        c = self._there(place, person, allowed=True)
        time = self._time_for(place, c)
        return _page(200, c.alias, _back(f"{place.path}/who"), _p(f"{time}.") if time else "", _rows(
            _row("Can see your health data"), _row("Can change your reminders and medicines" if c.is_primary else "Can’t change anything")),
            _link(f"{place.path}/who/{person}/stop", f"Stop sharing with {c.alias}", "x"))

    def _allow_page(self, visit: Visit, place: "Place", person: int) -> Page:
        c, here = self._there(place, person, allowed=False), f"{place.path}/who/{person}"
        if used := self._store.used_invitation(place.circle, person):
            meant, typed = used
            why = [_p(f"{c.alias} has joined with the link you sent{'' if meant == c.alias else f' to {meant}'}."),
                   _p(f"They gave their name as “{typed}”."),
                   _p(f"You stopped sharing with {c.alias} before, or didn’t allow it.") if self._store.needs_owner(place.circle, person) else "",
                   _p(f"If you didn’t send a link to {c.alias}, tap “Don’t allow”.")]
        else:
            why = [_p(f"You stopped sharing with {c.alias} before. They have been added again, but can’t see anything unless you allow it.")]
        return _page(200, f"Let {c.alias} see your health data?", _back(f"{place.path}/who"), *why,
                     _p(f"{c.alias} could also change your reminders and medicines.") if c.is_primary else "",
                     _button(f"{here}/allow", "Allow"), _button(f"{here}/stop", "Don’t allow", "o"))

    def _allow(self, visit: Visit, place: "Place", person: int) -> Page:
        self._there(place, person, allowed=False)
        self._coach.access.let_in(place.circle, person, place.person)
        return _go(place.home)

    def _stop_page(self, visit: Visit, place: "Place", person: int) -> Page:
        name = self._there(place, person, allowed=True).alias
        others = len(self._allowed(place)) > 1
        return _page(200, f"Stop sharing with {name}?", _back(f"{place.path}/who/{person}"), _points([
            f"{name} stops seeing your health data straight away.",
            f"{name} and the others are told it ended, but not that it was you." if others else f"{name} is told it ended, but not that it was you.",
            "Your reminders carry on."]),
            _button(f"{place.path}/who/{person}/stop", f"Stop sharing with {name}", "xx"), _link(f"{place.path}/who", "Keep sharing"))

    def _stop(self, visit: Visit, place: "Place", person: int) -> Page:
        """Also the answer "Don't allow"."""
        there = self._store.caregiver(place.circle, person) or self._there(place, person, allowed=True)
        self._coach.access.end(place.circle, person, place.person)
        return _go(f"{place.path}/who/{person}/stopped" if there.is_allowed else place.home)

    def _stopped_page(self, visit: Visit, place: "Place", person: int) -> Page:
        if person not in {e.person_id for e in self._store.ended(place.circle)}:
            raise _missing()
        name = self._store.alias(place.circle, person)
        return _page(200, f"{name} can’t see your health data any more", _p(still_see([c.alias for c in self._allowed(place)])),
                     _p(f"{name} can only come back if you allow it.") if self._store.needs_owner(place.circle, person) else "",
                     _link(place.home, "Back to home", ""))

    def _invite_page(self, visit: Visit, place: "Place") -> Page:
        unnamed = self._store.owner_name(place.circle, place.person) == UNNAMED
        return _page(200, "Who do you want to add?", _back(f"{place.path}/who"), _form_to(
            f"{place.path}/who/add", _input("name", "Their name, as you say it", placeholder="For example, Femi"),
            _input("owner_name", "What should they call you?") if unnamed else "", _submit("Next")))

    def _invite(self, visit: Visit, place: "Place") -> Page:
        """The name, then what they can do, then the link to send, which only this page shows."""
        name, can_change, here = _alias(visit, "name"), visit.form.get("can_change"), f"{place.path}/who/add"
        # Asked only of an owner nobody has named, who would be "Owner" to everyone.
        asked = {"owner_name": _alias(visit, "owner_name")} if "owner_name" in visit.form else {}
        if can_change not in ("0", "1"):
            return _page(200, f"Can {name} change your reminders and medicines?", _back(here), _form_to(here, _group(
                "What they can do", _choice("can_change", 0, "No", f"{name} can only see your health data", checked=True),
                _choice("can_change", 1, "Yes", f"{name} can also change reminders and medicines")), _submit("Next"), name=name, **asked))
        if asked:
            place.coach.data.set_about("owner_name", asked["owner_name"])
        text = "Please join me on the family coach. Tap this link within 2 days."
        url = f"{self._base(visit)}/join/{self._coach.access.invite(place.circle, name, can_change == '1')}"
        return _page(200, f"Send the invitation to {name}", _p("The link works once, within 48 hours."),
                     # The app opens the phone's own share sheet for it (`FeaturePages.shared`).
                     _link(f"coach://share?text={quote(f'{text} {url}', safe='')}", "Send the invitation", "") if place.in_app else _to_share(url, text),
                     _p(f"{name} can’t see anything yet. When {name} joins, your phone will ask you to allow it."),
                     _link(place.home, "Back to home"))

    def _sensor_page(self, place: "Place", came: str = "") -> Page:
        """Asked wherever someone who may change it comes in, until it is answered."""
        return _page(200, f"{'Your' if place.is_mine else place.whose} glucose sensor is sending data",
                     _p("Do you want to turn on Glucose? It shows the readings, and asks about a meal when glucose rises"
                        " and none was logged."), _button(f"{place.path}/device", "Turn on Glucose", on=1, **_hidden(came)),
                     _button(f"{place.path}/device", "Not now", "o", on=0, **_hidden(came)))

    def _features_page(self, visit: Visit, place: "Place") -> Page:
        came = _came_from(visit)
        if place.coach.sensor_waiting():
            return self._sensor_page(place, came)
        rows = [_tap_row(f"{place.path}/features", MODULE_NAMES[f.module], "On. Tap to turn off" if f.is_on else "Off. Tap to turn on",
                         module=f.module, on=int(not f.is_on), **_hidden(came)) for f in place.coach.features()]
        return _page(200, "Your features" if place.is_mine else f"Features for {place.name}",
                     _back(_before(place, came)), _p("Always on: steps, sleep, heart rate and reminders." if place.coach.devices.has_watch else "Always on: steps and reminders."),
                     _rows(*rows), _p("Turning one off stops its reminders. What it has saved is kept."),
                     _rows(_row("Conditions, height and weight", "Used to suggest features", f"{place.path}/setup"),
                           _row("Recent changes", "", f"{place.path}/changes")))

    def _switch_feature(self, visit: Visit, place: "Place") -> Page:
        place.change("modules", _switched(visit))
        return _go(_features(place, visit))

    def _answer_device(self, visit: Visit, place: "Place") -> Page:
        """Yes or "Not now" to a new sensor. The module's row remembers a no, so it isn't asked again."""
        if visit.form.get("on") not in ("0", "1"):
            raise _refused("Pick one of the buttons")
        place.change("modules", {"glucose": visit.form["on"] == "1"})
        return _go(_features(place, visit))

    def _conditions_page(self, visit: Visit, place: "Place") -> Page:
        there = place.coach.conditions()
        return _page(200, f"Do any of these apply to {'you' if place.is_mine else place.name}?", _back(f"{place.path}/features"),
                     _p("They’re only used to suggest features. Tick any that apply, or none."),
                     _form_to(f"{place.path}/setup", _ticks("Conditions", *(
                         _tick(c, place.is_mine and condition.own_text or condition.text, checked=c in there)
                         for c, condition in CONDITIONS.items())),
                         _p(f"Only people who can see {place.whose} data can see these."), _submit("Next")))

    def _save_conditions(self, visit: Visit, place: "Place") -> Page:
        if not visit.form.keys() <= CONDITIONS.keys():
            raise _refused("There’s no such condition")
        place.change("conditions", {"conditions": list(visit.form)})
        return _go(f"{place.path}/setup/measurements")

    def _measurements_page(self, visit: Visit, place: "Place", problem: str = "") -> Page:
        """`problem`: what was wrong with the form just sent, which is shown again as it was typed."""
        typed = visit.form if problem else _as_typed(place.coach.measurements())
        sexes = "".join(f'<option value="{value}"{" selected" if value == typed.get("sex") else ""}>{text}</option>'
                        for value, text in (("", "Choose"), ("female", "Female"), ("male", "Male")))
        field = lambda name, label, example, mode: _input(name, label, typed.get(name, ""), inputmode=mode,
                                                          placeholder=f"For example, {example}")
        return _page(400 if problem else 200, "Your measurements" if place.is_mine else f"{place.whose} measurements",
                     _back(f"{place.path}/setup"), _p("Used to estimate calories burned."), _p(problem, "bad") if problem else "",
                     _form_to(f"{place.path}/setup/measurements",
                              f'<label class="f">Sex<select name="sex">{sexes}</select></label>',
                              field("born", "Year of birth", 1950, "numeric"), field("height", "Height in cm", 165, "decimal"),
                              field("weight", "Weight in kg", 70, "decimal"), _submit("Next")),
                     _link(f"{place.path}/setup/features", "Skip for now"))

    def _save_measurements(self, visit: Visit, place: "Place") -> Page:
        there, form = place.coach.measurements(), visit.form
        shown = _as_typed(there)
        # What was left as shown goes back as stored, not rounded.
        value = lambda name, field, read: there[field] if form.get(name) == shown[name] and shown[name] else read(form.get(name, ""))
        try:
            place.change("profile", {"sex": form.get("sex"), "birth_year": value("born", "birth_year", _whole_typed),
                                     "height_cm": value("height", "height_cm", _decimal_typed),
                                     "weight_kg": value("weight", "weight_kg", _decimal_typed)})
        except ApiError as e:
            labels = {"birth_year": "Year of birth", "height_cm": "Height in cm", "weight_kg": "Weight in kg"}
            problem = f"{labels[e.field]}{e.message.removeprefix(e.field)}." if e.field in labels else "Choose a sex."
            return self._measurements_page(visit, place, f"{problem} You can also skip this for now.")
        return _go(f"{place.path}/setup/features")

    def _confirm_page(self, visit: Visit, place: "Place") -> Page:
        features = place.coach.features()
        return _page(200, "Which features should be on?", _back(f"{place.path}/setup/measurements"),
                     _p("We’ve ticked the ones that fit. Change any of them."),
                     _form_to(f"{place.path}/setup/features", _ticks("Features", *(
                         _tick(f.module, MODULE_NAMES[f.module], f"Suggested: {listed(f.reasons)}" if f.reasons and (f.is_on or f.is_suggested)
                               else "", f.is_on or f.is_suggested) for f in features)),
                         '<button class="b" id="count">Turn on what’s ticked</button>',
                         listed=",".join(f.module for f in features), because=_because(place)))

    def _confirm(self, visit: Visit, place: "Place") -> Page:
        on_page = visit.form.get("listed", "").split(",")
        if not set(on_page) <= MODULE_NAMES.keys() or not visit.form.keys() <= {"listed", "because", *on_page}:
            raise _refused("There’s no such feature")
        if visit.form.get("because") != _because(place):
            # A condition or sensor came or went since the page was shown: what it suggests isn't turned down unseen.
            return _go(f"{place.path}/setup/features")
        place.change("modules", {module: module in visit.form for module in on_page})
        return _go(f"{place.path}/features")

    def _home_page(self, visit: Visit, place: "Place") -> Page:
        now = place.coach.data.home
        return _page(200, "Your Home" if place.is_mine else f"{place.whose} Home", _back("/" if place.in_app else place.path),
                     _p(f"The first screen of the app on {place.whose} phone."), _rows(*(
                         _row(home.capitalize(), f"{HOME_SAYS[home]}. Showing now") if home == now else
                         _tap_row(f"{place.path}/home", home.capitalize(), f"{HOME_SAYS[home]}. Tap to switch", home=home)
                         for home in HOMES)))

    def _save_home(self, visit: Visit, place: "Place") -> Page:
        place.change("home", _home(visit))
        return _go("/" if place.in_app else place.path)

    def _changes_page(self, visit: Visit, place: "Place") -> Page:
        zone = ZoneInfo(place.coach.data.time_zone)
        now = self._coach.clock().astimezone(zone)
        rows = []
        for change in place.coach.changes(place.person)["changes"]:
            did, values = described(change, place.whose, now.date())
            at = when(datetime.fromisoformat(change["time"]).astimezone(zone), now)
            rows.append(_row(did, f"{values} {at}".strip()))
        return _page(200, "Recent changes", _back(f"{place.path}/features" if place.in_app else place.path),
                     _rows(*rows) if rows else _p("Nothing yet."),
                     _small(f"Times are where {place.name} is.") if rows and not place.is_mine else "")

    # The admin ------------------------------------------------------------------------

    def _admin(self, method: str, visit: Visit) -> Page:
        if visit.session is None:
            return _signed_out()
        person = visit.session.person_id
        if not self._store.is_admin(person):
            raise _missing()
        if (method, visit.path) == ("POST", "/admin/code"):
            return self._code(visit, person)
        # Where a page left on the screen goes by itself, so it isn't activity, also while another tab keeps the admin page open.
        if (method, visit.path) == ("GET", "/admin/code") or not self._use_admin(visit):
            return self._ask_code(person)
        try:
            for route_method, pattern, answer in ADMIN_ROUTES:
                match = method == route_method and re.fullmatch(pattern.replace("<id>", "([0-9]{1,18})"), visit.path)
                if match:
                    return _clears_itself(answer(self, visit, *map(int, match.groups())))
            raise _missing()
        except Stop as e:
            raise Stop(_clears_itself(e.page)) from None

    def _use_admin(self, visit: Visit) -> bool:
        """Whether the admin page is open in this browser. If so, this request keeps it open, unless the page sent it by itself."""
        now, browser = self._coach.clock(), hashed(visit.token)
        used = self._admin_used.get(browser)
        if used is None or now - used >= ADMIN_IDLE or (visit.session.admin_until or "") <= utc_text(now):
            return False
        if visit.query != AGAIN:
            self._admin_used[browser] = now
        return True

    def _ask_code(self, person: int, secret: str | None = None, wrong: bool = False) -> Page:
        """Asks for a code; the first time, with the secret to put in an authenticator (`secret`: the one shown before)."""
        parts = [_p("That code isn’t right. Try the one showing now.", "bad")] if wrong else []
        code = _input("code", "6-digit code", inputmode="numeric", autocomplete="one-time-code")
        if self._store.totp_secret(person):
            return _page(200, "Enter your code", _p("From your authenticator app."), *parts,
                         _form_to("/admin/code", code, _submit("Open the admin page")),
                         _small("Lost the authenticator? Reset it with the command on the server."))
        secret = secret or totp.new_secret()
        return _page(200, "Set up your authenticator", _p("Add this key to an authenticator app, then type the code it shows."),
                     _p(" ".join(re.findall("....", secret)), "secret"),
                     _link(totp.setup_link(secret, "Admin", APP), "Open it in an app on this phone"), *parts,
                     _form_to("/admin/code", code, _submit("Open the admin page"), secret=secret))

    def _code(self, visit: Visit, person: int) -> Page:
        stored, offered, now = self._store.totp_secret(person), visit.form.get("secret", ""), self._coach.clock()
        # An offered secret counts only while there is none.
        secret = stored or (offered if re.fullmatch("[A-Z2-7]{32}", offered) else None)

        def right() -> bool:
            step = totp.step_of(secret, visit.form.get("code", ""), now) if secret else None
            # A new secret has no codes from before a restart.
            used = self._steps.get(person, self._started if stored else -1)
            if step is None or step <= used or not stored and not self._store.set_totp_secret(
                    person, secret, now):
                return False
            self._steps[person] = step
            return True

        # Counted by person: another address gets no more tries.
        if not self._codes.guess(str(person), right):
            return self._ask_code(person, secret, wrong=True)
        self._store.open_admin(hashed(visit.token), now + ADMIN_FOR)
        self._admin_used[hashed(visit.token)] = now
        return _go("/admin")

    def _admin_page(self, visit: Visit) -> Page:
        now = self._coach.clock()
        waiting = [_row(f"{self._who_asks(r)} asks for a link", f"{'' if r.person_id else 'Typed name, not checked. '}"
                        f"{r.browser}, {_ago(r.asked_at, now)}", f"/admin/requests/{r.id}") for r in self._store.sign_in_requests()]
        if reports := len(self._store.problem_reports()):
            waiting.append(_row(_count(reports, "problem report"), "", "/admin/reports"))
        if self._coach.costs.near_ceiling:
            waiting.append(_row(self._coach.costs.title, self._coach.costs.breakdown))
        name, owners = self._store.account_name, dict(self._store.circles())
        waiting += [_row(f"{name(owners[circle])} has no primary caregiver", "Only the owner can change reminders and medicines",
                         f"/admin/circles/{circle}") for circle in self._store.without_primary() if not self._store.off_since(circle)]
        waiting += [row for circle, owner in owners.items() if not self._store.off_since(circle) for row in self._phone_needs(circle, owner)]
        access = [_row(f"{name(person)} {'can now see' if sees else 'no longer sees'} {name(owners[circle])}’s data", _ago(at, now).capitalize(),
                       f"/admin/circles/{circle}{'' if sees else '/ended'}")
                  for person, circle, at, sees in self._store.access_since(now - ACCESS_LISTED)]
        circles = [_row(self._store.account_name(owner), self._off_said(circle) or f"{_count(len(self._store.caregivers(circle)), 'caregiver')} · "
                        f"{self._heard(circle)}", f"/admin/circles/{circle}") for circle, owner in self._store.circles()]
        # Never whose: that is gone too.
        circles += [_row(f"A circle was deleted on {day_said(datetime.fromisoformat(at).date())}") for at in self._store.deleted_circles()]
        return _page(200, "Admin", _h2("To do") + _rows(*waiting) if waiting else "", _h2("Circles"), _rows(*circles),
                     _link("/admin/circles/new", "Create a circle"),
                     _h2("Who was added or stopped, last 2 weeks") + _rows(*access) if access else "", _h2("You"),
                     _rows(_row("Your signed-in browsers", "", "/admin/you")))

    def _heard(self, circle: int) -> str:
        at = self._store.last_heard(circle)
        return f"phone last sent data {_ago(at, self._coach.clock())}" if at else "nothing from a phone yet"

    # What an owner's phone says about itself (`coach/phones.py`)

    def _silence(self, circle: int, owner: int) -> tuple[str, str] | None:
        """That the phone in use hasn't sent anything for too long, and what to do about it; None if it has, or there is none."""
        now, paired, heard = self._coach.clock(), self._store.paired_at(owner), self._store.last_heard(circle)
        if not paired or now - datetime.fromisoformat(max(paired, heard or "")) < SILENT:
            return None
        if not self._coach.circle(circle).data.agreed:
            return "hasn’t sent anything yet", "Ask them to open the app and answer its questions."
        if not heard or heard < paired:
            return f"hasn’t sent anything since it was paired, {_ago(paired, now)}", "Give them a call, and ask them to open the app."
        return f"hasn’t sent anything for {_ago(heard, now).removesuffix(' ago')}", "Give them a call, and ask them to open the app."

    def _phone_needs(self, circle: int, owner: int) -> list[str]:
        """The lines about a phone under "To do": that it went quiet, and the settings that are off."""
        name, here, rows = self._store.account_name(owner), f"/admin/circles/{circle}", []
        if silence := self._silence(circle, owner):
            rows.append(_row(f"{name}: phone {silence[0]}", silence[1], here))
        report = self._store.phone_report(circle)
        problems = report.problems() if report else []
        if len(problems) == 1:
            rows.append(_row(f"{name}: {_within(problems[0].title)}", problems[0].ask, here))
        elif problems:
            rows.append(_row(f"{name}: {len(problems)} phone settings to change", ". ".join(p.title for p in problems), here))
        return rows

    def _phone_state(self, circle: int, owner: int) -> list[str]:
        """The lines about how the owner's phone is doing, on their circle's page."""
        now, paired, heard = self._coach.clock(), self._store.paired_at(owner), self._store.last_heard(circle)
        ago = lambda at: _ago(at, now)
        arrived = self._store.last_arrivals(circle)
        data = ", ".join(f"{name} {ago(arrived[t])}" for t, name in RECORD_NAMES.items() if t in arrived)
        data = f"Last data: {data}" if data else "No data from it yet" if heard else ""
        if paired and (not heard or heard < paired):
            title = "Nothing from this phone yet"
        else:
            # A phone sends its settings before any data.
            title = f"Last {'sent data' if arrived else 'in touch'} {ago(heard)}" if heard else "Nothing from a phone yet"
        silence = self._silence(circle, owner)
        rows = [_row(title, f"{silence[1]} {data}".strip() if silence else data, bad=bool(silence))]
        report = self._store.phone_report(circle)
        if report is None:
            # The settings come before the data, so data without them is from an app that doesn't send them.
            return rows + [_row("This version of the app doesn’t report its settings yet")] if paired and heard and heard >= paired else rows
        problems = report.problems()
        rows += [_row(p.title, p.ask, bad=True) for p in problems] or [_row("All permissions on", "Battery, notifications and updates too")]
        latest = self._coach.app.latest()
        return rows + [_row(*report.app(latest.version_code if latest else None, ago)), _row(report.phone, f"Told us its settings {ago(report.reported_at)}")]

    # Requests for a link

    def _who_asks(self, request) -> str:
        return self._store.account_name(request.person_id) if request.person_id else f"“{request.typed_name}”"

    def _request(self, request_id: int):
        """The request, if it is still waiting."""
        found = next((r for r in self._store.sign_in_requests() if r.id == request_id), None)
        if not found:
            raise _missing()
        return found

    def _request_page(self, visit: Visit, request_id: int) -> Page:
        request = self._request(request_id)
        choices = [_choice("person", person, name, self._in_circles(person), person == request.person_id) for person, name in self._can_sign_in()]
        here = f"/admin/requests/{request_id}"
        return _page(200, f"Who is {self._who_asks(request)}?", _back("/admin", "Admin"),
                     _p(f"Asked {_ago(request.asked_at, self._coach.clock())} from {request.browser}."),
                     "" if request.person_id else _p("The name is as they typed it. Send the link to the person you pick,"
                                                     " the way you usually reach them."),
                     _form_to(f"{here}/share", _group("Account", *choices), _submit("Make a link")),
                     _button(f"{here}/ignore", "Ignore this request", "o"))

    def _in_circles(self, person: int) -> str:
        """Tells accounts with like names apart."""
        return f"In {_count(sum(person == c.person_id for circle, _ in self._store.circles() for c in self._store.caregivers(circle)), 'circle')}"

    def _can_sign_in(self) -> list[tuple[int, str]]:
        """Who a link does something for: caregivers and admins."""
        caregivers = {c.person_id for circle, _ in self._store.circles() for c in self._store.caregivers(circle)}
        return [(p, name) for p, name in self._store.accounts() if p in caregivers or self._store.is_admin(p)]

    def _share_for_request(self, visit: Visit, request_id: int) -> Page:
        self._request(request_id)
        person = _number(visit.form.get("person"))
        if person not in dict(self._can_sign_in()):
            raise _refused("Pick whose account it is")
        self._store.handle_request(request_id, self._coach.clock())
        return self._new_link(visit, person, "/admin")

    def _ignore_request(self, visit: Visit, request_id: int) -> Page:
        self._store.handle_request(request_id, self._coach.clock())
        return _go("/admin")

    # Links and signed-in browsers

    def _new_link(self, visit: Visit, person: int, back: str, *notes: str) -> Page:
        return _page(200, f"A link for {self._store.account_name(person)}", *notes,
                     _p("It works once, within 48 hours. This page is the only place it is shown."),
                     _to_share(f"{self._base(visit)}/in/{self._coach.new_sign_in_link(person)}",
                               "Sign in to the family coach: tap this link within 2 days."),
                     _link(back, "Done"))

    def _base(self, visit: Visit) -> str:
        """Where links to these pages start."""
        return self._coach.url or f"http://{visit.host}"

    def _link_for(self, visit: Visit, person: int) -> Page:
        if person not in dict(self._can_sign_in()):
            raise _missing()
        return self._new_link(visit, person, _way_back(visit))

    def _browsers(self, person: int, back: str) -> str:
        """The browsers a person is signed in on, their latest links, and a button for a new one."""
        now = self._coach.clock()
        signed_in = [_row(browser, f"Last visit {_ago(at, now)}", "",
                          _button("/admin/sign-out", "Sign out", "o", browser=session, back=back))
                     for session, browser, at in self._store.sessions(person, now)]
        links = [_row(f"Used {_ago(used, now)}, {browser}" if used else "Not used yet", f"Works for {_left(until, now)} more"
                      if not used else "") for until, used, browser in self._store.links(person, now)]
        return "".join((_h2("Signed in on"), _rows(*signed_in) if signed_in else _p("None yet."),
                        _h2("Links from the last 2 days") + _rows(*links) if links else "",
                        _button(f"/admin/people/{person}/link", "Make a sign-in link", back=back)))

    def _sign_out_browser(self, visit: Visit) -> Page:
        self._store.end_session(visit.form.get("browser", ""))
        return _go(_way_back(visit))

    def _you(self, visit: Visit) -> Page:
        return _page(200, "Your signed-in browsers", _back("/admin", "Admin"), self._browsers(visit.session.person_id, "/admin/you"))

    # Circles

    def _running(self, circle: int) -> int:
        """A circle's owner, as `_owner`; stops if coach is turned off, when the admin can only pair a phone."""
        owner = self._owner(circle)
        if self._store.off_since(circle):
            raise Stop(_page(409, "Coach is turned off", _back(f"/admin/circles/{circle}"), _p("Only the owner can turn it back on.")))
        return owner

    def _off_said(self, circle: int) -> str | None:
        """That a circle is turned off, None if it isn't."""
        day = self._coach.circle(circle).turning_off.deleted_on
        return f"Turned off by the owner. Deleted on {day_said(day)}, unless they turn it back on" if day else None

    def _owner(self, circle: int) -> int:
        """A circle's owner; stops with "no such page" if there is no such circle."""
        owner = dict(self._store.circles()).get(circle)
        if owner is None:
            raise _missing()
        return owner

    def _account(self, visit: Visit, known: list[tuple[int, str]]) -> int:
        """Who a form is about: one of `known`, or a new person called what was typed. Everything else in the form must
        be checked first."""
        if visit.form.get("person"):
            person = _number(visit.form["person"])
            if person not in dict(known):
                raise _refused("That person can’t be added here")
            return person
        account = _name(visit.form.get("account"))
        if not account:
            raise _refused(f"A full name is needed, at most {NAME_MAX} characters")
        # Also what a form sent twice runs into.
        if account.casefold() in {name.casefold() for _, name in self._store.accounts()}:
            raise _refused(f"There is already a {account}. Pick them from the list, or use another name")
        return self._coach.new_person(account)

    def _without_circle(self) -> list[tuple[int, str]]:
        return [(p, name) for p, name in self._store.accounts() if self._store.own_circle(p) is None]

    def _new_circle_page(self, visit: Visit) -> Page:
        return _page(200, "Create a circle", _back("/admin", "Admin"), _form_to(
            "/admin/circles", _who("Whose data is it?", self._without_circle()),
            _input("owner_name", "What should the app call them?"), _submit("Create")))

    def _create_circle(self, visit: Visit) -> Page:
        name = _alias(visit, "owner_name")
        circle = self._coach.new_circle(name, self._account(visit, self._without_circle()))
        return self._pairing_code(visit, circle)

    def _circle(self, visit: Visit, circle: int) -> Page:
        owner, now, here = self._owner(circle), self._coach.clock(), f"/admin/circles/{circle}"
        off, paired = self._off_said(circle), self._store.phones(owner)
        phones = [_row("Read-only token" if read_only else "Phone", f"Paired {_ago(at, now)}. Tap to unpair",
                       f"/admin/phones/{phone}") for phone, read_only, at in paired]
        if all(read_only for _, read_only, _ in paired):
            phones.insert(0, _row("No phone", "Pair one with a new code"))
        if off:
            return _page(200, self._store.account_name(owner), _back("/admin", "Admin"), _p(f"{off}."), _h2("Phone"), _rows(*phones),
                         _p("If they lost their phone, pair a new one: it opens on “Coach is turned off”, where they can turn it back on."),
                         _button(f"{here}/app-link", "Make a link to the app", "o"), _button(f"{here}/pair", "New pairing code", "o"))
        if self._store.paired_at(owner):
            report = self._store.phone_report(circle)
            phones.insert(0, _row("Follow the setup", _steps_done(report) if report else "", f"{here}/setup"))
        people = [_row(c.account_name, ("Can change" if c.is_primary else "Can see")
                       + ("" if c.is_allowed else ". Waiting for the owner to allow them"), f"{here}/people/{c.person_id}")
                  for c in self._store.caregivers(circle)]
        home = self._store.home(owner)
        other = SIMPLE if home == FULL else FULL
        return _page(200, self._store.account_name(owner), _back("/admin", "Admin"), _h2("Phone"),
                     _rows(*self._phone_state(circle, owner), *phones),
                     _button(f"{here}/app-link", "Make a link to the app", "o"), _button(f"{here}/pair", "New pairing code", "o"),
                     _h2("People"), _rows(*people) if people else _p("No caregivers yet."),
                     _link(f"{here}/add", "Add someone"), _h2("The app"), _rows(
                         _row("Features", "Switch on or off", f"{here}/features"),
                         _row("Home", home.capitalize(), "", _button(f"{here}/home", f"Switch to {other.capitalize()}", "o", home=other)),
                         _row("Who ended access", "Only you see this", f"{here}/ended")))

    def _ended(self, visit: Visit, circle: int) -> Page:
        owner, now = self._owner(circle), self._coach.clock()
        said = lambda e: (f"{'Left by themselves' if e.ended_by == e.person_id else f'Ended by {self._store.account_name(e.ended_by)}'},"
                          f" {_ago(e.ended_at, now)}" + (". Coming back needs the owner’s Allow" if e.ended_by == owner else ""))
        rows = [_row(self._store.account_name(e.person_id), said(e)) for e in self._store.ended(circle)]
        return _page(200, "Who ended access", _back(f"/admin/circles/{circle}"),
                     _rows(*rows) if rows else _p("Nobody’s access has ended."))

    def _pairing_code(self, visit: Visit, circle: int) -> Page:
        self._owner(circle)
        code = self._coach.new_pairing_code(circle=circle)
        return _page(200, "Code for the phone", _p(f"{code[:4]} {code[4:]}", "num"), _p("Type it into the app within 10 minutes."),
                     _p("Pairing a new phone switches the old one off."),
                     _link(f"/admin/circles/{circle}/setup", "Follow the setup", ""), _link(f"/admin/circles/{circle}", "Done"))

    def _app_link(self, visit: Visit, circle: int) -> Page:
        """A link to send someone whose phone doesn't have the app yet."""
        self._owner(circle)
        back = f"/admin/circles/{circle}"
        if self._coach.app.latest() is None:
            return _page(409, "There’s no app to send yet", _back(back), _p("This server has no copy of it. Add them as a tester on Google Play instead."))
        return _page(200, "A link to the app", _p("It works for 48 hours. It gives the app and nothing else."),
                     _p("The pairing code isn’t in it. Make one when the app is on the phone."),
                     _to_share(f"{self._base(visit)}/start/{self._coach.new_app_link()}", "Get the family coach app: tap this link within 2 days."),
                     _link(back, "Done"))

    def _follow_setup(self, visit: Visit, circle: int) -> Page:
        """The steps of the guided setup, each done or not yet, for during the call: the page looks again by itself, which
        doesn't keep the admin page open."""
        owner, now = self._owner(circle), self._coach.clock()
        name, back, paired = self._store.account_name(owner), f"/admin/circles/{circle}", self._store.paired_at(owner)
        report = self._store.phone_report(circle)
        # While a code waits to be typed, what is known is about the phone before.
        if self._store.waits_to_pair(owner, now):
            said = [_p("Waiting for the code to be typed into the app.")]
        elif not paired:
            said = [_p("No phone is paired. A pairing code works for 10 minutes; make a new one if it has stopped working.")]
        elif report is None:
            said = [_p("The phone is paired. The steps show here once the questions about data are answered."
                       if not self._coach.circle(circle).data.agreed else "The phone is paired, but hasn’t said yet which steps are done.")]
        else:
            by_them = f". {name} says so; the app can’t check"
            said = [_p(f"{_steps_done(report)}."), _rows(*(
                _row(s.name, ("Done" + ("" if s.is_checked else by_them)) if s.is_done else
                     "Not yet" + ("" if s.is_checked else ". The app can’t check this one")) for s in report.steps())),
                _small(f"{report.phone}. Paired {_ago(paired, now)}.")]
        return _page(200, f"Setting up {name}’s phone", _back(back), *said, _link(back, "Done"),
                     head=f'<meta http-equiv="refresh" content="{FOLLOW_EVERY};url=?{AGAIN}">')

    def _phone(self, phone: int) -> tuple[int, bool, str]:
        """Whose a phone in use is, whether it is a read-only token, and the page of that person's circle."""
        found = self._store.phone_owner(phone)
        if not found:
            raise _missing()
        circle = self._store.own_circle(found[0])
        return *found, f"/admin/circles/{circle}" if circle else "/admin"

    def _phone_page(self, visit: Visit, phone: int) -> Page:
        person, read_only, back = self._phone(phone)
        whose = self._store.account_name(person)
        if read_only:
            parts = f"Unpair {whose}’s read-only token?", _p("Whatever uses it can’t read the data any more.")
        else:
            parts = f"Unpair {whose}’s phone?", _p("It stops sending data and reminding now. The data is kept, and"
                                                       " caregivers keep their access. To pair a phone again, make a new pairing code.")
        return _page(200, *parts, _button(f"/admin/phones/{phone}/unpair", "Unpair", "xx"), _link(back, "Cancel"))

    def _unpair(self, visit: Visit, phone: int) -> Page:
        *_, back = self._phone(phone)
        self._coach.unpair(phone)
        return _go(back)

    # Caregivers

    def _can_join(self, circle: int) -> list[tuple[int, str]]:
        there = {self._owner(circle), *(c.person_id for c in self._store.caregivers(circle))}
        return [(p, name) for p, name in self._store.accounts() if p not in there]

    def _add_page(self, visit: Visit, circle: int) -> Page:
        owner, here = self._store.account_name(self._running(circle)), f"/admin/circles/{circle}"
        return _page(200, f"Add someone to {owner}’s circle", _back(here), _form_to(
            f"{here}/add", _who("Who is it?", self._can_join(circle)), _input("name", f"What does {owner} call them?"),
            _group("What they can do", _choice("can_change", 0, "Can only see", checked=True),
                   _choice("can_change", 1, "Can also change reminders and settings")), _submit("Add and make a link")))

    def _add(self, visit: Visit, circle: int) -> Page:
        self._running(circle)
        known, name = self._can_join(circle), _alias(visit, "name")
        person = self._account(visit, known)
        self._coach.add_caregiver(circle, person, name, primary=visit.form.get("can_change") == "1")
        notes = []
        if self._store.needs_owner(circle, person) and self._owner(circle) != visit.session.person_id:
            self._coach.access.ask(circle, person)
            notes = [_p("The owner removed this person before, so the owner has to allow them. Until then they see nothing.")]
        else:
            self._coach.access.let_in(circle, person, visit.session.person_id)
        return self._new_link(visit, person, f"/admin/circles/{circle}", *notes)

    def _caregiver(self, circle: int, person: int) -> Caregiver:
        self._owner(circle)
        found = next((c for c in self._store.caregivers(circle) if c.person_id == person), None)
        if not found:
            raise _missing()
        return found

    def _person(self, visit: Visit, circle: int, person: int) -> Page:
        c = self._caregiver(circle, person)
        back = f"/admin/circles/{circle}"
        here = f"{back}/people/{person}"
        return _page(200, c.account_name, _back(back), _small(f"This circle calls them “{c.alias}”. They can"
                                                             f" {'change settings' if c.is_primary else 'only see'}."),
                     self._browsers(person, here), _button(f"{here}/remove", "End their access", "x"))

    def _remove(self, visit: Visit, circle: int, person: int) -> Page:
        self._caregiver(circle, person)
        self._coach.access.end(circle, person, visit.session.person_id)
        return _go(f"/admin/circles/{circle}")

    # Features and problem reports

    def _features(self, visit: Visit, circle: int) -> Page:
        owner, here = self._store.account_name(self._running(circle)), f"/admin/circles/{circle}"
        rows = [_row(MODULE_NAMES[module], "On" if on else "Off", "", _button(
            f"{here}/features", "Turn off" if on else "Turn on", "o", module=module, on=int(not on)))
            for module, on in self._store.modules(circle).items()]
        return _page(200, f"Features for {owner}", _back(here), _p("Always on: sync, steps, sleep, heart rate and reminders."),
                     _rows(*rows), _small("Turning one off stops its reminders and hides its screens. What it has saved is kept."))

    def _switch(self, visit: Visit, circle: int) -> Page:
        self._running(circle)
        self._coach.circle(circle).change_setting("modules", _switched(visit), visit.session.person_id)
        return _go(f"/admin/circles/{circle}/features")

    def _switch_home(self, visit: Visit, circle: int) -> Page:
        self._running(circle)
        self._coach.circle(circle).change_setting("home", _home(visit), visit.session.person_id)
        return _go(f"/admin/circles/{circle}")

    def _reports(self, visit: Visit) -> Page:
        cards = [f'<div class="card">{_small(f"{name} · {_ago(at, self._coach.clock())}")}{_p(body)}'
                 f'<button class="b o copy" hidden>Copy the text to write it up</button>'
                 f'{_button("/admin/reports/done", "Mark as done", "o", person=person, report=report)}</div>'
                 for person, report, name, body, at in self._store.problem_reports()]
        return _page(200, "Problem reports", _back("/admin", "Admin"), _p("Nothing here goes public by itself."),
                     *(cards or [_p("No reports waiting.")]))

    def _report_done(self, visit: Visit) -> Page:
        self._store.report_done(_number(visit.form.get("person")), visit.form.get("report", ""), self._coach.clock())
        return _go("/admin/reports")


@dataclass(frozen=True)
class Place:
    """A circle, as one visitor to its pages sees it. `name`: what they call its owner; `in_app`: the owner's app shows the
    page, so there is no page above Features."""
    coach: object  # its CircleCoach
    person: int
    name: str
    is_mine: bool
    may_change: bool
    in_app: bool

    @property
    def circle(self) -> int:
        return self.coach.data.circle_id

    @property
    def path(self) -> str:
        return f"/people/{self.circle}"

    @property
    def home(self) -> str:
        """Where the owner's pages end: the app's Home, or the circle's page in a browser."""
        return "/" if self.in_app else self.path

    @property
    def whose(self) -> str:
        return "your" if self.is_mine else f"{self.name}’s"

    @property
    def whose_times(self) -> str:
        """For a caregiver with another time than the owner: whose the times on the page are."""
        return "" if self.coach.apart(self.person).is_same else _small(f"Times on this page are where {self.name} is.")

    def change(self, setting: str, payload: dict) -> None:
        self.coach.change_setting(setting, payload, self.person)


# What a caregiver can do before the owner has agreed: it shows and stores nothing about the owner.
BEFORE_AGREEING = frozenset({"/leave"})
# What the owner can do while coach is turned off (`coach/copy_pages.py`).
WHILE_OFF = frozenset({"/copy", "/copy/print", "/copy/files"})

# (method, path after /people/<id>, who may use it, answer). An `<id>` in it is a caregiver's.
PEOPLE_ROUTES = (
    ("GET", "/who", OWNS, Web._who_page),
    ("GET", "/who/add", OWNS, Web._invite_page),
    ("POST", "/who/add", OWNS, Web._invite),
    ("GET", "/who/<id>", OWNS, Web._who_person),
    ("GET", "/who/<id>/allow", OWNS, Web._allow_page),
    ("POST", "/who/<id>/allow", OWNS, Web._allow),
    ("GET", "/who/<id>/stop", OWNS, Web._stop_page),
    ("POST", "/who/<id>/stop", OWNS, Web._stop),
    ("GET", "/who/<id>/stopped", OWNS, Web._stopped_page),
    ("POST", "/name", VIEWS, Web._rename),
    ("GET", "/leave", VIEWS, Web._leave_page),
    ("POST", "/leave", VIEWS, Web._leave),
    ("GET", "/changes", VIEWS, Web._changes_page),
    ("GET", "/features", CHANGES, Web._features_page),
    ("POST", "/features", CHANGES, Web._switch_feature),
    ("POST", "/device", CHANGES, Web._answer_device),
    ("GET", "/home", CHANGES, Web._home_page),
    ("POST", "/home", CHANGES, Web._save_home),
    ("GET", "/preferences", OWNS, Web._owner_preferences_page),
    ("POST", "/preferences", OWNS, Web._save_owner_preferences),
    ("GET", "/setup", CHANGES, Web._conditions_page),
    ("POST", "/setup", CHANGES, Web._save_conditions),
    ("GET", "/setup/measurements", CHANGES, Web._measurements_page),
    ("POST", "/setup/measurements", CHANGES, Web._save_measurements),
    ("GET", "/setup/features", CHANGES, Web._confirm_page),
    ("POST", "/setup/features", CHANGES, Web._confirm),
)

# (method, path, answer), for an admin who gave a code. A GET changes nothing.
ADMIN_ROUTES = (
    ("GET", "/admin", Web._admin_page),
    ("GET", "/admin/you", Web._you),
    ("GET", "/admin/requests/<id>", Web._request_page),
    ("POST", "/admin/requests/<id>/share", Web._share_for_request),
    ("POST", "/admin/requests/<id>/ignore", Web._ignore_request),
    ("GET", "/admin/circles/new", Web._new_circle_page),
    ("POST", "/admin/circles", Web._create_circle),
    ("GET", "/admin/circles/<id>", Web._circle),
    ("POST", "/admin/circles/<id>/pair", Web._pairing_code),
    ("POST", "/admin/circles/<id>/app-link", Web._app_link),
    ("GET", "/admin/circles/<id>/setup", Web._follow_setup),
    ("GET", "/admin/circles/<id>/add", Web._add_page),
    ("POST", "/admin/circles/<id>/add", Web._add),
    ("GET", "/admin/circles/<id>/people/<id>", Web._person),
    ("POST", "/admin/circles/<id>/people/<id>/remove", Web._remove),
    ("GET", "/admin/circles/<id>/ended", Web._ended),
    ("GET", "/admin/circles/<id>/features", Web._features),
    ("POST", "/admin/circles/<id>/features", Web._switch),
    ("POST", "/admin/circles/<id>/home", Web._switch_home),
    ("GET", "/admin/phones/<id>", Web._phone_page),
    ("POST", "/admin/phones/<id>/unpair", Web._unpair),
    ("POST", "/admin/people/<id>/link", Web._link_for),
    ("POST", "/admin/sign-out", Web._sign_out_browser),
    ("GET", "/admin/reports", Web._reports),
    ("POST", "/admin/reports/done", Web._report_done),
)


def browser_of(agent: str) -> str:
    """Which browser it is and what it runs on, from its User-Agent: "Chrome on Android"."""
    first = lambda names: next((name for mark, name in names if mark in agent), None)
    program = first((("Edg", "Edge"), ("SamsungBrowser", "Samsung Internet"), ("OPR/", "Opera"), ("Firefox", "Firefox"),
                     ("FxiOS", "Firefox"), ("Chrome", "Chrome"), ("CriOS", "Chrome"), ("Safari", "Safari")))
    system = first((("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Windows", "Windows"),
                    ("Mac OS X", "Mac"), ("CrOS", "Chromebook"), ("Linux", "Linux")))
    return " on ".join(part for part in (program, system) if part) or "Unknown browser"


def _same_site(headers) -> bool:
    """Whether a form came from our own page: browsers say where a POST is from, and the session cookie alone wouldn't
    tell."""
    origin = headers.get("Origin")
    return origin is None or urlsplit(origin).netloc == headers.get("Host")


def _form(body: bytes) -> dict[str, str]:
    try:
        return {k: v[-1] for k, v in parse_qs(body.decode(), keep_blank_values=True, max_num_fields=20).items()}
    except ValueError:
        raise Stop(_page(400, "That didn’t arrive in one piece", _p("Go back and try again.")))


def _with_photo(kind: str, body: bytes) -> tuple[dict[str, str], tuple[bytes, str] | None]:
    """A form that holds a photo: its other fields, and the photo with its type, if it is one the model can read."""
    form, photo = {}, None
    sent = message_from_bytes(b"Content-Type: " + kind.encode() + b"\r\n\r\n" + body, policy=policy.HTTP)
    for part in sent.iter_parts() if sent.is_multipart() else ():
        name, data = part.get_param("name", header="content-disposition"), part.get_payload(decode=True) or b""
        if part.get_filename() is None:
            form[str(name)] = data.decode(errors="replace")
        elif mime := pictures.kind(data):
            photo = data, mime
    return form, photo


def _cookie(headers, name: str) -> str:
    try:
        found = SimpleCookie(headers.get("Cookie") or "").get(name)
    except CookieError:
        return ""
    return found.value if found else ""


def _name(value: str | None) -> str | None:
    """A typed name on one line, or None without one or if it is too long."""
    name = " ".join((value or "").split())
    return name if 0 < len(name) <= NAME_MAX and name.isprintable() else None


def _alias(visit: Visit, field_name: str) -> str:
    """A name typed in a form; stops with the form's error without one."""
    name = _name(visit.form.get(field_name))
    if not name:
        raise _refused(f"What to call them is needed, at most {NAME_MAX} characters")
    return name


def _number(value: str | None) -> int:
    """An id sent in a form, -1 (nobody's) if it isn't one."""
    return int(value) if re.fullmatch("[0-9]{1,18}", value or "", re.ASCII) else -1


def _steps_done(report: PhoneReport) -> str:
    steps = report.steps()
    return f"{sum(s.is_done for s in steps)} of {len(steps)} steps done"


def _may(c: Caregiver) -> str:
    return "Can see it, and can change reminders and medicines" if c.is_primary else "Can see it"


# The owner's pages with a text that links to another page, by the name its address then carries.
LINKED_FROM = {"medicines": "/medicines", "reminders": "/reminders"}


def _came_from(visit: Visit) -> str:
    """The name of the page in `LINKED_FROM` that led here, so that going back and saving lead there again; "" for any other way in."""
    name = parse_qs(visit.query).get("from", [""])[0] or visit.form.get("from", "")
    return name if name in LINKED_FROM else ""


def _before(place: Place, came: str) -> str:
    return place.path + LINKED_FROM[came] if came else place.home


def _hidden(came: str) -> dict[str, str]:
    """What a form sends along, so that the page after it still knows."""
    return {"from": came} if came else {}


def _features(place: Place, visit: Visit) -> str:
    came = _came_from(visit)
    return f"{place.path}/features" + (f"?from={came}" if came else "")


def _switched(visit: Visit) -> dict[str, bool]:
    """The module a form switches, and which way."""
    module, on = visit.form.get("module"), visit.form.get("on")
    if module not in MODULE_NAMES or on not in ("0", "1"):
        raise _refused("There’s no such feature")
    return {module: on == "1"}


def _home(visit: Visit) -> dict[str, str]:
    """The Home a form picks."""
    if visit.form.get("home") not in HOMES:
        raise _refused("Pick Simple or Full")
    return {"home": visit.form["home"]}


def _because(place: Place) -> str:
    """What the list of features was ticked from."""
    return ",".join(sorted(place.coach.suggesting()))


def _as_typed(measurements: dict) -> dict[str, str]:
    """The stored measurements as their form shows them, to one decimal."""
    said = lambda value: "" if value is None else f"{round(value, 1):g}"
    born = measurements["birth_year"]
    return {"sex": measurements["sex"] or "", "born": str(born or ""), "height": said(measurements["height_cm"]),
            "weight": said(measurements["weight_kg"])}


def _whole_typed(text: str) -> int | None:
    return int(text) if re.fullmatch("[0-9]{1,4}", text.strip(), re.ASCII) else None


def _decimal_typed(text: str) -> float | None:
    """A number with a decimal point or comma."""
    text = text.strip().replace(",", ".")
    return float(text) if re.fullmatch(r"[0-9]{1,4}(\.[0-9]{1,4})?", text, re.ASCII) else None


def _way_back(visit: Visit) -> str:
    """The admin page a form says to go back to."""
    back = visit.form.get("back", "")
    return back if re.fullmatch("/admin[/a-z0-9]*", back) else "/admin"


def _missing() -> Stop:
    return Stop(_page(404, "There’s no such page"))


def _refused(why: str) -> Stop:
    return Stop(_page(400, why, _p("Go back and try again.")))


def _ago(at: str, now: datetime) -> str:
    """How long ago a stored time was; it needs no time zone."""
    return ago(datetime.fromisoformat(at), now)


def _left(until: str, now: datetime) -> str:
    return _span((datetime.fromisoformat(until) - now).total_seconds())


def from_app(source: str) -> str:
    """Where a device's reading came from. Not from what device: the record doesn't say."""
    return f"From {APPS.get(source, 'another app')}"


def day_said(day: date) -> str:
    return f"{day.day} {day:%B %Y}"


def length_said(hours: float, short: bool = False) -> str:
    """"6 h 50 min", or "6h 50"."""
    h, m = divmod(round(hours * 60), 60)
    return f"{h}h {m:02}" if short else f"{h} h {m} min" if m else f"{h} h"


def _within(title: str) -> str:
    """A heading as the rest of a sentence, but for a name it starts with."""
    return title if title.startswith("Health Connect") else title[0].lower() + title[1:]


# HTML: every argument is plain text and escaped here, except `*parts`, which are HTML from these functions ----------

def _page(status: int, heading: str, *parts: str, title: str | None = None, head: str = "", top: str = "") -> Page:
    """`title`: the tab's, when the heading shouldn't show in a link's preview. `head`: more HTML for the page's head. `top`: what stands in the
    heading's place."""
    return Page(status, f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport"'
                        f' content="width=device-width,initial-scale=1"><title>{escape(title or heading)}</title>'
                        f"<style>{STYLE}</style>{head}</head><body><main>{top or f'<h1>{escape(heading)}</h1>'}{''.join(parts)}</main>"
                        f"<script>{SCRIPT}</script></body></html>")


def _clears_itself(page: Page) -> Page:
    """An admin page that SCRIPT takes off the screen after ADMIN_IDLE. The server closes the admin page by itself."""
    idle = ADMIN_IDLE // timedelta(milliseconds=1)
    return replace(page, html=page.html.replace("<body>", f'<body data-idle="{idle}">', 1))


def _privacy(notice: tuple[Part, ...]) -> Page:
    """The privacy notice, for anyone: the same text as in the app."""
    return _page(200, "Privacy notice", *(part for p in notice for part in (
        _h2(p.heading), *map(_p, p.text), _points(p.points) if p.points else "")))


def _go(path: str) -> Page:
    return Page(303, "", (("Location", path), ("Cache-Control", "no-store")))


def _signed_out() -> Page:
    return _page(401, "Sign in", _p("You need a sign-in link for this browser."), _button("/ask", "Ask for a new link"))


def _icon(path: str) -> str:
    """Only beside words that say the same."""
    return f'<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="{path}"/></svg>'


# As the app's (`CoachIcon`). A problem has the sign too, as not everyone sees the red.
_WARN = _icon("M12 3l10 18H2zM12 10v5M12 18h.01")
_BEFORE = _icon("M15 5l-7 7 7 7")


def _p(text: str, kind: str = "") -> str:
    """`kind`: "bad" for a problem."""
    return f'<p class="{kind}">{_WARN if kind == "bad" else ""}{escape(text)}</p>' if kind else f"<p>{escape(text)}</p>"


def _points(points: list[str]) -> str:
    return f"<ul>{''.join(f'<li>{escape(point)}</li>' for point in points)}</ul>"


def _card(*parts: str) -> str:
    """One subject. Never inside another: they have the same colour."""
    return f'<div class="card">{"".join(parts)}</div>'


def _box(*parts: str) -> str:
    """Sets something off on a card."""
    return f'<div class="box">{"".join(parts)}</div>'


# Marks a page that asks about the browser's time zone, for the script.
_ASKS_ZONE = '<span id="zone" hidden></span>'


def _show_time(is_on: bool, small: str) -> str:
    return _ticks("Show my time", _tick("show_time", "Show my time", small, is_on))


def _device(browser: str) -> str:
    """What to call what they hold, from `browser_of`. "This browser" for the rest: an iPad says it is a Mac."""
    return "Your phone" if browser.endswith(("iPhone", "Android")) else "This browser"


def _to_share(url: str, text: str) -> str:
    """A link to send someone, with the buttons the script shows; `text` goes before it in the message."""
    return (f'<label class="f">Link<input type="text" id="link" readonly value="{escape(url)}" data-text="{escape(text)}"></label>'
            '<button class="b" id="share" hidden>Share</button><button class="b o" id="copy" hidden>Copy</button>')


def _h2(text: str) -> str:
    return f"<h2>{escape(text)}</h2>"


# Notifications are off. Only beside words that say so: alone it could be read as "I turned off alerts about them".
_BELL_OFF = "&nbsp;" + _icon("M6 9a6 6 0 0 1 12 0c0 7 3 8 3 8H3s3-1 3-8M10 21h4M3 3l18 18")


def _are_off(name: str) -> str:
    return f"Notifications are off on {name}’s phone"


def cant_show(name: str) -> str:
    return f"Reminders can’t show on {name}’s phone"


def _with_sign(tag: str, name: str, path: str) -> str:
    """The name of someone on whose phone notifications are off, as a heading, with the sign and the line that opens what to do. `path`: their
    page's."""
    return f'<div><{tag}>{escape(name)}{_BELL_OFF}</{tag}><a class="back" href="{escape(path)}/notifications">{escape(_are_off(name))}</a></div>'


def _back(to: str, text: str = "Back") -> str:
    return f'<a class="back" href="{escape(to)}">{_BEFORE}{escape(text)}</a>'


def _group(label: str, *choices: str) -> str:
    return f"<fieldset><legend>{escape(label)}</legend>{''.join(choices)}</fieldset>"


def _choice(name: str, value: int | str, text: str, small: str = "", checked: bool = False) -> str:
    return (f'<label class="c"><input type="radio" name="{escape(name)}" value="{escape(str(value))}"{" checked" if checked else ""}>'
            f"<span>{escape(text)}{_small(small) if small else ''}</span></label>")


def _ticks(label: str, *ticks: str) -> str:
    return f'<div class="ticks" role="group" aria-label="{escape(label)}">{"".join(ticks)}</div>'


def _tick(name: str, text: str, small: str = "", checked: bool = False) -> str:
    return (f'<label class="c"><input type="checkbox" name="{escape(name)}" value="1"{" checked" if checked else ""}>'
            f"<span>{escape(text)}{_small(small) if small else ''}</span></label>")


def _select(name: str, label: str, options: dict[str, str], chosen: str) -> str:
    listed = "".join(f'<option value="{escape(value)}"{" selected" if value == chosen else ""}>{escape(text)}</option>'
                     for value, text in options.items())
    return f'<label class="f">{escape(label)}<select name="{escape(name)}">{listed}</select></label>'


def _who(label: str, known: list[tuple[int, str]]) -> str:
    """Someone new, by full name, or one of the people `known`."""
    options = "".join(f'<option value="{person}">{escape(name)}</option>' for person, name in known)
    return (f'<label class="f">{escape(label)}<select name="person"><option value="">Someone new</option>{options}</select></label>'
            if known else "") + _input("account", "Full name, if new. Only you see this" if known else f"{label} Full name, only you see this")


def _small(text: str) -> str:
    return f"<small>{escape(text)}</small>".replace("\n", "<br>")


def _rows(*parts: str) -> str:
    return f'<div class="rows">{"".join(parts)}</div>'


def _row(text: str, small: str = "", to: str = "", *parts: str, bad: bool = False, below: str = "", sign: str = "") -> str:
    """A line in a list; `to`: the page it opens. `parts`: what stands at its end. `bad`: something is wrong. `below`: a line under `small`. `sign`: HTML beside `text`."""
    inside = f"<span><strong{' class="bad"' if bad else ''}>{_WARN if bad else ''}{escape(text)}{sign}</strong>{_small(small) if small else ''}{_small(below) if below else ''}</span>{''.join(parts)}"
    return f'<a class="r" href="{escape(to)}">{inside}</a>' if to else f'<div class="r">{inside}</div>'


def _tap_row(action: str, text: str, small: str, **hidden) -> str:
    """A line in a list that does something when tapped."""
    return _form_to(action, f'<button class="r"><span><strong>{escape(text)}</strong>{_small(small)}</span></button>', **hidden)


def _link(to: str, text: str, kind: str = "o") -> str:
    return f'<a class="b {kind}" href="{escape(to)}">{escape(text)}</a>'


def _submit(text: str, kind: str = "") -> str:
    """`kind`: "o" for anything but the main thing to do; "x" for what deletes or stops something, and "xx" when that is what the page
    asks: then the way out is "o"."""
    return f'<button class="b {kind}">{escape(text)}</button>'


def _form_to(action: str, *parts: str, **hidden) -> str:
    fields = "".join(f'<input type="hidden" name="{escape(k)}" value="{escape(str(v))}">' for k, v in hidden.items())
    return f'<form method="post" action="{escape(action)}">{fields}{"".join(parts)}</form>'


def _button(action: str, text: str, kind: str = "", **hidden) -> str:
    """A button that does something."""
    return _form_to(action, _submit(text, kind), **hidden)


def _input(name: str, label: str, value: str = "", autocomplete: str = "off", **more: str) -> str:
    extra = "".join(f' {k}="{escape(v)}"' for k, v in more.items())
    return (f'<label class="f">{escape(label)}<input type="text" name="{escape(name)}" value="{escape(value)}"'
            f' autocomplete="{autocomplete}"{extra}></label>')
