import os
import subprocess
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

procesos = [
    subprocess.Popen([sys.executable, "-m", "uvicorn", "main:app", "--reload"], cwd=BASE_DIR),
    subprocess.Popen([sys.executable, "bot.py"], cwd=BASE_DIR),
]

try:
    for proceso in procesos:
        proceso.wait()
except KeyboardInterrupt:
    pass
finally:
    for proceso in procesos:
        if proceso.poll() is None:
            proceso.terminate()