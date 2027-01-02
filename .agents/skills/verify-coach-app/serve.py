"""`python3 -m coach serve` for app.py, with a stand-in for the service that writes down what someone says: it answers the words in the
file `said` beside the database, or a reading."""
import os
import sys
from pathlib import Path

sys.path.insert(0, os.getcwd())  # server/
import coach.__main__ as server

SAID = Path(os.environ["COACH_DB"]).with_name("said")


class StandIn:
    def write_down(self, recording: bytes) -> str:
        return SAID.read_text() if SAID.exists() else "One thirty-five over eighty-two."


server.speech_client = StandIn
server.main(["coach", "serve"])
