"""Build dist/kompas-mcp-<version>.mcpb — a Claude Desktop extension bundle (zip with manifest.json).

The bundle carries the source, pyproject.toml and uv.lock; Claude Desktop starts the server with `uv run`
(uv must be installed: https://docs.astral.sh/uv/). Dependencies are pinned by uv.lock. Enterprise installs use the
MSI/internal index instead (PLAN §10). Nothing from tests/, spikes/ or local caches goes into the bundle.

    uv run python tools/build_mcpb.py
"""

from __future__ import annotations

import json
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from kompas_mcp import __version__  # noqa: E402

TOOLS = [
    ("kompas_status", "Версия КОМПАС, лицензия, модальные окна, политика"),
    ("doc_list", "Открытые документы и их handles"),
    ("doc_open", "Открыть документ; импорт STEP/IGES"),
    ("job_status", "Состояние фонового задания"),
    ("inspect_model", "Дерево, переменные, МЦХ, габарит, свойства, ревизия"),
    ("select", "Грани/рёбра по геометрии; материалы из справочника"),
    ("selection_get", "Что выделил пользователь"),
    ("view_capture", "PNG текущего вида"),
    ("material_pick", "Выбор материала в окне справочника КОМПАС"),
    ("variables_set", "Переменные, выражения, допуски"),
    ("sketch_create", "Эскиз одним вызовом"),
    ("aux_plane", "Смещённая плоскость"),
    ("part_extrude", "Выдавливание"),
    ("part_revolve", "Вращение"),
    ("part_sweep_loft", "Кинематическая операция и операция по сечениям"),
    ("part_thread_rib_draft", "Резьба на валу или в отверстии, ребро жёсткости, уклон"),
    ("part_body", "Многотельные детали: булевы операции, отсечение плоскостью, перенос тел"),
    ("part_fillet_chamfer", "Скругление/фаска"),
    ("part_shell", "Оболочка"),
    ("part_pattern", "Массивы"),
    ("part_hole", "Отверстие с резьбой"),
    ("batch", "Несколько операций одним Ctrl+Z"),
    ("feature_edit", "Переименовать/исключить/удалить операцию"),
    ("part_set_properties", "Обозначение, наименование, материал"),
    ("doc_create", "Новый документ"),
    ("doc_save", "Сохранить / сохранить как"),
    ("doc_close", "Закрыть документ"),
    ("inspect_check", "Проверка геометрии"),
    ("drw_set_stamp", "Основная надпись"),
    ("export", "Экспорт STEP/IGES/STL/PDF/DXF/SVG/PNG/XLSX заданием"),
    ("embodiment", "Исполнения детали"),
    ("asm_add_component", "Компонент в сборку"),
    ("asm_mate", "Сопряжение компонентов"),
    ("asm_edit", "Перемещение, замена, удаление компонентов и сопряжений"),
    ("asm_check_collisions", "Проверка коллизий"),
    ("asm_bom", "Состав изделия"),
    ("drw_create_views", "Ассоциативные виды чертежа"),
    ("drw_add_section", "Разрезы и сечения"),
    ("drw_add_dimension", "Ассоциативные размеры"),
    ("drw_add_positions", "Позиции на сборочном чертеже"),
    ("drw_view_edit", "Масштаб, положение и поворот вида чертежа"),
    ("drw_tech_requirements", "Технические требования"),
    ("drw_rebuild", "Обновить чертёж после изменения модели"),
    ("spec_create", "Спецификация по сборке"),
    ("spec_edit", "Строки спецификации: документация, прочие изделия, материалы"),
    ("project_check", "Готовность комплекта документов в папке"),
]

MANIFEST = {
    "manifest_version": "0.2",
    "name": "kompas-mcp",
    "display_name": "КОМПАС-3D",
    "version": __version__,
    "description": "Локальный MCP-сервер для КОМПАС-3D v25 (COM API7): детали, сборки, чертежи, спецификации, "
                   "экспорт. Работает с уже запущенным КОМПАС.",
    "long_description": "Сервер подключается к запущенному КОМПАС-3D того же пользователя, работает только с "
                        "папками из настройки «Папки проектов», делает бэкап перед изменениями и проверяет "
                        "каждое изменение (объём, ошибки дерева). Сетевых вызовов и телеметрии нет.",
    "author": {"name": "biryak", "url": "https://github.com/biryak"},
    "repository": {"type": "git", "url": "https://github.com/biryak/kompas-otk"},
    "homepage": "https://github.com/biryak/kompas-otk",
    "license": "MIT",
    "keywords": ["КОМПАС-3D", "CAD", "ЕСКД", "MCP"],
    "server": {
        "type": "python",
        "entry_point": "src/kompas_mcp/__main__.py",
        "mcp_config": {
            "command": "uv",
            "args": ["--directory", "${__dirname}", "run", "--frozen", "kompas-mcp", "serve"],
            "env": {"KOMPAS_MCP_ROOTS": "${user_config.roots}", "KOMPAS_MCP_PROFILE": "${user_config.profile}"},
        },
    },
    "user_config": {
        "roots": {"type": "string", "title": "Папки проектов",
                  "description": "Папки, с которыми серверу разрешено работать; несколько — через «;»",
                  "required": True},
        "profile": {"type": "string", "title": "Профиль", "default": "standard",
                    "description": "standard — чтение и построение; read-only — только чтение"},
    },
    "tools": [{"name": n, "description": d} for n, d in TOOLS],
    "prompts": [{"name": n, "description": d} for n, d in (
        ("review_model", "Ревизия модели"), ("create_part_from_spec", "Деталь по заданию"),
        ("modify_parameter", "Изменить параметр"), ("fill_title_block", "Основная надпись"),
        ("batch_export", "Пакетный экспорт"), ("make_drawing", "Чертёж по модели"),
        ("assembly_bom", "Спецификация сборки"),
        ("review_documents", "Сверка модели, чертежа, спецификации и ТЗ"),
        ("precheck", "Самопроверка комплекта перед нормоконтролем"))],
    "compatibility": {"platforms": ["win32"], "runtimes": {"python": ">=3.11,<3.14"}},
}

INCLUDE = ["pyproject.toml", "uv.lock", "README.md", "LICENSE", "src/kompas_mcp"]
EXCLUDE_PARTS = {"__pycache__", ".pytest_cache"}


def _tracked() -> set[Path] | None:
    """Files under git (security audit 0.5.0: a local build must not pick up untracked files); None without git."""
    try:
        out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    return {(ROOT / n).resolve() for n in out.decode("utf-8").split("\0") if n}


def build(out_dir: Path = ROOT / "dist") -> Path:
    out_dir.mkdir(exist_ok=True)
    tracked = _tracked()
    out = out_dir / f"kompas-mcp-{__version__}.mcpb"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(MANIFEST, ensure_ascii=False, indent=2))
        for item in INCLUDE:
            p = ROOT / item
            files = [p] if p.is_file() else [f for f in p.rglob("*") if f.is_file()]
            for f in files:
                if EXCLUDE_PARTS & set(f.parts) or f.suffix == ".pyc":
                    continue
                if tracked is not None and f.resolve() not in tracked:
                    continue
                z.write(f, f.relative_to(ROOT).as_posix())
    return out


if __name__ == "__main__":
    print(build())
