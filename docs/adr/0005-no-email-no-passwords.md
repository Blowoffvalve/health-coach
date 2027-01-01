# No email and no passwords

Decided 2026-12-22 (#51, #70), extended to the caregivers' apps 2027-01-01 (#317).

An owner's phone is paired with a code. A caregiver signs in with a link that the admin or the owner sends them privately, which works once, within 48 hours. There is no mail provider and no password to forget or leak. Sending links by email was recommended and turned down.

In the caregivers' apps (ADR 0006), which aren't built yet, the same links lead into the app:

- **Joining happens in the app.** The invitation opens a page with "Get the app" and "Open the app", and only Join inside the app uses it up. So it survives the install, and someone who has an account joins with it. Turned down: joining in the browser and carrying the sign-in over, which asks the owner sooner but makes a second account for someone who isn't signed in there. Joining in the browser stays as the backup.
- **The apps name no server.** The page's button tells the app which one, and the app shows the address before anyone joins or signs in, because any web page can open it with another. Turned down: the address built into the app, so that a link opens it at once. Apple would then learn the address, and the app would work with one server only.
- **The app stays signed in** until someone signs that phone out or the person's last place ends. Ending it after 30 days, as in a browser, could silently stop the alerts of someone who seldom opens it.
- **Another phone is added from one that is signed in,** with the square and the number that move an owner to a new phone. It never changes which phone an owner's readings come from.
- **With no phone left, only the admin can send a sign-in link.** The owner can only ask for it. Turned down: the owner sending it, because they could open it themselves and see everyone else that caregiver cares for.

## Consequences

- A sign-in link sits behind a "Sign in" button, because chat apps open links to build previews and would use it up.
- Sessions last 30 days from the last visit, not from sign-in, so that caregivers seldom need the admin.
- The admin also needs an authenticator code. Without email, the way back in is a command on the server.
