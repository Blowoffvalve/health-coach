# The server writes what the apps say about a person

Decided 2027-01-01 (#324).

On caregiver screens, the server sends finished sentences and numbers, and the iPhone and Android apps show them as they are. This covers everything said about a person: alerts and the buttons that answer them, notices, what a chart's words and VoiceOver say, and why something typed in was refused. For a chart it also sends the points, and the app draws them. The web pages use the same sentences.

The apps keep only their own fixed words: names of tabs and screens, buttons such as "Save", steps for the phone's own settings, and that there is no connection. They also decide how everything looks.

There are two apps with no shared code (ADR 0021) and the web pages beside them. Written in each, every sentence and its rules would exist three times and drift apart, and a correction would wait for two app updates.

Turned down:

- **The server sends data, and each app writes the sentences.** It is the usual way, and lets a phone follow its own settings, but has the cost above.
- **The server decides the layout too.** Caregivers get screens built for the app (ADR 0006).

## Consequences

- The server writes for the reader: "Mum's steps" for a caregiver, "Your steps" for the owner on an iPhone. Home on the owner's Android phone keeps its own words, as it has to work without a connection.
- Times are written like "2:10 pm" for everyone, whatever clock the phone is set to.
- Heights and weights are written in the units of the reader: each person chooses feet and pounds, or centimetres and kilos, for everyone they see (#367). So the server keeps that choice, and the same sentence can differ between two readers.
- An app that hasn't been updated can still show and answer a new kind of alert or notice, on one plain screen for every kind. It tells the server what it can show, and says "Update Coach to see this" in place of a screen or chart it doesn't know.
- Sentences now mixed into the web pages' code have to be taken out of it first.
- A sentence kept on a phone gets old: a stored "yesterday" is wrong a day later. So what a caregiver last loaded can be read without a connection only until midnight where the owner is, under a line that gives its time (#337). After that only the medicine list stays, with its date, for 7 days. Turned down: the apps rewriting the sentences as they age. For one that is wrong within minutes, such as "4 minutes ago", the server also sends one with the time.
