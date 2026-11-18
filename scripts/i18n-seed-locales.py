#!/usr/bin/env python3
"""为新增的六门语言生成语言包骨架，并写入已确认的核心翻译。

用法：
    python3 scripts/i18n-seed-locales.py          # 生成/更新六个语言包
    python3 scripts/i18n-seed-locales.py --check  # 只校验，不写文件

设计取舍：
- 结构以 zh-CN 为准，缺失的英文（en-US）值回退到中文，保证 key 一个不少；
- 未翻译的条目暂时用英文占位，而不是机翻假充译文——英文至少语义正确，
  且一眼能看出「这条还没翻」；
- 只覆盖本轮已确认的核心文案（导航、通用按钮、应用菜单、语言名），
  其余留给后续批次逐门补齐。

注意：这是**中间态**，六个包目前不是可发布的语言包。
"""

from __future__ import annotations

import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
LOCALES = ROOT / "ui" / "src" / "i18n" / "locales"

# 语言名一律用本族语，所有语言包里都写同一份，方便用户认出自己的语言。
LANG_NAMES = {
    "lang_zh": "简体中文",
    "lang_zh_tw": "繁體中文",
    "lang_en": "English",
    "lang_es": "Español",
    "lang_fr": "Français",
    "lang_de": "Deutsch",
    "lang_pt": "Português (Brasil)",
    "lang_ja": "日本語",
    "lang_ru": "Русский",
}

# 本轮已确认的核心翻译：点分路径 -> 目标语言文案。
# 只收导航、通用按钮、应用菜单三类最高频可见的文案，其余保持英文占位。
TRANSLATIONS: dict[str, dict[str, str]] = {
    "es-ES": {
        "nav.workspace": "Espacio de trabajo",
        "nav.gallery": "Galería",
        "nav.projects": "Proyectos",
        "nav.databases": "Bases de datos",
        "nav.agent": "Agente",
        "nav.capture": "Captura de artículos",
        "nav.git": "Git",
        "nav.settings": "Ajustes",
        "common.save": "Guardar",
        "common.cancel": "Cancelar",
        "common.delete": "Eliminar",
        "common.confirm": "Confirmar",
        "common.delete_confirm_title": "Confirmar eliminación",
        "common.delete_confirm_action": "Eliminar",
        "common.close": "Cerrar",
        "common.loading": "Cargando…",
        "common.retry": "Reintentar",
        "common.edit": "Editar",
        "common.add": "Añadir",
        "common.remove": "Quitar",
        "common.enabled": "Activado",
        "common.disabled": "Desactivado",
        "menu.aria": "Menú de la aplicación",
        "menu.edit": "Editar",
        "menu.view": "Ver",
        "menu.window": "Ventana",
        "menu.quit": "Salir de Trilobite",
        "menu.search": "Buscar en el espacio de trabajo",
        "menu.workspace": "Espacio de trabajo",
        "menu.gallery": "Galería",
        "menu.projects": "Proyectos",
        "menu.agent": "Agente",
        "menu.companion": "Agente acompañante",
        "menu.git": "Git",
        "menu.settings": "Ajustes",
        "menu.ai_panel": "Panel de Agente",
        "menu.minimize": "Minimizar",
        "menu.maximize": "Maximizar / Restaurar",
        "menu.hide_window": "Ocultar en la bandeja",
        "menu.about": "Acerca de Trilobite",
        "settings.appearance.language": "Idioma de la interfaz",
    },
    "fr-FR": {
        "nav.workspace": "Espace de travail",
        "nav.gallery": "Galerie",
        "nav.projects": "Projets",
        "nav.databases": "Bases de données",
        "nav.agent": "Agent",
        "nav.capture": "Collecte d'articles",
        "nav.git": "Git",
        "nav.settings": "Paramètres",
        "common.save": "Enregistrer",
        "common.cancel": "Annuler",
        "common.delete": "Supprimer",
        "common.confirm": "Confirmer",
        "common.delete_confirm_title": "Confirmer la suppression",
        "common.delete_confirm_action": "Supprimer",
        "common.close": "Fermer",
        "common.loading": "Chargement…",
        "common.retry": "Réessayer",
        "common.edit": "Modifier",
        "common.add": "Ajouter",
        "common.remove": "Retirer",
        "common.enabled": "Activé",
        "common.disabled": "Désactivé",
        "menu.aria": "Menu de l'application",
        "menu.edit": "Édition",
        "menu.view": "Affichage",
        "menu.window": "Fenêtre",
        "menu.quit": "Quitter Trilobite",
        "menu.search": "Rechercher dans l'espace de travail",
        "menu.workspace": "Espace de travail",
        "menu.gallery": "Galerie",
        "menu.projects": "Projets",
        "menu.agent": "Agent",
        "menu.companion": "Agent compagnon",
        "menu.git": "Git",
        "menu.settings": "Paramètres",
        "menu.ai_panel": "Panneau Agent",
        "menu.minimize": "Réduire",
        "menu.maximize": "Agrandir / Restaurer",
        "menu.hide_window": "Masquer dans la zone de notification",
        "menu.about": "À propos de Trilobite",
        "settings.appearance.language": "Langue de l'interface",
    },
    "de-DE": {
        "nav.workspace": "Arbeitsbereich",
        "nav.gallery": "Galerie",
        "nav.projects": "Projekte",
        "nav.databases": "Datenbanken",
        "nav.agent": "Agent",
        "nav.capture": "Artikel-Sammlung",
        "nav.git": "Git",
        "nav.settings": "Einstellungen",
        "common.save": "Speichern",
        "common.cancel": "Abbrechen",
        "common.delete": "Löschen",
        "common.confirm": "Bestätigen",
        "common.delete_confirm_title": "Löschen bestätigen",
        "common.delete_confirm_action": "Löschen",
        "common.close": "Schließen",
        "common.loading": "Wird geladen…",
        "common.retry": "Erneut versuchen",
        "common.edit": "Bearbeiten",
        "common.add": "Hinzufügen",
        "common.remove": "Entfernen",
        "common.enabled": "Aktiviert",
        "common.disabled": "Deaktiviert",
        "menu.aria": "Anwendungsmenü",
        "menu.edit": "Bearbeiten",
        "menu.view": "Ansicht",
        "menu.window": "Fenster",
        "menu.quit": "Trilobite beenden",
        "menu.search": "Im Arbeitsbereich suchen",
        "menu.workspace": "Arbeitsbereich",
        "menu.gallery": "Galerie",
        "menu.projects": "Projekte",
        "menu.agent": "Agent",
        "menu.companion": "Begleitagent",
        "menu.git": "Git",
        "menu.settings": "Einstellungen",
        "menu.ai_panel": "Agent-Bereich",
        "menu.minimize": "Minimieren",
        "menu.maximize": "Maximieren / Wiederherstellen",
        "menu.hide_window": "In den Infobereich ausblenden",
        "menu.about": "Über Trilobite",
        "settings.appearance.language": "Sprache der Oberfläche",
    },
    "pt-BR": {
        "nav.workspace": "Área de trabalho",
        "nav.gallery": "Galeria",
        "nav.projects": "Projetos",
        "nav.databases": "Bancos de dados",
        "nav.agent": "Agente",
        "nav.capture": "Coleta de artigos",
        "nav.git": "Git",
        "nav.settings": "Configurações",
        "common.save": "Salvar",
        "common.cancel": "Cancelar",
        "common.delete": "Excluir",
        "common.confirm": "Confirmar",
        "common.delete_confirm_title": "Confirmar exclusão",
        "common.delete_confirm_action": "Excluir",
        "common.close": "Fechar",
        "common.loading": "Carregando…",
        "common.retry": "Tentar novamente",
        "common.edit": "Editar",
        "common.add": "Adicionar",
        "common.remove": "Remover",
        "common.enabled": "Ativado",
        "common.disabled": "Desativado",
        "menu.aria": "Menu do aplicativo",
        "menu.edit": "Editar",
        "menu.view": "Exibir",
        "menu.window": "Janela",
        "menu.quit": "Sair do Trilobite",
        "menu.search": "Pesquisar na área de trabalho",
        "menu.workspace": "Área de trabalho",
        "menu.gallery": "Galeria",
        "menu.projects": "Projetos",
        "menu.agent": "Agente",
        "menu.companion": "Agente companheiro",
        "menu.git": "Git",
        "menu.settings": "Configurações",
        "menu.ai_panel": "Painel do Agente",
        "menu.minimize": "Minimizar",
        "menu.maximize": "Maximizar / Restaurar",
        "menu.hide_window": "Ocultar na bandeja",
        "menu.about": "Sobre o Trilobite",
        "settings.appearance.language": "Idioma da interface",
    },
    "ja-JP": {
        "nav.workspace": "ワークスペース",
        "nav.gallery": "ギャラリー",
        "nav.projects": "プロジェクト",
        "nav.databases": "データベース",
        "nav.agent": "エージェント",
        "nav.capture": "記事キャプチャ",
        "nav.git": "Git",
        "nav.settings": "設定",
        "common.save": "保存",
        "common.cancel": "キャンセル",
        "common.delete": "削除",
        "common.confirm": "確認",
        "common.delete_confirm_title": "削除の確認",
        "common.delete_confirm_action": "削除する",
        "common.close": "閉じる",
        "common.loading": "読み込み中…",
        "common.retry": "再試行",
        "common.edit": "編集",
        "common.add": "追加",
        "common.remove": "削除",
        "common.enabled": "有効",
        "common.disabled": "無効",
        "menu.aria": "アプリケーションメニュー",
        "menu.edit": "編集",
        "menu.view": "表示",
        "menu.window": "ウインドウ",
        "menu.quit": "Trilobite を終了",
        "menu.search": "ワークスペース内を検索",
        "menu.workspace": "ワークスペース",
        "menu.gallery": "ギャラリー",
        "menu.projects": "プロジェクト",
        "menu.agent": "エージェント",
        "menu.companion": "コンパニオンエージェント",
        "menu.git": "Git",
        "menu.settings": "設定",
        "menu.ai_panel": "エージェントパネル",
        "menu.minimize": "最小化",
        "menu.maximize": "最大化 / 元に戻す",
        "menu.hide_window": "トレイに隠す",
        "menu.about": "Trilobite について",
        "settings.appearance.language": "表示言語",
    },
    "ru-RU": {
        "nav.workspace": "Рабочая область",
        "nav.gallery": "Галерея",
        "nav.projects": "Проекты",
        "nav.databases": "Базы данных",
        "nav.agent": "Агент",
        "nav.capture": "Сбор статей",
        "nav.git": "Git",
        "nav.settings": "Настройки",
        "common.save": "Сохранить",
        "common.cancel": "Отмена",
        "common.delete": "Удалить",
        "common.confirm": "Подтвердить",
        "common.delete_confirm_title": "Подтвердить удаление",
        "common.delete_confirm_action": "Удалить",
        "common.close": "Закрыть",
        "common.loading": "Загрузка…",
        "common.retry": "Повторить",
        "common.edit": "Изменить",
        "common.add": "Добавить",
        "common.remove": "Убрать",
        "common.enabled": "Включено",
        "common.disabled": "Отключено",
        "menu.aria": "Меню приложения",
        "menu.edit": "Правка",
        "menu.view": "Вид",
        "menu.window": "Окно",
        "menu.quit": "Выйти из Trilobite",
        "menu.search": "Поиск в рабочей области",
        "menu.workspace": "Рабочая область",
        "menu.gallery": "Галерея",
        "menu.projects": "Проекты",
        "menu.agent": "Агент",
        "menu.companion": "Агент-компаньон",
        "menu.git": "Git",
        "menu.settings": "Настройки",
        "menu.ai_panel": "Панель агента",
        "menu.minimize": "Свернуть",
        "menu.maximize": "Развернуть / Восстановить",
        "menu.hide_window": "Скрыть в трее",
        "menu.about": "О Trilobite",
        "settings.appearance.language": "Язык интерфейса",
    },
}


def load(name: str) -> dict:
    return json.loads((LOCALES / f"{name}.json").read_text(encoding="utf-8-sig"))


def dump(name: str, data: dict) -> None:
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    (LOCALES / f"{name}.json").write_text(text, encoding="utf-8-sig")


def seed_from(source: dict, fill: dict) -> dict:
    """以 source 的 key 结构为准，取 fill 的值；fill 缺失时回退 source 的值。"""
    out: dict = {}
    for k, v in source.items():
        fv = fill.get(k) if isinstance(fill, dict) else None
        if isinstance(v, dict):
            out[k] = seed_from(v, fv if isinstance(fv, dict) else {})
        else:
            out[k] = fv if isinstance(fv, str) else v
    return out


def set_path(data: dict, path: str, value: str) -> bool:
    parts = path.split(".")
    cur = data
    for p in parts[:-1]:
        nxt = cur.get(p)
        if not isinstance(nxt, dict):
            return False
        cur = nxt
    if parts[-1] not in cur:
        return False
    cur[parts[-1]] = value
    return True


def apply_lang_names(data: dict) -> int:
    """语言名是新增 key，这里按「创建」语义写入，不要求预先存在。"""
    settings = data.setdefault("settings", {})
    appearance = settings.setdefault("appearance", {})
    for key, value in LANG_NAMES.items():
        appearance[key] = value
    return len(LANG_NAMES)


def main() -> int:
    check = "--check" in sys.argv
    zh = load("zh-CN")
    en = load("en-US")

    # 三个既有语言包补上新增的语言名，界面才能列出九种语言。
    for name in ("zh-CN", "en-US", "zh-TW"):
        data = load(name)
        n = apply_lang_names(data)
        if n != len(LANG_NAMES):
            print(f"[FAIL] {name}: 只写入 {n}/{len(LANG_NAMES)} 个语言名")
            return 1
        if not check:
            dump(name, data)
        print(f"[ok] {name}: 补全 {n} 个语言名")

    for locale, pairs in TRANSLATIONS.items():
        data = seed_from(zh, en)
        apply_lang_names(data)

        missing = [path for path in pairs if not set_path(data, path, pairs[path])]
        if missing:
            print(f"[FAIL] {locale}: 以下路径不存在 {missing}")
            return 1

        if not check:
            dump(locale, data)
        print(f"[ok] {locale}: 骨架已生成，核心译文 {len(pairs)} 条")

    if check:
        print("\n--check 模式：未写文件")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
