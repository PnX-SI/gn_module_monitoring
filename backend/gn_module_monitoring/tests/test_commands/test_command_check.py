from pathlib import Path

import pytest
from flask import current_app

from gn_module_monitoring import EXTENSION_CODE
from gn_module_monitoring.command.cmd import cmd_check
from gn_module_monitoring.utils.module import list_available_modules

PROTOCOLS_DIR = Path(__file__).parent.parent / "protocols"


class TestCheckCommand:
    @pytest.fixture
    def protocols_dir(self, monkeypatch):
        monkeypatch.setitem(
            current_app.config["MONITORINGS"], "SUB_MODULES_CONFIG_DIRS", [str(PROTOCOLS_DIR)]
        )
        monkeypatch.setitem(
            current_app.extensions[EXTENSION_CODE], "available_modules", list_available_modules()
        )
        return PROTOCOLS_DIR

    def test_check_test_protocol(self, protocols_dir):
        runner = current_app.test_cli_runner()
        result = runner.invoke(cmd_check, ["test_check"])
        assert result.exit_code == 0
        assert "Aucune anomalie détectée" in result.output
