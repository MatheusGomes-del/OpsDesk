import pytest

from app.cli.admin import main


def test_admin_cli_rejects_password_arguments_without_echoing_values(
    capsys: pytest.CaptureFixture[str],
) -> None:
    private_value = "synthetic-cli-password-99"
    with pytest.raises(SystemExit) as error:
        main(["provision-first-admin", "--password", private_value])

    assert error.value.code == 2
    captured = capsys.readouterr()
    assert private_value not in captured.out
    assert private_value not in captured.err
    assert "invalid command line" in captured.err
