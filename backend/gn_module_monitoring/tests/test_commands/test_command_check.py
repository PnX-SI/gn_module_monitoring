from flask import current_app

from gn_module_monitoring.command.cmd import cmd_check


class TestCheckCommand:
    def test_check_test_protocol(self):
        runner = current_app.test_cli_runner()
        result = runner.invoke(cmd_check, ["test_check"])
        assert result.exit_code == 0
        assert "Aucune anomalie détectée" in result.output
