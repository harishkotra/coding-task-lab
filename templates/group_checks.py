import json
import unittest
from pathlib import Path

import click
from click.testing import CliRunner


DATA = json.loads(Path(__file__).with_suffix(".json").read_text())
UNKNOWN = DATA["unknown"]


def create_group(group_class, **options):
    @click.group(cls=group_class, context_settings={"token_normalize_func": str.lower}, **options)
    @click.pass_context
    def cli(ctx):
        click.echo(f"selected={ctx.invoked_subcommand}")

    @cli.command()
    @click.option("--count", type=int, default=1)
    def deploy(count):
        click.echo(f"deploy={count}")

    @cli.command()
    @click.option("--label")
    @click.argument("words", nargs=-1)
    @click.pass_context
    def inspect(ctx, label, words):
        click.echo(json.dumps([ctx.info_name, label, list(words)]))

    return cli


def invoke(*args, **options):
    return CliRunner().invoke(create_group(click.FallbackGroup, **options), args, catch_exceptions=False)


class Feature(unittest.TestCase):
    def test_forwards_original_word_and_remaining_arguments(self):
        operand = DATA["operand"]
        result = invoke(UNKNOWN, operand, "--label", "demo", "tail", fallback_command="inspect")
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(json.loads(result.output.splitlines()[1])[1:], ["demo", [UNKNOWN, operand, "tail"]])

    def test_reports_registered_fallback_in_parent_and_child_contexts(self):
        result = invoke(UNKNOWN, fallback_command="inspect")
        self.assertEqual(result.exit_code, 0, result.output)
        selection, payload = result.output.splitlines()
        self.assertEqual(selection, "selected=inspect")
        self.assertEqual(json.loads(payload)[0], "inspect")

    def test_exact_registered_command_wins(self):
        result = invoke("deploy", fallback_command="inspect")
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(result.output, "selected=deploy\ndeploy=1\n")

    def test_normalized_registered_command_wins(self):
        result = invoke("DEPLOY", fallback_command="inspect")
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(result.output, "selected=deploy\ndeploy=1\n")

    def test_explicit_fallback_command_uses_normal_arguments(self):
        result = invoke("inspect", UNKNOWN, fallback_command="inspect")
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(json.loads(result.output.splitlines()[1])[2], [UNKNOWN])

    def test_existing_command_error_does_not_fall_back(self):
        result = invoke("deploy", "--count", "invalid", fallback_command="inspect")
        self.assertEqual(result.exit_code, 2, result.output)
        self.assertIn("Invalid value for '--count'", result.output)
        self.assertNotIn("selected=inspect", result.output)

    def test_disabled_fallback_preserves_unknown_command_error(self):
        result = invoke(UNKNOWN)
        self.assertEqual(result.exit_code, 2, result.output)
        self.assertIn("No such command", result.output)

    def test_unregistered_fallback_preserves_unknown_command_error(self):
        result = invoke(UNKNOWN, fallback_command="unregistered")
        self.assertEqual(result.exit_code, 2, result.output)
        self.assertIn("No such command", result.output)

    def test_group_help_still_shows_registered_commands(self):
        result = invoke("--help", fallback_command="inspect")
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("Commands:", result.output)
        self.assertIn("deploy", result.output)
        self.assertNotIn("selected=", result.output)

    def test_empty_input_preserves_group_behavior(self):
        expected = CliRunner().invoke(create_group(click.Group), [])
        result = invoke(fallback_command="inspect")
        self.assertEqual(result.exit_code, expected.exit_code, result.output)
        self.assertEqual(result.output, expected.output)

    def test_option_like_word_does_not_trigger_fallback(self):
        result = invoke("--", "--unknown", fallback_command="inspect")
        self.assertEqual(result.exit_code, 2, result.output)
        self.assertNotIn("selected=inspect", result.output)

    def test_resilient_parsing_does_not_trigger_fallback(self):
        group = create_group(click.FallbackGroup, fallback_command="inspect")
        context = click.Context(group, resilient_parsing=True)
        self.assertEqual(group.resolve_command(context, [UNKNOWN]), (None, None, []))

    def test_rejects_chain_with_fallback(self):
        with self.assertRaises(ValueError):
            create_group(click.FallbackGroup, chain=True, fallback_command="inspect")


class Regression(unittest.TestCase):
    def test_plain_group_still_rejects_unknown_command(self):
        result = CliRunner().invoke(create_group(click.Group), [UNKNOWN])
        self.assertEqual(result.exit_code, 2, result.output)
        self.assertIn("No such command", result.output)


if __name__ == "__main__":
    unittest.main()
