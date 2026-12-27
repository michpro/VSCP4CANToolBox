"""GUI/venv diagnostics tests (no CAN, no display needed)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import hil  # noqa: F401  (bootstrap)
from hil.virtual import deps
from hil.virtual import gui_check


def test_deps_missing_module_names_interpreter_and_fix():
    """Bare import failure becomes interpreter + install command."""
    try:
        deps.require("definitely_missing_module_xyz")
        assert False, "must raise"
    except ImportError as exc:
        text = str(exc)
        assert "definitely_missing_module_xyz" in text
        assert "Interpreter:" in text
        assert "Fix:" in text


def test_deps_customtkinter_hint_names_requirements():
    """customtkinter hint names requirements.txt install command."""
    text = deps.missing_message("customtkinter",
                                ModuleNotFoundError("No module named "
                                                    "'customtkinter'"))
    assert "requirements.txt" in text


def test_gui_check_gives_reinstall_and_headless():
    """GUI-missing message prints interpreter + reinstall + --no-gui."""
    cause = ModuleNotFoundError("No module named 'customtkinter'")
    text = gui_check.gui_missing_message(cause)
    assert "Interpreter:" in text
    assert "requirements.txt" in text
    assert "--no-gui" in text


def test_panel_gui_raises_actionable_import_error(monkeypatch):
    """PanelGui without customtkinter raises ImportError (not traceback)."""
    import builtins

    from hil.products.touch_switch import panel_gui

    real_import = builtins.__import__

    def _blocked(name, *args, **kwargs):
        if "customtkinter" == name:
            raise ModuleNotFoundError("No module named 'customtkinter'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _blocked)
    try:
        panel_gui.PanelGui(panel=None)
        assert False, "must raise"
    except ImportError as exc:
        assert "--no-gui" in str(exc)


def test_panel_gui_display_color_keeps_dim_night_led_visible():
    """GUI gamma keeps night LED (raw RGB 0,0,10) visibly blue, not black."""
    from hil.products.touch_switch import panel_gui

    red, green, blue = panel_gui.led_display_color(0, 0, 10)
    assert (0, 0) == (red, green)
    assert 0 < blue < 255
    assert (0, 0, 0) == panel_gui.led_display_color(0, 0, 0)
    assert (0, 0, 255) == panel_gui.led_display_color(0, 0, 255)
    assert (255, 255, 255) == panel_gui.led_display_color(255, 255, 255)


def test_temperature_entry_follows_configured_panel_unit():
    """GUI parses active unit and displays C/F from panel state."""
    from hil.products.touch_switch import panel_gui

    assert 25.0 == panel_gui.parse_temperature_value("25")
    assert 66.5 == panel_gui.parse_temperature_value("66,5")
    assert -12.3 == panel_gui.parse_temperature_value(" -12.3 ")
    for bad in ("", "abc", "nan", "inf", "-inf"):
        assert None is panel_gui.parse_temperature_value(bad)
    assert 60.0 == panel_gui.temperature_to_celsius(140.0, True)
    assert 25.0 == panel_gui.temperature_to_celsius(77.0, True)
    assert 25.0 == panel_gui.temperature_to_celsius(25.0, False)
    assert (25.0, "°C") == panel_gui.temperature_display({
        "celsius": 25.0, "formatted": 250, "is_fahrenheit": False})
    assert (77.0, "°F") == panel_gui.temperature_display({
        "celsius": 25.0, "formatted": 770, "is_fahrenheit": True})


def test_resolve_gui_config_defaults_and_yaml_overrides():
    """YAML gui config sets dimensions, resize/scroll policy and appearance."""
    from hil.products.touch_switch import panel_gui

    assert {
        "width": 420, "height": 520,
        "resizable": False, "scrollable": False,
        "appearance": "system",
    } == panel_gui.resolve_gui_config()
    assert {
        "width": 480, "height": 600,
        "resizable": True, "scrollable": True,
        "appearance": "dark",
    } == panel_gui.resolve_gui_config({
        "width": 480, "height": "600",
        "resizable": True, "scrollable": True,
        "appearance": "DARK",
    })
    assert "light" == panel_gui.resolve_gui_config({
        "appearance": "light"})["appearance"]
    assert panel_gui.DEFAULT_GUI_CONFIG == panel_gui.resolve_gui_config({
        "width": "bad", "height": 0, "appearance": "neon",
    })
