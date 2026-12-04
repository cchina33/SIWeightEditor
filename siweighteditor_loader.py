# -*- coding: utf-8 -*-
"""plug-ins フォルダから SIWeightEditor-master_improve を起動するためのランチャープラグイン。"""

import importlib
import inspect
import os
import sys

from maya import cmds
import maya.api.OpenMaya as om2


PACKAGE_DIR_NAME = "SIWeightEditor-master_improve"
LOADER_PLUGIN_NAME = "siweighteditor_loader.py"
BUNDLED_PLUGINS = (
    "bake_skin_weight_improve.py",
    "siwe_bone_visualizer.py",
)


def maya_useNewAPI():
    """OpenMaya API 2.0 準拠であることを宣言する。"""
    pass


def _resolve_loader_dir(mplugin):
    """MFnPlugin.loadPath() 等から本ランチャーの配置ディレクトリを取得する。"""
    candidates = []
    try:
        load_path = mplugin.loadPath()
        if load_path:
            candidates.append(load_path)
    except Exception:
        pass

    try:
        plugin_path = cmds.pluginInfo(LOADER_PLUGIN_NAME, query=True, path=True)
        if plugin_path:
            candidates.append(plugin_path)
    except Exception:
        pass

    file_path = globals().get("__file__")
    if file_path:
        candidates.append(file_path)

    try:
        src_path = inspect.getsourcefile(_resolve_loader_dir)
        if src_path:
            candidates.append(src_path)
    except Exception:
        pass

    for path in candidates:
        abs_path = os.path.abspath(path)
        if os.path.isfile(abs_path):
            return os.path.dirname(abs_path)
        if os.path.isdir(abs_path):
            return abs_path

    raise RuntimeError("Could not determine loader plugin directory.")


def _resolve_package_paths(base_dir):
    """配置ディレクトリを基準に scripts / plug-ins フォルダを相対解決する。"""
    package_root = os.path.join(base_dir, PACKAGE_DIR_NAME)
    scripts_dir = os.path.join(package_root, "Contents", "scripts")
    plugins_dir = os.path.join(package_root, "Contents", "plug-ins")
    return package_root, scripts_dir, plugins_dir


def _prioritize_scripts_path(scripts_dir):
    """SIWeightEditor のスクリプトパスを sys.path の先頭に配置する。"""
    norm_target = os.path.normcase(os.path.abspath(scripts_dir))
    existing = [p for p in sys.path if os.path.normcase(os.path.abspath(p)) == norm_target]
    for path in existing:
        try:
            sys.path.remove(path)
        except ValueError:
            pass
    sys.path.insert(0, scripts_dir)


def _load_bundled_plugins(plugins_dir):
    """同梱プラグインを相対パスからロードする。"""
    for plugin_name in BUNDLED_PLUGINS:
        plugin_path = os.path.join(plugins_dir, plugin_name)
        if not os.path.exists(plugin_path):
            continue
        try:
            if not cmds.pluginInfo(plugin_name, query=True, loaded=True):
                cmds.loadPlugin(plugin_path, quiet=True)
        except Exception as exc:
            sys.stderr.write("SIWeightEditor Improve loader: failed to load {0}: {1}\n".format(plugin_name, exc))


def _deferred_startup():
    """Maya UI 構築後にメニューとランタイムコマンドを登録する。"""
    try:
        from siweighteditor_improve import startup
        importlib.reload(startup)
        startup.execute(force=True)
    except Exception as exc:
        sys.stderr.write("SIWeightEditor Improve loader: startup failed: {0}\n".format(exc))


def initializePlugin(mobject):
    """プラグインマネージャからのロード時にパス設定・同梱プラグイン読込・メニュー登録を行う。"""
    mplugin = om2.MFnPlugin(mobject, "SIWeightEditorImprove", "1.0", "Any")

    base_dir = _resolve_loader_dir(mplugin)
    package_root, scripts_dir, plugins_dir = _resolve_package_paths(base_dir)
    if not os.path.isdir(scripts_dir):
        raise RuntimeError(
            "SIWeightEditor Improve scripts directory not found: {0}".format(scripts_dir)
        )

    _prioritize_scripts_path(scripts_dir)
    _load_bundled_plugins(plugins_dir)

    cmds.evalDeferred(_deferred_startup)
    print("SIWeightEditor Improve loaded from:", package_root)


def uninitializePlugin(mobject):
    """プラグインのアンロード時にウィンドウ・描画ノード・メニューを後始末する。"""
    om2.MFnPlugin(mobject)

    try:
        from siweighteditor_improve import siweighteditor
        window = getattr(siweighteditor, "WINDOW", None)
        if window is not None:
            try:
                window.close()
            except Exception:
                pass
    except Exception:
        pass

    try:
        from siweighteditor_improve.viewport import joint_display_helper
        joint_display_helper.cleanup()
    except Exception:
        pass

    try:
        from siweighteditor_improve.viewport import bone_visualizer
        bone_visualizer.cleanup()
    except Exception:
        pass

    try:
        from siweighteditor_improve import startup
        startup.remove_menu()
    except Exception:
        pass
