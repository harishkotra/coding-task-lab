class PrefixChoice(Choice[ParamTypeValue]):
    """Accept a unique normalized prefix after trying exact matches."""

    def convert(
        self, value: t.Any, param: Parameter | None, ctx: Context | None
    ) -> ParamTypeValue:
        try:
            return super().convert(value, param, ctx)
        except BadParameter:
            normalized_input = self.normalize_choice(choice=value, ctx=ctx)
            if len(normalized_input) >= __MIN_LENGTH__:
                matches = [
                    choice
                    for choice, name in self._normalized_mapping(ctx).items()
                    if name.startswith(normalized_input)
                ]
                if len(matches) == 1:
                    return matches[0]
            raise
