class AliasChoice(Choice[ParamTypeValue]):
    """Separately structured candidate for the canonical-priority spec."""

    def __init__(self, choices, *, aliases, case_sensitive=True):
        super().__init__(choices, case_sensitive=case_sensitive)
        self.alias_positions = {}
        for spelling, target in aliases.items():
            self.alias_positions[spelling] = self.choices.index(target)

    def convert(self, value, param, ctx):
        try:
            return super().convert(value, param, ctx)
        except BadParameter:
            normalized_input = self.normalize_choice(choice=value, ctx=ctx)
            positions = {
                position
                for spelling, position in self.alias_positions.items()
                if self.normalize_choice(choice=spelling, ctx=ctx) == normalized_input
            }
            if len(positions) == 1:
                return self.choices[positions.pop()]
            raise
