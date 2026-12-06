import enum
import json
import unittest
from pathlib import Path

import click
from click.testing import CliRunner


SPEC = json.loads(Path(__file__).with_suffix(".json").read_text())


def invoke(kind, value, *, context_settings=None):
    @click.command(context_settings=context_settings)
    @click.option("--mode", type=kind, required=True)
    def cli(mode):
        click.echo(mode.name if isinstance(mode, enum.Enum) else mode)

    return CliRunner().invoke(cli, ["--mode", value], catch_exceptions=False)


class Regression(unittest.TestCase):
    def test_legacy_choice_still_requires_exact_match(self):
        choice = click.Choice(["syn", "sync"], case_sensitive=False)
        self.assertEqual(invoke(choice, "SYN").output, "syn\n")
        self.assertEqual(invoke(choice, "sy").exit_code, 2)


class Feature(unittest.TestCase):
    def assert_contract_case(self, rule):
        case = SPEC["cases"][rule]
        feature = getattr(click, SPEC["class_name"])
        choice = feature(case["choices"], **case["options"])
        result = invoke(choice, case["input"],
                        context_settings={"token_normalize_func": lambda s: s.replace("_", "-")})
        expected = case["expected"]
        if expected is None:
            self.assertEqual(result.exit_code, 2, result.output)
            self.assertIn("Invalid value for '--mode'", result.output)
        else:
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertEqual(result.output, expected + "\n")

    @unittest.skipUnless(SPEC["class_name"] == "PrefixChoice", "prefix-only contract")
    def test_prefix_exact_match_wins(self):
        self.assert_contract_case("exact beats earlier longer match")

    @unittest.skipUnless(SPEC["class_name"] == "PrefixChoice", "prefix-only contract")
    def test_prefix_unique_match(self):
        self.assert_contract_case("unique prefix")

    @unittest.skipUnless(SPEC["class_name"] == "PrefixChoice", "prefix-only contract")
    def test_prefix_ambiguity(self):
        self.assert_contract_case("ambiguous prefix")

    @unittest.skipUnless(SPEC["class_name"] == "PrefixChoice", "prefix-only contract")
    def test_prefix_one_character(self):
        self.assert_contract_case("one character")

    @unittest.skipUnless(SPEC["class_name"] == "PrefixChoice", "prefix-only contract")
    def test_prefix_two_characters(self):
        self.assert_contract_case("two characters")

    @unittest.skipUnless(SPEC["class_name"] == "PrefixChoice", "prefix-only contract")
    def test_prefix_empty_input(self):
        self.assert_contract_case("empty input")

    @unittest.skipUnless(SPEC["class_name"] == "PrefixChoice", "prefix-only contract")
    def test_prefix_length_after_normalization(self):
        self.assert_contract_case("length after normalization")

    @unittest.skipUnless(SPEC["class_name"] == "AliasChoice", "alias-only contract")
    def test_alias_canonical_input(self):
        self.assert_contract_case("canonical input")

    @unittest.skipUnless(SPEC["class_name"] == "AliasChoice", "alias-only contract")
    def test_alias_maps_to_canonical(self):
        self.assert_contract_case("alias maps to canonical")

    @unittest.skipUnless(SPEC["class_name"] == "AliasChoice", "alias-only contract")
    def test_alias_canonical_collision(self):
        self.assert_contract_case("canonical collision")

    @unittest.skipUnless(SPEC["class_name"] == "AliasChoice", "alias-only contract")
    def test_alias_same_target_canonical_collision(self):
        self.assert_contract_case("same-target canonical collision")

    @unittest.skipUnless(SPEC["class_name"] == "AliasChoice", "alias-only contract")
    def test_alias_rejects_ambiguous_aliases(self):
        self.assert_contract_case("ambiguous aliases")

    @unittest.skipUnless(SPEC["class_name"] == "AliasChoice", "alias-only contract")
    def test_alias_equivalent_spellings(self):
        self.assert_contract_case("equivalent aliases")

    def test_choice_normalizes_input_and_choices(self):
        self.assert_contract_case("context and case normalization")

    def test_choice_rejects_unmatched_input(self):
        self.assert_contract_case("unknown input")

    def test_choice_returns_original_enum_object(self):
        feature = getattr(click, SPEC["class_name"])
        mode = enum.Enum("Mode", ["ARCHIVE", "BUILD"])
        if SPEC["class_name"] == "PrefixChoice":
            choice = feature(mode, case_sensitive=False)
            spelling = "arch"
        else:
            choice = feature(mode, aliases={"old": mode.ARCHIVE})
            spelling = "old"
        self.assertIs(choice.convert(spelling, None, None), mode.ARCHIVE)

    @unittest.skipUnless(SPEC["class_name"] == "AliasChoice", "alias-only contract")
    def test_alias_rejects_undeclared_target(self):
        with self.assertRaises(ValueError):
            click.AliasChoice(["canonical"], aliases={"legacy": "missing"})

    @unittest.skipUnless(SPEC["class_name"] == "AliasChoice", "alias-only contract")
    def test_alias_completion_lists_canonical_choices_only(self):
        kind = click.AliasChoice(["canonical"], aliases={"legacy": "canonical"})
        self.assertEqual(kind.choices, ("canonical",))
        command = click.Command("example")
        option = click.Option(["--mode"], type=kind)
        context = click.Context(command)
        self.assertEqual([item.value for item in kind.shell_complete(context, option, "")], ["canonical"])
        self.assertEqual(kind.shell_complete(context, option, "leg"), [])


if __name__ == "__main__":
    unittest.main()
