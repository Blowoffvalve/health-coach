FROM python:3.13-slim
# tzdata: "today" is computed in the phone's IANA zone; slim images may not ship the zone database.
RUN pip install --no-cache-dir tzdata==2026.6
WORKDIR /app
COPY coach ./coach
ENV PYTHONUNBUFFERED=1 COACH_DB=/data/coach.db
CMD ["python", "-m", "coach", "serve"]
