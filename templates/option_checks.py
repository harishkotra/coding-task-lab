import json
import unittest
from pathlib import Path

import click
from click.testing import CliRunner


VALUE = json.loads(Path(__file__).with_suffix(".json").read_text())["config_value"]


def run(option_class, arguments=None, config=None, environment=None):
    @click.command()
    @click.option("--workers", cls=option_class, type=int, envvar="FACTORY_WORKERS", default=4)
    @click.pass_context
    def cli(ctx, workers):
        source = ctx.get_parameter_source("workers")
        click.echo(f"{workers}:{source.name}")

    result = CliRunner().invoke(
        cli, arguments or [], env={"FACTORY_WORKERS": environment},
        default_map=config, catch_exceptions=False,
    )
    assert result.exit_code == 0, result.output
    return result.output.strip()


class Feature(unittest.TestCase):
    def test_explicit_command_line_wins(self):
        self.assertEqual(run(click.ConfigFirstOption, ["--workers", "7"], {"workers": VALUE}, "5"), "7:COMMANDLINE")

    def test_config_wins_over_environment(self):
        self.assertEqual(run(click.ConfigFirstOption, config={"workers": VALUE}, environment="5"), f"{VALUE}:DEFAULT_MAP")

    def test_zero_config_wins_over_environment(self):
        self.assertEqual(run(click.ConfigFirstOption, config={"workers": 0}, environment="5"), "0:DEFAULT_MAP")

    def test_missing_config_falls_back_to_environment(self):
        self.assertEqual(run(click.ConfigFirstOption, config={"other": 3}, environment="5"), "5:ENVIRONMENT")

    def test_missing_sources_use_option_default(self):
        self.assertEqual(run(click.ConfigFirstOption), "4:DEFAULT")


class Regression(unittest.TestCase):
    def test_standard_option_keeps_environment_priority(self):
        self.assertEqual(run(click.Option, config={"workers": VALUE}, environment="5"), "5:ENVIRONMENT")


if __name__ == "__main__":
    unittest.main()
