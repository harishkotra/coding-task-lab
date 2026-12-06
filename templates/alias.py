class AliasChoice(Choice[ParamTypeValue]):
    """Accept explicit alternate spellings for canonical choice objects."""

    def __init__(
        self,
        choices: cabc.Iterable[ParamTypeValue],
        *,
        aliases: cabc.Mapping[str, ParamTypeValue],
        case_sensitive: bool = True,
    ) -> None:
        super().__init__(choices, case_sensitive=case_sensitive)
        self.aliases = dict(aliases)
        if any(target not in self.choices for target in self.aliases.values()):
            raise ValueError("Alias target must be a canonical choice")

    def convert(
        self, value: t.Any, param: Parameter | None, ctx: Context | None
    ) -> ParamTypeValue:
        canonical = self._normalized_mapping(ctx)
        normalized_input = self.normalize_choice(choice=value, ctx=ctx)
        matching_aliases = [
            target
            for alias, target in self.aliases.items()
            if self.normalize_choice(choice=alias, ctx=ctx) == normalized_input
        ]
        exact = [choice for choice, name in canonical.items() if name == normalized_input]
        if exact:
            if __REJECT_COLLISION__ and any(target != exact[0] for target in matching_aliases):
                self.fail("Alias conflicts with a canonical choice", param, ctx)
            return exact[0]
        if matching_aliases:
            if any(target != matching_aliases[0] for target in matching_aliases):
                self.fail("Alias matches multiple choices", param, ctx)
            target = matching_aliases[0]
            return next(choice for choice in self.choices if choice == target)
        return super().convert(value, param, ctx)
