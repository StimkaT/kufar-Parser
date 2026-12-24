from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path


ROOT = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
if ROOT.is_file():
    ROOT = ROOT.parent
VENV = ROOT / ".venv"
PYTHON = VENV / "Scripts" / "python.exe"
URL = "http://127.0.0.1:18767"


def say(text: str) -> None:
    print(text, flush=True)


def system_python() -> str | None:
    for candidate in ("py", "python"):
        if shutil.which(candidate):
            return candidate
    return None


def run(command: list[str]) -> None:
    result = subprocess.run(command, cwd=ROOT)
    if result.returncode:
        raise RuntimeError(f"Команда завершилась с кодом {result.returncode}: {' '.join(command)}")


def port_open() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", 18767), timeout=0.3):
            return True
    except OSError:
        return False


def main() -> int:
    os.chdir(ROOT)
    if port_open():
        say("Kufar Monitor уже запущен. Открываю страницу.")
        webbrowser.open(URL)
        return 0

    try:
        if not PYTHON.exists():
            host_python = system_python()
            if not host_python:
                raise RuntimeError("Python не найден. Установите Python 3.11 или новее и повторите запуск.")
            say("Создаю виртуальное окружение...")
            command = [host_python, "-3", "-m", "venv", str(VENV)] if Path(host_python).name.lower() == "py.exe" else [host_python, "-m", "venv", str(VENV)]
            run(command)

        if not (ROOT / ".env").exists():
            shutil.copyfile(ROOT / ".env.example", ROOT / ".env")

        say("Проверяю и устанавливаю зависимости...")
        run([str(PYTHON), "-m", "pip", "install", "-r", str(ROOT / "requirements.txt")])
    except Exception as error:
        say(f"Ошибка подготовки запуска: {error}")
        input("Нажмите Enter для выхода...")
        return 1

    say("Запускаю Kufar Monitor...")
    server = subprocess.Popen(
        [str(PYTHON), "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", "18767"],
        cwd=ROOT,
    )
    try:
        deadline = time.monotonic() + 60
        ready = False
        while time.monotonic() < deadline:
            if server.poll() is not None:
                raise RuntimeError("Сервер завершился до запуска. Проверьте сообщения выше.")
            try:
                with urllib.request.urlopen(URL, timeout=1) as response:
                    ready = response.status == 200
                if ready:
                    break
            except OSError:
                time.sleep(0.4)
        if not ready:
            raise RuntimeError("Сервер не ответил за 60 секунд.")
        say(f"Сайт запущен: {URL}")
        webbrowser.open(URL)
        server.wait()
    except KeyboardInterrupt:
        say("Останавливаю сервер...")
    except Exception as error:
        say(f"Ошибка запуска: {error}")
        input("Нажмите Enter для выхода...")
        return 1
    finally:
        if server.poll() is None:
            server.terminate()
            try:
                server.wait(timeout=8)
            except subprocess.TimeoutExpired:
                server.kill()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
