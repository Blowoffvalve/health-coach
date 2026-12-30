# Meals are kept on the server for a year, to measure the estimates

Decided 2026-12-30 (#81).

Real meals show where the model goes wrong in a way made-up cases don't. So the server keeps every meal of an owner who agreed to it: the photo, what was sent to the model, what it answered, and each correction with the answer to that. It does so for every circle, not only the admin's, and a script copies the meals to the admin's Mac, where the evals run. After a year they are deleted, or sooner if the meal is deleted, a yes it depends on is taken back, or the circle is deleted.

Until now the server kept no meal photo, and the admin saw no one else's health data (ADR 0002). Both change for this use only. It is a new kind of use, so each owner is asked and it stays off until they say yes (ADR 0010).

Only what a person said counts as right: a food's name, what they didn't eat, calories they typed. The calories the model works out after a correction are never scored against, because that would measure the model by itself.

## Consequences

- The privacy notice has to say that meals are kept and that the admin can see them, before the first one is.
- The photos are files beside the database, unlike everything else a circle has (ADR 0001): every upgrade copies the database and keeps the copy for 7 days. Whatever deletes a meal or a circle has to delete its files too.
- They are in the server's backups too, for about 7 days after they are deleted (ADR 0003).
- What is deleted on the server has to go from the Mac too, so an eval run syncs first.
- Claude, which works on this project on the Mac, doesn't open other people's meals: its service isn't limited to providers that keep nothing. The admin reads their corrections on a page the script opens.
- The meals stay out of git. The repo is public, and only the person whose meal it is can ask for it to be published.

Turned down: keeping them on the phone and copying them over a cable, which works only for a phone that is at the Mac; keeping only the admin's own, which would measure one person's food; and keeping only corrected ones.
