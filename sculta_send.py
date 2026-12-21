#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Отправить скрипт Sculta-Pipe в живой Blender с аддоном Sculta Panel (чат-мост).

Аддон раз в ~0.3 с смотрит в %TEMP%\\sculta_bridge\\inbox, создаёт/обновляет
текст Blender, выполняет `sculta eval --strict` и импортирует детали в
коллекцию (по умолчанию «Sculta») текущей сцены. Результат печатается в JSON.

Примеры:
  python sculta_send.py -f ball.sculta --name ball
  echo 'ball = sphere(20)' | python sculta_send.py --name ball
  python sculta_send.py --status
"""

import argparse
import json
import os
import sys
import tempfile
import time
import uuid

VIEWS = ("quad", "iso", "front", "back", "right", "left", "top")


def default_root():
    return os.path.join(tempfile.gettempdir(), "sculta_bridge")


def read_alive(root):
    path = os.path.join(root, "alive.json")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            info = json.load(handle)
        age = max(0.0, time.time() - os.path.getmtime(path))
        return info, age
    except Exception:
        return None, None


def write_json_atomic(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False)
    os.replace(tmp, path)


def emit(payload):
    print(json.dumps(payload, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description="Sculta Panel chat bridge client")
    parser.add_argument("--file", "-f", default="-", help="файл .sculta или - (stdin)")
    parser.add_argument("--python", "-p", default=None, help="выполнить Python-код из файла в живом Blender")
    parser.add_argument("--name", "-n", default="sculta_chat", help="имя текста Blender (без .sculta)")
    parser.add_argument("--collection", default="Sculta", help="коллекция для импорта")
    parser.add_argument("--view", default="quad", choices=VIEWS, help="вид для превью")
    parser.add_argument("--no-import", action="store_true", help="только выполнить/отрисовать, без импорта")
    parser.add_argument("--no-render", action="store_true", help="без превью")
    parser.add_argument("--single-part", action="store_true", help="не передавать --scene")
    parser.add_argument("--no-replace", action="store_true", help="не удалять прошлые объекты Sculta")
    parser.add_argument("--no-frame", action="store_true", help="не наводить 3D Viewport на результат")
    parser.add_argument("--dir", default=None, help="папка моста (по умолчанию %%TEMP%%\\sculta_bridge)")
    parser.add_argument("--timeout", type=float, default=120.0, help="ждать ответ, с")
    parser.add_argument("--wait-bridge", type=float, default=10.0, help="ждать запуск моста, с")
    parser.add_argument("--status", action="store_true", help="показать состояние моста и выйти")
    args = parser.parse_args()

    root = args.dir or default_root()
    inbox = os.path.join(root, "inbox")
    outbox = os.path.join(root, "outbox")

    info, age = read_alive(root)
    if args.status:
        alive = bool(info and age is not None and age < 12)
        emit({"alive": alive, "age_s": None if age is None else round(age, 1), "info": info, "dir": root})
        return 0 if alive else 2

    deadline = time.time() + max(0.0, args.wait_bridge)
    while not (info and age is not None and age < 6):
        if time.time() > deadline:
            break
        time.sleep(0.3)
        info, age = read_alive(root)
    if not (info and age is not None and age < 12):
        emit({
            "ok": False,
            "error": "Чат-мост не активен. Откройте Blender 5.2 с включённым аддоном Sculta Panel "
                     "(вкладка Sculta в N-панели должна показывать «Чат-мост: активен»). Папка: " + root,
        })
        return 2

    os.makedirs(inbox, exist_ok=True)
    os.makedirs(outbox, exist_ok=True)
    job_id = uuid.uuid4().hex[:12]
    if args.python:
        try:
            with open(args.python, "r", encoding="utf-8-sig") as handle:
                code = handle.read()
        except OSError as exc:
            emit({"ok": False, "error": "Не прочитать python-файл: {}".format(exc)})
            return 1
        if not code.strip():
            emit({"ok": False, "error": "Пустой python-код"})
            return 1
        job = {"id": job_id, "kind": "python", "python": code, "created": time.time()}
    else:
        if args.file and args.file != "-":
            try:
                with open(args.file, "r", encoding="utf-8-sig") as handle:
                    script = handle.read()
            except OSError as exc:
                emit({"ok": False, "error": "Не прочитать файл скрипта: {}".format(exc)})
                return 1
        else:
            script = sys.stdin.read()
        if not script.strip():
            emit({"ok": False, "error": "Пустой скрипт"})
            return 1
        job = {
            "id": job_id,
            "name": args.name,
            "script": script,
            "collection": args.collection,
            "view": args.view,
            "use_scene": not args.single_part,
            "replace": not args.no_replace,
            "render": not args.no_render,
            "do_import": not args.no_import,
            "frame": not args.no_frame,
            "created": time.time(),
        }
    job_path = os.path.join(inbox, job_id + ".json")
    write_json_atomic(job_path, job)
    result_path = os.path.join(outbox, job_id + ".json")
    deadline = time.time() + max(1.0, args.timeout)
    while time.time() < deadline:
        if os.path.isfile(result_path):
            try:
                with open(result_path, "r", encoding="utf-8") as handle:
                    result = json.load(handle)
            except Exception:
                time.sleep(0.1)
                continue
            try:
                os.remove(result_path)
            except OSError:
                pass
            emit(result)
            return 0 if result.get("ok") else 1
        time.sleep(0.1)
    try:
        os.remove(job_path)
    except OSError:
        pass
    emit({"ok": False, "error": "Таймаут {:.0f} с: аддон не ответил на задание {}".format(args.timeout, job_id)})
    return 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    sys.exit(main())
