FROM python:3.13-slim
# tzdata: "today" is computed in the phone's IANA zone; slim images may not ship the zone database.
# cryptography: signs caregivers' alerts for the push services (coach/push.py).
RUN pip install --no-cache-dir tzdata==2026.6 cryptography==48.0.0
WORKDIR /app
COPY coach ./coach
# The commit deployed (written by server/deploy/coach-deploy or cloud.sh deploy); the [N] keeps COPY from failing without it.
COPY REVISIO[N] ./
ENV PYTHONUNBUFFERED=1 COACH_DB=/data/coach.db
CMD ["python", "-m", "coach", "serve"]
