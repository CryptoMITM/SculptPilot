# -*- coding: utf-8 -*-
"""
Sculta Panel — N-панель 3D Viewport для движка Sculta (sculta.exe).

Пишете скрипт Sculta-Pipe в Text Editor, жмёте «Выполнить» в N-панели:
аддон запускает `sculta eval --strict --json --out scene.glb`, импортирует
результат в коллекцию «Sculta» и показывает 4-view превью.

Чат-мост: аддон слушает папку %TEMP%\\sculta_bridge\\inbox; скрипт
sculta_send.py кладёт туда задание, аддон создаёт/обновляет текст Blender,
выполняет скрипт в текущей сцене и пишет ответ в outbox.

Установка: Preferences -> Add-ons -> Install from Disk -> sculptpilot.py
(или скопировать файл в scripts/addons). Панель: 3D Viewport -> N -> Sculta.
"""

bl_info = {
    "name": "SculptPilot",
    "author": "Mycogen",
    "version": (1, 2, 0),
    "blender": (5, 2, 0),
    "location": "3D Viewport > N > SculptPilot",
    "description": "Sculta-Pipe в N-панели: eval, импорт GLB в сцену, 4-view превью, чат-мост",
    "category": "3D View",
}

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import traceback

import bpy
import bpy.utils.previews
from bpy.props import BoolProperty, EnumProperty, IntProperty, PointerProperty, StringProperty
from bpy.types import AddonPreferences, Operator, Panel, PropertyGroup
from bpy_extras.io_utils import ExportHelper, ImportHelper

ADDON_ID = __name__

DEFAULT_SCRIPT = '''units("mm")
plate = box(40, 20, 4)
  | mat("steel", color=(0.55, 0.68, 0.85), metallic=0.9, roughness=0.25)
  | cut(cyl(4, 6), at=[(-12, 0, 0), (12, 0, 0)])
  | bevel("top_rim", 0.6)
'''

VIEW_ITEMS = (
    ("quad", "4 вида", "Спереди, справа, сверху, изометрия"),
    ("iso", "Изо", "Изометрический вид"),
    ("front", "Спереди", "Вид спереди"),
    ("top", "Сверху", "Вид сверху"),
    ("right", "Справа", "Вид справа"),
)
VIEW_KEYS = tuple(item[0] for item in VIEW_ITEMS)

_PREVIEWS = None
_PREVIEW_SEQ = 0
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

_BRIDGE_LAST_ALIVE = 0.0
_BRIDGE_LAST_CLEAN = 0.0


class ScultaError(Exception):
    pass


# --------------------------------------------------------------------------- paths / process

def get_prefs(context):
    addon = context.preferences.addons.get(ADDON_ID)
    return addon.preferences if addon else None


def get_prefs_standalone():
    addons = getattr(bpy.context.preferences, "addons", None)
    addon = addons.get(ADDON_ID) if addons is not None else None
    return addon.preferences if addon else None


def detect_sculta():
    env = (os.environ.get("SCULTA_BIN") or "").strip().strip('"')
    if env and os.path.isfile(env):
        return env
    found = shutil.which("sculta")
    if found:
        return found
    candidates = []
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA")
        if local:
            candidates.append(os.path.join(local, "sculta", "bin", "sculta.exe"))
        candidates.append(os.path.join(os.path.expanduser("~"), ".local", "bin", "sculta.exe"))
    else:
        candidates.append(os.path.expanduser("~/.local/bin/sculta"))
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def resolve_sculta(prefs):
    path = (prefs.sculta_path or "").strip().strip('"') if prefs else ""
    if path and os.path.isfile(path):
        return path
    found = detect_sculta()
    if found and prefs is not None:
        prefs.sculta_path = found
    return found


def run_cli(exe, args, timeout):
    return subprocess.run(
        [exe] + list(args),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=CREATE_NO_WINDOW,
        cwd=tempfile.gettempdir(),
    )


def ensure_tmp():
    path = os.path.join(tempfile.gettempdir(), "sculta_panel")
    os.makedirs(path, exist_ok=True)
    return path


def parse_obs(stdout):
    text = (stdout or "").strip()
    if not text:
        return {}
    try:
        return json.loads(text)
    except ValueError:
        pass
    for line in reversed(text.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except ValueError:
                continue
    return {}


def short_lines(text, width=44, limit=7):
    lines = []
    for raw in (text or "").splitlines():
        raw = raw.strip()
        if not raw:
            continue
        while len(raw) > width:
            lines.append(raw[:width])
            raw = raw[width:]
        lines.append(raw)
        if len(lines) >= limit:
            return lines[:limit]
    return lines[:limit]


# --------------------------------------------------------------------------- preview icons

def get_previews():
    global _PREVIEWS
    if _PREVIEWS is None:
        _PREVIEWS = bpy.utils.previews.new()
    return _PREVIEWS


def load_preview_icon(png_path):
    pc = get_previews()
    for key in list(pc.keys()):
        try:
            del pc[key]
        except Exception:
            pass
    thumb = pc.load("current", png_path, "IMAGE")
    return int(thumb.icon_id)


# --------------------------------------------------------------------------- scene helpers

def remove_generated():
    old_mats = set()
    removed = 0
    for ob in list(bpy.data.objects):
        if not ob.get("sculta_gen"):
            continue
        for slot in getattr(ob, "material_slots", []):
            if slot.material is not None:
                old_mats.add(slot.material)
        data = ob.data if ob.type == "MESH" else None
        bpy.data.objects.remove(ob, do_unlink=True)
        removed += 1
        if data is not None and data.users == 0:
            try:
                bpy.data.meshes.remove(data)
            except Exception:
                pass
    for mat in old_mats:
        if mat.get("sculta_gen") and mat.users == 0:
            try:
                bpy.data.materials.remove(mat)
            except Exception:
                pass
    return removed


def ensure_collection(context, name):
    name = (name or "").strip() or "Sculta"
    coll = bpy.data.collections.get(name)
    if coll is None:
        coll = bpy.data.collections.new(name)
    scene_coll = context.scene.collection
    if coll.name not in scene_coll.children:
        try:
            scene_coll.children.link(coll)
        except RuntimeError:
            pass
    return coll


def import_result(context, glb_path, replace, collection_name):
    if replace:
        remove_generated()
    before = {o.name for o in bpy.data.objects}
    result = bpy.ops.import_scene.gltf(filepath=glb_path)
    if "FINISHED" not in result:
        raise ScultaError("Blender не смог импортировать GLB из Sculta")
    new_objs = [o for o in bpy.data.objects if o.name not in before]
    coll = ensure_collection(context, collection_name)
    for ob in new_objs:
        ob["sculta_gen"] = True
        for c in list(ob.users_collection):
            c.objects.unlink(ob)
        coll.objects.link(ob)
        for slot in getattr(ob, "material_slots", []):
            if slot.material is not None:
                slot.material["sculta_gen"] = True
    return new_objs, coll


def summarize(data):
    parts = data.get("parts") or {}
    total = len(parts)
    wt = bool(parts) and all(bool(p.get("watertight")) for p in parts.values())
    nm = 0
    for p in parts.values():
        nm += int(p.get("non_manifold_edges", 0) or 0) + int(p.get("non_manifold_verts", 0) or 0)
    try:
        ms = float(data.get("elapsed_ms", 0.0) or 0.0)
    except (TypeError, ValueError):
        ms = 0.0
    names = ", ".join(sorted(parts.keys())[:4])
    if total > 4:
        names += ", …"
    return "OK {:.1f} мс · частей: {} · WT {} · NM={}".format(ms, total, "ok" if wt else "FAIL", nm), names


def eval_sculta(context, text, do_import, do_render,
                use_scene=None, replace=None, view=None, collection=None):
    """Запустить sculta eval. Возвращает (data, glb_path, png_path, new_objs, coll_name)."""
    global _PREVIEW_SEQ
    props = context.scene.sculta_props
    prefs = get_prefs(context)
    if prefs is None:
        raise ScultaError("Sculta Panel выключен в Preferences → Add-ons")
    exe = resolve_sculta(prefs)
    if not exe:
        raise ScultaError(
            "sculta.exe не найден. Скачайте sculta-windows-x86_64.zip с GitHub Releases "
            "или укажите путь к sculta.exe в поле ниже."
        )
    source = text.as_string() if text is not None else ""
    if not source.strip():
        raise ScultaError("Скрипт пуст: выберите текст в списке или нажмите «Новый».")
    tmp = ensure_tmp()
    script_path = os.path.join(tmp, "script.sculta")
    with open(script_path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(source)
    glb_path = os.path.join(tmp, "scene.glb")
    png_path = None
    if do_import and os.path.exists(glb_path):
        try:
            os.remove(glb_path)
        except OSError:
            pass
    if do_render:
        _PREVIEW_SEQ += 1
        png_path = os.path.join(tmp, "preview_{}.png".format(_PREVIEW_SEQ))
    use_scene_val = props.use_scene if use_scene is None else bool(use_scene)
    view_val = view if view in VIEW_KEYS else props.view
    cmd = ["eval", "--strict", "--json"]
    if use_scene_val:
        cmd.append("--scene")
    if do_import:
        cmd += ["--out", glb_path]
    if do_render:
        cmd += ["--render", png_path, "--view", view_val, "--size", "512"]
    cmd.append(script_path)
    try:
        proc = run_cli(exe, cmd, max(5, int(prefs.timeout)))
    except subprocess.TimeoutExpired:
        raise ScultaError("sculta не ответил за {} с".format(int(prefs.timeout)))
    except OSError as exc:
        raise ScultaError("Не удалось запустить {}: {}".format(exe, exc))
    data = parse_obs(proc.stdout)
    if proc.returncode != 0 or not data.get("ok", False):
        message = data.get("error") or data.get("text") or ""
        if proc.stderr and proc.stderr.strip():
            message = (message + "\n" + proc.stderr.strip()).strip()
        if not message:
            message = (proc.stdout or "").strip() or "sculta завершился с кодом {}".format(proc.returncode)
        raise ScultaError(message)
    new_objs = []
    coll_name = ""
    if do_import:
        if not os.path.isfile(glb_path):
            raise ScultaError("sculta не создал GLB: проверьте, что в скрипте есть хотя бы одна деталь")
        replace_val = props.replace_old if replace is None else bool(replace)
        coll_val = props.collection if collection is None else str(collection)
        new_objs, coll = import_result(context, glb_path, replace_val, coll_val)
        coll_name = coll.name
    return data, glb_path, png_path, new_objs, coll_name


def open_in_text_editor(context, text):
    win = context.window
    if win is None:
        return False
    for area in win.screen.areas:
        if area.type == "TEXT_EDITOR":
            area.spaces.active.text = text
            return True
    scripting = bpy.data.workspaces.get("Scripting")
    if scripting is not None and win.workspace != scripting:
        try:
            win.workspace = scripting
        except Exception:
            return False
        for area in win.screen.areas:
            if area.type == "TEXT_EDITOR":
                area.spaces.active.text = text
                return True
    return False


# --------------------------------------------------------------------------- chat bridge

def bridge_root():
    prefs = get_prefs_standalone()
    base = (prefs.bridge_dir or "").strip().strip('"') if prefs else ""
    if not base:
        base = os.path.join(tempfile.gettempdir(), "sculta_bridge")
    return base


def write_json_atomic(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False)
    os.replace(tmp, path)


def bridge_text(script, name):
    """Создать или обновить текст Blender для скрипта из чата."""
    raw = (name or "sculta_chat").strip() or "sculta_chat"
    base = os.path.basename(raw.replace("\\", "/")).strip()
    if base.lower().endswith(".sculta"):
        base = base[:-7]
    base = "".join(ch for ch in base if ch.isalnum() or ch in "-_. ").strip(" .") or "sculta_chat"
    text_name = base + ".sculta"
    text = bpy.data.texts.get(text_name)
    if text is not None and not text.get("sculta_chat"):
        index = 2
        while True:
            alt = "{}_{}.sculta".format(base, index)
            candidate = bpy.data.texts.get(alt)
            if candidate is None or candidate.get("sculta_chat"):
                text_name, text = alt, candidate
                break
            index += 1
    if text is None:
        text = bpy.data.texts.new(text_name)
    else:
        text.clear()
    text.write(script if script.endswith("\n") else script + "\n")
    text.use_fake_user = True
    text["sculta_chat"] = True
    return text


def bridge_cleanup(inbox, outbox):
    now = time.time()
    for folder in (inbox, outbox):
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        for name in names:
            path = os.path.join(folder, name)
            try:
                if now - os.path.getmtime(path) > 3600:
                    os.remove(path)
            except OSError:
                pass


def frame_objects(win, scene, objs):
    """Выделить импортированные объекты и навести на них 3D Viewport."""
    if win is None or not objs:
        return
    try:
        area = next((a for a in win.screen.areas if a.type == "VIEW_3D"), None)
        region = next((r for r in area.regions if r.type == "WINDOW"), None) if area else None
        with bpy.context.temp_override(window=win, scene=scene, area=area, region=region):
            view_layer = scene.view_layers[0]
            for ob in view_layer.objects:
                ob.select_set(False)
            for ob in objs:
                if ob.name in view_layer.objects:
                    ob.select_set(True)
            if objs[0].name in view_layer.objects:
                view_layer.objects.active = objs[0]
            if area is not None and region is not None:
                bpy.ops.view3d.view_selected(use_all_regions=False)
    except Exception:
        pass


def bridge_run_python(job_id, code, win, scene):
    """Выполнить Python-код в главном потоке Blender (текущая сцена)."""
    import contextlib
    import io
    stdout = io.StringIO()
    namespace = {"__name__": "__main__", "bpy": bpy}
    error = None
    try:
        compiled = compile(code, "<sculta_chat_python>", "exec")
        with bpy.context.temp_override(window=win, scene=scene):
            with contextlib.redirect_stdout(stdout):
                exec(compiled, namespace, namespace)
    except Exception:
        error = traceback.format_exc()
    payload = {"id": job_id, "ok": error is None, "stdout": stdout.getvalue()}
    if error:
        payload["error"] = error
        payload["error_kind"] = "python"
    elif "result" in namespace and namespace["result"] is not None:
        try:
            payload["result"] = json.loads(json.dumps(namespace["result"], ensure_ascii=False, default=str))
        except Exception:
            payload["result"] = str(namespace["result"])
    return payload


def bridge_run_job(path, win):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            job = json.load(handle)
    except Exception as exc:
        return {"id": "", "ok": False, "error": "Некорректный файл задания: {}".format(exc)}
    job_id = str(job.get("id", ""))
    if job.get("kind") == "python" or isinstance(job.get("python"), str):
        if win is None:
            windows = list(bpy.context.window_manager.windows)
            win = windows[0] if windows else None
        if win is None:
            return {"id": job_id, "ok": False, "error": "Нет открытого окна Blender (нужен GUI-режим)"}
        return bridge_run_python(job_id, str(job.get("python") or ""), win, win.scene)
    script = job.get("script")
    if not isinstance(script, str) or not script.strip():
        return {"id": job_id, "ok": False, "error": "Пустой скрипт"}
    if win is None:
        windows = list(bpy.context.window_manager.windows)
        win = windows[0] if windows else None
    if win is None:
        return {"id": job_id, "ok": False, "error": "Нет открытого окна Blender (нужен GUI-режим)"}
    scene = win.scene
    try:
        with bpy.context.temp_override(window=win, scene=scene):
            props = scene.sculta_props
            text = bridge_text(script, job.get("name"))
            props.text = text
            do_import = bool(job.get("do_import", True))
            do_render = bool(job.get("render", True))
            view = job.get("view") if job.get("view") in VIEW_KEYS else None
            data, _glb, png, new_objs, coll_name = eval_sculta(
                bpy.context,
                text,
                do_import=do_import,
                do_render=do_render,
                use_scene=job.get("use_scene"),
                replace=job.get("replace"),
                view=view,
                collection=job.get("collection"),
            )
            summary, _names = summarize(data)
            props.error = ""
            props.status = summary + (" · объектов: {}".format(len(new_objs)) if new_objs else "")
            if png and os.path.isfile(png):
                try:
                    props.preview_icon = load_preview_icon(png)
                    props.preview_png = png
                except Exception:
                    pass
            if bool(job.get("frame", True)):
                frame_objects(win, scene, new_objs)
            parts = sorted((data.get("parts") or {}).keys())
            return {
                "id": job_id,
                "ok": True,
                "status": summary,
                "error": "",
                "text": text.name,
                "objects": [ob.name for ob in new_objs],
                "parts": parts,
                "collection": coll_name,
                "scene": scene.name,
                "preview": png or "",
                "elapsed_ms": data.get("elapsed_ms"),
            }
    except ScultaError as exc:
        try:
            props = scene.sculta_props
            props.error = str(exc)
            props.status = ""
        except Exception:
            pass
        return {"id": job_id, "ok": False, "error": str(exc), "status": "", "error_kind": "sculta"}
    except Exception as exc:
        traceback.print_exc()
        return {"id": job_id, "ok": False, "error": "{}: {}".format(type(exc).__name__, exc), "error_kind": "internal"}


def bridge_tick():
    """Таймер главного потока Blender: alive-файл и обработка заданий из inbox."""
    global _BRIDGE_LAST_ALIVE, _BRIDGE_LAST_CLEAN
    try:
        prefs = get_prefs_standalone()
        if prefs is None or not prefs.chat_bridge:
            return 0.5
        root = bridge_root()
        inbox = os.path.join(root, "inbox")
        outbox = os.path.join(root, "outbox")
        os.makedirs(inbox, exist_ok=True)
        os.makedirs(outbox, exist_ok=True)
        now = time.time()
        windows = list(bpy.context.window_manager.windows)
        win = windows[0] if windows else None
        if now - _BRIDGE_LAST_ALIVE >= 3.0:
            _BRIDGE_LAST_ALIVE = now
            try:
                write_json_atomic(os.path.join(root, "alive.json"), {
                    "pid": os.getpid(),
                    "blender": bpy.app.version_string,
                    "addon": ".".join(str(part) for part in bl_info.get("version", ())),
                    "python_jobs": True,
                    "scene": win.scene.name if win is not None else "",
                    "file": bpy.data.filepath,
                    "time": now,
                })
            except Exception:
                pass
        try:
            names = sorted(n for n in os.listdir(inbox) if n.endswith(".json") and ".claim_" not in n)
        except OSError:
            names = []
        for name in names:
            src = os.path.join(inbox, name)
            claimed = os.path.join(inbox, name[:-5] + ".claim_{}.json".format(os.getpid()))
            try:
                os.replace(src, claimed)
            except OSError:
                continue
            result = bridge_run_job(claimed, win)
            try:
                write_json_atomic(os.path.join(outbox, name), result)
            except Exception:
                traceback.print_exc()
            try:
                os.remove(claimed)
            except OSError:
                pass
            break
        if now - _BRIDGE_LAST_CLEAN >= 120.0:
            _BRIDGE_LAST_CLEAN = now
            bridge_cleanup(inbox, outbox)
    except Exception:
        traceback.print_exc()
    return 0.3


def bridge_alive_age():
    path = os.path.join(bridge_root(), "alive.json")
    try:
        return max(0.0, time.time() - os.path.getmtime(path))
    except OSError:
        return None


# --------------------------------------------------------------------------- properties

class SCULTA_AP_prefs(AddonPreferences):
    bl_idname = ADDON_ID

    sculta_path: StringProperty(
        name="sculta.exe",
        description="Путь к sculta.exe. Пусто — автопоиск (SCULTA_BIN, PATH, %LOCALAPPDATA%\\sculta\\bin)",
        subtype="FILE_PATH",
        default="",
    )
    timeout: IntProperty(
        name="Таймаут, с",
        description="Сколько ждать sculta eval",
        default=180,
        min=5,
        max=3600,
    )
    chat_bridge: BoolProperty(
        name="Чат-мост (OpenCode)",
        description="Принимать скрипты от агента из папки обмена и выполнять их в текущей сцене",
        default=True,
    )
    bridge_dir: StringProperty(
        name="Папка моста",
        description="Пусто — %TEMP%\\sculta_bridge",
        subtype="DIR_PATH",
        default="",
    )

    def draw(self, context):
        layout = self.layout
        col = layout.column(align=True)
        col.prop(self, "sculta_path")
        col.prop(self, "timeout")
        col.separator()
        col.prop(self, "chat_bridge")
        col.prop(self, "bridge_dir")
        found = resolve_sculta(self) or detect_sculta()
        if found:
            col.label(text="Найден: " + found, icon="INFO")
        else:
            col.label(text="sculta.exe не найден", icon="ERROR")
        if self.chat_bridge:
            age = bridge_alive_age()
            if age is not None and age < 12:
                col.label(text="Мост активен: " + bridge_root(), icon="CHECKMARK")
            else:
                col.label(text="Мост ещё не отвечал: " + bridge_root(), icon="INFO")


class SCULTA_PG_props(PropertyGroup):
    text: PointerProperty(
        name="Скрипт",
        description="Текст Blender с кодом Sculta-Pipe",
        type=bpy.types.Text,
    )
    use_scene: BoolProperty(
        name="Все части",
        description="Передавать --scene: экспортировать и рендерить все именованные детали",
        default=True,
    )
    replace_old: BoolProperty(
        name="Заменять",
        description="Удалять объекты и материалы прошлого запуска Sculta перед импортом",
        default=True,
    )
    show_preview: BoolProperty(
        name="Превью",
        description="Рендерить 4-view превью при выполнении",
        default=True,
    )
    view: EnumProperty(name="Вид", items=VIEW_ITEMS, default="quad")
    collection: StringProperty(
        name="Коллекция",
        description="Коллекция для импортированных деталей",
        default="Sculta",
    )
    status: StringProperty(default="", options={"SKIP_SAVE"})
    error: StringProperty(default="", options={"SKIP_SAVE"})
    preview_icon: IntProperty(default=0, options={"SKIP_SAVE"})
    preview_png: StringProperty(default="", options={"SKIP_SAVE"})


# --------------------------------------------------------------------------- operators

class SCULTA_OT_run(Operator):
    bl_idname = "sculta.run"
    bl_label = "Выполнить"
    bl_description = "Вычислить скрипт Sculta (--strict) и импортировать детали в коллекцию"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        props = context.scene.sculta_props
        try:
            data, _glb, png, new_objs, _coll = eval_sculta(
                context, props.text, do_import=True, do_render=props.show_preview
            )
        except ScultaError as exc:
            props.error = str(exc)
            props.status = ""
            first = short_lines(str(exc), width=200, limit=1)
            self.report({"ERROR"}, first[0] if first else "Sculta: ошибка")
            return {"CANCELLED"}
        props.error = ""
        summary, names = summarize(data)
        if new_objs:
            summary += " · объектов: {}".format(len(new_objs))
        props.status = summary + ("\n" + names if names else "")
        self._update_preview(props, png)
        self.report({"INFO"}, summary)
        return {"FINISHED"}

    @staticmethod
    def _update_preview(props, png):
        if png and os.path.isfile(png):
            try:
                props.preview_icon = load_preview_icon(png)
                props.preview_png = png
            except Exception:
                props.preview_icon = 0


class SCULTA_OT_preview(Operator):
    bl_idname = "sculta.preview"
    bl_label = "Только превью"
    bl_description = "Вычислить скрипт и отрисовать превью, не меняя сцену"

    def execute(self, context):
        props = context.scene.sculta_props
        try:
            data, _glb, png, _objs, _coll = eval_sculta(context, props.text, do_import=False, do_render=True)
        except ScultaError as exc:
            props.error = str(exc)
            props.status = ""
            first = short_lines(str(exc), width=200, limit=1)
            self.report({"ERROR"}, first[0] if first else "Sculta: ошибка")
            return {"CANCELLED"}
        props.error = ""
        summary, names = summarize(data)
        props.status = summary + "\n" + names if names else summary
        SCULTA_OT_run._update_preview(props, png)
        self.report({"INFO"}, summary)
        return {"FINISHED"}


class SCULTA_OT_open_preview(Operator):
    bl_idname = "sculta.open_preview"
    bl_label = "Открыть PNG"
    bl_description = "Открыть последнее превью системным просмотрщиком"

    def execute(self, context):
        path = context.scene.sculta_props.preview_png
        if not path or not os.path.isfile(path):
            self.report({"ERROR"}, "Превью ещё не сгенерировано")
            return {"CANCELLED"}
        try:
            if os.name == "nt":
                os.startfile(path)  # noqa: S606
            elif sys.platform == "darwin":
                subprocess.Popen(["open", path])
            else:
                subprocess.Popen(["xdg-open", path])
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return {"FINISHED"}


class SCULTA_OT_new_script(Operator):
    bl_idname = "sculta.new_script"
    bl_label = "Новый"
    bl_description = "Создать новый текст Sculta-Pipe и открыть его в Text Editor"

    def execute(self, context):
        props = context.scene.sculta_props
        name = "sculta_script.sculta"
        index = 2
        while name in bpy.data.texts:
            name = "sculta_script_{:02d}.sculta".format(index)
            index += 1
        text = bpy.data.texts.new(name)
        text.write(DEFAULT_SCRIPT)
        text.use_fake_user = True
        props.text = text
        props.error = ""
        if not open_in_text_editor(context, text):
            self.report({"INFO"}, "Текст создан: откройте Text Editor и выберите " + name)
        return {"FINISHED"}


class SCULTA_OT_edit_script(Operator):
    bl_idname = "sculta.edit_script"
    bl_label = "Редактировать"
    bl_description = "Открыть выбранный текст в Text Editor"

    def execute(self, context):
        props = context.scene.sculta_props
        if props.text is None:
            self.report({"ERROR"}, "Сначала создайте или выберите скрипт")
            return {"CANCELLED"}
        if not open_in_text_editor(context, props.text):
            self.report({"INFO"}, "Откройте Text Editor (Shift+F11) и выберите " + props.text.name)
        return {"FINISHED"}


class SCULTA_OT_import_script(Operator, ImportHelper):
    bl_idname = "sculta.import_script"
    bl_label = "Открыть .sculta"
    bl_description = "Загрузить файл .sculta как текст Blender"

    filename_ext = ".sculta"
    filter_glob: StringProperty(default="*.sculta;*.txt", options={"HIDDEN"})

    def execute(self, context):
        try:
            with open(self.filepath, "r", encoding="utf-8", errors="replace") as handle:
                source = handle.read()
        except OSError as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        name = os.path.basename(self.filepath)
        text = bpy.data.texts.new(name)
        text.write(source)
        text.use_fake_user = True
        props = context.scene.sculta_props
        props.text = text
        props.error = ""
        if not open_in_text_editor(context, text):
            self.report({"INFO"}, "Текст загружен: " + text.name)
        return {"FINISHED"}


class SCULTA_OT_export_script(Operator, ExportHelper):
    bl_idname = "sculta.export_script"
    bl_label = "Сохранить .sculta"
    bl_description = "Сохранить выбранный текст в файл .sculta"

    filename_ext = ".sculta"
    filter_glob: StringProperty(default="*.sculta", options={"HIDDEN"})

    def invoke(self, context, event):
        props = context.scene.sculta_props
        if not self.filepath and props.text is not None:
            base = props.text.name
            if not base.lower().endswith(".sculta"):
                base += ".sculta"
            self.filepath = base
        return ExportHelper.invoke(self, context, event)

    def execute(self, context):
        props = context.scene.sculta_props
        if props.text is None:
            self.report({"ERROR"}, "Нет выбранного скрипта")
            return {"CANCELLED"}
        try:
            with open(self.filepath, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(props.text.as_string())
        except OSError as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        self.report({"INFO"}, "Сохранено: " + self.filepath)
        return {"FINISHED"}


# --------------------------------------------------------------------------- N-panel

class SCULTA_PT_main(Panel):
    bl_label = "SculptPilot"
    bl_idname = "SCULTA_PT_main"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "SculptPilot"

    def draw(self, context):
        layout = self.layout
        props = context.scene.sculta_props
        prefs = get_prefs(context)

        box = layout.box()
        box.label(text="Скрипт Sculta-Pipe", icon="TEXT")
        row = box.row(align=True)
        row.prop(props, "text", text="")
        row.operator("sculta.edit_script", text="", icon="TEXT")
        row = box.row(align=True)
        row.operator("sculta.new_script", text="Новый", icon="ADD")
        row.operator("sculta.import_script", text="Открыть", icon="FILE_FOLDER")
        row.operator("sculta.export_script", text="", icon="FILE_TICK")

        col = layout.column(align=True)
        col.scale_y = 1.4
        col.operator("sculta.run", text="Выполнить", icon="PLAY")

        box = layout.box()
        row = box.row(align=True)
        row.prop(props, "use_scene", toggle=True)
        row.prop(props, "replace_old", toggle=True)
        row = box.row(align=True)
        row.prop(props, "show_preview", toggle=True)
        row.prop(props, "view", text="")
        box.prop(props, "collection")

        box = layout.box()
        if props.preview_icon:
            box.label(text="Превью", icon="IMAGE")
            try:
                box.template_icon(icon_value=props.preview_icon, scale=11.0)
            except Exception:
                pass
            row = box.row(align=True)
            row.operator("sculta.preview", text="Обновить", icon="FILE_REFRESH")
            row.operator("sculta.open_preview", text="PNG", icon="FILE_FOLDER")
        else:
            row = box.row(align=True)
            row.operator("sculta.preview", text="Превью", icon="RENDER_STILL")
            row.operator("sculta.open_preview", text="PNG", icon="FILE_FOLDER")

        if props.error:
            box = layout.box()
            col = box.column(align=True)
            for line in short_lines(props.error):
                col.label(text=line, icon="ERROR")
        elif props.status:
            box = layout.box()
            for line in short_lines(props.status):
                box.label(text=line, icon="INFO")

        if prefs is not None:
            box = layout.box()
            box.label(text="sculta.exe", icon="CONSOLE")
            box.prop(prefs, "sculta_path", text="")
            if not prefs.sculta_path and not detect_sculta():
                box.label(text="Не найден", icon="ERROR")
            if prefs.chat_bridge:
                age = bridge_alive_age()
                if age is not None and age < 12:
                    box.label(text="Чат-мост: активен", icon="CHECKMARK")
                else:
                    box.label(text="Чат-мост: запускается…", icon="INFO")
            else:
                box.label(text="Чат-мост выключен", icon="INFO")


# --------------------------------------------------------------------------- registration

classes = (
    SCULTA_AP_prefs,
    SCULTA_PG_props,
    SCULTA_OT_run,
    SCULTA_OT_preview,
    SCULTA_OT_open_preview,
    SCULTA_OT_new_script,
    SCULTA_OT_edit_script,
    SCULTA_OT_import_script,
    SCULTA_OT_export_script,
    SCULTA_PT_main,
)


def register():
    global _PREVIEWS, _PREVIEW_SEQ, _BRIDGE_LAST_ALIVE, _BRIDGE_LAST_CLEAN
    _PREVIEWS = None
    _PREVIEW_SEQ = 0
    _BRIDGE_LAST_ALIVE = 0.0
    _BRIDGE_LAST_CLEAN = 0.0
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.sculta_props = PointerProperty(type=SCULTA_PG_props)
    if not bpy.app.timers.is_registered(bridge_tick):
        bpy.app.timers.register(bridge_tick, first_interval=1.0, persistent=True)


def unregister():
    global _PREVIEWS
    try:
        if bpy.app.timers.is_registered(bridge_tick):
            bpy.app.timers.unregister(bridge_tick)
    except Exception:
        pass
    if hasattr(bpy.types.Scene, "sculta_props"):
        del bpy.types.Scene.sculta_props
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
    if _PREVIEWS is not None:
        bpy.utils.previews.remove(_PREVIEWS)
        _PREVIEWS = None
