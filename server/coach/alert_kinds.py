"""The kinds of alert (`coach/alerts.py`), and what a caregiver can answer to each. By themselves, so that the words (`coach/alert_words.py`)
need nothing else."""
MISSED, NOT_UP, HIGH, OFFLINE = "missed_dose", "not_up", "high_pressure", "phone_offline"
CHECK, TAKEN, NOT_TAKEN, UP, FINE, CANT = "check", "taken", "not_taken", "up", "fine", "cant"
ANSWERS = {MISSED: (CHECK, TAKEN, NOT_TAKEN, CANT), NOT_UP: (CHECK, UP, CANT), HIGH: (CHECK, FINE, CANT), OFFLINE: (CHECK, FINE, CANT)}
